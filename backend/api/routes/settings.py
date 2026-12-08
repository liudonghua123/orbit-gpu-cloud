"""Settings endpoints: read, patch, switch run mode."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ...models import SettingsPatch
from ...security import require
from ...services import settings_service

router = APIRouter()


@router.get("/settings")
def get_settings() -> dict:
    """Effective settings and raw layers."""
    return settings_service.get()


@router.patch("/settings/simple")
def update_simple(patch: SettingsPatch, _=Depends(require("settings:manage"))) -> dict:
    """Patch the simple layer."""
    return {"simple": settings_service.update_simple(patch.patch)}


@router.patch("/settings/advanced")
def update_advanced(patch: SettingsPatch, _=Depends(require("settings:manage"))) -> dict:
    """Patch the advanced layer."""
    return {"advanced": settings_service.update_advanced(patch.patch)}


@router.post("/settings/mode/{mode}")
def switch_mode(mode: str, _=Depends(require("settings:manage"))) -> dict:
    """Switch between demo and live mode."""
    try:
        return settings_service.switch_mode(mode)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
