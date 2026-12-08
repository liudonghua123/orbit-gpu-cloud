"""Registry that instantiates every adapter from configuration."""

from __future__ import annotations

from typing import Any

from ..config import settings
from .base import AdapterResult, BaseAdapter
from .gpustack import GPUStackAdapter
from .hami import HAMiAdapter
from .kubeflow import KubeflowAdapter
from .kueue import KueueAdapter
from .opencost import OpenCostAdapter
from .prometheus import PrometheusAdapter
from .volcano import VolcanoAdapter

CLASSES: dict[str, type[BaseAdapter]] = {
    "hami": HAMiAdapter,
    "kueue": KueueAdapter,
    "volcano": VolcanoAdapter,
    "kubeflow": KubeflowAdapter,
    "gpustack": GPUStackAdapter,
    "opencost": OpenCostAdapter,
    "prometheus": PrometheusAdapter,
}


class AdapterRegistry:
    def __init__(self) -> None:
        self._cache: dict[str, BaseAdapter] = {}

    def get(self, key: str) -> BaseAdapter:
        if key not in self._cache:
            config = settings.get("integrations", key, default={}) or {}
            self._cache[key] = CLASSES[key](config, settings.mode)
        return self._cache[key]

    def all(self) -> list[BaseAdapter]:
        return [self.get(key) for key in CLASSES]

    def health(self) -> list[dict[str, Any]]:
        return [adapter.health() for adapter in self.all()]

    def sync(self) -> list[dict[str, Any]]:
        output = []
        for adapter in self.all():
            try:
                result: AdapterResult = adapter.sync()
                output.append({"key": adapter.key, "ok": result.ok,
                               "detail": result.detail, "error": result.error,
                               "count": len(result.items)})
            except Exception as exc:
                output.append({"key": adapter.key, "ok": False, "detail": "adapter error", "error": str(exc)[:200], "count": 0})
        return output


registry = AdapterRegistry()
