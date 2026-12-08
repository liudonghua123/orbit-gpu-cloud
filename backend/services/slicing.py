"""GPU partition (slice) catalogue.

Covers the three real-world ways a card is shared in this platform:

* ``mig``   – NVIDIA MIG hardware partitions (1g.10gb … 3g.40gb). Advertised by
              the NVIDIA GPU Operator / HAMi device plugin as ``nvidia.com/mig-*``.
* ``vgpu``  – time-sliced or memory-isolated vGPU. NVIDIA cards without MIG
              (L4/L40S) use HAMi ``nvidia.com/gpumem`` + ``nvidia.com/gpucores``.
              Domestic accelerators expose the same idea under vendor namespaces.
* ``vnpu``  – Ascend vNPU (``huawei.com/Ascend910*``).
* ``sriov`` – SR-IOV virtual functions (AMD MI300X through the AMD GPU Operator).

A slice always carries a ``fraction`` of a whole card. The capacity ledger works
in card equivalents, so four 1/4 slices consume exactly one card and releasing
them symmetrically returns that card to the pool.
"""

from __future__ import annotations

import hashlib
import sqlite3
from typing import Any

from ..config import settings
from ..db import one, query


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

CARD_MEMORY_MB = {
    "NVIDIA A100 80GB": 81920,
    "NVIDIA H100 80GB": 81920,
    "NVIDIA L4": 24576,
    "NVIDIA L40S": 49152,
    "AMD MI300X": 196608,
    "Ascend 910B": 65536,
    "Hygon DCU": 65536,
    "Cambricon MLU590": 32768,
    "MetaX C500": 65536,
    "Moore Threads S4000": 32768,
}

# gpu_type, key, name, kind, fraction, memory_mb, per_card, runtime,
# primary resource, memory resource, cores resource, notes
CATALOG: list[tuple] = [
    # --- NVIDIA MIG (A100 / H100 are the two MIG-capable models in the fleet) ---
    ("NVIDIA A100 80GB", "mig-1g.10gb", "MIG 1g.10gb", "mig", 1 / 7, 10240, 7, "nvidia/mig",
     "nvidia.com/mig-1g.10gb", None, None, "7 slices per card, hardware isolated"),
    ("NVIDIA A100 80GB", "mig-2g.20gb", "MIG 2g.20gb", "mig", 2 / 7, 20480, 3, "nvidia/mig",
     "nvidia.com/mig-2g.20gb", None, None, "3 slices per card"),
    ("NVIDIA A100 80GB", "mig-3g.40gb", "MIG 3g.40gb", "mig", 3 / 7, 40960, 2, "nvidia/mig",
     "nvidia.com/mig-3g.40gb", None, None, "2 slices per card, full NVLink pair"),
    ("NVIDIA H100 80GB", "mig-1g.10gb", "MIG 1g.10gb", "mig", 1 / 7, 10240, 7, "nvidia/mig",
     "nvidia.com/mig-1g.10gb", None, None, "7 slices per card, hardware isolated"),
    ("NVIDIA H100 80GB", "mig-2g.20gb", "MIG 2g.20gb", "mig", 2 / 7, 20480, 3, "nvidia/mig",
     "nvidia.com/mig-2g.20gb", None, None, "3 slices per card"),
    ("NVIDIA H100 80GB", "mig-3g.40gb", "MIG 3g.40gb", "mig", 3 / 7, 40960, 2, "nvidia/mig",
     "nvidia.com/mig-3g.40gb", None, None, "2 slices per card"),
    # --- NVIDIA time-sliced vGPU through HAMi (no MIG on L4/L40S) ---
    ("NVIDIA L4", "vgpu-1-8", "vGPU 1/8", "vgpu", 0.125, 3072, 8, "hami",
     None, "nvidia.com/gpumem", "nvidia.com/gpucores", "Time-sliced, memory capped at 3 GB"),
    ("NVIDIA L4", "vgpu-1-4", "vGPU 1/4", "vgpu", 0.25, 6144, 4, "hami",
     None, "nvidia.com/gpumem", "nvidia.com/gpucores", "Time-sliced, memory capped at 6 GB"),
    ("NVIDIA L4", "vgpu-1-2", "vGPU 1/2", "vgpu", 0.5, 12288, 2, "hami",
     None, "nvidia.com/gpumem", "nvidia.com/gpucores", "Time-sliced, memory capped at 12 GB"),
    ("NVIDIA L40S", "vgpu-1-8", "vGPU 1/8", "vgpu", 0.125, 6144, 8, "hami",
     None, "nvidia.com/gpumem", "nvidia.com/gpucores", "Time-sliced, memory capped at 6 GB"),
    ("NVIDIA L40S", "vgpu-1-4", "vGPU 1/4", "vgpu", 0.25, 12288, 4, "hami",
     None, "nvidia.com/gpumem", "nvidia.com/gpucores", "Time-sliced, memory capped at 12 GB"),
    ("NVIDIA L40S", "vgpu-1-2", "vGPU 1/2", "vgpu", 0.5, 24576, 2, "hami",
     None, "nvidia.com/gpumem", "nvidia.com/gpucores", "Time-sliced, memory capped at 24 GB"),
    # --- AMD SR-IOV virtual functions ---
    ("AMD MI300X", "vf-1-8", "VF 1/8", "sriov", 0.125, 24576, 8, "amd-gpu-operator",
     "amd.com/gpu", None, None, "SR-IOV VF with 24 GB framebuffer"),
    ("AMD MI300X", "vf-1-4", "VF 1/4", "sriov", 0.25, 49152, 4, "amd-gpu-operator",
     "amd.com/gpu", None, None, "SR-IOV VF with 48 GB framebuffer"),
    # --- Ascend vNPU ---
    ("Ascend 910B", "vnpu-1-4", "vNPU 1/4", "vnpu", 0.25, 16384, 4, "hami-ascend",
     "huawei.com/Ascend910B3", "huawei.com/Ascend910-memory", "huawei.com/Ascend910-cores",
     "Ascend vNPU via device plugin"),
    ("Ascend 910B", "vnpu-1-2", "vNPU 1/2", "vnpu", 0.5, 32768, 2, "hami-ascend",
     "huawei.com/Ascend910B3", "huawei.com/Ascend910-memory", "huawei.com/Ascend910-cores",
     "Ascend vNPU via device plugin"),
    # --- Hygon DCU vGPU ---
    ("Hygon DCU", "vgpu-1-4", "vGPU 1/4", "vgpu", 0.25, 16384, 4, "hami",
     "hygon.com/dcunum", "hygon.com/dcumem", "hygon.com/dcucores", "DCU memory + core isolation"),
    ("Hygon DCU", "vgpu-1-2", "vGPU 1/2", "vgpu", 0.5, 32768, 2, "hami",
     "hygon.com/dcunum", "hygon.com/dcumem", "hygon.com/dcucores", "DCU memory + core isolation"),
    # --- Cambricon MLU vMLU ---
    ("Cambricon MLU590", "vgpu-1-4", "vMLU 1/4", "vgpu", 0.25, 8192, 4, "hami",
     "cambricon.com/vmlu", "cambricon.com/mlu590.smlu.vmemory", "cambricon.com/mlu590.smlu.vcore",
     "vMLU with isolated memory"),
    ("Cambricon MLU590", "vgpu-1-2", "vMLU 1/2", "vgpu", 0.5, 16384, 2, "hami",
     "cambricon.com/vmlu", "cambricon.com/mlu590.smlu.vmemory", "cambricon.com/mlu590.smlu.vcore",
     "vMLU with isolated memory"),
    # --- MetaX ---
    ("MetaX C500", "vgpu-1-4", "vGPU 1/4", "vgpu", 0.25, 16384, 4, "hami",
     "metax-tech.com/gpu", "metax-tech.com/gpumem", "metax-tech.com/gpucores",
     "C500 vGPU partition"),
    ("MetaX C500", "vgpu-1-2", "vGPU 1/2", "vgpu", 0.5, 32768, 2, "hami",
     "metax-tech.com/gpu", "metax-tech.com/gpumem", "metax-tech.com/gpucores",
     "C500 vGPU partition"),
    # --- Moore Threads ---
    ("Moore Threads S4000", "vgpu-1-4", "vGPU 1/4", "vgpu", 0.25, 8192, 4, "hami",
     "mthreads.com/vgpu", "mthreads.com/vgpu-memory", "mthreads.com/vgpu-core",
     "MT vGPU slice"),
    ("Moore Threads S4000", "vgpu-1-2", "vGPU 1/2", "vgpu", 0.5, 16384, 2, "hami",
     "mthreads.com/vgpu", "mthreads.com/vgpu-memory", "mthreads.com/vgpu-core",
     "MT vGPU slice"),
]

WHOLE_CARD = {
    "key": "", "name": "Whole card", "kind": "full", "fraction": 1.0,
    "memory_mb": 0, "per_card": 1, "runtime": "device-plugin",
    "primary_resource": "", "memory_resource": "", "cores_resource": "",
    "notes": "Exclusive card",
}


def seed(conn: sqlite3.Connection) -> None:
    for index, row in enumerate(CATALOG):
        (gpu_type, key, name, kind, fraction, memory_mb, per_card, runtime,
         primary, mem_res, cores_res, notes) = row
        conn.execute(
            "INSERT INTO gpu_profiles (id,gpu_type,key,name,kind,fraction,memory_mb,per_card,"
            "runtime,primary_resource,memory_resource,cores_resource,notes,sort)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(gpu_type,key) DO UPDATE SET"
            " name=excluded.name, fraction=excluded.fraction, memory_mb=excluded.memory_mb,"
            " per_card=excluded.per_card, runtime=excluded.runtime,"
            " primary_resource=excluded.primary_resource, memory_resource=excluded.memory_resource,"
            " cores_resource=excluded.cores_resource, notes=excluded.notes, sort=excluded.sort",
            (f"prof-{hashlib.sha1(f'{gpu_type}:{key}'.encode()).hexdigest()[:10]}", gpu_type, key, name, kind,
             float(fraction), int(memory_mb), int(per_card), runtime, primary or "", mem_res or "",
             cores_res or "", notes, index))
    conn.commit()


def _decode(row: dict[str, Any]) -> dict[str, Any]:
    row["fraction"] = float(row["fraction"])
    row["cores_percent"] = max(1, round(row["fraction"] * 100))
    row["memory_gb"] = round(float(row["memory_mb"]) / 1024, 1)
    row["whole_card"] = False
    return row


def list_profiles(gpu_type: str | None = None, kind: str | None = None) -> list[dict[str, Any]]:
    conn = _connect()
    try:
        sql = "SELECT * FROM gpu_profiles"
        clauses, params = [], []
        if gpu_type:
            clauses.append("gpu_type=?")
            params.append(gpu_type)
        if kind:
            clauses.append("kind=?")
            params.append(kind)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY gpu_type, fraction"
        return [_decode(row) for row in query(conn, sql, tuple(params))]
    finally:
        conn.close()


def get(gpu_type: str, key: str | None) -> dict[str, Any] | None:
    if not key:
        return None
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM gpu_profiles WHERE gpu_type=? AND key=?", (gpu_type, key))
        return _decode(row) if row else None
    finally:
        conn.close()


def resolve(gpu_type: str, key: str | None) -> dict[str, Any]:
    """Return the profile for a request; empty key means a whole card."""
    profile = get(gpu_type, key)
    if profile:
        return profile
    whole = dict(WHOLE_CARD)
    whole["gpu_type"] = gpu_type
    whole["memory_mb"] = CARD_MEMORY_MB.get(gpu_type, 0)
    whole["memory_gb"] = round(whole["memory_mb"] / 1024, 1) if whole["memory_mb"] else 0
    whole["cores_percent"] = 100
    return whole


def fraction_of(gpu_type: str, key: str | None) -> float:
    return float(resolve(gpu_type, key)["fraction"])


def cards_required(gpu_type: str, key: str | None, count: int) -> float:
    return round(max(0, int(count)) * fraction_of(gpu_type, key), 4)


def manifest_resources(gpu_type: str, key: str | None, count: int) -> dict[str, Any]:
    """Kubernetes resources for a slice request (empty dict means whole card)."""
    profile = get(gpu_type, key)
    if not profile:
        return {}
    count = max(1, int(count))
    result: dict[str, Any] = {}
    if profile["primary_resource"]:
        result[profile["primary_resource"]] = count
    if profile["memory_resource"]:
        result[profile["memory_resource"]] = int(profile["memory_mb"])
    if profile["cores_resource"]:
        result[profile["cores_resource"]] = max(1, round(profile["fraction"] * 100))
    return result


def annotations(gpu_type: str, key: str | None) -> dict[str, str]:
    profile = get(gpu_type, key)
    if not profile:
        return {}
    return {
        "orbit.dev/gpu-slice": profile["name"],
        "orbit.dev/gpu-slice-runtime": profile["runtime"],
        "orbit.dev/gpu-slice-fraction": f"{float(profile['fraction']):.4f}",
        "orbit.dev/gpu-slice-memory": str(int(profile["memory_mb"])),
    }


def models() -> list[dict[str, Any]]:
    """Profiles grouped per GPU model, for selectors and documentation."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for profile in list_profiles():
        grouped.setdefault(profile["gpu_type"], []).append(profile)
    result = []
    for gpu_type, items in grouped.items():
        result.append({
            "gpu_type": gpu_type,
            "memory_mb": CARD_MEMORY_MB.get(gpu_type, 0),
            "kinds": sorted({item["kind"] for item in items}),
            "profiles": items,
        })
    return result
