"""Inference service endpoints: list, create, scale, delete."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from ...config import settings
from ...db import now, query, execute
from ...models import ServiceCreate
from ...security import can_access_tenant, identity, require
from ...services import audit, clusters, slicing
from ...services.iam import resolve_project
from ...services.workspace import _target_cluster

router = APIRouter()


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


@router.get("/services")
def list_services() -> list[dict[str, Any]]:
    """Inference services."""
    conn = _connect()
    try:
        if settings.mode == "demo":
            _simulate_rollout(conn)
        return [row for row in query(conn,
                "SELECT s.*, c.code AS cluster, c.name AS cluster_name FROM services s"
                " LEFT JOIN clusters c ON c.id=s.cluster_id ORDER BY s.qps DESC")
                if can_access_tenant(row.get("tenant_id"))]
    finally:
        conn.close()


def _simulate_rollout(conn: sqlite3.Connection) -> None:
    """Demo mode has no controller, so simulate readiness a few seconds after create."""
    cutoff = (datetime.now() - timedelta(seconds=8)).replace(microsecond=0).isoformat()
    pending = query(conn, "SELECT id FROM services WHERE status='provisioning'"
                          " AND (created_at IS NULL OR created_at <= ?)", (cutoff,))
    if not pending:
        return
    for row in pending:
        execute(conn, "UPDATE services SET status='healthy', qps=0.0 WHERE id=?", (row["id"],))
    conn.commit()


@router.post("/services")
def create_service(payload: ServiceCreate, _=Depends(require("service:create"))) -> dict[str, Any]:
    """Create an inference service and reserve capacity."""
    service_id = f"svc-{payload.name[:12]}"
    actor = identity()
    project, tenant_id = resolve_project(payload.project, actor)
    profile = slicing.resolve(payload.gpu_type, payload.profile)
    try:
        target = _target_cluster(payload.cluster, payload.gpu_type, max(1, payload.replicas), payload.profile)
        clusters.allocate_capacity(target["cluster_id"], payload.gpu_type, max(1, payload.replicas), payload.profile)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    conn = _connect()
    try:
        execute(conn, "INSERT INTO services (id,name,model,engine,gpu_type,replicas,endpoint,status,qps,tokens_24h,tenant_id,user_id,created_at,cluster_id,profile,profile_kind,slice_fraction) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (service_id, payload.name, payload.model, payload.engine, payload.gpu_type,
                 payload.replicas, f"https://{payload.name}.orbit.local/v1", "provisioning", 0.0, 0,
                 tenant_id, actor.get("id"), now(), target["cluster_id"], payload.profile,
                 profile["kind"] if payload.profile else None,
                 float(profile["fraction"]) if payload.profile else None))
        execute(conn, "INSERT INTO events (ts,level,source,message) VALUES (?,?,?,?)",
                (now(), "info", "gpustack", f"create service {payload.name} on {target['cluster']}"))
        return {"id": service_id, "status": "provisioning", "name": payload.name,
                "cluster": target["cluster"], "profile": payload.profile or ""}
    except sqlite3.IntegrityError as error:
        # Roll back before compensating, otherwise the open write transaction
        # blocks the capacity release on a second connection.
        conn.rollback()
        clusters.release_capacity(target["cluster_id"], payload.gpu_type, max(1, payload.replicas), payload.profile)
        raise HTTPException(409, f"A service named '{payload.name}' already exists") from error
    except Exception:
        conn.rollback()
        clusters.release_capacity(target["cluster_id"], payload.gpu_type, max(1, payload.replicas), payload.profile)
        raise
    finally:
        conn.close()


@router.post("/services/{service_id}/{action}")
def service_action(service_id: str, action: str, _=Depends(require("service:operate"))) -> dict[str, Any]:
    """Scale up, scale down or delete a service."""
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM services WHERE id=?", (service_id,)).fetchone()
        if not row:
            raise HTTPException(404, "service not found")
        if not can_access_tenant(row["tenant_id"]):
            raise HTTPException(404, "service not found")
        if action == "scale-up":
            try:
                clusters.allocate_capacity(row["cluster_id"], row["gpu_type"], 1, row["profile"])
            except ValueError as error:
                raise HTTPException(400, str(error)) from error
            execute(conn, "UPDATE services SET replicas=replicas+1, status=CASE WHEN status='provisioning' THEN status ELSE 'healthy' END WHERE id=?", (service_id,))
        elif action == "scale-down":
            if int(row["replicas"]) > 1:
                clusters.release_capacity(row["cluster_id"], row["gpu_type"], 1, row["profile"])
            execute(conn, "UPDATE services SET replicas=MAX(1,replicas-1) WHERE id=?", (service_id,))
        elif action == "restart":
            execute(conn, "UPDATE services SET status='healthy' WHERE id=?", (service_id,))
        elif action == "delete":
            clusters.release_capacity(row["cluster_id"], row["gpu_type"], int(row["replicas"]), row["profile"])
            execute(conn, "DELETE FROM services WHERE id=?", (service_id,))
            audit.event("inference", f"delete {row['name']} on {clusters.code_for(row['cluster_id'])}",
                        actor="api")
            return {"id": service_id, "deleted": True}
        else:
            raise HTTPException(400, "invalid action")
        return dict(conn.execute("SELECT * FROM services WHERE id=?", (service_id,)).fetchone())
    finally:
        conn.close()
