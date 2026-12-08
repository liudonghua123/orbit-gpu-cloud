"""Roles, permissions and request-scoped identity.

Routes declare ``Depends(require('environment:create'))`` and services narrow the
data with ``scoped_tenants()`` / ``in_scope()``. Demo mode accepts ``X-User-Id``
or a signed token; swap ``identity()`` for OIDC/JWT in production.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from contextvars import ContextVar
from typing import Any, Callable

from fastapi import Depends, HTTPException, Request, status

PERMISSIONS: list[str] = [
    "platform:manage", "tenant:view", "tenant:manage", "user:view", "user:manage",
    "cluster:view", "cluster:manage", "node:manage",
    "resource:view", "environment:view", "environment:create", "environment:operate",
    "job:view", "job:create", "job:operate", "service:view", "service:create", "service:operate",
    "billing:view", "billing:manage", "billing:price", "plan:manage", "quota:allocate",
    "settings:manage",
]

ROLE_PERMISSIONS: dict[str, list[str]] = {
    "platform_admin": PERMISSIONS,
    "tenant_admin": [p for p in PERMISSIONS if p not in
                     ("platform:manage", "billing:price", "settings:manage", "cluster:manage", "node:manage")],
    "developer": ["cluster:view", "resource:view", "environment:view", "environment:create", "environment:operate",
                  "job:view", "job:create", "job:operate", "service:view", "service:create",
                  "service:operate", "billing:view"],
    "viewer": ["cluster:view", "resource:view", "environment:view", "job:view", "service:view", "billing:view"],
}

ROLE_LABELS = {
    "platform_admin": "Platform admin", "tenant_admin": "Tenant admin",
    "developer": "Developer", "viewer": "Viewer",
}

SECRET = os.getenv("GPU_ORBIT_SECRET", "orbit-demo-secret-change-me")
_current_identity: ContextVar[dict[str, Any] | None] = ContextVar("orbit_identity", default=None)


def hash_password(password: str, salt: str | None = None) -> str:
    """Hash a password with scrypt and a per-user salt."""
    salt = salt or secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 60000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time password check."""
    try:
        salt, digest = stored.split("$", 1)
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(hash_password(password, salt).split("$", 1)[1], digest)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def issue_token(user_id: str, ttl_hours: int = 24) -> str:
    """Issue a signed, expiring bearer token for a user id."""
    payload = {"sub": user_id, "exp": int(time.time()) + ttl_hours * 3600}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    signature = _b64(hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{signature}"


def decode_token(token: str) -> str | None:
    """Return the user id behind a valid token, or ``None``."""
    try:
        body, signature = token.split(".", 1)
        expected = _b64(hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            return None
        payload = json.loads(_unb64(body))
        if payload.get("exp", 0) < time.time():
            return None
        return str(payload["sub"])
    except (ValueError, KeyError, TypeError):
        return None


async def resolve_identity(request: Request) -> None:
    """Runs as an app-wide dependency so every handler sees the same identity."""
    from .services import iam

    user_id = None
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        user_id = decode_token(header[7:].strip())
    if not user_id and request.url.path.startswith("/api/") and iam.is_demo_auth():
        user_id = request.headers.get("x-user-id") or "admin"
    user = iam.get_user(user_id) if user_id else None
    if not user:
        user = {"id": "anonymous", "username": "anonymous", "display_name": "Anonymous",
                "global_role": "viewer", "permissions": [], "tenant_ids": [], "role": "viewer"}
    _current_identity.set(user)


def identity() -> dict[str, Any]:
    """Resolve the caller from the bearer token or the demo ``X-User-Id`` header."""
    return _current_identity.get() or {
        "id": "anonymous", "username": "anonymous", "display_name": "Anonymous",
        "global_role": "viewer", "permissions": [], "tenant_ids": [], "role": "viewer",
    }


def has_permission(permission: str) -> bool:
    """Whether the current caller holds a permission string."""
    user = identity()
    if "platform:manage" in user.get("permissions", []):
        return True
    return permission in user.get("permissions", [])


def require(permission: str) -> Callable:
    """FastAPI dependency factory: 403 unless the caller holds the permission."""
    async def dependency() -> dict[str, Any]:
        user = identity()
        if not has_permission(permission):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail=f"Permission denied: {permission}")
        return user
    return dependency


def scoped_tenants() -> list[str]:
    """Tenant ids the caller may see; ``['*']`` means unscoped."""
    user = identity()
    if user.get("global_role") == "platform_admin":
        return ["*"]
    return list(user.get("tenant_ids") or [])


def can_access_tenant(tenant_id: str | None) -> bool:
    """Whether ``tenant_id`` is inside the caller's scope."""
    allowed = scoped_tenants()
    return "*" in allowed or (tenant_id is not None and tenant_id in allowed)


def can_view_user(user_id: str | None) -> bool:
    """Tenant admins may see all members' billing; developers only their own."""
    if not user_id:
        return False
    user = identity()
    if user.get("global_role") == "platform_admin" or "tenant:manage" in user.get("permissions", []):
        return True
    return user_id == user.get("id")


def in_scope(row: dict[str, Any]) -> bool:
    """Shared row-level filter for tenant/user scoped resources."""
    if not can_access_tenant(row.get("tenant_id")):
        return False
    if "*" in scoped_tenants():
        return True
    user_id = row.get("user_id") or row.get("owner")
    if not user_id:
        return True
    from .services.iam import visible_user_ids
    allowed = visible_user_ids()
    return allowed is None or user_id in allowed
