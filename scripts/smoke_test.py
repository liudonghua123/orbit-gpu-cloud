"""End-to-end smoke test against a running Orbit control plane.

Covers read endpoints, RBAC boundaries and the quota-allocation flow.
Usage: uv run python scripts/smoke_test.py
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8600/api/v1"
failures: list[str] = []


def call(method: str, path: str, body: dict | None = None, user: str = "admin"):
    if os.environ.get("SMOKE_DEBUG"):
        print(f"... {method} {path}", flush=True)
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json", "X-User-Id": user})
    with urllib.request.urlopen(request, timeout=5) as response:
        text = response.read().decode()
        return response.status, (json.loads(text) if text else None)


def expect(method: str, path: str, status: int = 200, user: str = "admin") -> None:
    label = f"{method} {path} as {user}"
    try:
        actual, _ = call(method, path, user=user)
    except urllib.error.HTTPError as exc:
        actual = exc.code
    except Exception as exc:  # network or shape errors
        failures.append(label)
        print(f"FAIL {label}: {exc}")
        return
    if actual == status:
        print(f"OK   {label} -> {actual}")
    else:
        failures.append(label)
        print(f"FAIL {label}: expected {status}, got {actual}")


READS = ["/health", "/meta", "/dashboard", "/resources", "/nodes", "/clusters", "/environments",
         "/jobs", "/services", "/clusters/control-plane/manifest", "/billing/summary", "/billing/prices", "/settings",
         "/integrations", "/metrics/timeseries", "/auth/me", "/auth/users", "/roles",
         "/iam/permissions", "/tenants", "/plans", "/subscriptions", "/billing/wallets",
         "/billing/ledger", "/billing/usage", "/billing/invoices"]

for path in READS:
    expect("GET", path)

# RBAC: a developer must not reach admin-only collections.
expect("GET", "/tenants", status=403, user="carol")
expect("GET", "/users", status=403, user="carol")
expect("PATCH", "/settings/simple", status=403, user="carol")
expect("POST", "/clusters", status=403, user="carol")
expect("POST", "/clusters/prod/probe", status=403, user="carol")
expect("GET", "/clusters", status=200, user="carol")
expect("GET", "/clusters/control-plane/manifest", status=403, user="carol")

# Tenant isolation: bob cannot fund another tenant or a member of it.
status, _ = 0, None
try:
    status, _ = call("POST", "/billing/allocate",
                     {"owner_type": "tenant", "owner_id": "t-001", "hours": 10}, user="bob")
except urllib.error.HTTPError as exc:
    status = exc.code
if status == 403:
    print("OK   tenant admin blocked from funding other tenants")
else:
    failures.append("cross-tenant allocation")
    print(f"FAIL cross-tenant allocation: got {status}")

# Delegation: tenant admin allocates to own member.
try:
    status, created = call("POST", "/billing/allocate",
                           {"owner_type": "user", "owner_id": "carol", "hours": 5,
                            "note": "smoke"}, user="bob")
    entry = (created or {}).get("entry", {})
    wallet = (created or {}).get("wallet", {})
    if status == 200 and entry.get("delta_hours") == 5 and wallet.get("owner_id") == "carol":
        print("OK   tenant admin delegated 5 h to own member")
    else:
        failures.append("delegated allocation")
        print(f"FAIL delegated allocation: {status} {created}")
except urllib.error.HTTPError as exc:
    failures.append("delegated allocation")
    print(f"FAIL delegated allocation: HTTP {exc.code} {exc.read().decode()[:120]}")

# Lifecycle: create -> start -> stop settles a bill and drains quota slightly.
try:
    status, env = call("POST", "/environments",
                       {"name": "smoke-env", "kind": "dev", "project": "p-001",
                        "gpu_type": "NVIDIA L4", "gpu_count": 1, "gpu_memory_mb": 4096})
    env_id = (env or {}).get("id")
    call("POST", f"/environments/{env_id}/start")
    call("POST", f"/environments/{env_id}/stop")
    status, manifest = call("GET", f"/environments/{env_id}/manifest")
    if env_id and "kind:" in (manifest or {}).get("yaml", ""):
        print("OK   environment lifecycle and manifest generation")
    else:
        failures.append("environment lifecycle")
        print("FAIL environment lifecycle")
except urllib.error.HTTPError as exc:
    failures.append("environment lifecycle")
    print(f"FAIL environment lifecycle: HTTP {exc.code} {exc.read().decode()[:120]}")


# Service lifecycle: create allocates cards, delete returns them to the pool.
try:
    status, before = call("GET", "/resources")
    free_before = sum(row["total"] - row["allocated"] for row in before if row["name"] == "NVIDIA L4")
    status, service = call("POST", "/services", {
        "name": f"smoke-svc-{int(time.time()) % 100000}", "model": "Qwen3-8B", "engine": "vLLM",
        "gpu_type": "NVIDIA L4", "replicas": 1, "project": "p-001"})
    service_id = (service or {}).get("id")
    status, during = call("GET", "/resources")
    free_during = sum(row["total"] - row["allocated"] for row in during if row["name"] == "NVIDIA L4")
    call("POST", f"/services/{service_id}/delete")
    status, after = call("GET", "/resources")
    free_after = sum(row["total"] - row["allocated"] for row in after if row["name"] == "NVIDIA L4")
    if service_id and free_during == free_before - 1 and free_after == free_before:
        print("OK   service create holds a card and delete releases it")
    else:
        failures.append("service lifecycle")
        print(f"FAIL service lifecycle: {free_before} -> {free_during} -> {free_after}")
except urllib.error.HTTPError as exc:
    failures.append("service lifecycle")
    print(f"FAIL service lifecycle: HTTP {exc.code} {exc.read().decode()[:120]}")


# ---------------------------------------------------------------------------
# GPU slicing: MIG / vGPU profiles share one card and bill by fraction
# ---------------------------------------------------------------------------
try:
    status, catalog = call("GET", "/gpu/profiles")
    kinds = {profile["kind"] for profile in (catalog or {}).get("profiles", [])}
    if status == 200 and {"mig", "vgpu", "vnpu"} <= kinds and len(catalog["profiles"]) >= 20:
        print(f"OK   slice catalogue exposes {len(catalog['profiles'])} profiles {sorted(kinds)}")
    else:
        failures.append("slice catalogue")
        print(f"FAIL slice catalogue: {status} {sorted(kinds) if kinds else None}")

    status, before = call("GET", "/resources")
    a100_before = sum(float(row["allocated"] or 0) for row in before if row["name"] == "NVIDIA A100 80GB")
    status, env = call("POST", "/environments", {
        "name": f"smoke-mig-{int(time.time()) % 100000}", "kind": "dev", "project": "p-001",
        "gpu_type": "NVIDIA A100 80GB", "gpu_count": 4, "profile": "mig-1g.10gb"})
    env_id = (env or {}).get("id")
    status, during = call("GET", "/resources")
    a100_during = sum(float(row["allocated"] or 0) for row in during if row["name"] == "NVIDIA A100 80GB")
    charged = round(a100_during - a100_before, 4)
    manifest = ((env or {}).get("config") or {}).get("manifest", "")
    if env_id and abs(charged - 4 / 7) < 0.001 and "nvidia.com/mig-1g.10gb: 4" in manifest:
        print(f"OK   4 MIG slices charged {charged:g} cards and render nvidia.com/mig-1g.10gb")
    else:
        failures.append("mig allocation")
        print(f"FAIL mig allocation: charged {charged} env {env_id}")

    status, whole = call("POST", "/environments", {
        "name": f"smoke-vgpu-{int(time.time()) % 100000}", "kind": "dev", "project": "p-001",
        "gpu_type": "NVIDIA L4", "gpu_count": 2, "profile": "vgpu-1-4"})
    whole_id = (whole or {}).get("id")
    manifest = ((whole or {}).get("config") or {}).get("manifest", "")
    if whole_id and "nvidia.com/gpumem: 6144" in manifest and "nvidia.com/gpucores: 25" in manifest:
        print("OK   vGPU slice renders HAMi gpumem/gpucores requests")
    else:
        failures.append("vgpu manifest")
        print(f"FAIL vgpu manifest: {whole_id}")

    call("POST", f"/environments/{whole_id}/start")
    time.sleep(1)
    status, bill = call("POST", f"/environments/{whole_id}/stop")
    status, bills = call("GET", "/billing/bills")
    latest = next((row for row in bills if row.get("profile") == "vgpu-1-4" and row.get("resource") == "NVIDIA L4"), None)
    if latest and abs(float(latest["slice_fraction"]) - 0.25) < 1e-6 and float(latest["amount"]) < float(latest["hours"]) * 3.2 * 2:
        print(f"OK   sliced usage billed on 0.25 cards (¥{latest['amount']} for {latest['hours']} h)")
    else:
        failures.append("slice billing")
        print(f"FAIL slice billing: {latest}")

    status, placement = call("GET", "/clusters/placement?gpu_type=NVIDIA%20A100%2080GB&gpu_count=8&profile=mig-1g.10gb")
    recommended = (placement or {}).get("recommended", {})
    if status == 200 and abs(float(placement.get("need", 0)) - 8 / 7) < 0.001 and recommended.get("fit", 0) >= 8:
        print(f"OK   placement works in slice units (8 slices ≈ {placement['need']:g} cards, fit {recommended['fit']})")
    else:
        failures.append("slice placement")
        print(f"FAIL slice placement: {status} {placement}")

    call("POST", f"/environments/{env_id}/delete")
    call("POST", f"/environments/{whole_id}/delete")
    status, after = call("GET", "/resources")
    a100_after = sum(float(row["allocated"] or 0) for row in after if row["name"] == "NVIDIA A100 80GB")
    if abs(a100_after - a100_before) < 0.001:
        print("OK   deleting sliced environments returns the card capacity")
    else:
        failures.append("slice release")
        print(f"FAIL slice release: {a100_before} -> {a100_after}")
except urllib.error.HTTPError as exc:
    failures.append("gpu slicing")
    print(f"FAIL gpu slicing: HTTP {exc.code} {exc.read().decode()[:160]}")

# ---------------------------------------------------------------------------
# Multi-cluster: register -> probe -> node -> components -> placement -> cleanup
# ---------------------------------------------------------------------------
code = f"smoke-{int(time.time()) % 100000}"
cluster_id = None
try:
    status, cluster = call("POST", "/clusters", {
        "name": f"Smoke Cluster {code}", "code": code, "provider": "k3s",
        "region": "smoke-1", "endpoint": f"https://{code}.smoke.local:6443",
        "role": "workload", "is_default": False})
    cluster_id = (cluster or {}).get("id")
    if status == 200 and cluster.get("status") == "pending" and cluster.get("components_total") == 9:
        print("OK   cluster registered · pending · 9 components seeded")
    else:
        failures.append("cluster register")
        print(f"FAIL cluster register: {status} {cluster}")

    status, probed = call("POST", f"/clusters/{cluster_id}/probe")
    if status == 200 and probed.get("last_probe"):
        print("OK   cluster probe writes status and latency")
    else:
        failures.append("cluster probe")
        print(f"FAIL cluster probe: {status}")

    status, node = call("POST", f"/clusters/{cluster_id}/nodes", {
        "name": f"node-{code}", "ip": "10.99.0.11", "gpu_vendor": "NVIDIA",
        "gpu_model": "L40S", "gpu_count": 4, "cpu": 64, "memory_gb": 256})
    node_id = next((n["id"] for n in (node or {}).get("nodes", []) if n["name"] == f"node-{code}"), None)
    if status == 200 and node_id and node.get("gpu_count") == 4:
        print("OK   node registered and GPU inventory materialised")
    else:
        failures.append("cluster node register")
        print(f"FAIL cluster node register: {status} {node}")

    status, synced = call("POST", f"/clusters/{cluster_id}/sync")
    if status == 200 and synced.get("status") == "healthy":
        print("OK   cluster sync promotes status to healthy")
    else:
        failures.append("cluster sync")
        print(f"FAIL cluster sync: {status} {synced.get('status') if synced else None}")

    status, installed = call("POST", f"/clusters/{cluster_id}/components/kueue/install")
    if status == 200 and installed.get("status") == "installing" and "--kube-context" in installed.get("command", ""):
        print("OK   component install returns helm plan")
    else:
        failures.append("component install")
        print(f"FAIL component install: {status} {installed}")

    status, bundle = call("GET", f"/clusters/{cluster_id}/bundle")
    manifest = (bundle or {}).get("manifest", "")
    if (status == 200 and "kind: CronJob" in manifest and "kind: Secret" not in manifest
            and any("create secret generic orbit-agent" in command for command in bundle.get("commands", []))
            and "REPLACE_WITH_AGENT_TOKEN" not in manifest):
        print("OK   agent bundle ships no credentials and creates the secret out-of-band")
    else:
        failures.append("agent bundle")
        print(f"FAIL agent bundle: {status}")

    status, placement = call("GET", f"/clusters/placement?gpu_type=NVIDIA%20A100%2080GB&gpu_count=2")
    if status == 200 and placement.get("recommended", {}).get("cluster"):
        print("OK   placement recommends a cluster with free cards")
    else:
        failures.append("placement")
        print(f"FAIL placement: {status}")

    status, env = call("POST", "/environments", {
        "name": f"smoke-{code}", "kind": "dev", "project": "p-001",
        "cluster": code, "gpu_type": "NVIDIA L40S", "gpu_count": 1})
    env_id = (env or {}).get("id")
    status, manifest = call("GET", f"/environments/{env_id}/manifest")
    if env_id and env.get("cluster_id") == cluster_id and f"# cluster: {code}" in (manifest or {}).get("yaml", ""):
        print("OK   environment pinned to selected cluster and manifest carries context")
    else:
        failures.append("cluster placement of environment")
        print(f"FAIL cluster placement of environment: {env_id}")

    if env_id:
        call("POST", f"/environments/{env_id}/delete")
    if node_id:
        call("POST", f"/clusters/{cluster_id}/nodes/{node_id}/remove")
    status, _ = call("DELETE", f"/clusters/{cluster_id}")
    if status == 200:
        print("OK   cluster removed after cleanup")
    else:
        failures.append("cluster delete")
        print(f"FAIL cluster delete: {status}")
except urllib.error.HTTPError as exc:
    failures.append("multi-cluster flow")
    print(f"FAIL multi-cluster flow: HTTP {exc.code} {exc.read().decode()[:160]}")

print("PASS" if not failures else f"FAILED: {failures}")
sys.exit(1 if failures else 0)
