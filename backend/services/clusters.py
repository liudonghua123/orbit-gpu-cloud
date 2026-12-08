"""Cluster registry, node inventory, component matrix, capacity ledger and placement.

Capacity is measured in **card equivalents** (a float — a 1/7 MIG slice is 0.1429)
so whole cards and slices share one ledger. ``reconcile_allocations()`` rebuilds
``resources.allocated`` from live workloads on start-up: the ledger is derived
state, so seeds and crash drift cannot survive a restart.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import tempfile
import time
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import yaml

from ..config import settings
from ..db import execute, now, one, query
from ..security import identity
from . import slicing
from .audit import event


class _LiteralDumper(yaml.SafeDumper):
    """Emit multi-line strings as literal blocks so ConfigMap data stays readable."""


def _literal_str(dumper: yaml.SafeDumper, data: str):
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_LiteralDumper.add_representer(str, _literal_str)


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# Component catalog: everything that must exist on a node before it can serve
# GPU workloads. Charts are only used in live mode; demo mode tracks state.
# ---------------------------------------------------------------------------

COMPONENTS: list[dict[str, Any]] = [
    {"key": "hami", "name": "HAMi", "namespace": "kube-system", "chart": "hami/hami",
     "version": "2.4.1", "layer": "device", "required": True,
     "detail": "Heterogeneous device plugin, vGPU slicing and resource registration"},
    {"key": "kueue", "name": "Kueue", "namespace": "kueue-system", "chart": "oci://registry.k8s.io/kueue/charts/kueue",
     "version": "0.9.1", "layer": "scheduling", "required": True,
     "detail": "Queue admission, quotas and workload preemption"},
    {"key": "volcano", "name": "Volcano", "namespace": "volcano-system", "chart": "volcano-sh/volcano",
     "version": "1.9.0", "layer": "scheduling", "required": False,
     "detail": "Gang scheduling for distributed training jobs"},
    {"key": "kubeflow", "name": "Kubeflow Trainer", "namespace": "kubeflow", "chart": "kubeflow/trainer",
     "version": "1.9.0", "layer": "workload", "required": False,
     "detail": "Notebooks, PyTorchJob and training operator CRDs"},
    {"key": "gpustack", "name": "GPUStack", "namespace": "gpustack-system", "chart": "gpustack/gpustack",
     "version": "2.0.0", "layer": "inference", "required": False,
     "detail": "Model serving with OpenAI-compatible endpoints"},
    {"key": "opencost", "name": "OpenCost", "namespace": "opencost", "chart": "opencost/opencost",
     "version": "1.112.0", "layer": "billing", "required": False,
     "detail": "Cost allocation and reconciliation feed"},
    {"key": "prometheus", "name": "Prometheus", "namespace": "monitoring", "chart": "prometheus-community/kube-prometheus-stack",
     "version": "65.1.0", "layer": "observability", "required": False,
     "detail": "DCGM / vendor SMI metrics and alerting"},
    {"key": "ingress", "name": "Ingress NGINX", "namespace": "ingress-nginx", "chart": "ingress-nginx/ingress-nginx",
     "version": "4.11.3", "layer": "networking", "required": False,
     "detail": "Routes notebooks, APIs and the console"},
    {"key": "cert-manager", "name": "cert-manager", "namespace": "cert-manager", "chart": "jetstack/cert-manager",
     "version": "1.16.1", "layer": "security", "required": False,
     "detail": "Automatic TLS for per-cluster endpoints"},
]

INSTALLED_BY_CLUSTER = {
    "c-001": {"hami", "kueue", "volcano", "kubeflow", "gpustack", "opencost", "prometheus", "ingress", "cert-manager"},
    "c-002": {"hami", "kueue", "kubeflow", "gpustack", "prometheus", "ingress"},
    "c-003": {"hami", "volcano", "prometheus"},
}


def seed_components(conn: sqlite3.Connection) -> None:
    """Create the nine-chart matrix row for a new cluster."""
    for row in query(conn, "SELECT id FROM clusters"):
        existing = {item["name"] for item in query(
            conn, "SELECT name FROM cluster_components WHERE cluster_id=?", (row["id"],))}
        for comp in COMPONENTS:
            if comp["key"] in existing:
                continue
            installed = comp["key"] in INSTALLED_BY_CLUSTER.get(row["id"], set())
            conn.execute(
                "INSERT INTO cluster_components (id,cluster_id,name,namespace,version,status,detail,updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (f"cc-{row['id']}-{comp['key']}", row["id"], comp["key"], comp["namespace"],
                 comp["version"], "installed" if installed else "missing",
                 comp["detail"], now(-240 if installed else 0)))
    conn.commit()


# ---------------------------------------------------------------------------
# Serialization and inventory
# ---------------------------------------------------------------------------

def _decode(row: dict[str, Any], reveal: bool = False) -> dict[str, Any]:
    raw_config = row.pop("kubeconfig", "") or ""
    row["labels"] = json.loads(row.pop("labels", None) or "{}")
    row["control_plane"] = json.loads(row.pop("control_plane", None) or "{}")
    row["has_kubeconfig"] = bool(raw_config or row.get("kubeconfig_path"))
    row["kubeconfig_source"] = "inline" if raw_config else ("path" if row.get("kubeconfig_path") else "none")
    row["kubeconfig_preview"] = (raw_config[:160] + "…") if raw_config and reveal else ""
    row["is_default"] = bool(row.get("is_default"))
    if not reveal:
        row.pop("kubeconfig_path", None)
    return row


def _inventory(conn: sqlite3.Connection, cluster_id: str) -> dict[str, Any]:
    nodes = query(conn, "SELECT id,status,role,unschedulable FROM nodes WHERE cluster_id=?", (cluster_id,))
    resources = query(conn, "SELECT total,allocated,partitionable FROM resources WHERE cluster_id=?", (cluster_id,))
    ready = [n for n in nodes if n["status"] == "ready" and not n["unschedulable"]]
    total = sum(int(r["total"] or 0) for r in resources)
    allocated = round(sum(float(r["allocated"] or 0) for r in resources), 2)
    return {
        "node_count": len(nodes),
        "ready_nodes": len(ready),
        "gpu_count": total,
        "gpu_allocated": allocated,
        "gpu_free": round(max(0.0, total - allocated), 2),
        "utilization": round(allocated / total * 100, 1) if total else 0,
        "partitionable": sum(int(r["total"] or 0) for r in resources if r["partitionable"]),
        "control_plane_nodes": len([n for n in nodes if n["role"] == "control-plane"]),
        "slices": _slices_in_use(conn, cluster_id),
    }


def _slices_in_use(conn: sqlite3.Connection, cluster_id: str | None = None) -> dict[str, int]:
    """Slice counts derived from live workloads, keyed by ``gpu_type/profile``."""
    where = " WHERE COALESCE(profile,'')<>''"
    params: tuple = ()
    if cluster_id:
        where += " AND cluster_id=?"
        params = (cluster_id,)
    counts: dict[str, int] = {}

    def bump(key: str, amount: int) -> None:
        counts[key] = counts.get(key, 0) + int(amount)

    for row in query(conn, f"SELECT gpu_type,profile,gpu_count FROM environments{where}"
                           " AND status IN ('provisioning','running')", params):
        bump(f"{row['gpu_type']}/{row['profile']}", row["gpu_count"] or 0)
    for row in query(conn, f"SELECT gpu_type,profile,gpu_count FROM jobs{where}"
                           " AND status IN ('queued','running')", params):
        bump(f"{row['gpu_type']}/{row['profile']}", row["gpu_count"] or 0)
    for row in query(conn, f"SELECT gpu_type,profile,replicas FROM services{where}", params):
        bump(f"{row['gpu_type']}/{row['profile']}", row["replicas"] or 0)
    return counts


def list_clusters(reveal: bool = False) -> list[dict[str, Any]]:
    """All clusters with live inventory; kubeconfigs are masked unless ``reveal``."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT * FROM clusters ORDER BY is_default DESC, name")
        result = []
        for row in rows:
            item = _decode(dict(row), reveal=reveal)
            item.update(_inventory(conn, item["id"]))
            comps = query(conn, "SELECT status FROM cluster_components WHERE cluster_id=?", (item["id"],))
            item["components_ready"] = len([c for c in comps if c["status"] in ("installed", "healthy")])
            item["components_total"] = len(comps)
            result.append(item)
        return result
    finally:
        conn.close()


def get_cluster(cluster_id: str, reveal: bool = False) -> dict[str, Any] | None:
    """One cluster by id, or ``None``."""
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM clusters WHERE id=? OR code=?", (cluster_id, cluster_id))
        if not row:
            return None
        item = _decode(row, reveal=reveal)
        item.update(_inventory(conn, item["id"]))
        item["nodes"] = _nodes(conn, item["id"])
        item["components"] = _components(conn, item["id"])
        item["components_ready"] = len([c for c in item["components"]
                                        if c["status"] in ("installed", "healthy")])
        item["components_total"] = len(item["components"])
        item["recent_events"] = query(
            conn, "SELECT * FROM events WHERE source='cluster' AND message LIKE ? ORDER BY ts DESC LIMIT 8",
            (f"%{item['code']}%",))
        return item
    finally:
        conn.close()


def summary() -> dict[str, Any]:
    """Fleet totals used by the cluster page header and the placement widget."""
    items = list_clusters()
    return {
        "total": len(items),
        "healthy": len([c for c in items if c["status"] == "healthy"]),
        "degraded": len([c for c in items if c["status"] == "degraded"]),
        "pending": len([c for c in items if c["status"] == "pending"]),
        "nodes": sum(c["node_count"] for c in items),
        "gpu_count": sum(c["gpu_count"] for c in items),
        "gpu_allocated": sum(c["gpu_allocated"] for c in items),
        "control_plane": sum(1 for c in items if c["role"] == "management"),
        "items": [{"id": c["id"], "name": c["name"], "code": c["code"], "status": c["status"],
                   "role": c["role"], "region": c["region"], "nodes": c["node_count"],
                   "gpu_count": c["gpu_count"], "gpu_allocated": c["gpu_allocated"],
                   "utilization": c["utilization"], "is_default": c["is_default"],
                   "components_ready": c["components_ready"], "components_total": c["components_total"]}
                  for c in items],
    }


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------

def create_cluster(payload: dict[str, Any]) -> dict[str, Any]:
    """Register a cluster; ``code`` doubles as the kubectl context and node label."""
    code = str(payload.get("code") or payload.get("name", "")).strip().lower().replace(" ", "-")
    if not code:
        raise ValueError("Cluster code is required")
    actor = identity()
    conn = _connect()
    try:
        if one(conn, "SELECT id FROM clusters WHERE code=?", (code,)):
            raise ValueError(f"Cluster code '{code}' already exists")
        cluster_id = f"c-{hashlib.sha1(code.encode()).hexdigest()[:6]}"
        make_default = bool(payload.get("is_default"))
        if make_default:
            conn.execute("UPDATE clusters SET is_default=0")
        conn.execute(
            "INSERT INTO clusters (id,name,code,role,provider,region,endpoint,version,status,"
            "kubeconfig,kubeconfig_path,labels,control_plane,is_default,notes,created_at,last_probe,latency_ms)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cluster_id, payload.get("name") or code, code, payload.get("role") or "workload",
             payload.get("provider") or "on-premise", payload.get("region") or "default",
             str(payload.get("endpoint") or "").rstrip("/"), payload.get("version") or "",
             "pending", payload.get("kubeconfig") or "", payload.get("kubeconfig_path") or "",
             json.dumps(payload.get("labels") or {}),
             json.dumps(payload.get("control_plane") or {"replicas": 1, "database": "sqlite", "ha": False}),
             int(make_default), payload.get("notes") or "", now(), None, None))
        conn.commit()
        seed_components(conn)
    finally:
        conn.close()
    event("cluster", f"registered cluster {code} ({payload.get('provider') or 'on-premise'})",
          level="info", actor=actor.get("id"))
    return probe(cluster_id)


def update_cluster(cluster_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Patch a cluster record."""
    allowed = ("name", "provider", "region", "endpoint", "kubeconfig", "kubeconfig_path",
               "role", "notes", "version", "status")
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM clusters WHERE id=? OR code=?", (cluster_id, cluster_id))
        if not row:
            raise ValueError("Cluster not found")
        sets, params = [], []
        for key in allowed:
            if key in payload and payload[key] is not None:
                sets.append(f"{key}=?")
                params.append(payload[key])
        if "labels" in payload:
            sets.append("labels=?")
            params.append(json.dumps(payload["labels"] or {}))
        if "control_plane" in payload:
            sets.append("control_plane=?")
            params.append(json.dumps(payload["control_plane"] or {}))
        if payload.get("is_default"):
            conn.execute("UPDATE clusters SET is_default=0")
            sets.append("is_default=?")
            params.append(1)
        if sets:
            params.append(row["id"])
            conn.execute(f"UPDATE clusters SET {', '.join(sets)} WHERE id=?", tuple(params))
            conn.commit()
    finally:
        conn.close()
    event("cluster", f"updated cluster {row['code']}", level="info", actor=identity().get("id"))
    return get_cluster(cluster_id) or {}


def delete_cluster(cluster_id: str) -> bool:
    """Remove a cluster and its nodes; refuses while workloads still reference it."""
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM clusters WHERE id=? OR code=?", (cluster_id, cluster_id))
        if not row:
            raise ValueError("Cluster not found")
        if row["role"] == "management" or row["is_default"]:
            raise ValueError("The management / default cluster cannot be removed")
        bound = sum(conn.execute(f"SELECT COUNT(*) FROM {table} WHERE cluster_id=?",
                                 (row["id"],)).fetchone()[0]
                    for table in ("nodes", "resources", "environments", "jobs", "services"))
        if bound:
            raise ValueError(f"Cluster still owns {bound} objects; migrate or remove them first")
        conn.execute("DELETE FROM cluster_components WHERE cluster_id=?", (row["id"],))
        conn.execute("DELETE FROM clusters WHERE id=?", (row["id"],))
        conn.commit()
    finally:
        conn.close()
    event("cluster", f"removed cluster {row['code']}", level="warning", actor=identity().get("id"))
    return True


# ---------------------------------------------------------------------------
# Probes, node sync and registration
# ---------------------------------------------------------------------------

def _kubectl(cluster: dict[str, Any], args: list[str], timeout: int = 12) -> subprocess.CompletedProcess[str]:
    command = ["kubectl"]
    path = cluster.get("kubeconfig_path") or ""
    temp = None
    if cluster.get("kubeconfig"):
        temp = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
        temp.write(cluster["kubeconfig"])
        temp.flush()
        path = temp.name
    if path:
        command += ["--kubeconfig", path]
    command += ["--request-timeout=8s", *args]
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=True)
    finally:
        if temp:
            temp.close()
            import os
            os.unlink(temp.name)


def _probe_live(cluster: dict[str, Any]) -> tuple[str, str | None, int | None, str]:
    started = time.time()
    try:
        raw = json.loads(_kubectl(cluster, ["get", "--raw", "/version"]).stdout)
        version = f"v{raw.get('major', '').lstrip('v')}.{raw.get('minor', '').lstrip('v')}".rstrip(".")
        nodes = json.loads(_kubectl(cluster, ["get", "nodes", "-o", "json"]).stdout)
        not_ready = 0
        for node in nodes.get("items", []):
            conditions = node.get("status", {}).get("conditions", [])
            ready = next((c for c in conditions if c.get("type") == "Ready"), {})
            if ready.get("status") != "True":
                not_ready += 1
        status = "degraded" if not_ready else "healthy"
        latency = int((time.time() - started) * 1000)
        detail = f"API reachable · {len(nodes.get('items', []))} nodes · {not_ready} not ready"
        return status, version, latency, detail
    except Exception as exc:  # noqa: BLE001 - surfaced to the operator
        return "unavailable", None, int((time.time() - started) * 1000), str(exc)[:200]


def _status_from_nodes(conn: sqlite3.Connection, cluster_id: str) -> str:
    nodes = query(conn, "SELECT status FROM nodes WHERE cluster_id=?", (cluster_id,))
    if not nodes:
        return "pending"
    if any(node["status"] != "ready" for node in nodes):
        return "degraded"
    return "healthy"


def probe(cluster_id: str) -> dict[str, Any]:
    """Probe the API server (kubectl in live mode) and persist status and latency."""
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM clusters WHERE id=? OR code=?", (cluster_id, cluster_id))
        if not row:
            raise ValueError("Cluster not found")
        if settings.mode == "live":
            status, version, latency, detail = _probe_live(row)
        else:
            time.sleep(0.04)
            status = _status_from_nodes(conn, row["id"])
            version = row["version"] or "v1.31.4"
            latency = 9 + (int(hashlib.sha1(row["id"].encode()).hexdigest()[:4], 16) % 24)
            detail = f"API server answered in {latency} ms · {len(query(conn, 'SELECT id FROM nodes WHERE cluster_id=?', (row['id'],)))} nodes"
        conn.execute("UPDATE clusters SET status=?, version=?, last_probe=?, latency_ms=? WHERE id=?",
                     (status, version, now(), latency, row["id"]))
        conn.commit()
    finally:
        conn.close()
    event("cluster", f"probe {row['code']}: {status} · {latency} ms", level="info" if status == "healthy" else "warning",
          actor=identity().get("id"))
    result = get_cluster(row["id"]) or {}
    result["probe_detail"] = detail
    return result


def _nodes(conn: sqlite3.Connection, cluster_id: str) -> list[dict[str, Any]]:
    rows = query(conn, "SELECT * FROM nodes WHERE cluster_id=? ORDER BY role DESC, name", (cluster_id,))
    for row in rows:
        row["cards"] = json.loads(row["cards"] or "[]")
        row["labels"] = json.loads(row["labels"] or "{}")
        row["unschedulable"] = bool(row.get("unschedulable"))
    return rows


def list_nodes(cluster_id: str) -> list[dict[str, Any]]:
    """Nodes of a cluster with their accelerator inventory."""
    conn = _connect()
    try:
        return _nodes(conn, cluster_id)
    finally:
        conn.close()


VENDOR_MEMORY = {
    "NVIDIA": 80, "AMD": 192, "Ascend": 64, "Hygon": 64,
    "Cambricon": 32, "MetaX": 64, "Moore Threads": 32,
}


def _upsert_node_resources(conn: sqlite3.Connection, cluster_id: str, node: dict[str, Any]) -> int:
    """Materialise GPU inventory for nodes that have no resource rows yet."""
    existing = conn.execute("SELECT COUNT(*) FROM resources WHERE cluster_id=? AND node=?",
                            (cluster_id, node["name"])).fetchone()[0]
    if existing:
        return 0
    created = 0
    cards = node["cards"]
    if isinstance(cards, str):
        cards = json.loads(cards or "[]")
    for card in cards:
        key = hashlib.sha1(f"{cluster_id}:{node['id']}:{card['vendor']}:{card['model']}".encode()).hexdigest()[:8]
        conn.execute(
            "INSERT INTO resources (id,name,vendor,model,total,allocated,memory_gb,partitionable,node,status,cluster_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (f"res-{key}", f"{card['vendor']} {card['model']}", card["vendor"], card["model"],
             int(card.get("count") or 1), 0, VENDOR_MEMORY.get(card["vendor"], 32), 1,
             node["name"], "ready", cluster_id))
        created += 1
    return created


def sync(cluster_id: str) -> dict[str, Any]:
    """Refresh nodes and GPU inventory from the cluster, then reconcile the ledger."""
    cluster = _raw_cluster(cluster_id)
    if not cluster:
        raise ValueError("Cluster not found")
    conn = _connect()
    created = 0
    try:
        for node in _nodes(conn, cluster["id"]):
            created += _upsert_node_resources(conn, cluster["id"], node)
        conn.commit()
    finally:
        conn.close()
    if settings.mode == "live":
        try:
            nodes = json.loads(_kubectl(cluster, ["get", "nodes", "-o", "json"]).stdout)
            conn = _connect()
            try:
                for item in nodes.get("items", []):
                    meta = item.get("metadata", {})
                    name = meta.get("name")
                    if not name:
                        continue
                    conditions = item.get("status", {}).get("conditions", [])
                    ready = next((c for c in conditions if c.get("type") == "Ready"), {})
                    status = "ready" if ready.get("status") == "True" else "notready"
                    exists = one(conn, "SELECT id FROM nodes WHERE cluster_id=? AND name=?", (cluster["id"], name))
                    if exists:
                        conn.execute("UPDATE nodes SET status=? WHERE id=?", (status, exists["id"]))
                    else:
                        node_id = f"node-{hashlib.sha1(name.encode()).hexdigest()[:6]}"
                        conn.execute(
                            "INSERT INTO nodes (id,name,status,zone,cpu,memory_gb,cards,labels,cluster_id,role,ip,kubelet_version,unschedulable)"
                            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (node_id, name, status, "zone-a", 0, 0, "[]", "{}", cluster["id"],
                             "control-plane" if "node-role.kubernetes.io/control-plane" in meta.get("labels", {}) else "worker",
                             item.get("status", {}).get("addresses", [{}])[0].get("address", ""),
                             item.get("status", {}).get("nodeInfo", {}).get("kubeletVersion", ""), 0))
                conn.commit()
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            event("cluster", f"node sync failed for {cluster['code']}: {str(exc)[:160]}", level="error")
    result = probe(cluster["id"])
    event("cluster", f"synced {cluster['code']}: {created} new resource rows", level="info")
    result["resources_created"] = created
    return result


def register_node(cluster_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Register a node manually (demo mode) and materialise its GPU resources."""
    if settings.mode == "live":
        raise ValueError("In live mode nodes must join with kubeadm; use the join command instead")
    conn = _connect()
    try:
        cluster = one(conn, "SELECT * FROM clusters WHERE id=? OR code=?", (cluster_id, cluster_id))
        if not cluster:
            raise ValueError("Cluster not found")
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("Node name is required")
        if one(conn, "SELECT id FROM nodes WHERE name=?", (name,)):
            raise ValueError(f"Node '{name}' already exists")
        vendor = payload.get("gpu_vendor") or "NVIDIA"
        model = payload.get("gpu_model") or "A100 80GB"
        count = int(payload.get("gpu_count") or 1)
        cluster_pk = cluster["id"]
        node_id = f"node-{hashlib.sha1(f'{cluster_pk}:{name}'.encode()).hexdigest()[:6]}"
        conn.execute(
            "INSERT INTO nodes (id,name,status,zone,cpu,memory_gb,cards,labels,cluster_id,role,ip,kubelet_version,unschedulable)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (node_id, name, "ready", payload.get("zone") or "zone-a",
             int(payload.get("cpu") or 64), int(payload.get("memory_gb") or 256),
             json.dumps([{"vendor": vendor, "model": model, "count": count}]),
             json.dumps({"accelerator": vendor.lower(), "orbit.dev/joined": "true"}),
             cluster["id"], payload.get("role") or "worker", payload.get("ip") or "",
             cluster["version"] or "", 0))
        conn.commit()
        nodes = _nodes(conn, cluster["id"])
        node = next(n for n in nodes if n["id"] == node_id)
        created = _upsert_node_resources(conn, cluster["id"], node)
        conn.commit()
    finally:
        conn.close()
    event("cluster", f"node {name} joined {cluster['code']} with {count}× {vendor} {model}", level="info")
    result = probe(cluster["id"])
    result["resource_rows"] = created
    return result


def node_action(cluster_id: str, node_id: str, action: str) -> dict[str, Any]:
    """Cordon, uncordon or drain a node."""
    conn = _connect()
    try:
        cluster = one(conn, "SELECT * FROM clusters WHERE id=? OR code=?", (cluster_id, cluster_id))
        node = one(conn, "SELECT * FROM nodes WHERE id=? AND cluster_id=?", (node_id, (cluster or {}).get("id")))
        if not cluster or not node:
            raise ValueError("Node not found in this cluster")
        if action == "cordon":
            conn.execute("UPDATE nodes SET unschedulable=1, status='cordoned' WHERE id=?", (node_id,))
        elif action == "uncordon":
            conn.execute("UPDATE nodes SET unschedulable=0, status='ready' WHERE id=?", (node_id,))
        elif action == "drain":
            conn.execute("UPDATE nodes SET unschedulable=1, status='draining' WHERE id=?", (node_id,))
        elif action == "remove":
            if settings.mode == "live":
                raise ValueError("Remove the node from Kubernetes first; it will disappear on the next sync")
            conn.execute("DELETE FROM resources WHERE cluster_id=? AND node=?", (cluster["id"], node["name"]))
            conn.execute("DELETE FROM nodes WHERE id=?", (node_id,))
        else:
            raise ValueError("Unsupported node action")
        conn.commit()
    finally:
        conn.close()
    event("cluster", f"{action} node {node['name']} on {cluster['code']}", level="warning",
          actor=identity().get("id"))
    result = probe(cluster["id"])
    result["node"] = node_id
    return result


# ---------------------------------------------------------------------------
# Components
# ---------------------------------------------------------------------------

def _components(conn: sqlite3.Connection, cluster_id: str) -> list[dict[str, Any]]:
    rows = query(conn, "SELECT * FROM cluster_components WHERE cluster_id=?", (cluster_id,))
    by_key = {row["name"]: row for row in rows}
    output = []
    for comp in COMPONENTS:
        row = by_key.get(comp["key"], {})
        status = row.get("status") or "missing"
        if status in ("installing", "uninstalling") and row.get("updated_at"):
            try:
                elapsed = (datetime.now() - datetime.fromisoformat(row["updated_at"])).total_seconds()
            except ValueError:
                elapsed = 0
            if elapsed >= 6:
                settled = "installed" if status == "installing" else "missing"
                conn.execute("UPDATE cluster_components SET status=?, updated_at=? WHERE id=?",
                             (settled, now(), row["id"]))
                conn.commit()
                status = settled
        output.append({**comp, "status": status, "updated_at": row.get("updated_at"),
                       "namespace": row.get("namespace") or comp["namespace"]})
    return output


def components(cluster_id: str) -> list[dict[str, Any]]:
    """Nine-chart component matrix with install state for one cluster."""
    conn = _connect()
    try:
        cluster = one(conn, "SELECT id FROM clusters WHERE id=? OR code=?", (cluster_id, cluster_id))
        if not cluster:
            raise ValueError("Cluster not found")
        return _components(conn, cluster["id"])
    finally:
        conn.close()


def _component_command(cluster: dict[str, Any], comp: dict[str, Any], action: str) -> str:
    command = [
        "helm", "upgrade", "--install", comp["key"], comp["chart"],
        "--namespace", comp["namespace"], "--create-namespace",
        "--version", comp["version"],
        "--kube-context", cluster["code"],
    ]
    if action == "uninstall":
        return f"helm uninstall {comp['key']} --namespace {comp['namespace']} --kube-context {cluster['code']}"
    return " ".join(command)


def component_action(cluster_id: str, key: str, action: str) -> dict[str, Any]:
    """Install, reinstall or uninstall a component; returns the Helm plan."""
    catalog = next((c for c in COMPONENTS if c["key"] == key), None)
    if not catalog:
        raise ValueError(f"Unknown component '{key}'")
    if action == "uninstall" and catalog["required"]:
        raise ValueError(f"{catalog['name']} is required for GPU scheduling and cannot be removed")
    conn = _connect()
    try:
        cluster = one(conn, "SELECT * FROM clusters WHERE id=? OR code=?", (cluster_id, cluster_id))
        if not cluster:
            raise ValueError("Cluster not found")
        row = one(conn, "SELECT * FROM cluster_components WHERE cluster_id=? AND name=?", (cluster["id"], key))
        status = "uninstalling" if action == "uninstall" else "installing"
        if row:
            conn.execute("UPDATE cluster_components SET status=?, updated_at=?, detail=? WHERE id=?",
                         (status, now(), catalog["detail"], row["id"]))
        else:
            conn.execute(
                "INSERT INTO cluster_components (id,cluster_id,name,namespace,version,status,detail,updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (f"cc-{cluster['id']}-{key}", cluster["id"], key, catalog["namespace"],
                 catalog["version"], status, catalog["detail"], now()))
        conn.commit()
    finally:
        conn.close()
    plan = _component_command(cluster, catalog, action)
    executed = False
    if settings.mode == "live" and settings.get("runtime", "allow_mutations", default=False):
        try:
            _kubectl(cluster, ["get", "ns", catalog["namespace"]], timeout=8)
            result = subprocess.run(plan.split(), capture_output=True, text=True, timeout=180)
            executed = result.returncode == 0
        except Exception:
            executed = False
    event("cluster", f"{action} {catalog['name']} on {cluster['code']}" + (" (applied)" if executed else " (plan)"),
          level="info", actor=identity().get("id"))
    return {"cluster": cluster["code"], "component": key, "status": status,
            "executed": executed, "command": plan,
            "components": components(cluster["id"])}


# ---------------------------------------------------------------------------
# Capacity, placement and join
# ---------------------------------------------------------------------------

EPSILON = 1e-6


def reconcile_allocations(conn: sqlite3.Connection) -> dict[str, Any]:
    """Rebuild the capacity ledger from live workloads.

    The ledger is derived state: environments, jobs and services are the source
    of truth. Running this at startup repairs drift from crashed writers and
    keeps demo seeds honest about slice fractions.
    """
    conn.execute("UPDATE resources SET allocated=0")
    workload: list[tuple[str, str, str, int, str | None]] = []
    for row in query(conn, "SELECT cluster_id,gpu_type,gpu_count,profile,created_at FROM environments"
                           " WHERE status IN ('provisioning','running')"):
        workload.append((row["created_at"] or "", "env", f"{row['cluster_id']}|{row['gpu_type']}|{row['profile'] or ''}", row["gpu_count"] or 0, row["profile"]))
    for row in query(conn, "SELECT cluster_id,gpu_type,gpu_count,profile,created_at FROM jobs"
                           " WHERE status IN ('queued','running')"):
        workload.append((row["created_at"] or "", "job", f"{row['cluster_id']}|{row['gpu_type']}|{row['profile'] or ''}", row["gpu_count"] or 0, row["profile"]))
    for row in query(conn, "SELECT cluster_id,gpu_type,replicas,profile,created_at FROM services"):
        workload.append((row["created_at"] or "", "service", f"{row['cluster_id']}|{row['gpu_type']}|{row['profile'] or ''}", row["replicas"] or 0, row["profile"]))
    charged, skipped = 0.0, 0
    for _, _, key, count, profile in sorted(workload):
        cluster_id, gpu_type, _ = key.split("|")
        try:
            charged += _allocate_on(conn, cluster_id, gpu_type, count, profile or None)
        except ValueError:
            skipped += 1
    conn.commit()
    return {"charged": round(charged, 4), "workloads": len(workload), "unplaced": skipped}


def free_capacity(cluster_id: str, gpu_type: str | None = None) -> float:
    """Free capacity in card equivalents (a 1/4 slice holds back 0.25)."""
    conn = _connect()
    try:
        sql = "SELECT total,allocated,name FROM resources WHERE cluster_id=?"
        params: tuple = (cluster_id,)
        if gpu_type:
            sql += " AND name=?"
            params += (gpu_type,)
        return round(sum(max(0.0, float(r["total"] or 0) - float(r["allocated"] or 0))
                         for r in query(conn, sql, params)), 4)
    finally:
        conn.close()


def free_slices(cluster_id: str, gpu_type: str, profile: str | None) -> int:
    """How many slices of a profile still fit in the cluster."""
    fraction = slicing.fraction_of(gpu_type, profile)
    return int((free_capacity(cluster_id, gpu_type) + EPSILON) // fraction)


def _allocate_on(conn: sqlite3.Connection, cluster_id: str, gpu_type: str, count: int,
                 profile: str | None = None) -> float:
    need = slicing.cards_required(gpu_type, profile, count)
    if need <= 0:
        return 0.0
    rows = query(conn, "SELECT * FROM resources WHERE cluster_id=? AND name=? AND total-allocated>=? "
                       "ORDER BY total-allocated DESC", (cluster_id, gpu_type, need - EPSILON))
    if not rows:
        label = f"{count} × {gpu_type}" + (f" ({profile})" if profile else "")
        free = sum(max(0.0, float(r["total"] or 0) - float(r["allocated"] or 0))
                   for r in query(conn, "SELECT total,allocated FROM resources WHERE cluster_id=? AND name=?",
                                  (cluster_id, gpu_type)))
        raise ValueError(f"Cluster has {free:g} free {gpu_type} cards, {label} needs {need:g}")
    conn.execute("UPDATE resources SET allocated=ROUND(allocated+?,4) WHERE id=?", (need, rows[0]["id"]))
    return need


def allocate_capacity(cluster_id: str, gpu_type: str, count: int, profile: str | None = None) -> float:
    """Reserve ``count`` cards or slices; returns the card equivalents charged."""
    if count <= 0:
        return 0.0
    conn = _connect()
    try:
        charged = _allocate_on(conn, cluster_id, gpu_type, count, profile)
        conn.commit()
        return charged
    finally:
        conn.close()


def release_capacity(cluster_id: str | None, gpu_type: str, count: int, profile: str | None = None) -> float:
    """Return the exact amount reserved by :func:`allocate_capacity`."""
    if not cluster_id or count <= 0:
        return 0.0
    amount = slicing.cards_required(gpu_type, profile, count)
    if amount <= 0:
        return 0.0
    conn = _connect()
    try:
        remaining = amount
        rows = query(conn, "SELECT * FROM resources WHERE cluster_id=? AND name=? AND allocated>0 "
                           "ORDER BY allocated DESC", (cluster_id, gpu_type))
        for row in rows:
            if remaining <= EPSILON:
                break
            give_back = min(remaining, float(row["allocated"] or 0))
            conn.execute("UPDATE resources SET allocated=ROUND(MAX(0,allocated-?),4) WHERE id=?",
                         (give_back, row["id"]))
            remaining = round(remaining - give_back, 4)
        conn.commit()
        return amount
    finally:
        conn.close()


def _raw_cluster(cluster_id: str) -> dict[str, Any] | None:
    conn = _connect()
    try:
        return one(conn, "SELECT * FROM clusters WHERE id=? OR code=?", (cluster_id, cluster_id))
    finally:
        conn.close()


def _cluster_for(code: str | None) -> dict[str, Any] | None:
    if not code:
        return None
    conn = _connect()
    try:
        return one(conn, "SELECT * FROM clusters WHERE id=? OR code=? OR name=?", (code, code, code))
    finally:
        conn.close()


def default_cluster() -> dict[str, Any]:
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM clusters ORDER BY is_default DESC, created_at LIMIT 1")
    finally:
        conn.close()
    if not row:
        raise ValueError("No cluster registered; add one under Clusters first")
    return row


def placement(gpu_type: str, count: int, cluster_code: str | None = None,
              profile: str | None = None) -> dict[str, Any]:
    """Dry-run placement: need and fit per cluster, measured in slice units."""
    count = max(1, int(count or 1))
    fraction = slicing.fraction_of(gpu_type, profile)
    need = round(count * fraction, 4)
    items = list_clusters()
    candidates = []
    for item in items:
        conn = _connect()
        try:
            rows = query(conn, "SELECT * FROM resources WHERE cluster_id=? AND name=?",
                         (item["id"], gpu_type))
            free = round(sum(max(0.0, float(r["total"] or 0) - float(r["allocated"] or 0))
                             for r in rows), 4)
            nodes = query(conn, "SELECT name,zone,status FROM nodes WHERE cluster_id=? AND status='ready' AND COALESCE(unschedulable,0)=0",
                          (item["id"],))
        finally:
            conn.close()
        fit = int((free + EPSILON) // fraction) if fraction else int(free)
        eligible = free + EPSILON >= need and item["status"] in ("healthy", "degraded")
        score = round(free - need + (30 if item["is_default"] else 0)
                      - (20 if item["status"] == "degraded" else 0), 2)
        candidates.append({
            "cluster": item["code"], "cluster_id": item["id"], "name": item["name"],
            "status": item["status"], "region": item["region"], "role": item["role"],
            "endpoint": item["endpoint"], "provider": item["provider"],
            "is_default": item["is_default"], "free": free, "total": item["gpu_count"],
            "fit": fit, "need": need, "nodes": len(nodes), "score": score, "eligible": eligible,
            "reason": "enough free cards" if eligible else (
                f"needs {need:g} cards, {free:g} free" if free + EPSILON < need
                else f"cluster is {item['status']}"),
        })
    candidates.sort(key=lambda c: (not c["eligible"], -c["score"]))
    if cluster_code:
        picked = next((c for c in candidates if cluster_code in (c["cluster"], c["cluster_id"], c["name"])), None)
        if not picked:
            raise ValueError(f"Cluster '{cluster_code}' not found")
        if not picked["eligible"]:
            raise ValueError(f"{picked['name']}: {picked['reason']}")
        return {"gpu_type": gpu_type, "gpu_count": count, "profile": profile or "",
                "need": need, "recommended": picked, "candidates": candidates}
    eligible = [c for c in candidates if c["eligible"]]
    if not eligible:
        label = f"{count} × {profile}" if profile else f"{count} free {gpu_type} cards"
        raise ValueError(f"No cluster can host {label}")
    return {"gpu_type": gpu_type, "gpu_count": count, "profile": profile or "",
            "need": need, "recommended": eligible[0], "candidates": candidates}


def choose_cluster(gpu_type: str, count: int, cluster_code: str | None = None,
                   profile: str | None = None) -> dict[str, Any]:
    """Pick a cluster for a new workload: explicit code wins, else best fit."""
    return placement(gpu_type, count, cluster_code, profile)["recommended"]


def slice_capacity() -> list[dict[str, Any]]:
    """Per model / profile availability across the fleet, for the console."""
    conn = _connect()
    try:
        resources = query(conn, "SELECT cluster_id,name,total,allocated FROM resources")
        in_use = _slices_in_use(conn)
    finally:
        conn.close()
    result = []
    for model in slicing.models():
        gpu_type = model["gpu_type"]
        total = sum(int(r["total"] or 0) for r in resources if r["name"] == gpu_type)
        allocated = sum(float(r["allocated"] or 0) for r in resources if r["name"] == gpu_type)
        free = round(max(0.0, total - allocated), 4)
        profiles = []
        for profile in model["profiles"]:
            used = in_use.get(f"{gpu_type}/{profile['key']}", 0)
            profiles.append({
                **profile,
                "in_use": used,
                "available": int((free + EPSILON) // float(profile["fraction"])),
                "capacity": total * int(profile["per_card"]),
            })
        result.append({
            "gpu_type": gpu_type, "kind": model["kinds"][0] if model["kinds"] else "full",
            "kinds": model["kinds"], "memory_gb": round(model["memory_mb"] / 1024, 1),
            "cards": total, "cards_allocated": round(allocated, 2), "cards_free": free,
            "profiles": profiles,
        })
    return result


def code_for(cluster_id: str | None) -> str:
    """Cluster code for an id (the code is also the kubectl context)."""
    if not cluster_id:
        return "default"
    row = _raw_cluster(cluster_id)
    return row["code"] if row else "default"


def join_command(cluster_id: str) -> dict[str, Any]:
    """``kubeadm join`` command plus the labels a new node needs."""
    conn = _connect()
    try:
        cluster = one(conn, "SELECT * FROM clusters WHERE id=? OR code=?", (cluster_id, cluster_id))
    finally:
        conn.close()
    if not cluster:
        raise ValueError("Cluster not found")
    host = urlparse(cluster["endpoint"]).hostname or f"{cluster['code']}.orbit.local"
    digest = hashlib.sha256(f"{cluster['code']}:{cluster['endpoint']}".encode()).hexdigest()
    token = f"{digest[:6]}.{digest[6:22]}"
    command = (f"kubeadm join {host}:6443 --token {token} "
               f"--discovery-token-ca-cert-hash sha256:{hashlib.sha256(digest.encode()).hexdigest()}")
    label = (f"kubectl label node $NODE orbit.dev/cluster={cluster['code']} "
             f"node-role.kubernetes.io/worker= --overwrite")
    return {
        "cluster": cluster["code"], "endpoint": cluster["endpoint"], "token_ttl": "24h",
        "command": command, "label_command": label,
        "steps": [
            f"Install containerd + kubelet + kubeadm on the new machine (same minor as {cluster['version'] or 'the control plane'}).",
            "Disable swap and enable br_netfilter, then restart kubelet.",
            f"Point the node at the API server {cluster['endpoint']} and verify the CA hash.",
            "Run the join command on the new node as root.",
            f"Label the node with orbit.dev/cluster={cluster['code']} so the control plane can place workloads.",
            "Run Sync in the console (or wait for the agent) to materialise GPU inventory.",
        ],
        "note": "Demo mode prints a deterministic token. In live mode run `kubeadm token create --print-join-command` on a control-plane node.",
    }


# ---------------------------------------------------------------------------
# Deployment bundles
# ---------------------------------------------------------------------------

def cluster_bundle(cluster_id: str) -> dict[str, Any]:
    """Downloadable agent bundle: read-only RBAC, no credentials embedded."""
    cluster = get_cluster(cluster_id)
    if not cluster:
        raise ValueError("Cluster not found")
    agent = {
        "apiVersion": "v1", "kind": "Namespace",
        "metadata": {"name": "orbit-system", "labels": {"app.kubernetes.io/part-of": "orbit"}},
    }
    service_account = {
        "apiVersion": "v1", "kind": "ServiceAccount",
        "metadata": {"name": "orbit-agent", "namespace": "orbit-system"},
    }
    role = {
        "apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole",
        "metadata": {"name": "orbit-agent"},
        "rules": [
            {"apiGroups": [""], "resources": ["nodes", "nodes/status", "pods", "namespaces"],
             "verbs": ["get", "list", "watch"]},
            {"apiGroups": ["metrics.k8s.io"], "resources": ["nodes", "pods"], "verbs": ["get", "list"]},
            {"apiGroups": ["apps"], "resources": ["deployments", "statefulsets"], "verbs": ["get", "list", "watch"]},
            {"apiGroups": ["nvidia.com", "amd.com", "huawei.com", "hygon.com", "cambricon.com",
                           "metax-tech.com", "mthreads.com"], "resources": ["*"], "verbs": ["get", "list", "watch"]},
        ],
    }
    binding = {
        "apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding",
        "metadata": {"name": "orbit-agent"},
        "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "orbit-agent"},
        "subjects": [{"kind": "ServiceAccount", "name": "orbit-agent", "namespace": "orbit-system"}],
    }
    cron = {
        "apiVersion": "batch/v1", "kind": "CronJob",
        "metadata": {"name": "orbit-agent", "namespace": "orbit-system"},
        "spec": {
            "schedule": "*/1 * * * *",
            "concurrencyPolicy": "Forbid",
            "jobTemplate": {"spec": {"backoffLimit": 1, "template": {"spec": {
                "serviceAccountName": "orbit-agent",
                "restartPolicy": "OnFailure",
                "containers": [{
                    "name": "agent", "image": "registry.local/orbit/agent:0.3.0",
                    "args": ["sync", "--cluster", cluster["code"]],
                    "envFrom": [{"secretRef": {"name": "orbit-agent"}}],
                    "resources": {"requests": {"cpu": "50m", "memory": "64Mi"},
                                  "limits": {"cpu": "200m", "memory": "128Mi"}},
                }],
            }}}},
        },
    }
    # The agent credential is never bundled: the manifest stays safe to apply
    # as-is and the token is supplied out-of-band by the operator.
    manifest = yaml.safe_dump_all([agent, service_account, role, binding, cron],
                                  allow_unicode=True, sort_keys=False)
    public_url = settings.get("server", "public_url", default="https://orbit.example.com")
    helm = [f"# {c['name']}\n{_component_command(cluster, c, 'install')}"
            for c in COMPONENTS if c["layer"] in ("device", "scheduling", "workload", "inference", "observability")]
    secret_command = (
        f"kubectl --context {cluster['code']} -n orbit-system create secret generic orbit-agent "
        f"--from-literal=cluster-code={cluster['code']} --from-literal=control-plane={public_url} "
        '--from-literal=token="$ORBIT_AGENT_TOKEN" --dry-run=client -o yaml | '
        f"kubectl --context {cluster['code']} apply -f -"
    )
    return {
        "cluster": cluster["code"], "manifest": manifest,
        "commands": [
            secret_command,
            f"kubectl --context {cluster['code']} apply -f orbit-agent.yaml",
            *map(lambda line: line.split("\n")[1], helm),
        ],
        "note": "Export ORBIT_AGENT_TOKEN first; the bundle itself contains no credentials.",
        "join": join_command(cluster["id"]),
    }


def _deployment_config() -> str:
    """Effective simple config for a live deployment, without secret values."""
    config = json.loads(json.dumps(settings.simple or {}))
    config["mode"] = "live"
    server = config.setdefault("server", {})
    server.setdefault("public_url", settings.get("server", "public_url", default="https://orbit.example.com"))
    database = config.setdefault("database", {})
    database.setdefault("path", "data/orbit.db")
    integrations = config.setdefault("integrations", {})
    for key in ("hami", "kueue", "volcano", "kubeflow"):
        integrations.setdefault(key, {})
        integrations[key]["enabled"] = True
    return yaml.safe_dump(config, allow_unicode=True, sort_keys=False)


def control_plane_bundle() -> dict[str, Any]:
    """Reference multi-node deployment bundle for the control plane.

    The control plane keeps a single active writer on a PVC because the
    built-in store is SQLite; GPU agents, device plugins and schedulers run on
    every node. Scale the API horizontally only after moving to an external
    SQL database (database.path), which the config layer already reserves.
    """
    config = {
        "apiVersion": "v1", "kind": "ConfigMap",
        "metadata": {"name": "orbit-config", "namespace": settings.get("conventions", "cluster_namespace", default="orbit-system")},
        "data": {"platform.simple.yaml": _deployment_config()},
    }
    namespace = str(settings.get("conventions", "cluster_namespace", default="orbit-system"))
    deployment = {
        "apiVersion": "apps/v1", "kind": "Deployment",
        "metadata": {"name": "orbit-control-plane", "namespace": namespace,
                     "labels": {"app": "orbit-control-plane"}},
        "spec": {
            "replicas": 1,
            "strategy": {"type": "Recreate"},
            "selector": {"matchLabels": {"app": "orbit-control-plane"}},
            "template": {
                "metadata": {"labels": {"app": "orbit-control-plane"}},
                "spec": {
                    "containers": [{
                        "name": "api", "image": "registry.local/orbit/control-plane:0.3.0",
                        "args": ["uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8600"],
                        "env": [
                            {"name": "GPU_ORBIT_MODE", "value": settings.mode},
                            {"name": "GPU_ORBIT_DB", "value": "data/orbit.db"},
                            {"name": "GPU_ORBIT_SECRET", "valueFrom": {"secretKeyRef": {"name": "orbit-secret", "key": "secret"}}},
                        ],
                        "ports": [{"containerPort": 8600, "name": "http"}],
                        "readinessProbe": {"httpGet": {"path": "/api/v1/health", "port": "http"}, "initialDelaySeconds": 5},
                        "livenessProbe": {"httpGet": {"path": "/api/v1/health", "port": "http"}, "periodSeconds": 20},
                        "resources": {"requests": {"cpu": "500m", "memory": "512Mi"},
                                      "limits": {"cpu": "2", "memory": "2Gi"}},
                        "volumeMounts": [{"name": "data", "mountPath": "/app/data"}],
                    }],
                    "volumes": [{"name": "data", "persistentVolumeClaim": {"claimName": "orbit-data"}}],
                },
            },
        },
    }
    pvc = {
        "apiVersion": "v1", "kind": "PersistentVolumeClaim",
        "metadata": {"name": "orbit-data", "namespace": namespace},
        "spec": {"accessModes": ["ReadWriteOnce"],
                 "storageClassName": settings.get("conventions", "storage_class", default="standard"),
                 "resources": {"requests": {"storage": settings.get("conventions", "storage_size", default="20Gi")}}},
    }
    service = {
        "apiVersion": "v1", "kind": "Service",
        "metadata": {"name": "orbit-control-plane", "namespace": namespace},
        "spec": {"selector": {"app": "orbit-control-plane"},
                 "ports": [{"name": "http", "port": 80, "targetPort": "http"}]},
    }
    ingress = {
        "apiVersion": "networking.k8s.io/v1", "kind": "Ingress",
        "metadata": {"name": "orbit-control-plane", "namespace": namespace,
                     "annotations": {"cert-manager.io/cluster-issuer": "letsencrypt-prod",
                                     "nginx.ingress.kubernetes.io/proxy-body-size": "32m"}},
        "spec": {
            "ingressClassName": settings.get("conventions", "ingress_class", default="nginx"),
            "tls": [{"hosts": ["orbit.example.com"], "secretName": "orbit-tls"}],
            "rules": [{"host": "orbit.example.com", "http": {"paths": [{
                "path": "/", "pathType": "Prefix",
                "backend": {"service": {"name": "orbit-control-plane", "port": {"name": "http"}}},
            }]}}],
        },
    }
    manifest = yaml.dump_all([config, pvc, deployment, service, ingress], Dumper=_LiteralDumper,
                             allow_unicode=True, sort_keys=False)
    return {
        "manifest": manifest,
        "commands": [
            f"kubectl create namespace {namespace} --dry-run=client -o yaml | kubectl apply -f -",
            f"kubectl -n {namespace} create secret generic orbit-secret --from-literal=secret=$(openssl rand -hex 32)",
            "kubectl apply -f orbit-control-plane.yaml",
            f"kubectl -n {namespace} rollout status deploy/orbit-control-plane",
        ],
        "notes": [
            "GPU agents, HAMi device plugins and schedulers run on every node; the API itself needs one pod",
            "SQLite is single-writer, so the API runs with Recreate and a ReadWriteOnce volume",
            "To scale the API horizontally, point database.path at an external SQL database first",
            "Ingress + cert-manager terminate TLS; set server.public_url in config",
        ],
    }
