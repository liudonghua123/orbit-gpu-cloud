"""SQLite schema, forward migrations, seeds and query helpers.

``initialize()`` is idempotent: create tables, add new columns through
``COLUMN_MIGRATIONS``, seed the demo fleet on an empty database, then reconcile
the capacity ledger. Every connection uses a 10 s busy timeout because the API
is deliberately single-writer.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS clusters (
  id TEXT PRIMARY KEY, name TEXT, code TEXT UNIQUE, role TEXT, provider TEXT, region TEXT,
  endpoint TEXT, version TEXT, status TEXT, kubeconfig TEXT, kubeconfig_path TEXT,
  labels TEXT, control_plane TEXT, is_default INTEGER, notes TEXT,
  created_at TEXT, last_probe TEXT, latency_ms INTEGER
);
CREATE TABLE IF NOT EXISTS cluster_components (
  id TEXT PRIMARY KEY, cluster_id TEXT, name TEXT, namespace TEXT, version TEXT,
  status TEXT, detail TEXT, updated_at TEXT, UNIQUE(cluster_id, name)
);
CREATE TABLE IF NOT EXISTS nodes (
  id TEXT PRIMARY KEY, name TEXT, status TEXT, zone TEXT, cpu INTEGER, memory_gb INTEGER,
  cards TEXT, labels TEXT, cluster_id TEXT, role TEXT, ip TEXT, kubelet_version TEXT,
  unschedulable INTEGER
);
CREATE TABLE IF NOT EXISTS resources (
  id TEXT PRIMARY KEY, name TEXT, vendor TEXT, model TEXT, total INTEGER, allocated INTEGER,
  memory_gb INTEGER, partitionable INTEGER, node TEXT, status TEXT, cluster_id TEXT
);
CREATE TABLE IF NOT EXISTS gpu_profiles (
  id TEXT PRIMARY KEY, gpu_type TEXT, key TEXT, name TEXT, kind TEXT, fraction REAL,
  memory_mb INTEGER, per_card INTEGER, runtime TEXT, primary_resource TEXT,
  memory_resource TEXT, cores_resource TEXT, notes TEXT, sort INTEGER,
  UNIQUE(gpu_type, key)
);
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY, name TEXT, owner TEXT, quota_hours REAL, used_hours REAL, status TEXT
);
CREATE TABLE IF NOT EXISTS environments (
  id TEXT PRIMARY KEY, name TEXT, kind TEXT, project TEXT, image TEXT, gpu_type TEXT,
  gpu_count INTEGER, gpu_memory_mb INTEGER, status TEXT, endpoint TEXT, created_at TEXT,
  started_at TEXT, stopped_at TEXT, config TEXT
);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, name TEXT, kind TEXT, project TEXT, queue TEXT, gpu_type TEXT,
  gpu_count INTEGER, status TEXT, progress INTEGER, created_at TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS services (
  id TEXT PRIMARY KEY, name TEXT, model TEXT, engine TEXT, gpu_type TEXT, replicas INTEGER,
  endpoint TEXT, status TEXT, qps REAL, tokens_24h INTEGER
);
CREATE TABLE IF NOT EXISTS bills (
  id TEXT PRIMARY KEY, project TEXT, owner TEXT, kind TEXT, resource TEXT, gpu_count INTEGER,
  hours REAL, unit_price REAL, amount REAL, start TEXT, end TEXT, status TEXT, detail TEXT
);
CREATE TABLE IF NOT EXISTS prices (
  gpu_type TEXT PRIMARY KEY, unit_price REAL, currency TEXT, effective_from TEXT
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, level TEXT, source TEXT, message TEXT
);
CREATE TABLE IF NOT EXISTS roles (
  id TEXT PRIMARY KEY, name TEXT UNIQUE, description TEXT, system INTEGER, permissions TEXT
);
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, username TEXT UNIQUE, display_name TEXT, email TEXT, password_hash TEXT,
  global_role TEXT, status TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS tenants (
  id TEXT PRIMARY KEY, name TEXT, code TEXT UNIQUE, owner_id TEXT, plan_id TEXT,
  status TEXT, description TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS memberships (
  user_id TEXT, tenant_id TEXT, role TEXT, PRIMARY KEY (user_id, tenant_id)
);
CREATE TABLE IF NOT EXISTS plans (
  id TEXT PRIMARY KEY, name TEXT, code TEXT UNIQUE, description TEXT, monthly_hours REAL,
  price REAL, currency TEXT, features TEXT, status TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS subscriptions (
  id TEXT PRIMARY KEY, tenant_id TEXT, plan_id TEXT, status TEXT, start_at TEXT,
  end_at TEXT, auto_renew INTEGER, created_at TEXT
);
CREATE TABLE IF NOT EXISTS wallets (
  id TEXT PRIMARY KEY, owner_type TEXT, owner_id TEXT, balance_hours REAL,
  total_hours REAL, spent_hours REAL, currency TEXT, UNIQUE(owner_type, owner_id)
);
CREATE TABLE IF NOT EXISTS ledger (
  id TEXT PRIMARY KEY, wallet_id TEXT, owner_type TEXT, owner_id TEXT, delta_hours REAL,
  balance_after REAL, reason TEXT, ref TEXT, operator TEXT, note TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS invoices (
  id TEXT PRIMARY KEY, tenant_id TEXT, period TEXT, hours REAL, weighted_hours REAL,
  amount REAL, status TEXT, created_at TEXT, detail TEXT
);
"""

PROJECT_TENANT = {
    "p-001": "t-001", "p-002": "t-002", "p-003": "t-003", "p-004": "t-004",
}

COLUMN_MIGRATIONS = {
    "projects": [("tenant_id", "TEXT")],
    "environments": [("tenant_id", "TEXT"), ("user_id", "TEXT"), ("cluster_id", "TEXT"),
                     ("profile", "TEXT"), ("profile_kind", "TEXT"), ("slice_fraction", "REAL")],
    "jobs": [("tenant_id", "TEXT"), ("user_id", "TEXT"), ("cluster_id", "TEXT"),
             ("profile", "TEXT"), ("profile_kind", "TEXT"), ("slice_fraction", "REAL")],
    "services": [("tenant_id", "TEXT"), ("user_id", "TEXT"), ("created_at", "TEXT"), ("cluster_id", "TEXT"),
                 ("profile", "TEXT"), ("profile_kind", "TEXT"), ("slice_fraction", "REAL")],
    "bills": [("tenant_id", "TEXT"), ("user_id", "TEXT"), ("weighted_hours", "REAL"), ("cluster_id", "TEXT"),
              ("profile", "TEXT"), ("slice_fraction", "REAL")],
    "prices": [("weight", "REAL")],
    "nodes": [("cluster_id", "TEXT"), ("role", "TEXT"), ("ip", "TEXT"),
              ("kubelet_version", "TEXT"), ("unschedulable", "INTEGER")],
    "resources": [("cluster_id", "TEXT")],
}

# Default placement for records created before multi-cluster support existed.
LEGACY_NODE_CLUSTER = {
    "node-01": "c-001", "node-02": "c-001", "node-03": "c-001", "node-04": "c-001",
    "node-05": "c-002", "node-09": "c-002",
    "node-06": "c-003", "node-07": "c-003", "node-08": "c-003",
}
LEGACY_PROJECT_CLUSTER = {"p-001": "c-001", "p-002": "c-001", "p-003": "c-002", "p-004": "c-003"}

CLUSTERS = [
    ("c-001", "Orbit Production", "prod", "management", "on-premise", "cn-north-1",
     "https://k8s-prod.orbit.local:6443", "v1.31.4", "healthy", 1,
     {"replicas": 3, "database": "postgres", "ha": True, "scheduler": "kueue+volcano"}),
    ("c-002", "Edge Inference", "edge", "workload", "aliyun-ack", "cn-east-2",
     "https://ack-edge.orbit.internal:6443", "v1.30.6", "degraded", 0,
     {"replicas": 3, "database": "postgres", "ha": True, "scheduler": "volcano"}),
    ("c-003", "Lab Sandbox", "lab", "workload", "k3s", "cn-south-1",
     "https://k3s-lab.orbit.local:6443", "v1.29.9", "healthy", 0,
     {"replicas": 1, "database": "sqlite", "ha": False, "scheduler": "kueue"}),
]


def migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after the initial schema without dropping data."""
    for table, columns in COLUMN_MIGRATIONS.items():
        existing = {row["name"] for row in query(conn, f"PRAGMA table_info({table})")}
        for name, definition in columns:
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
    conn.commit()
    for project_id, tenant_id in PROJECT_TENANT.items():
        conn.execute("UPDATE projects SET tenant_id=? WHERE id=? AND (tenant_id IS NULL OR tenant_id='')",
                     (tenant_id, project_id))
        for table in ("environments", "jobs", "bills"):
            conn.execute(f"UPDATE {table} SET tenant_id=? WHERE project=? AND (tenant_id IS NULL OR tenant_id='')",
                         (tenant_id, project_id))
    conn.commit()


def seed_clusters(conn: sqlite3.Connection) -> None:
    """Insert the demo clusters when the table is still empty."""
    if one(conn, "SELECT id FROM clusters LIMIT 1"):
        return
    for cid, name, code, role, provider, region, endpoint, version, status, is_default, control_plane in CLUSTERS:
        conn.execute(
            "INSERT INTO clusters (id,name,code,role,provider,region,endpoint,version,status,"
            "kubeconfig,kubeconfig_path,labels,control_plane,is_default,notes,created_at,last_probe,latency_ms)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cid, name, code, role, provider, region, endpoint, version, status, "", "",
             json.dumps({"tier": "production" if role == "management" else "shared",
                         "topology.kubernetes.io/region": region}),
             json.dumps(control_plane), is_default, "", now(-10080), now(-3), 18 + len(name)))
    conn.commit()


def assign_legacy(conn: sqlite3.Connection) -> None:
    """One-time placement for rows that predate the clusters table."""
    unassigned = conn.execute("SELECT COUNT(*) FROM nodes WHERE cluster_id IS NULL OR cluster_id=''").fetchone()[0]
    loose_resources = conn.execute("SELECT COUNT(*) FROM resources WHERE cluster_id IS NULL OR cluster_id=''").fetchone()[0]
    if not unassigned and not loose_resources:
        return
    for node_id, cluster_id in LEGACY_NODE_CLUSTER.items():
        conn.execute("UPDATE nodes SET cluster_id=? WHERE id=? AND (cluster_id IS NULL OR cluster_id='')",
                     (cluster_id, node_id))
    conn.execute("UPDATE nodes SET role='worker' WHERE role IS NULL OR role=''")
    conn.execute("UPDATE nodes SET role='control-plane' WHERE id IN ('node-01','node-02') AND cluster_id='c-001'")
    conn.execute("UPDATE nodes SET unschedulable=1 WHERE status IN ('draining','cordoned')")
    conn.execute("UPDATE nodes SET kubelet_version=(SELECT version FROM clusters WHERE id=nodes.cluster_id)"
                 " WHERE kubelet_version IS NULL OR kubelet_version=''")
    conn.execute("UPDATE resources SET cluster_id=(SELECT cluster_id FROM nodes WHERE nodes.id=resources.node)"
                 " WHERE cluster_id IS NULL OR cluster_id=''")
    for project_id, cluster_id in LEGACY_PROJECT_CLUSTER.items():
        for table in ("environments", "jobs", "bills"):
            conn.execute(f"UPDATE {table} SET cluster_id=? WHERE project=? AND (cluster_id IS NULL OR cluster_id='')",
                         (cluster_id, project_id))
    conn.execute("UPDATE services SET cluster_id='c-001' WHERE cluster_id IS NULL OR cluster_id=''")
    if not conn.execute("SELECT 1 FROM nodes WHERE id='node-09' LIMIT 1").fetchone():
        conn.execute(
            "INSERT INTO nodes (id,name,status,zone,cpu,memory_gb,cards,labels,cluster_id,role,ip,kubelet_version,unschedulable)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("node-09", "gpu-node-09", "notready", "zone-b", 64, 256,
             json.dumps([{"model": "910B", "vendor": "Ascend", "count": 2}]),
             json.dumps({"accelerator": "ascend", "orbit.dev/joined": "true"}),
             "c-002", "worker", "10.30.0.22", "v1.30.6", 0))
    conn.commit()


VENDORS = [
    ("NVIDIA A100 80GB", "NVIDIA", "A100 80GB", 16, 80, True),
    ("NVIDIA H100 80GB", "NVIDIA", "H100 80GB", 8, 80, True),
    ("NVIDIA L4", "NVIDIA", "L4", 12, 24, True),
    ("NVIDIA L40S", "NVIDIA", "L40S", 8, 48, True),
    ("AMD MI300X", "AMD", "MI300X", 4, 192, True),
    ("Ascend 910B", "Ascend", "910B", 12, 64, True),
    ("Hygon DCU", "Hygon", "DCU", 8, 64, True),
    ("Cambricon MLU590", "Cambricon", "MLU590", 6, 32, True),
    ("MetaX C500", "MetaX", "C500", 6, 64, True),
    ("Moore Threads S4000", "Moore Threads", "S4000", 4, 32, True),
]


def now(offset_minutes: int = 0) -> str:
    """Timestamp in the SQLite ``datetime`` format used across the schema."""
    return (datetime.now() + timedelta(minutes=offset_minutes)).replace(microsecond=0).isoformat()


def _profile_meta(gpu_type: str, key: str | None) -> tuple[str | None, float]:
    """Seed helper: profile kind and card fraction for a slice key."""
    if not key:
        return None, 1.0
    from .services.slicing import get

    profile = get(gpu_type, key)
    return (profile["kind"], float(profile["fraction"])) if profile else (None, 1.0)


def connect() -> sqlite3.Connection:
    """Open a connection with named rows and a 10 s busy timeout."""
    path: Path = settings.db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def query(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    """Run a SELECT and return a list of dicts."""
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def one(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> dict[str, Any] | None:
    """Run a SELECT and return the first row, or ``None``."""
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def execute(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> None:
    """Run a write statement and commit immediately."""
    conn.execute(sql, params)
    conn.commit()


def _seed(conn: sqlite3.Connection) -> None:
    if one(conn, "SELECT id FROM resources LIMIT 1"):
        return
    for index, (name, vendor, model, total, memory, partitionable) in enumerate(VENDORS):
        node = f"node-{index//2+1:02d}"
        execute(
            conn,
            "INSERT INTO resources (id,name,vendor,model,total,allocated,memory_gb,partitionable,node,status,cluster_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (f"res-{index+1:02d}", name, vendor, model, total, max(1, int(total * 0.42)), memory,
             int(partitionable), node, "ready", LEGACY_NODE_CLUSTER.get(node, "c-001")),
        )
    # Lab cluster: one model per node so every seeded cluster has usable capacity.
    for offset, (node, vendor, model, memory) in enumerate([
            ("node-06", "Hygon", "DCU", 64),
            ("node-07", "Cambricon", "MLU590", 32),
            ("node-08", "MetaX", "C500", 64)]):
        execute(
            conn,
            "INSERT INTO resources (id,name,vendor,model,total,allocated,memory_gb,partitionable,node,status,cluster_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (f"res-lab-{offset+1:02d}", f"{vendor} {model}", vendor, model, 2, 0, memory, 1,
             node, "ready", "c-003"))
    NODES = [
        ("node-01", "gpu-node-01", "ready", "zone-a", 72, 288, "c-001", "control-plane", "10.20.0.11"),
        ("node-02", "gpu-node-02", "ready", "zone-b", 80, 320, "c-001", "control-plane", "10.20.0.12"),
        ("node-03", "gpu-node-03", "ready", "zone-a", 88, 352, "c-001", "worker", "10.20.0.13"),
        ("node-04", "gpu-node-04", "ready", "zone-b", 96, 384, "c-001", "worker", "10.20.0.14"),
        ("node-05", "gpu-node-05", "ready", "zone-a", 104, 416, "c-002", "worker", "10.30.0.21"),
        ("node-09", "gpu-node-09", "notready", "zone-b", 64, 256, "c-002", "worker", "10.30.0.22"),
        ("node-06", "gpu-node-06", "ready", "zone-a", 64, 256, "c-003", "worker", "10.40.0.31"),
        ("node-07", "gpu-node-07", "ready", "zone-b", 72, 288, "c-003", "worker", "10.40.0.32"),
        ("node-08", "gpu-node-08", "ready", "zone-a", 64, 256, "c-003", "worker", "10.40.0.33"),
    ]
    for index, (node_id, name, status, zone, cpu, memory, cluster_id, role, ip) in enumerate(NODES, start=1):
        vendor = VENDORS[(index - 1) % len(VENDORS)]
        execute(
            conn,
            "INSERT INTO nodes (id,name,status,zone,cpu,memory_gb,cards,labels,cluster_id,role,ip,kubelet_version,unschedulable)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (node_id, name, status, zone, cpu, memory,
             json.dumps([{"model": vendor[2], "vendor": vendor[1], "count": 2}]),
             json.dumps({"accelerator": vendor[1].lower(), "rdma": index % 3 == 0}),
             cluster_id, role, ip, "v1.31.4" if cluster_id == "c-001" else "v1.30.6",
             int(status in ("draining", "cordoned"))),
        )
    for index, (pid, name, owner, quota) in enumerate([
        ("p-001", "Vision Lab", "alice", 2400), ("p-002", "LLM Research", "bob", 4800),
        ("p-003", "Speech Team", "carol", 1600), ("p-004", "Platform Ops", "admin", 800),
    ]):
        execute(conn, "INSERT INTO projects (id,name,owner,quota_hours,used_hours,status,tenant_id) VALUES (?,?,?,?,?,?,?)",
                (pid, name, owner, quota, int(quota * (0.25 + index * 0.11)), "active", PROJECT_TENANT[pid]))
    envs = [
        ("env-001", "notebook-alice", "dev", "p-001", "registry.local/ai/notebook:latest", "NVIDIA A100 80GB", 1, 8192, "running", "https://nb-001.orbit.local", -180, "mig-1g.10gb"),
        ("env-002", "llama-factory-qwen", "finetune", "p-002", "registry.local/ai/llama-factory:latest", "NVIDIA H100 80GB", 4, 0, "running", "https://ft-002.orbit.local", -420, None),
        ("env-003", "deepspeed-pretrain", "training", "p-002", "registry.local/ai/trainer:latest", "Ascend 910B", 8, 0, "running", "https://job-003.orbit.local", -1440, None),
        ("env-004", "asr-notebook", "dev", "p-003", "registry.local/ai/notebook:cn", "Hygon DCU", 1, 12288, "stopped", "", -2880, "vgpu-1-2"),
        ("env-005", "vllm-qwen72b", "inference", "p-002", "registry.local/ai/vllm:latest", "NVIDIA H100 80GB", 2, 0, "running", "https://api-005.orbit.local/v1", -2880, None),
        ("env-006", "mlu-eval", "dev", "p-004", "registry.local/ai/notebook:mlu", "Cambricon MLU590", 1, 8192, "stopped", "", -4320, None),
    ]
    for index, (env_id, name, kind, project, image, gpu, count, mem, status, endpoint, offset, profile) in enumerate(envs):
        profile_kind, fraction = _profile_meta(gpu, profile)
        execute(conn, "INSERT INTO environments (id,name,kind,project,tenant_id,user_id,cluster_id,image,gpu_type,gpu_count,gpu_memory_mb,status,endpoint,created_at,started_at,stopped_at,config,profile,profile_kind,slice_fraction) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (env_id, name, kind, project, PROJECT_TENANT[project], ["alice", "bob", "bob", "carol", "bob", "admin"][index],
                 LEGACY_PROJECT_CLUSTER[project],
                 image, gpu, count, mem, status, endpoint,
                 now(offset), now(offset + 5) if status == "running" else None,
                 now(-30) if status == "stopped" else None,
                 json.dumps({"cpu": "4", "memory": "16Gi", "advanced": False}),
                 profile, profile_kind, fraction))
    for index, (name, kind, queue, gpu, status, progress, profile) in enumerate([
        ("sft-qwen2-7b", "finetune", "team-llm", "NVIDIA H100 80GB", "running", 62, None),
        ("resnet50-batch", "training", "team-vision", "NVIDIA L4", "running", 35, "vgpu-1-4"),
        ("whisper-tune", "finetune", "team-speech", "Hygon DCU", "queued", 0, "vgpu-1-2"),
        ("clip-embedding", "training", "team-vision", "Ascend 910B", "succeeded", 100, "vnpu-1-4"),
        ("rlhf-step2", "finetune", "team-llm", "NVIDIA A100 80GB", "failed", 41, "mig-1g.10gb"),
    ]):
        project = "p-002" if index % 2 == 0 else "p-001"
        owner = ["carol", "bob", "frank", "bob", "carol"][index]
        profile_kind, fraction = _profile_meta(gpu, profile)
        execute(conn, "INSERT INTO jobs (id,name,kind,project,tenant_id,user_id,cluster_id,queue,gpu_type,gpu_count,status,progress,created_at,detail,profile,profile_kind,slice_fraction) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"job-{index+1:03d}", name, kind, project, PROJECT_TENANT[project], owner,
                 LEGACY_PROJECT_CLUSTER[project],
                 queue, gpu, 4 if index % 3 == 0 else 2, status, progress, now(-120 + index * 25),
                 json.dumps({"framework": "DeepSpeed" if kind == "finetune" else "PyTorch"}),
                 profile, profile_kind, fraction))
    for index, (name, model, engine, gpu, endpoint, status, profile) in enumerate([
        ("qwen3-72b", "Qwen3-72B", "vLLM", "NVIDIA H100 80GB", "https://api.orbit.local/v1", "healthy", None),
        ("qwen2vl-7b", "Qwen2-VL-7B", "SGLang", "NVIDIA L40S", "https://vl.orbit.local/v1", "healthy", "vgpu-1-2"),
        ("glm-4-asend", "GLM-4-9B", "MindIE", "Ascend 910B", "https://ascend.orbit.local/v1", "degraded", "vnpu-1-2"),
        ("sensechat-edge", "SenseChat-8B", "vLLM", "MetaX C500", "https://edge.orbit.local/v1", "healthy", "vgpu-1-4"),
    ]):
        profile_kind, fraction = _profile_meta(gpu, profile)
        execute(conn, "INSERT INTO services (id,name,model,engine,gpu_type,replicas,endpoint,status,qps,tokens_24h,tenant_id,user_id,created_at,cluster_id,profile,profile_kind,slice_fraction) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"svc-{index+1:03d}", name, model, engine, gpu, 2, endpoint, status,
                 12.4 - index * 3.1, 840000 - index * 230000,
                 ["t-002", "t-001", "t-003", "t-004"][index], ["bob", "alice", "frank", "admin"][index],
                 now(-600), ["c-001", "c-001", "c-001", "c-002"][index], profile, profile_kind, fraction))
    prices = settings.get("billing", "prices", default={}) or {}
    if not prices:
        prices = {"NVIDIA A100 80GB": 12.5, "NVIDIA H100 80GB": 24.0, "NVIDIA L4": 3.2,
                  "Ascend 910B": 9.5, "Hygon DCU": 6.8}
    weights = {"NVIDIA A100 80GB": 1.0, "NVIDIA H100 80GB": 1.8, "NVIDIA L4": 0.3,
               "Ascend 910B": 1.0, "Hygon DCU": 0.7}
    for gpu_type, price in prices.items():
        execute(conn, "INSERT OR REPLACE INTO prices (gpu_type,unit_price,currency,effective_from,weight) VALUES (?,?,?,?,?)",
                (gpu_type, float(price), settings.get("billing", "currency", default="CNY"),
                 now(-10000), weights.get(gpu_type, 0.6)))
    for index in range(24):
        hours = 1.5 + (index % 6) * 0.5
        price = list(prices.values())[index % len(prices)]
        gpu_type = list(prices.keys())[index % len(prices)]
        project = "p-002" if index % 3 else "p-001"
        owner = ["alice", "bob", "carol"][index % 3]
        tenant = PROJECT_TENANT[project]
        execute(conn, "INSERT INTO bills (id,project,owner,kind,resource,gpu_count,hours,unit_price,amount,start,end,status,detail,tenant_id,user_id,weighted_hours,cluster_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"bill-{index+1:03d}", project, owner, "environment" if index % 2 else "job",
                 gpu_type, 2, round(hours, 2), float(price),
                 round(hours * 2 * float(price), 2), now(-60 * (index + 1)), now(-60 * index),
                 "settled", json.dumps({"region": "zone-a"}), tenant, owner,
                 round(hours * 2 * weights.get(gpu_type, 0.6), 2), LEGACY_PROJECT_CLUSTER[project]))
    for message, level, source in [
        ("HAMi device plugin sync completed", "info", "hami"),
        ("Queue team-llm admitted 4 GPUs", "info", "kueue"),
        ("Inference service qwen3-72b scaled to 2 replicas", "info", "gpustack"),
        ("Node gpu-node-07 marked draining", "warning", "cluster"),
        ("OpenCost allocation export ready", "info", "opencost"),
        ("LoRA job sft-qwen2-7b reached 62%", "info", "kubeflow"),
    ]:
        execute(conn, "INSERT INTO events (ts,level,source,message) VALUES (?,?,?,?)",
                (now(-45), level, source, message))


def initialize() -> None:
    """Create, migrate and seed the database, then reconcile the capacity ledger."""
    from .services import clusters, iam, slicing

    conn = connect()
    try:
        migrate(conn)
        seed_clusters(conn)
        assign_legacy(conn)
        slicing.seed(conn)
        _seed(conn)
        clusters.seed_components(conn)
        clusters.reconcile_allocations(conn)
        iam.seed(conn)
        iam.seed_billing(conn)
    finally:
        conn.close()
