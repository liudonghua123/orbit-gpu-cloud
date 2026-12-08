"""Kubeflow adapter — Notebook and PyTorchJob custom resources."""

from __future__ import annotations

import json

from .base import AdapterResult, BaseAdapter


class KubeflowAdapter(BaseAdapter):
    key = "kubeflow"
    label = "Kubeflow · notebooks and training"

    def health(self) -> dict:
        base = {"key": self.key, "label": self.label, "mode": self.mode, "enabled": self.enabled}
        if self.mode != "live" or not self.enabled:
            return {**base, "status": "demo", "detail": "Demo workloads"}
        try:
            self.kubectl(["get", "notebooks", "-A", "-o", "name"])
            return {**base, "status": "healthy", "detail": "Notebook CRD reachable"}
        except Exception as exc:
            return {**base, "status": "unavailable", "detail": str(exc)[:160]}

    def sync(self) -> AdapterResult:
        if self.mode != "live" or not self.enabled:
            return AdapterResult(ok=True, detail="demo mode")
        try:
            raw = json.loads(self.kubectl(["get", "notebooks,pytorchjobs", "-A", "-o", "json"]).stdout)
            items = [{"kind": i.get("kind"), "name": i.get("metadata", {}).get("name"),
                      "namespace": i.get("metadata", {}).get("namespace"),
                      "ready": bool(i.get("status", {}).get("ready"))} for i in raw.get("items", [])]
            return AdapterResult(ok=True, detail=f"{len(items)} workloads", items=items)
        except Exception as exc:
            return AdapterResult(ok=False, detail="Kubeflow sync failed", error=str(exc)[:300])

    def apply(self, manifest: str, context: str | None = None) -> AdapterResult:
        if self.mode != "live" or not self.enabled:
            return AdapterResult(ok=True, detail="manifest generated (demo, not applied)")
        try:
            result = self.kubectl(["apply", "-f", "-"], input_text=manifest, context=context)
            return AdapterResult(ok=True, detail=result.stdout.strip() or "applied")
        except Exception as exc:
            return AdapterResult(ok=False, detail="kubectl apply failed", error=str(exc)[:300])
