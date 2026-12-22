"""Environments: capacity reservation, manifest rendering and lifecycle actions.

Creating an environment reserves ``count × fraction`` card equivalents, renders a
Kubeflow Notebook manifest and records the target cluster; stopping settles the
bill and returns the capacity.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime
from typing import Any

import yaml

from ..adapters.registry import registry
from ..config import settings
from ..db import execute, now, one, query
from ..models import EnvironmentCreate
from ..security import identity, in_scope
from . import clusters, slicing
from .iam import resolve_project

RESOURCE_MAP = {
    "NVIDIA A100 80GB": {"nvidia.com/gpu": "gpu", "nvidia.com/gpumem": "mem"},
    "NVIDIA H100 80GB": {"nvidia.com/gpu": "gpu", "nvidia.com/gpumem": "mem"},
    "NVIDIA L4": {"nvidia.com/gpu": "gpu", "nvidia.com/gpumem": "mem"},
    "NVIDIA L40S": {"nvidia.com/gpu": "gpu", "nvidia.com/gpumem": "mem"},
    "AMD MI300X": {"amd.com/gpu": "gpu"},
    "Ascend 910B": {"huawei.com/Ascend910B3": "gpu"},
    "Hygon DCU": {"hygon.com/dcunum": "gpu", "hygon.com/dcumem": "mem"},
    "Cambricon MLU590": {"cambricon.com/vmlu": "gpu", "cambricon.com/mlu590.smlu.vmemory": "mem"},
    "MetaX C500": {"metax-tech.com/gpu": "gpu"},
    "Moore Threads S4000": {"mthreads.com/vgpu": "gpu"},
}


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _decode(row: dict[str, Any]) -> dict[str, Any]:
    row["config"] = json.loads(row["config"] or "{}")
    return row


def list_environments(kind: str | None = None) -> list[dict[str, Any]]:
    """Environments inside the caller's scope, optionally by kind."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT * FROM environments ORDER BY created_at DESC")
        return [_decode(row) for row in rows if (not kind or row["kind"] == kind) and in_scope(row)]
    finally:
        conn.close()


def get_environment(env_id: str) -> dict[str, Any] | None:
    """One environment (config JSON decoded), or ``None``."""
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM environments WHERE id=?", (env_id,))
        return _decode(row) if row else None
    finally:
        conn.close()


def _resources(gpu_type: str, gpu_count: int, memory_mb: int, profile: str | None = None) -> dict[str, Any]:
    """Kubernetes resource requests for a whole card or a MIG/vGPU slice."""
    sliced = slicing.manifest_resources(gpu_type, profile, gpu_count)
    if sliced:
        return sliced
    mapping = RESOURCE_MAP.get(gpu_type, {"nvidia.com/gpu": "gpu", "nvidia.com/gpumem": "mem"})
    result: dict[str, Any] = {}
    for key, kind in mapping.items():
        result[key] = gpu_count if kind == "gpu" else (memory_mb or 4096)
    return result


def _cluster_context(env: dict[str, Any]) -> dict[str, Any]:
    if not env.get("cluster_id"):
        return {"code": "default", "endpoint": "", "region": ""}
    item = clusters.get_cluster(env["cluster_id"])
    if not item:
        return {"code": "default", "endpoint": "", "region": ""}
    return {"code": item["code"], "endpoint": item["endpoint"], "region": item["region"],
            "namespace_prefix": str(settings.get("conventions", "namespace_prefix", default="gpu"))}


def render_manifest(env: dict[str, Any]) -> str:
    """Render the Notebook manifest for an environment, slice-aware."""
    prefix = str(settings.get("conventions", "namespace_prefix", default="gpu"))
    namespace = f"{prefix}-{env['project']}"
    image = env["image"] or str(settings.get("conventions", "default_image", env["kind"],
                                              default="registry.local/ai/notebook:latest"))
    cpu = str(settings.get("conventions", "default_cpu", default="2"))
    memory = str(settings.get("conventions", "default_memory", default="8Gi"))
    slice_memory = env.get("gpu_memory_mb") or 0
    gpu_resources = _resources(env["gpu_type"], env["gpu_count"], slice_memory, env.get("profile"))
    resources = {"requests": {"cpu": cpu, "memory": memory, **gpu_resources},
                 "limits": {"cpu": cpu, "memory": memory, **gpu_resources}}
    context = _cluster_context(env)
    common_labels = {"orbit.dev/project": env["project"], "orbit.dev/kind": env["kind"],
                     "orbit.dev/cluster": context["code"], "orbit.dev/billing": "gpu_hour"}
    kind = env["kind"]
    if kind == "dev":
        spec = {
            "apiVersion": "kubeflow.org/v1", "kind": "Notebook",
            "metadata": {"name": env["name"], "namespace": namespace, "labels": common_labels},
            "spec": {"template": {"spec": {"containers": [{
                "name": "notebook", "image": image,
                "resources": resources,
                "env": [{"name": "JUPYTER_ENABLE_LAB", "value": "yes"}],
            }]}}},
        }
    elif kind == "inference":
        spec = {
            "apiVersion": "serving.kserve.io/v1beta1", "kind": "InferenceService",
            "metadata": {"name": env["name"], "namespace": namespace, "labels": common_labels},
            "spec": {"predictor": {"model": {"name": "default", "uri": image, "resources": resources}}},
        }
    else:
        spec = {
            "apiVersion": "kubeflow.org/v1", "kind": "PyTorchJob",
            "metadata": {"name": env["name"], "namespace": namespace, "labels": common_labels},
            "spec": {"runWithDepth": True, "pytorchReplicaSpecs": {"Master": {
                "replicas": max(1, env["gpu_count"]), "restartPolicy": "OnFailure",
                "template": {"spec": {"containers": [{"name": "pytorch", "image": image,
                                                      "resources": resources}]}}}}},
        }
    annotations = spec["metadata"].setdefault("annotations", {})
    annotations["orbit.dev/cluster"] = context["code"]
    annotations["orbit.dev/cluster-endpoint"] = context["endpoint"] or "in-cluster"
    annotations["orbit.dev/region"] = context["region"] or "default"
    annotations.update(slicing.annotations(env["gpu_type"], env.get("profile")))
    if env.get("profile"):
        annotations["orbit.dev/gpu-profile"] = env["profile"]
    if env.get("config", {}).get("advanced"):
        annotations["orbit.dev/advanced-config"] = "enabled"
        annotations["orbit.dev/advanced"] = json.dumps(env["config"]["advanced"])
    body = yaml.safe_dump(spec, allow_unicode=True, sort_keys=False)
    header = (f"# cluster: {context['code']} ({context['endpoint'] or 'in-cluster'})\n"
              f"# context: {context['code']}\n")
    if env.get("profile"):
        profile = slicing.resolve(env["gpu_type"], env["profile"])
        header += (f"# gpu: {env['gpu_type']} · {profile['name']} "
                   f"({profile['memory_mb']} MB, {float(profile['fraction']):.0%} of a card)\n")
    header += f"# apply: kubectl --context {context['code']} apply -f -\n"
    return header + body


def _target_cluster(code: str | None, gpu_type: str, gpu_count: int,
                    profile: str | None = None) -> dict[str, Any]:
    if gpu_count > 0:
        return clusters.choose_cluster(gpu_type, gpu_count, code, profile)
    if code:
        item = clusters.get_cluster(code)
        if not item:
            raise ValueError(f"Cluster '{code}' not found")
        return {"cluster": item["code"], "cluster_id": item["id"], "name": item["name"],
                "endpoint": item["endpoint"], "region": item["region"], "status": item["status"]}
    item = clusters.default_cluster()
    return {"cluster": item["code"], "cluster_id": item["id"], "name": item["name"],
            "endpoint": item["endpoint"], "region": item["region"], "status": item["status"]}


def create_environment(payload: EnvironmentCreate) -> dict[str, Any]:
    """Reserve capacity, pick a cluster and persist the environment."""
    env_id = f"env-{uuid.uuid4().hex[:8]}"
    prefix = str(settings.get("conventions", "namespace_prefix", default="gpu"))
    actor = identity()
    project, tenant_id = resolve_project(payload.project, actor)
    payload.project = project
    from .billing import get_wallet
    wallet = get_wallet("user", actor.get("id"))
    if wallet and float(wallet["balance_hours"]) <= 0:
        raise ValueError("GPU-hour quota exhausted. Ask your tenant admin for more quota.")
    target = _target_cluster(payload.cluster, payload.gpu_type, payload.gpu_count, payload.profile)
    profile = slicing.resolve(payload.gpu_type, payload.profile)
    slice_fraction = float(profile["fraction"]) if payload.profile else None
    memory_mb = payload.gpu_memory_mb or (int(profile["memory_mb"]) if payload.profile else 0)
    row = {
        "id": env_id, "name": payload.name, "kind": payload.kind, "project": project,
        "tenant_id": tenant_id, "user_id": actor.get("id"), "cluster_id": target["cluster_id"],
        "image": payload.image or str(settings.get("conventions", "default_image", payload.kind,
                                                   default="registry.local/ai/notebook:latest")),
        "gpu_type": payload.gpu_type, "gpu_count": payload.gpu_count,
        "gpu_memory_mb": memory_mb, "status": "provisioning",
        "endpoint": f"https://{payload.name}.{prefix}.orbit.local", "created_at": now(),
        "started_at": None, "stopped_at": None,
        "config": json.dumps({"cpu": settings.get("conventions", "default_cpu", default="2"),
                              "memory": settings.get("conventions", "default_memory", default="8Gi"),
                              "command": payload.command, "advanced": payload.advanced,
                              "cluster": target["cluster"], "cluster_name": target["name"],
                              "cluster_endpoint": target["endpoint"], "cluster_region": target["region"],
                              "profile": payload.profile or "", "profile_name": profile["name"],
                              "manifest": ""}),
    }
    conn = _connect()
    try:
        if payload.gpu_count > 0:
            clusters.allocate_capacity(target["cluster_id"], payload.gpu_type, payload.gpu_count, payload.profile)
        execute(conn, "INSERT INTO environments (id,name,kind,project,tenant_id,user_id,cluster_id,image,gpu_type,gpu_count,gpu_memory_mb,status,endpoint,created_at,started_at,stopped_at,config,profile,profile_kind,slice_fraction) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (*tuple(row.values()), payload.profile, profile["kind"] if payload.profile else None, slice_fraction))
        env = get_environment(env_id) or row
        manifest = render_manifest(env)
        env["config"]["manifest"] = manifest
        execute(conn, "UPDATE environments SET config=? WHERE id=?", (json.dumps(env["config"]), env_id))
        if settings.mode == "live" and not settings.get("runtime", "dry_run", default=False):
            result = registry.get("kubeflow").apply(manifest, context=target["cluster"])
            execute(conn, "INSERT INTO events (ts,level,source,message) VALUES (?,?,?,?)",
                    (now(), "info" if result.ok else "error", "kubeflow",
                     f"apply {env['name']} on {target['cluster']}: {result.detail}"
                     + ("" if result.ok else f" — {result.error}")))
        return get_environment(env_id) or env
    except Exception:
        conn.rollback()
        if payload.gpu_count > 0:
            clusters.release_capacity(target["cluster_id"], payload.gpu_type, payload.gpu_count, payload.profile)
        raise
    finally:
        conn.close()


def environment_action(env_id: str, action: str) -> dict[str, Any] | None:
    """Start, stop or delete; stop settles the bill before releasing capacity."""
    from .billing import finalize_environment_bill

    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM environments WHERE id=?", (env_id,))
        if not row:
            return None
        held = row["status"] in ("provisioning", "running")
        if action == "start":
            if row["status"] == "stopped" and row["gpu_count"] > 0:
                clusters.allocate_capacity(row.get("cluster_id"), row["gpu_type"], row["gpu_count"], row.get("profile"))
            execute(conn, "UPDATE environments SET status='running', started_at=?, stopped_at=NULL WHERE id=?", (now(), env_id))
        elif action == "stop":
            if row["status"] == "running":
                finalize_environment_bill(row)
            if held:
                clusters.release_capacity(row.get("cluster_id"), row["gpu_type"], row["gpu_count"], row.get("profile"))
            execute(conn, "UPDATE environments SET status='stopped', stopped_at=? WHERE id=?", (now(), env_id))
        elif action == "delete":
            if row["status"] == "running":
                finalize_environment_bill(row)
            if held:
                clusters.release_capacity(row.get("cluster_id"), row["gpu_type"], row["gpu_count"], row.get("profile"))
            execute(conn, "DELETE FROM environments WHERE id=?", (env_id,))
            return {"id": env_id, "deleted": True}
        else:
            return None
        execute(conn, "INSERT INTO events (ts,level,source,message) VALUES (?,?,?,?)",
                (now(), "info", "workspace",
                 f"{action} {row['name']} on {clusters.code_for(row.get('cluster_id'))}"))
        return get_environment(env_id)
    finally:
        conn.close()
