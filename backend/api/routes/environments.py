"""Environment endpoints: list, create, inspect, manifest preview and lifecycle actions."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ...models import EnvironmentCreate
from ...security import can_access_tenant, require
from ...services import workspace

router = APIRouter()


@router.get("/environments")
def list_environments(kind: str | None = None, _=Depends(require("environment:view"))) -> list[dict]:
    """Environments, optionally by kind."""
    return workspace.list_environments(kind)


@router.post("/environments")
def create_environment(payload: EnvironmentCreate, _=Depends(require("environment:create"))) -> dict:
    """Create an environment and reserve capacity."""
    try:
        return workspace.create_environment(payload)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


def _scoped(row: dict | None) -> dict:
    if not row or not can_access_tenant(row.get("tenant_id")):
        raise HTTPException(404, "environment not found")
    return row


@router.get("/environments/{env_id}")
def get_environment(env_id: str, _=Depends(require("environment:view"))) -> dict:
    """One environment."""
    return _scoped(workspace.get_environment(env_id))


@router.get("/environments/{env_id}/manifest")
def manifest(env_id: str, _=Depends(require("environment:view"))) -> dict:
    """Kubernetes manifest of an environment."""
    row = _scoped(workspace.get_environment(env_id))
    return {"id": env_id, "yaml": row["config"].get("manifest") or workspace.render_manifest(row)}


@router.post("/environments/{env_id}/{action}")
def action(env_id: str, action: str, _=Depends(require("environment:operate"))) -> dict:
    """Start, stop or delete an environment."""
    _scoped(workspace.get_environment(env_id))
    try:
        row = workspace.environment_action(env_id, action)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    if not row:
        raise HTTPException(404, "environment not found or invalid action")
    return row
