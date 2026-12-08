"""Settings exposed to the UI: read, patch simple/advanced layers, switch run mode."""

from __future__ import annotations

from typing import Any

from ..config import settings


def get() -> dict[str, Any]:
    """Effective settings plus the raw layers, for the settings page."""
    return {"mode": settings.mode, "simple": settings.simple, "advanced": settings.advanced,
            "advanced_source": str(settings._advanced_source.name), "public": settings.public}


def update_simple(patch: dict[str, Any]) -> dict[str, Any]:
    """Patch simple.yaml (the layer most users edit)."""
    return settings.update_simple(patch)


def update_advanced(patch: dict[str, Any]) -> dict[str, Any]:
    """Patch advanced.yaml (expert knobs)."""
    return settings.update_advanced(patch)


def switch_mode(mode: str) -> dict[str, Any]:
    """Switch between demo and live mode."""
    if mode not in {"demo", "live"}:
        raise ValueError("mode must be demo or live")
    settings.update_simple({"mode": mode})
    return {"mode": settings.mode}
