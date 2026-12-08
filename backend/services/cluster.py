"""Resource inventory: GPU models and nodes across all clusters."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..adapters.registry import registry
from ..config import settings
from ..db import query


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def list_resources(vendor: str | None = None, cluster: str | None = None) -> list[dict[str, Any]]:
    """GPU models per cluster with total, allocated and free cards."""
    conn = _connect()
    try:
        rows = query(conn,
                     "SELECT r.*, c.code AS cluster, c.name AS cluster_name, c.status AS cluster_status,"
                     " c.region AS cluster_region FROM resources r"
                     " LEFT JOIN clusters c ON c.id = r.cluster_id ORDER BY c.is_default DESC, r.vendor, r.name")
        return [row for row in rows
                if (not vendor or row["vendor"].lower() == vendor.lower())
                and (not cluster or cluster in (row.get("cluster"), row.get("cluster_id")))]
    finally:
        conn.close()


def list_nodes(cluster: str | None = None) -> list[dict[str, Any]]:
    """Nodes with their accelerator inventory, optionally for one cluster."""
    conn = _connect()
    try:
        rows = query(conn,
                     "SELECT n.*, c.code AS cluster, c.name AS cluster_name FROM nodes n"
                     " LEFT JOIN clusters c ON c.id = n.cluster_id ORDER BY c.is_default DESC, n.name")
        result = []
        for row in rows:
            if cluster and cluster not in (row.get("cluster"), row.get("cluster_id")):
                continue
            row["cards"] = json.loads(row["cards"] or "[]")
            row["labels"] = json.loads(row["labels"] or "{}")
            row["unschedulable"] = bool(row.get("unschedulable"))
            result.append(row)
        return result
    finally:
        conn.close()


def overview() -> dict[str, Any]:
    """Fleet totals for the resources page header."""
    resources = list_resources()
    total = sum(row["total"] for row in resources)
    allocated = round(sum(float(row["allocated"] or 0) for row in resources), 2)
    conn = _connect()
    try:
        rows = query(conn, "SELECT id,code,name,status,role,region,is_default FROM clusters")
    finally:
        conn.close()
    return {
        "total_cards": total,
        "allocated_cards": allocated,
        "utilization": round(allocated / total * 100, 1) if total else 0,
        "vendors": sorted({row["vendor"] for row in resources}),
        "partitionable": sum(row["total"] for row in resources if row["partitionable"]),
        "nodes": len(list_nodes()),
        "clusters": len(rows),
        "healthy_clusters": len([row for row in rows if row["status"] == "healthy"]),
        "cluster_list": [{"id": row["id"], "code": row["code"], "name": row["name"],
                          "status": row["status"], "role": row["role"],
                          "region": row["region"], "is_default": bool(row["is_default"])} for row in rows],
    }


def sync() -> list[dict[str, Any]]:
    """Re-read inventory after a cluster sync."""
    return registry.sync()
