"""Training jobs: queue admission, gang-scheduling metadata and Volcano manifests."""

from __future__ import annotations

import json
import sqlite3
import uuid

import yaml

from ..adapters.registry import registry
from ..config import settings
from ..db import execute, now, one, query
from ..models import JobCreate
from ..security import identity, in_scope
from . import clusters
from .iam import resolve_project
from . import slicing
from .workspace import RESOURCE_MAP, _resources, _target_cluster


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def list_jobs(status: str | None = None) -> list[dict[str, object]]:
    """Jobs inside the caller's scope, optionally filtered by status."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT * FROM jobs ORDER BY created_at DESC")
        for row in rows:
            row["detail"] = json.loads(row["detail"] or "{}")
        return [row for row in rows if (not status or row["status"] == status) and in_scope(row)]
    finally:
        conn.close()


def render_job_manifest(job: dict[str, object]) -> str:
    """Render the Volcano Job manifest for a training job."""
    prefix = str(settings.get("conventions", "namespace_prefix", default="gpu"))
    queue = job["queue"] or f"{settings.get('conventions', 'queue_prefix', default='team')}-{job['project']}"
    resources = _resources(str(job["gpu_type"]), int(job["gpu_count"]), 0, job.get("profile"))
    cluster_code = "default"
    cluster_endpoint = ""
    if job.get("cluster_id"):
        item = clusters.get_cluster(str(job["cluster_id"]))
        if item:
            cluster_code, cluster_endpoint = item["code"], item["endpoint"]
    spec = {
        "apiVersion": "batch.volcano.sh/v1alpha1", "kind": "Job",
        "metadata": {"name": job["name"], "namespace": f"{prefix}-{job['project']}",
                     "labels": {"orbit.dev/project": str(job["project"]), "orbit.dev/queue": str(queue),
                                "orbit.dev/cluster": cluster_code},
                     "annotations": {"orbit.dev/cluster": cluster_code,
                                     "orbit.dev/cluster-endpoint": cluster_endpoint or "in-cluster",
                                     **slicing.annotations(str(job["gpu_type"]), job.get("profile"))}},
        "spec": {
            "schedulerName": "volcano",
            "queue": queue,
            "tasks": [{"name": "worker", "replicas": int(job["gpu_count"]),
                       "template": {"spec": {"containers": [{
                           "name": "trainer",
                           "image": "registry.local/ai/trainer:latest",
                           "command": ["python", "train.py"],
                           "resources": {"limits": resources, "requests": resources},
                       }], "restartPolicy": "Never"}}}],
        },
    }
    body = yaml.safe_dump(spec, allow_unicode=True, sort_keys=False)
    return (f"# cluster: {cluster_code} ({cluster_endpoint or 'in-cluster'})\n"
            f"# context: {cluster_code}\n# apply: kubectl --context {cluster_code} apply -f -\n" + body)


def create_job(payload: JobCreate) -> dict[str, object]:
    """Reserve capacity and persist a queued training job."""
    job_id = f"job-{uuid.uuid4().hex[:8]}"
    actor = identity()
    project, tenant_id = resolve_project(payload.project, actor)
    payload.project = project
    from .billing import get_wallet
    wallet = get_wallet("user", actor.get("id"))
    if wallet and float(wallet["balance_hours"]) <= 0:
        raise ValueError("GPU-hour quota exhausted. Ask your tenant admin for more quota.")
    queue = payload.queue or f"{settings.get('conventions', 'queue_prefix', default='team')}-{project}"
    target = _target_cluster(payload.cluster, payload.gpu_type, payload.gpu_count, payload.profile)
    profile = slicing.resolve(payload.gpu_type, payload.profile)
    clusters.allocate_capacity(target["cluster_id"], payload.gpu_type, payload.gpu_count, payload.profile)
    detail = {"framework": payload.framework, "script": payload.script, "advanced": payload.advanced,
              "cluster": target["cluster"], "cluster_region": target["region"],
              "profile": payload.profile or "", "profile_name": profile["name"]}
    conn = _connect()
    try:
        execute(conn, "INSERT INTO jobs (id,name,kind,project,tenant_id,user_id,cluster_id,queue,gpu_type,gpu_count,status,progress,created_at,detail,profile,profile_kind,slice_fraction) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, payload.name, payload.kind, project, tenant_id, actor.get("id"),
                 target["cluster_id"], queue, payload.gpu_type, payload.gpu_count, "queued", 0,
                 now(), json.dumps(detail), payload.profile,
                 profile["kind"] if payload.profile else None,
                 float(profile["fraction"]) if payload.profile else None))
        row = one(conn, "SELECT * FROM jobs WHERE id=?", (job_id,)) or {}
        manifest = render_job_manifest(row)
        if settings.mode == "live" and not settings.get("runtime", "dry_run", default=False):
            result = registry.get("kubeflow").apply(manifest, context=target["cluster"])
            execute(conn, "INSERT INTO events (ts,level,source,message) VALUES (?,?,?,?)",
                    (now(), "info" if result.ok else "error", "volcano",
                     f"submit {payload.name} on {target['cluster']}: {result.detail}"
                     + ("" if result.ok else f" — {result.error}")))
        return {**row, "manifest": manifest}
    except Exception:
        conn.rollback()
        clusters.release_capacity(target["cluster_id"], payload.gpu_type, payload.gpu_count, payload.profile)
        raise
    finally:
        conn.close()


def job_action(job_id: str, action: str) -> dict[str, object] | None:
    """Cancel, retry or delete a job, releasing capacity when the job ends."""
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM jobs WHERE id=?", (job_id,))
        if not row:
            return None
        if action == "cancel":
            if row["status"] in ("queued", "running"):
                clusters.release_capacity(row.get("cluster_id"), row["gpu_type"], row["gpu_count"], row.get("profile"))
            execute(conn, "UPDATE jobs SET status='cancelled' WHERE id=?", (job_id,))
        elif action == "retry":
            if row["status"] == "cancelled":
                clusters.allocate_capacity(row.get("cluster_id"), row["gpu_type"], row["gpu_count"], row.get("profile"))
            execute(conn, "UPDATE jobs SET status='queued', progress=0 WHERE id=?", (job_id,))
        elif action == "delete":
            if row["status"] in ("queued", "running"):
                clusters.release_capacity(row.get("cluster_id"), row["gpu_type"], row["gpu_count"], row.get("profile"))
            execute(conn, "DELETE FROM jobs WHERE id=?", (job_id,))
            execute(conn, "INSERT INTO events (ts,level,source,message) VALUES (?,?,?,?)",
                    (now(), "info", "jobs",
                     f"delete {row['name']} on {clusters.code_for(row.get('cluster_id'))}"))
            return {"id": job_id, "deleted": True}
        else:
            return None
        execute(conn, "INSERT INTO events (ts,level,source,message) VALUES (?,?,?,?)",
                (now(), "info", "jobs", f"{action} {row['name']}"))
        return one(conn, "SELECT * FROM jobs WHERE id=?", (job_id,))
    finally:
        conn.close()
