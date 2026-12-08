"""System endpoints: health, dashboard, GPU slice catalogue, integration health, events."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ...adapters.registry import registry
from ...security import require
from ...config import settings
from ...services import clusters, monitoring, slicing

router = APIRouter()


@router.get("/health")
def health() -> dict:
    """Liveness probe with the current mode."""
    return {"status": "ok", "mode": settings.mode, "service": "orbit-control-plane"}


@router.get("/meta")
def meta() -> dict:
    """Site metadata consumed by the UI shell."""
    return {"name": settings.get("site", "name"), "mode": settings.mode,
            "language": settings.get("site", "default_language"),
            "theme": settings.get("site", "default_theme"),
            "nav_position": settings.get("site", "nav_position"),
            "features": settings.get("features", default={}),
            "currency": settings.get("billing", "currency", default="CNY")}


@router.get("/gpu/profiles")
def gpu_profiles(gpu_type: str | None = None, _=Depends(require("resource:view"))) -> dict:
    """Slice catalogue: MIG / vGPU / vNPU / SR-IOV profiles per GPU model."""
    return {"models": slicing.models(), "profiles": slicing.list_profiles(gpu_type)}


@router.get("/gpu/slices")
def gpu_slices(_=Depends(require("resource:view"))) -> list[dict]:
    """Live slice availability per model and profile across the fleet."""
    return clusters.slice_capacity()


@router.get("/dashboard")
def dashboard(_=Depends(require("resource:view"))) -> dict:
    """Overview KPIs."""
    return monitoring.dashboard()


@router.get("/metrics/timeseries")
def timeseries(metric: str = "gpu", points: int = 24) -> list[dict]:
    """Utilisation series."""
    return monitoring.timeseries(metric, points)


@router.get("/integrations")
def integrations() -> list[dict]:
    """Adapter health."""
    return monitoring.integrations()


@router.get("/events")
def events(limit: int = 30) -> list[dict]:
    """Recent activity."""
    return monitoring.events(limit)


@router.post("/sync")
def sync(_=Depends(require("platform:manage"))) -> list[dict]:
    """Ask every adapter to sync."""
    return registry.sync()
