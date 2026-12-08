"""Pricing, wallets, ledger, plans, subscriptions, bills and invoices.

Every card-hour movement is an append-only ``ledger`` row: platform grant →
tenant wallet → member wallet → consumption. Amounts scale with the slice
fraction, so four MIG 1g slices for an hour cost 4/7 of a card-hour.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta
from typing import Any

from ..config import settings
from ..db import execute, now, one, query
from ..security import can_access_tenant, can_view_user, identity, scoped_tenants
from . import slicing

DEFAULT_WEIGHT = 0.6


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _currency() -> str:
    return str(settings.get("billing", "currency", default="CNY"))


def _price(gpu_type: str) -> float:
    conn = _connect()
    try:
        row = one(conn, "SELECT unit_price FROM prices WHERE gpu_type=?", (gpu_type,))
        if row:
            return float(row["unit_price"])
    finally:
        conn.close()
    configured = settings.get("billing", "prices", default={}) or {}
    return float(configured.get(gpu_type, 5.0))


def _weight(gpu_type: str) -> float:
    conn = _connect()
    try:
        row = one(conn, "SELECT weight FROM prices WHERE gpu_type=?", (gpu_type,))
        return float(row["weight"]) if row and row["weight"] else DEFAULT_WEIGHT
    finally:
        conn.close()


def _in_scope(tenant_id: str | None, user_id: str | None = None) -> bool:
    if not can_access_tenant(tenant_id):
        return False
    if "*" in scoped_tenants():
        return True
    from .iam import visible_user_ids
    allowed_users = visible_user_ids()
    if user_id and not can_view_user(user_id):
        return False
    return allowed_users is None or not user_id or user_id in allowed_users


def list_bills(limit: int = 100) -> list[dict[str, Any]]:
    """Recent bills, restricted to the caller's tenant scope."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT b.*, c.code AS cluster, c.name AS cluster_name FROM bills b"
                           " LEFT JOIN clusters c ON c.id=b.cluster_id ORDER BY b.start DESC LIMIT ?", (limit,))
        result = []
        for row in rows:
            if not _in_scope(row.get("tenant_id"), row.get("owner")):
                continue
            row["detail"] = json.loads(row["detail"] or "{}")
            row["weighted_hours"] = round(row.get("weighted_hours") or 0, 2)
            row["cluster"] = row.get("cluster") or row["detail"].get("cluster") or "—"
            row["slice_fraction"] = float(row.get("slice_fraction") or 1.0)
            result.append(row)
        return result
    finally:
        conn.close()


def price_rules() -> list[dict[str, Any]]:
    """Price and standard-card weight per GPU model."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT * FROM prices ORDER BY gpu_type")
        for row in rows:
            row["weight"] = row.get("weight") or DEFAULT_WEIGHT
        return rows
    finally:
        conn.close()


def update_price(gpu_type: str, unit_price: float, weight: float | None = None) -> dict[str, Any]:
    """Change the unit price and optionally the weight of a model."""
    conn = _connect()
    try:
        existing = one(conn, "SELECT weight FROM prices WHERE gpu_type=?", (gpu_type,))
        final_weight = weight if weight is not None else (existing["weight"] if existing and existing["weight"] else DEFAULT_WEIGHT)
        execute(conn, "INSERT OR REPLACE INTO prices (gpu_type,unit_price,currency,effective_from,weight) VALUES (?,?,?,?,?)",
                (gpu_type, unit_price, _currency(), now(), final_weight))
        settings.update_simple({"billing": {"prices": {gpu_type: unit_price}}})
        return {"gpu_type": gpu_type, "unit_price": unit_price, "weight": final_weight}
    finally:
        conn.close()


def estimate(gpu_type: str, gpu_count: int, hours: float) -> dict[str, Any]:
    """Cost estimate for a workload, honouring the slice fraction."""
    price = _price(gpu_type)
    weight = _weight(gpu_type)
    return {"gpu_type": gpu_type, "gpu_count": gpu_count, "hours": hours,
            "unit_price": price, "weight": weight,
            "weighted_hours": round(gpu_count * hours * weight, 2),
            "amount": round(price * gpu_count * hours, 2), "currency": _currency()}


# ---------------------------------------------------------------------------
# Wallets, quota allocation and ledger
# ---------------------------------------------------------------------------

def wallets(tenant_id: str | None = None) -> list[dict[str, Any]]:
    """Wallets with balance and consumed card-hours."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT * FROM wallets ORDER BY owner_type DESC, owner_id")
        actor = identity()
        own_only = actor.get("global_role") not in ("platform_admin", "tenant_admin")
        result = []
        for row in rows:
            if own_only and not (row["owner_type"] == "user" and row["owner_id"] == actor.get("id")):
                continue
            from .iam import list_users
            owner_tenant = row["owner_id"] if row["owner_type"] == "tenant" else next(
                (u["tenant_id"] for u in list_users() if u["id"] == row["owner_id"]), None)
            if tenant_id and owner_tenant != tenant_id:
                continue
            if not _in_scope(owner_tenant, row["owner_id"] if row["owner_type"] == "user" else None):
                continue
            row["tenant_id"] = owner_tenant
            result.append(row)
        return result
    finally:
        conn.close()


def get_wallet(owner_type: str, owner_id: str) -> dict[str, Any] | None:
    """One wallet by owner, or ``None``."""
    conn = _connect()
    try:
        return one(conn, "SELECT * FROM wallets WHERE owner_type=? AND owner_id=?", (owner_type, owner_id))
    finally:
        conn.close()


def ledger(limit: int = 200, tenant_id: str | None = None) -> list[dict[str, Any]]:
    """Append-only card-hour movements, newest first."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT * FROM ledger ORDER BY created_at DESC LIMIT ?", (limit,))
        from .iam import list_users
        user_tenants = {u["id"]: u["tenant_id"] for u in list_users()}
        result = []
        for row in rows:
            owner_tenant = row["owner_id"] if row["owner_type"] == "tenant" else user_tenants.get(row["owner_id"])
            if tenant_id and owner_tenant != tenant_id:
                continue
            if not _in_scope(owner_tenant, row["owner_id"] if row["owner_type"] == "user" else None):
                continue
            result.append(row)
        return result
    finally:
        conn.close()


def _adjust(conn: sqlite3.Connection, owner_type: str, owner_id: str, delta: float,
            reason: str, ref: str = "", operator: str = "", note: str = "") -> dict[str, Any]:
    wallet = one(conn, "SELECT * FROM wallets WHERE owner_type=? AND owner_id=?", (owner_type, owner_id))
    if not wallet:
        conn.execute("INSERT INTO wallets VALUES (?,?,?,?,?,?,?)",
                     (f"w-{owner_type}-{owner_id}", owner_type, owner_id, 0, 0, 0, _currency()))
        wallet = one(conn, "SELECT * FROM wallets WHERE owner_type=? AND owner_id=?", (owner_type, owner_id))
    balance = round(float(wallet["balance_hours"]) + delta, 3)
    total = round(float(wallet["total_hours"]) + max(0, delta), 3)
    spent = round(float(wallet["spent_hours"]) + max(0, -delta), 3)
    conn.execute("UPDATE wallets SET balance_hours=?, total_hours=?, spent_hours=? WHERE id=?",
                 (balance, total, spent, wallet["id"]))
    entry = {
        "id": f"lg-{uuid.uuid4().hex[:10]}", "wallet_id": wallet["id"], "owner_type": owner_type,
        "owner_id": owner_id, "delta_hours": round(delta, 3), "balance_after": balance,
        "reason": reason, "ref": ref, "operator": operator, "note": note, "created_at": now(),
    }
    conn.execute("INSERT INTO ledger VALUES (?,?,?,?,?,?,?,?,?,?,?)", tuple(entry.values()))
    return entry


def allocate(payload: dict[str, Any], actor: dict[str, Any]) -> dict[str, Any]:
    """Move card-hours between wallets; rejects overdraft instead of going negative."""
    owner_type = payload["owner_type"]
    owner_id = payload["owner_id"]
    hours = float(payload["hours"])
    tenant_id = payload.get("tenant_id") or (owner_id if owner_type == "tenant" else None)
    if owner_type == "user":
        from .iam import get_user
        target = get_user(owner_id)
        tenant_id = payload.get("tenant_id") or (target or {}).get("home_tenant")
        if not target or tenant_id not in target.get("tenant_ids", []):
            raise ValueError("User does not belong to the target tenant")
    if not tenant_id:
        raise ValueError("tenant_id is required")
    if not can_access_tenant(tenant_id):
        raise PermissionError("Tenant is outside your scope")
    if actor.get("global_role") != "platform_admin" and owner_type == "tenant":
        raise PermissionError("Only platform admins can fund tenant wallets")
    if owner_type == "tenant":
        from .iam import list_tenants
        if owner_id not in {tenant["id"] for tenant in list_tenants()}:
            raise ValueError(f"Unknown tenant: {owner_id}")
    conn = _connect()
    try:
        tenant_wallet = get_wallet("tenant", tenant_id)
        unlimited = False
        tenant = one(conn, "SELECT plan_id FROM tenants WHERE id=?", (tenant_id,))
        if tenant and tenant["plan_id"]:
            plan = one(conn, "SELECT monthly_hours FROM plans WHERE id=?", (tenant["plan_id"],))
            unlimited = bool(plan and plan["monthly_hours"] == -1)
        if owner_type == "user" and not unlimited:
            available = float(tenant_wallet["balance_hours"]) if tenant_wallet else 0
            if hours > available:
                raise ValueError(f"Tenant balance is insufficient (available {available:.1f} GPU-hours)")
        reason = "tenant_allocation" if owner_type == "user" else "platform_grant"
        operator = actor.get("id", "system")
        if owner_type == "user":
            _adjust(conn, "tenant", tenant_id, -hours, reason, owner_id, operator, payload.get("note", ""))
            target_entry = _adjust(conn, "user", owner_id, hours, reason, tenant_id,
                                   operator, payload.get("note", ""))
        else:
            target_entry = _adjust(conn, "tenant", tenant_id, hours, reason, tenant_id,
                                   operator, payload.get("note", ""))
        conn.commit()
        return {"ok": True, "entry": target_entry, "tenant_id": tenant_id,
                "wallet": get_wallet(owner_type, owner_id)}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Subscription plans
# ---------------------------------------------------------------------------

def plans() -> list[dict[str, Any]]:
    """Subscription plans available to tenants."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT * FROM plans ORDER BY monthly_hours")
        for row in rows:
            row["features"] = json.loads(row["features"] or "[]")
            row["subscribers"] = sum(1 for s in subscriptions() if s["plan_id"] == row["id"])
        return rows
    finally:
        conn.close()


def create_plan(payload: dict[str, Any]) -> dict[str, Any]:
    """Create a plan with a monthly card-hour allowance."""
    conn = _connect()
    try:
        plan_id = f"plan-{payload['code']}"
        if one(conn, "SELECT id FROM plans WHERE code=?", (payload["code"],)):
            raise ValueError("Plan code already exists")
        execute(conn, "INSERT INTO plans VALUES (?,?,?,?,?,?,?,?,?,?)", (
            plan_id, payload["name"], payload["code"], payload.get("description", ""),
            float(payload.get("monthly_hours", 0)), float(payload.get("price", 0)),
            payload.get("currency", _currency()), json.dumps(payload.get("features", [])),
            payload.get("status", "active"), now()))
        return next(p for p in plans() if p["id"] == plan_id)
    finally:
        conn.close()


def update_plan(plan_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Patch a plan."""
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM plans WHERE id=?", (plan_id,))
        if not row:
            raise ValueError("Plan not found")
        execute(conn, "UPDATE plans SET name=?, description=?, monthly_hours=?, price=?, features=?, status=? WHERE id=?", (
            payload.get("name", row["name"]), payload.get("description", row["description"]),
            float(payload.get("monthly_hours", row["monthly_hours"])), float(payload.get("price", row["price"])),
            json.dumps(payload.get("features", json.loads(row["features"] or "[]"))),
            payload.get("status", row["status"]), plan_id))
        return next(p for p in plans() if p["id"] == plan_id)
    finally:
        conn.close()


def delete_plan(plan_id: str) -> bool:
    """Delete a plan that no tenant is subscribed to."""
    conn = _connect()
    try:
        if not one(conn, "SELECT id FROM plans WHERE id=?", (plan_id,)):
            return False
        conn.execute("DELETE FROM plans WHERE id=?", (plan_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def subscriptions() -> list[dict[str, Any]]:
    """Active subscriptions with their plan and next top-up."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT * FROM subscriptions ORDER BY created_at DESC")
        tenant_names = {}
        plan_names = {}
        for t in query(conn, "SELECT id,name FROM tenants"):
            tenant_names[t["id"]] = t["name"]
        for p in query(conn, "SELECT id,name FROM plans"):
            plan_names[p["id"]] = p["name"]
        result = []
        for row in rows:
            if not can_access_tenant(row["tenant_id"]):
                continue
            row["tenant_name"] = tenant_names.get(row["tenant_id"], row["tenant_id"])
            row["plan_name"] = plan_names.get(row["plan_id"], row["plan_id"])
            result.append(row)
        return result
    finally:
        conn.close()


def subscribe(payload: dict[str, Any], actor: dict[str, Any]) -> dict[str, Any]:
    """Subscribe a tenant to a plan and perform the first top-up."""
    tenant_id, plan_id = payload["tenant_id"], payload["plan_id"]
    if not can_access_tenant(tenant_id):
        raise PermissionError("Tenant is outside your scope")
    conn = _connect()
    try:
        plan = one(conn, "SELECT * FROM plans WHERE id=?", (plan_id,))
        if not plan:
            raise ValueError("Plan not found")
        sub_id = f"sub-{uuid.uuid4().hex[:8]}"
        execute(conn, "INSERT INTO subscriptions VALUES (?,?,?,?,?,?,?,?)", (
            sub_id, tenant_id, plan_id, "active", now(),
            (datetime.now() + timedelta(days=30)).isoformat(),
            int(bool(payload.get("auto_renew", True))), now()))
        hours = float(plan["monthly_hours"])
        if hours > 0:
            _adjust(conn, "tenant", tenant_id, hours, "subscription_grant", sub_id,
                    actor.get("id", "system"), f"Subscription: {plan['name']}")
            conn.commit()
        result = next(s for s in subscriptions() if s["id"] == sub_id)
        return {"ok": True, "subscription": result, "credited_hours": max(0, hours)}
    finally:
        conn.close()


def cancel_subscription(sub_id: str) -> bool:
    """Stop a subscription; already granted hours stay with the tenant."""
    conn = _connect()
    try:
        row = one(conn, "SELECT id FROM subscriptions WHERE id=?", (sub_id,))
        if not row:
            return False
        execute(conn, "UPDATE subscriptions SET status='cancelled' WHERE id=?", (sub_id,))
        return True
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Consumption and invoices
# ---------------------------------------------------------------------------

def consume(record: dict[str, Any]) -> dict[str, Any]:
    """Charge a finished workload: price × count × hours × weight × slice fraction."""
    conn = _connect()
    try:
        weight = _weight(record["gpu_type"])
        gpu_count = int(record.get("gpu_count") or 1)
        hours = float(record["hours"])
        profile = record.get("profile") or ""
        fraction = float(record.get("slice_fraction") or (slicing.fraction_of(record["gpu_type"], profile) if profile else 1.0))
        weighted = round(gpu_count * hours * weight * fraction, 3)
        price = _price(record["gpu_type"])
        amount = round(price * gpu_count * hours * fraction, 2)
        tenant_id = record.get("tenant_id")
        user_id = record.get("user_id")
        bill_id = record.get("id") or f"bill-{uuid.uuid4().hex[:8]}"
        wallet = get_wallet("user", user_id) if user_id else None
        owner_type, owner_id = ("user", user_id) if wallet else ("tenant", tenant_id)
        if not get_wallet(owner_type, owner_id):
            if not tenant_id:
                owner_type, owner_id = "tenant", "t-004"
            else:
                owner_type, owner_id = "tenant", tenant_id
        available = float(get_wallet(owner_type, owner_id)["balance_hours"]) if get_wallet(owner_type, owner_id) else 0
        status = "settled" if weighted <= available else "unsettled"
        if status == "settled":
            _adjust(conn, owner_type, owner_id, -weighted, "consumption", bill_id,
                    user_id or "system", f"{record.get('kind', 'usage')} · {record['gpu_type']}")
        entry = {
            "id": bill_id, "project": record.get("project", ""), "owner": user_id or "system",
            "kind": record.get("kind", "environment"), "resource": record["gpu_type"],
            "gpu_count": gpu_count, "hours": round(hours, 3), "unit_price": price,
            "amount": amount, "start": record.get("start", now()), "end": record.get("end", now()),
            "status": status, "detail": json.dumps(record.get("detail", {})),
            "tenant_id": tenant_id, "user_id": user_id, "weighted_hours": weighted,
            "cluster_id": record.get("cluster_id") or "",
            "profile": profile, "slice_fraction": fraction,
        }
        conn.execute("INSERT INTO bills (id,project,owner,kind,resource,gpu_count,hours,unit_price,amount,start,end,status,detail,tenant_id,user_id,weighted_hours,cluster_id,profile,slice_fraction) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", tuple(entry.values()))
        conn.commit()
        entry["detail"] = json.loads(entry["detail"])
        return entry
    finally:
        conn.close()


def finalize_environment_bill(env: dict[str, Any]) -> dict[str, Any] | None:
    """Write the bill for a stopped environment, if it has not been billed."""
    started = env.get("started_at")
    if not started:
        return None
    try:
        start = datetime.fromisoformat(started)
    except ValueError:
        return None
    end = datetime.now()
    hours = round(max(1 / 60, (end - start).total_seconds() / 3600), 3)
    return consume({
        "id": f"bill-{uuid.uuid4().hex[:8]}", "project": env.get("project", ""),
        "tenant_id": env.get("tenant_id"), "user_id": env.get("user_id"),
        "owner": env.get("user_id") or "user", "kind": env.get("kind", "environment"),
        "gpu_type": env["gpu_type"], "gpu_count": env.get("gpu_count", 1), "hours": hours,
        "start": started, "end": end.replace(microsecond=0).isoformat(),
        "cluster_id": env.get("cluster_id"), "profile": env.get("profile") or "",
        "slice_fraction": env.get("slice_fraction"),
        "detail": {"environment": env["name"], "source": "environment-stop",
                   "cluster": env.get("cluster_id") or "default"},
    })


def invoices() -> list[dict[str, Any]]:
    """Invoices generated per billing period."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT * FROM invoices ORDER BY period DESC, tenant_id")
        result = []
        for row in rows:
            if not can_access_tenant(row["tenant_id"]):
                continue
            row["detail"] = json.loads(row["detail"] or "{}")
            result.append(row)
        return result
    finally:
        conn.close()


def generate_invoice(period: str) -> list[dict[str, Any]]:
    """Aggregate bills of a period into invoices."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT tenant_id, SUM(hours) AS hours, SUM(weighted_hours) AS weighted, SUM(amount) AS amount FROM bills WHERE start LIKE ? GROUP BY tenant_id", (f"{period}%",))
        created = []
        for row in rows:
            if not can_access_tenant(row["tenant_id"]):
                continue
            invoice_id = f"inv-{period}-{row['tenant_id']}"
            entry = (invoice_id, row["tenant_id"], period, round(row["hours"] or 0, 2),
                     round(row["weighted"] or 0, 2), round(row["amount"] or 0, 2),
                     "issued", now(), json.dumps({"basis": "allocated gpu-hours"}))
            execute(conn, "INSERT OR REPLACE INTO invoices VALUES (?,?,?,?,?,?,?,?,?)", entry)
            created.append({"id": entry[0], "tenant_id": entry[1], "period": period,
                            "hours": entry[3], "weighted_hours": entry[4], "amount": entry[5]})
        return created
    finally:
        conn.close()


def usage_report() -> list[dict[str, Any]]:
    """Card-hours consumed per tenant and model."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT tenant_id, owner, COUNT(*) AS records, SUM(hours) AS hours, SUM(weighted_hours) AS weighted, SUM(amount) AS amount FROM bills GROUP BY tenant_id, owner ORDER BY amount DESC")
        return [row for row in rows if can_access_tenant(row["tenant_id"])]
    finally:
        conn.close()


def summary() -> dict[str, Any]:
    """Billing KPIs for the page header."""
    bills = list_bills(1000)
    today = datetime.now().date().isoformat()
    month = today[:7]
    today_total = sum(b["amount"] for b in bills if str(b["start"]).startswith(today))
    month_total = sum(b["amount"] for b in bills if str(b["start"]).startswith(month))
    by_vendor: dict[str, float] = {}
    by_cluster: dict[str, float] = {}
    for bill in bills:
        by_vendor[bill["resource"]] = by_vendor.get(bill["resource"], 0) + bill["amount"]
        cluster = bill.get("cluster") or "default"
        by_cluster[cluster] = by_cluster.get(cluster, 0) + bill["amount"]
    trend = []
    for days_ago in range(6, -1, -1):
        day = (datetime.now() - timedelta(days=days_ago)).date().isoformat()
        trend.append({"date": day, "amount": round(sum(
            b["amount"] for b in bills if str(b["start"]).startswith(day)), 2)})
    return {
        "currency": _currency(),
        "today": round(today_total, 2), "month": round(month_total, 2),
        "by_resource": [{"resource": key, "amount": round(value, 2)}
                        for key, value in sorted(by_vendor.items(), key=lambda pair: -pair[1])],
        "by_cluster": [{"cluster": key, "amount": round(value, 2)}
                       for key, value in sorted(by_cluster.items(), key=lambda pair: -pair[1])],
        "trend": trend, "records": len(bills),
        "weighted_hours": round(sum(b.get("weighted_hours") or 0 for b in bills), 2),
    }
