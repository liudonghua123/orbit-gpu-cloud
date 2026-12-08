"""Volcano adapter — gang scheduling for distributed jobs."""

from __future__ import annotations

import json

from .base import AdapterResult, BaseAdapter


class VolcanoAdapter(BaseAdapter):
    key = "volcano"
    label = "Volcano · gang batch scheduling"

    def health(self) -> dict:
        base = {"key": self.key, "label": self.label, "mode": self.mode, "enabled": self.enabled}
        if self.mode != "live" or not self.enabled:
            return {**base, "status": "demo", "detail": "Demo batch jobs"}
        try:
            self.kubectl(["get", "queues", "-o", "name"])
            return {**base, "status": "healthy", "detail": "Volcano Queue API reachable"}
        except Exception as exc:
            return {**base, "status": "unavailable", "detail": str(exc)[:160]}

    def sync(self) -> AdapterResult:
        if self.mode != "live" or not self.enabled:
            return AdapterResult(ok=True, detail="demo mode")
        try:
            raw = json.loads(self.kubectl(["get", "vcjobs", "-A", "-o", "json"]).stdout)
            items = [{"name": i.get("metadata", {}).get("name"),
                      "namespace": i.get("metadata", {}).get("namespace"),
                      "state": (i.get("status", {}).get("state") or {}).get("phase", "unknown")}
                     for i in raw.get("items", [])]
            return AdapterResult(ok=True, detail=f"{len(items)} vcjobs", items=items)
        except Exception as exc:
            return AdapterResult(ok=False, detail="Volcano sync failed", error=str(exc)[:300])
