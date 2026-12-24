"""Layered configuration: built-in defaults → simple.yaml → advanced.yaml → env.

``Settings.get('billing', 'currency')`` walks the merged tree, so callers never
need to know which layer supplied a value.
"""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
SIMPLE_CONFIG = ROOT / "config" / "platform.simple.yaml"
ADVANCED_CONFIG = ROOT / "config" / "platform.advanced.yaml"
ADVANCED_EXAMPLE = ROOT / "config" / "platform.advanced.yaml.example"

DEFAULTS: dict[str, Any] = {
    "mode": "demo",
    "site": {"name": "Orbit GPU Cloud", "default_language": "en", "default_theme": "system", "nav_position": "left"},
    "server": {"host": "0.0.0.0", "port": 8600, "public_url": "https://orbit.example.com"},
    "database": {"path": "data/orbit.db"},
    "conventions": {
        "namespace_prefix": "gpu",
        "queue_prefix": "team",
        "storage_class": "standard",
        "image_registry": "registry.local/ai",
        "idle_timeout_hours": 2,
        "default_cpu": "2",
        "default_memory": "8Gi",
        "default_image": {
            "dev": "registry.local/ai/notebook:latest",
            "training": "registry.local/ai/trainer:latest",
            "finetune": "registry.local/ai/llama-factory:latest",
            "inference": "registry.local/ai/vllm:latest",
        },
        "queue_class": "gpu-shared",
        "storage_size": "20Gi",
        "ingress_class": "nginx",
        "cluster_namespace": "orbit-system",
        "agent_image": "registry.local/orbit/agent:0.3.0",
        # Native-workload fallback (clusters without the notebook controller):
        # pullable runtime substituted for registry.local placeholder images,
        # small resource requests so the demo Pod fits a single-node trial
        # cluster, and the host used to reach Service NodePorts from browsers.
        "live_fallback_image": "orbit/demo-notebook:0.1",
        "fallback_port": 8888,
        "fallback_cpu": "500m",
        "fallback_memory": "1Gi",
        "node_port_host": "127.0.0.1",
    },
    "billing": {"currency": "CNY", "default_unit": "gpu_hour", "prices": {}},
    "integrations": {
        name: {"enabled": False, "endpoint": "", "token": ""}
        for name in ("hami", "kueue", "volcano", "kubeflow", "gpustack", "opencost", "prometheus")
    },
    "runtime": {
        "log_level": "info",
        "cors_origins": ["*"],
        "request_timeout_seconds": 20,
        "sync_interval_seconds": 60,
        "dry_run": False,
        "allow_mutations": False,
        "cluster_heartbeat_seconds": 60,
    },
    "features": {
        "gpu_partitioning": True,
        "token_billing": True,
        "idle_reclaim": True,
        "manifest_preview": True,
        "advanced_config_editor": True,
    },
    "security": {"auth_required": False, "read_only_demo": False},
}


def _read(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _env_override(config: dict[str, Any]) -> dict[str, Any]:
    # (key path..., caster) — the last element is always the type to cast to.
    mapping: dict[str, tuple[Any, ...]] = {
        "GPU_ORBIT_MODE": ("mode", str),
        "GPU_ORBIT_HOST": ("server", "host", str),
        "GPU_ORBIT_PORT": ("server", "port", int),
        "GPU_ORBIT_DB": ("database", "path", str),
        "GPU_ORBIT_LANG": ("site", "default_language", str),
    }
    for env_key, spec in mapping.items():
        raw = os.getenv(env_key)
        if raw is None or raw == "":
            continue
        *keys, caster = spec
        target = config
        for part in keys[:-1]:
            node = target.get(part)
            if not isinstance(node, dict):
                node = {}
                target[part] = node
            target = node
        try:
            target[keys[-1]] = caster(raw)
        except (TypeError, ValueError):
            continue
    return config


class Settings:
    """Layered settings: defaults -> simple yaml -> optional advanced yaml -> env vars."""

    def __init__(self) -> None:
        self.reload()

    def reload(self) -> None:
        """Re-read both YAML layers and re-apply environment overrides."""
        merged = deep_merge(DEFAULTS, _read(SIMPLE_CONFIG))
        advanced_source = ADVANCED_CONFIG if ADVANCED_CONFIG.exists() else ADVANCED_EXAMPLE
        merged = deep_merge(merged, _read(advanced_source))
        self._simple = _read(SIMPLE_CONFIG)
        self._advanced = _read(ADVANCED_CONFIG)
        self._advanced_source = advanced_source
        self.data = _env_override(merged)

    def get(self, *path: str, default: Any = None) -> Any:
        """Read a nested setting, falling back to ``default`` when a key is missing."""
        node: Any = self.data
        for part in path:
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    @property
    def mode(self) -> str:
        return str(self.get("mode", default="demo"))

    @property
    def db_path(self) -> Path:
        raw = Path(str(self.get("database", "path", default="data/orbit.db")))
        return raw if raw.is_absolute() else ROOT / raw

    @property
    def simple(self) -> dict[str, Any]:
        return copy.deepcopy(self._simple)

    @property
    def advanced(self) -> dict[str, Any]:
        return copy.deepcopy(self._advanced)

    @property
    def public(self) -> dict[str, Any]:
        """Copy safe to hand to the API (callers must not mutate live settings)."""
        return copy.deepcopy(self.data)

    def update_simple(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Merge a patch into simple.yaml, write it back and reload."""
        updated = deep_merge(self._simple, patch)
        SIMPLE_CONFIG.write_text(yaml.safe_dump(updated, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.reload()
        return self.simple

    def update_advanced(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Merge a patch into advanced.yaml, write it back and reload."""
        updated = deep_merge(self._read(self._advanced_source), patch)
        ADVANCED_CONFIG.write_text(yaml.safe_dump(updated, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.reload()
        return self.advanced


settings = Settings()
