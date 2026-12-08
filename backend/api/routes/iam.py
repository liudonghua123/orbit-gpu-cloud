"""Identity endpoints: session, users, roles, tenants, memberships."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from ...models import TenantCreate, UserCreate, UserUpdate, LoginRequest, RoleUpdate
from ...security import PERMISSIONS, ROLE_PERMISSIONS, identity, issue_token, require
from ...services import iam

router = APIRouter()


@router.post("/auth/login")
def login(payload: LoginRequest) -> dict:
    """Exchange credentials for a bearer token."""
    user = iam.authenticate(payload.username, payload.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    return {"token": issue_token(user["id"]), "user": user}


@router.post("/auth/switch")
def switch(payload: dict) -> dict:
    """Demo helper: switch the caller identity."""
    if not iam.is_demo_auth():
        raise HTTPException(status_code=403, detail="Demo identity switching is disabled")
    user = iam.get_user(payload.get("user_id"))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return {"token": issue_token(user["id"]), "user": user}


@router.get("/auth/me")
def me() -> dict:
    """Current caller with role and permissions."""
    user = identity()
    return {**user, "demo_auth": iam.is_demo_auth()}


@router.get("/auth/users")
def demo_users() -> list[dict]:
    """Accounts available in demo mode."""
    if not iam.is_demo_auth():
        return []
    return [{"id": u["id"], "display_name": u["display_name"], "username": u["username"],
             "role": u["role"], "tenant_id": u["tenant_id"]} for u in iam.list_users()]


@router.get("/iam/permissions")
def permissions() -> dict:
    """Permission catalogue for the access-control page."""
    return {"all": PERMISSIONS, "by_role": ROLE_PERMISSIONS}


@router.get("/users")
def users(tenant_id: str | None = Query(default=None), _=Depends(require("user:view"))) -> list[dict]:
    """Users inside the caller's scope."""
    allowed = None if tenant_id else iam.visible_user_ids()
    result = iam.list_users(tenant_id)
    if allowed is not None:
        result = [u for u in result if u["id"] in allowed]
    return result


@router.post("/users")
def create_user(payload: UserCreate, actor=Depends(require("user:manage"))) -> dict:
    """Create a user."""
    if actor.get("global_role") != "platform_admin":
        payload.tenant_id = actor.get("home_tenant")
        if payload.role == "platform_admin" or payload.tenant_id != actor.get("home_tenant"):
            raise HTTPException(status_code=403, detail="Tenant admins can only add members to their own tenant")
    try:
        return iam.create_user(payload.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.patch("/users/{user_id}")
def update_user(user_id: str, payload: UserUpdate, actor=Depends(require("user:manage"))) -> dict:
    """Patch a user."""
    target = iam.get_user(user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if actor.get("global_role") != "platform_admin" and user_id != actor.get("id"):
        if actor.get("home_tenant") not in target.get("tenant_ids", []):
            raise HTTPException(status_code=403, detail="User is outside your tenant")
        if payload.role == "platform_admin":
            raise HTTPException(status_code=403, detail="Cannot grant platform admin role")
    result = iam.update_user(user_id, payload.model_dump(exclude_unset=True))
    if not result:
        raise HTTPException(status_code=404, detail="User not found")
    return result


@router.delete("/users/{user_id}")
def delete_user(user_id: str, actor=Depends(require("user:manage"))) -> dict:
    """Delete a user."""
    target = iam.get_user(user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if actor.get("global_role") != "platform_admin":
        if user_id == actor.get("id") or actor.get("home_tenant") not in target.get("tenant_ids", []):
            raise HTTPException(status_code=403, detail="Cannot delete this user")
    return {"ok": iam.delete_user(user_id)}


@router.get("/roles")
def roles(_=Depends(require("user:view"))) -> list[dict]:
    """Roles and their permissions."""
    return iam.list_roles()


@router.put("/roles/{role_id}")
def update_role(role_id: str, payload: RoleUpdate, _=Depends(require("platform:manage"))) -> dict:
    """Replace a role's permission set."""
    try:
        result = iam.update_role(role_id, payload.permissions)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not result:
        raise HTTPException(status_code=404, detail="Role not found")
    return result


@router.get("/tenants")
def tenants(_=Depends(require("tenant:view"))) -> list[dict]:
    """Tenants."""
    from ...security import can_access_tenant
    return [t for t in iam.list_tenants() if can_access_tenant(t["id"])]


@router.post("/tenants")
def create_tenant(payload: TenantCreate, _=Depends(require("platform:manage"))) -> dict:
    """Create a tenant."""
    try:
        return iam.create_tenant(payload.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.patch("/tenants/{tenant_id}")
def update_tenant(tenant_id: str, payload: dict, actor=Depends(require("tenant:manage"))) -> dict:
    """Patch a tenant."""
    from ...security import can_access_tenant
    if not can_access_tenant(tenant_id):
        raise HTTPException(status_code=403, detail="Tenant is outside your scope")
    result = iam.update_tenant(tenant_id, payload)
    if not result:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return result


@router.delete("/tenants/{tenant_id}")
def delete_tenant(tenant_id: str, _=Depends(require("platform:manage"))) -> dict:
    """Delete a tenant."""
    return {"ok": iam.delete_tenant(tenant_id)}
