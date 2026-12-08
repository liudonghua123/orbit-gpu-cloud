"""Dashboard aggregation, synthetic telemetry, integration health and the event feed."""

from __future__ import annotations

import math
import sqlite3
from typing import Any

from ..adapters.registry import registry
from ..config import settings
from ..db import PROJECT_TENANT, query
from ..security import can_access_tenant
from .billing import summary as billing_summary
from .cluster import overview as cluster_overview
from .clusters import summary as clusters_summary


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def dashboard() -> dict[str, Any]:
    """KPIs, utilisation trend, vendor capacity and health for the overview page."""
    from ..security import scoped_tenants
    allowed = scoped_tenants()
    if "*" in allowed:
        scope_sql, params = "", tuple()
    elif allowed:
        scope_sql = " AND tenant_id IN (" + ",".join("?" for _ in allowed) + ")"
        params = tuple(allowed)
    else:
        scope_sql, params = " AND 1=0", tuple()
    conn = _connect()
    try:
        running_envs = conn.execute(f"SELECT COUNT(*) FROM environments WHERE status='running'{scope_sql}", params).fetchone()[0]
        running_jobs = conn.execute(f"SELECT COUNT(*) FROM jobs WHERE status='running'{scope_sql}", params).fetchone()[0]
        services = conn.execute(f"SELECT COUNT(*) FROM services WHERE status='healthy'{scope_sql}", params).fetchone()[0]
        events = query(conn, "SELECT * FROM events ORDER BY ts DESC LIMIT 6")
        projects = [p for p in query(conn, "SELECT * FROM projects ORDER BY used_hours DESC")
                    if can_access_tenant(PROJECT_TENANT.get(p["id"]))]
    finally:
        conn.close()
    cluster = cluster_overview()
    fleet = clusters_summary()
    bill = billing_summary()
    return {
        "kpis": {
            "gpu_utilization": cluster["utilization"],
            "allocated_cards": cluster["allocated_cards"],
            "total_cards": cluster["total_cards"],
            "vendors": cluster.get("vendors", []),
            "vendor_count": len(cluster.get("vendors", [])),
            "partitionable": cluster.get("partitionable", 0),
            "clusters": fleet["total"],
            "healthy_clusters": fleet["healthy"],
            "running_environments": running_envs,
            "running_jobs": running_jobs,
            "healthy_services": services,
            "today_cost": bill["today"],
            "currency": bill["currency"],
        },
        "cluster": cluster,
        "clusters": fleet["items"],
        "fleet": {key: value for key, value in fleet.items() if key != "items"},
        "events": events,
        "projects": projects,
        "billing": bill,
    }


def timeseries(metric: str = "gpu", points: int = 24) -> list[dict[str, Any]]:
    """Utilisation series; live mode swaps in Prometheus."""
    base = {"gpu": 62, "memory": 48, "token": 71}.get(metric, 60)
    result = []
    for index in range(points):
        phase = index * 0.55
        value = base + 12 * math.sin(phase) + 6 * math.cos(phase * 0.4)
        result.append({"index": index, "label": f"{index:02d}:00", "value": round(max(4, min(98, value)), 1)})
    return result


def integrations() -> list[dict[str, Any]]:
    """Adapter health as rendered in the UI."""
    return registry.health()


def events(limit: int = 30) -> list[dict[str, Any]]:
    """Recent activity for the overview feed."""
    conn = _connect()
    try:
        return query(conn, "SELECT * FROM events ORDER BY ts DESC LIMIT ?", (limit,))
    finally:
        conn.close()
