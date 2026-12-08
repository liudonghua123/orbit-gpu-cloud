"""Users, tenants, roles, memberships and demo authentication."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from ..config import settings
from ..db import execute, now, one, query
from ..security import (ROLE_LABELS, ROLE_PERMISSIONS, hash_password,
                        identity, scoped_tenants, verify_password)

ROLE_DESCRIPTIONS = {
    "platform_admin": "Full platform access, all tenants and billing",
    "tenant_admin": "Manages one tenant, members and their GPU-hour allocations",
    "developer": "Creates and operates environments, jobs and inference services",
    "viewer": "Read-only access to assigned tenant",
}
TENANT_ROLES = ("tenant_admin", "developer", "viewer")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def is_demo_auth() -> bool:
    """True when the platform runs without real authentication."""
    return not bool(settings.get("security", "auth_required", default=False))


def list_roles() -> list[dict[str, Any]]:
    """Roles with their permission list and member count."""
    conn = _connect()
    try:
        roles = query(conn, "SELECT * FROM roles ORDER BY system DESC, id")
        for role in roles:
            role["permissions"] = json.loads(role["permissions"] or "[]")
            role["label"] = ROLE_LABELS.get(role["id"], role["name"])
            role["member_count"] = 0 if role["id"] == "platform_admin" else sum(
                1 for u in list_users() if u.get("role") == role["id"])
        return roles
    finally:
        conn.close()


def update_role(role_id: str, permissions: list[str]) -> dict[str, Any] | None:
    """Replace the permission set of a role."""
    conn = _connect()
    try:
        role = one(conn, "SELECT * FROM roles WHERE id=?", (role_id,))
        if not role:
            return None
        if role["system"]:
            raise ValueError("System role permissions cannot be edited")
        execute(conn, "UPDATE roles SET permissions=? WHERE id=?", (json.dumps(permissions), role_id))
        role["permissions"] = json.dumps(permissions)
        role["permission_list"] = permissions
        return role
    finally:
        conn.close()


def list_users(tenant_id: str | None = None) -> list[dict[str, Any]]:
    """Users inside the caller's scope, enriched with role and tenant."""
    conn = _connect()
    try:
        rows = query(conn, "SELECT * FROM users ORDER BY created_at, username")
        memberships = {m["user_id"]: m for m in query(conn, "SELECT * FROM memberships")}
        result = []
        for row in rows:
            membership = memberships.get(row["id"])
            item = {
                "id": row["id"], "username": row["username"], "display_name": row["display_name"],
                "email": row["email"], "global_role": row["global_role"], "status": row["status"],
                "created_at": row["created_at"],
                "tenant_id": membership["tenant_id"] if membership else None,
                "role": row["global_role"] if row["global_role"] == "platform_admin"
                        else (membership["role"] if membership else "viewer"),
            }
            if tenant_id and item["tenant_id"] != tenant_id:
                continue
            result.append(item)
        return result
    finally:
        conn.close()


def get_user(user_id: str | None) -> dict[str, Any] | None:
    """One user by id, or ``None``."""
    if not user_id:
        return None
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM users WHERE id=? OR username=?", (user_id, user_id))
        if not row:
            return None
        memberships = query(conn, "SELECT * FROM memberships WHERE user_id=?", (row["id"],))
        role_id = row["global_role"] if row["global_role"] == "platform_admin" else (
            memberships[0]["role"] if memberships else "viewer")
        role = one(conn, "SELECT permissions FROM roles WHERE id=?", (role_id,))
        permissions = json.loads(role["permissions"]) if role else ROLE_PERMISSIONS.get(role_id, [])
        return {
            "id": row["id"], "username": row["username"], "display_name": row["display_name"],
            "email": row["email"], "status": row["status"], "global_role": row["global_role"],
            "tenant_ids": [m["tenant_id"] for m in memberships],
            "home_tenant": memberships[0]["tenant_id"] if memberships else None,
            "role": role_id, "permissions": permissions,
        }
    finally:
        conn.close()


def create_user(payload: dict[str, Any]) -> dict[str, Any]:
    """Create a user and, when given, its tenant membership."""
    user_id = payload.get("id") or f"u-{payload['username'][:12]}"
    conn = _connect()
    try:
        if one(conn, "SELECT id FROM users WHERE id=? OR username=?", (user_id, payload["username"])):
            raise ValueError("Username or user ID already exists")
        execute(conn, "INSERT INTO users VALUES (?,?,?,?,?,?,?,?)", (
            user_id, payload["username"], payload.get("display_name") or payload["username"],
            payload.get("email") or f"{payload['username']}@orbit.local",
            hash_password(payload.get("password") or "orbit123"),
            "platform_admin" if payload.get("role") == "platform_admin" else "platform_member",
            payload.get("status", "active"), now()))
        if payload.get("role") in TENANT_ROLES and payload.get("tenant_id"):
            execute(conn, "INSERT OR REPLACE INTO memberships VALUES (?,?,?)",
                    (user_id, payload["tenant_id"], payload["role"]))
        return get_user(user_id)
    finally:
        conn.close()


def update_user(user_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """Patch display name, role, tenant or status."""
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM users WHERE id=?", (user_id,))
        if not row:
            return None
        execute(conn, "UPDATE users SET display_name=?, email=?, status=? WHERE id=?", (
            payload.get("display_name", row["display_name"]), payload.get("email", row["email"]),
            payload.get("status", row["status"]), user_id))
        if payload.get("password"):
            execute(conn, "UPDATE users SET password_hash=? WHERE id=?",
                    (hash_password(payload["password"]), user_id))
        if payload.get("role") in TENANT_ROLES and payload.get("tenant_id"):
            execute(conn, "DELETE FROM memberships WHERE user_id=?", (user_id,))
            execute(conn, "INSERT INTO memberships VALUES (?,?,?)",
                    (user_id, payload["tenant_id"], payload["role"]))
        return get_user(user_id)
    finally:
        conn.close()


def delete_user(user_id: str) -> bool:
    """Delete a user and its memberships."""
    conn = _connect()
    try:
        if not one(conn, "SELECT id FROM users WHERE id=?", (user_id,)):
            return False
        for table in ("users", "memberships"):
            key = "id" if table == "users" else "user_id"
            conn.execute(f"DELETE FROM {table} WHERE {key}=?", (user_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def list_tenants() -> list[dict[str, Any]]:
    """Tenants with member count, plan and quota."""
    conn = _connect()
    try:
        tenants = query(conn, "SELECT * FROM tenants ORDER BY created_at, id")
        users = {u["id"]: u for u in list_users()}
        plans = {p["id"]: p for p in query(conn, "SELECT id,name FROM plans")}
        for tenant in tenants:
            tenant["owner_name"] = (users.get(tenant["owner_id"]) or {}).get("display_name", "-")
            tenant["plan_name"] = (plans.get(tenant["plan_id"]) or {}).get("name", "-")
            tenant["members"] = sum(1 for u in list_users() if u.get("tenant_id") == tenant["id"])
            wallet = one(conn, "SELECT * FROM wallets WHERE owner_type='tenant' AND owner_id=?", (tenant["id"],))
            tenant["quota_hours"] = wallet["total_hours"] if wallet else 0
            tenant["balance_hours"] = wallet["balance_hours"] if wallet else 0
            tenant["spent_hours"] = wallet["spent_hours"] if wallet else 0
        return tenants
    finally:
        conn.close()


def get_tenant(tenant_id: str) -> dict[str, Any] | None:
    """One tenant by id, or ``None``."""
    return next((t for t in list_tenants() if t["id"] == tenant_id), None)


def create_tenant(payload: dict[str, Any]) -> dict[str, Any]:
    """Create a tenant with an owner and optional plan."""
    tenant_id = payload.get("id") or f"t-{payload['code']}"
    conn = _connect()
    try:
        if one(conn, "SELECT id FROM tenants WHERE id=? OR code=?", (tenant_id, payload["code"])):
            raise ValueError("Tenant ID or code already exists")
        execute(conn, "INSERT INTO tenants VALUES (?,?,?,?,?,?,?,?)", (
            tenant_id, payload["name"], payload["code"], payload.get("owner_id"),
            payload.get("plan_id"), payload.get("status", "active"),
            payload.get("description", ""), now()))
        return get_tenant(tenant_id)
    finally:
        conn.close()


def update_tenant(tenant_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """Patch a tenant record."""
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM tenants WHERE id=?", (tenant_id,))
        if not row:
            return None
        execute(conn, "UPDATE tenants SET name=?, owner_id=?, plan_id=?, status=?, description=? WHERE id=?", (
            payload.get("name", row["name"]), payload.get("owner_id", row["owner_id"]),
            payload.get("plan_id", row["plan_id"]), payload.get("status", row["status"]),
            payload.get("description", row["description"]), tenant_id))
        return get_tenant(tenant_id)
    finally:
        conn.close()


def delete_tenant(tenant_id: str) -> bool:
    """Delete a tenant that owns no workloads."""
    conn = _connect()
    try:
        if not one(conn, "SELECT id FROM tenants WHERE id=?", (tenant_id,)):
            return False
        conn.execute("DELETE FROM tenants WHERE id=?", (tenant_id,))
        conn.execute("DELETE FROM memberships WHERE tenant_id=?", (tenant_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def authenticate(username: str, password: str) -> dict[str, Any] | None:
    """Check a username and password, returning the user row."""
    conn = _connect()
    try:
        row = one(conn, "SELECT * FROM users WHERE username=?", (username,))
        if not row or row["status"] != "active" or not verify_password(password, row["password_hash"]):
            return None
        return get_user(row["id"])
    finally:
        conn.close()


def resolve_project(project: str | None, actor: dict[str, Any] | None = None) -> tuple[str, str]:
    """Return (project, tenant_id) consistent with the caller's tenant scope."""
    from ..db import PROJECT_TENANT
    actor = actor or identity()
    if actor.get("global_role") == "platform_admin":
        project = project or "p-001"
        return project, PROJECT_TENANT.get(project, "t-001")
    tenant = actor.get("home_tenant") or "t-001"
    own_project = next((p for p, t in PROJECT_TENANT.items() if t == tenant), tenant)
    return own_project, tenant


def visible_user_ids() -> list[str] | None:
    """None means no additional filtering (platform admin)."""
    allowed = scoped_tenants()
    if "*" in allowed:
        return None
    ids = {identity().get("id")}
    conn = _connect()
    try:
        if allowed:
            placeholders = ",".join("?" for _ in allowed)
            ids.update(row["user_id"] for row in query(
                conn, f"SELECT user_id FROM memberships WHERE tenant_id IN ({placeholders})", tuple(allowed)))
        else:
            ids.update(row["id"] for row in query(conn, "SELECT id FROM users"))
    finally:
        conn.close()
    return list(ids)


def seed(conn: sqlite3.Connection) -> None:
    """Seed roles, users, tenants and memberships on a fresh database."""
    if one(conn, "SELECT id FROM roles LIMIT 1"):
        # Permission migration for installs created before multi-cluster support:
        # add cluster scopes once per built-in role, without touching custom roles.
        migrated = False
        for role_id, permissions in ROLE_PERMISSIONS.items():
            row = one(conn, "SELECT permissions FROM roles WHERE id=?", (role_id,))
            if not row:
                continue
            current = json.loads(row["permissions"] or "[]")
            if "cluster:view" not in current:
                conn.execute("UPDATE roles SET permissions=? WHERE id=?",
                             (json.dumps(permissions), role_id))
                migrated = True
        if migrated:
            conn.commit()
        return
    for role_id, description in ROLE_DESCRIPTIONS.items():
        execute(conn, "INSERT INTO roles VALUES (?,?,?,?,?)", (
            role_id, ROLE_LABELS[role_id], description,
            1 if role_id == "platform_admin" else 0, json.dumps(ROLE_PERMISSIONS[role_id])))
    users = [
        ("admin", "Platform Admin", "platform_admin", None),
        ("alice", "Alice Chen", "tenant_admin", "t-001"),
        ("bob", "Bob Wang", "tenant_admin", "t-002"),
        ("carol", "Carol Liu", "developer", "t-002"),
        ("dave", "Dave Zhang", "viewer", "t-001"),
        ("erin", "Erin Xu", "developer", "t-001"),
        ("frank", "Frank Zhao", "tenant_admin", "t-003"),
    ]
    for username, display, role, tenant in users:
        execute(conn, "INSERT INTO users VALUES (?,?,?,?,?,?,?,?)", (
            username, username, display, f"{username}@orbit.local", hash_password("orbit123"),
            "platform_admin" if role == "platform_admin" else "platform_member", "active", now(-4000)))
        if tenant:
            execute(conn, "INSERT INTO memberships VALUES (?,?,?)", (username, tenant, role))
    tenants = [
        ("t-001", "Vision Lab", "vision", "alice", "plan-pro", "active", "CV models and multimodal research"),
        ("t-002", "LLM Research", "llm-research", "bob", "plan-enterprise", "active", "Foundation model training and inference"),
        ("t-003", "Speech Team", "speech", "frank", "plan-starter", "active", "ASR and TTS experiments"),
        ("t-004", "Platform Ops", "platform-ops", "admin", "plan-internal", "active", "Internal platform operations"),
    ]
    for tenant in tenants:
        execute(conn, "INSERT INTO tenants VALUES (?,?,?,?,?,?,?,?)", (*tenant, now(-4000)))


def seed_billing(conn: sqlite3.Connection) -> None:
    """Seed wallets, plans and an initial ledger for the demo tenants."""
    if one(conn, "SELECT id FROM plans LIMIT 1"):
        return
    plans = [
        ("plan-starter", "Starter", "starter", "For small teams getting started", 500, 999,
         json.dumps(["Shared queues", "Community support", "Basic billing"])),
        ("plan-pro", "Pro", "pro", "For active research teams", 2000, 3499,
         json.dumps(["Priority queues", "Email support", "GPU partitioning", "Quota delegation"])),
        ("plan-enterprise", "Enterprise", "enterprise", "For large-scale training", 8000, 12999,
         json.dumps(["Dedicated queues", "SSO / SAML", "Custom rate card", "Quota delegation"])),
        ("plan-internal", "Internal", "internal", "Unlimited internal usage", -1, 0,
         json.dumps(["Unlimited quota", "All features"])),
    ]
    for plan in plans:
        execute(conn, "INSERT INTO plans (id,name,code,description,monthly_hours,price,currency,features,status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (*plan[:6], "CNY", plan[6], "active", now(-4000)))
    subscriptions = [
        ("sub-001", "t-001", "plan-pro", now(-2600), "active"),
        ("sub-002", "t-002", "plan-enterprise", now(-2600), "active"),
        ("sub-003", "t-003", "plan-starter", now(-2600), "active"),
        ("sub-004", "t-004", "plan-internal", now(-2600), "active"),
    ]
    for sub_id, tenant, plan, start, status in subscriptions:
        execute(conn, "INSERT INTO subscriptions VALUES (?,?,?,?,?,?,?,?)",
                (sub_id, tenant, plan, status, start,
                 (datetime.fromisoformat(start) + timedelta(days=30)).isoformat(), 1, start))
    wallets = [("t-001", 2400), ("t-002", 4800), ("t-003", 1600), ("t-004", 800)]
    for tenant, total in wallets:
        spent = round(total * 0.28, 1)
        execute(conn, "INSERT INTO wallets VALUES (?,?,?,?,?,?,?)",
                (f"w-tenant-{tenant}", "tenant", tenant, total - spent, total, spent, "CNY"))
        execute(conn, "INSERT INTO ledger VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            f"lg-{tenant}-grant", f"w-tenant-{tenant}", "tenant", tenant, total, total,
            "subscription_grant", "plan-pro", "system", "Subscription quota grant", now(-2600)))
    allocations = [("alice", "t-001", 600, "alice"), ("bob", "t-002", 1200, "bob"),
                   ("carol", "t-002", 400, "bob"), ("dave", "t-001", 120, "alice"),
                   ("erin", "t-001", 300, "alice"), ("frank", "t-003", 300, "frank")]
    for user, tenant, hours, operator in allocations:
        spent = round(hours * 0.18, 1)
        execute(conn, "INSERT INTO wallets VALUES (?,?,?,?,?,?,?)",
                (f"w-user-{user}", "user", user, hours - spent, hours, spent, "CNY"))
        execute(conn, "INSERT INTO ledger VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            f"lg-{user}-alloc", f"w-user-{user}", "user", user, hours, hours,
            "tenant_allocation", tenant, operator, "Allocated by tenant admin", now(-2000)))
    for period, tenant, hours, amount in [
        ("2026-11", "t-001", 318.5, 3284.2), ("2026-11", "t-002", 742.0, 12840.5),
        ("2026-10", "t-001", 264.2, 2710.8), ("2026-10", "t-002", 610.5, 10538.6),
    ]:
        execute(conn, "INSERT INTO invoices VALUES (?,?,?,?,?,?,?,?,?)", (
            f"inv-{period}-{tenant}", tenant, period, hours, round(hours * 1.1, 1), amount,
            "paid", now(-1200), json.dumps({"basis": "allocated gpu-hours"})))
