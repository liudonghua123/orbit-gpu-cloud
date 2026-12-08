"""Kueue adapter — queue admission, quota and preemption."""

from __future__ import annotations

import json

from .base import AdapterResult, BaseAdapter


class KueueAdapter(BaseAdapter):
    key = "kueue"
    label = "Kueue · admission and quota"

    def health(self) -> dict:
        base = {"key": self.key, "label": self.label, "mode": self.mode, "enabled": self.enabled}
        if self.mode != "live" or not self.enabled:
            return {**base, "status": "demo", "detail": "Demo queues"}
        try:
            self.kubectl(["get", "clusterqueues", "-o", "name"])
            return {**base, "status": "healthy", "detail": "ClusterQueue API reachable"}
        except Exception as exc:
            return {**base, "status": "unavailable", "detail": str(exc)[:160]}

    def sync(self) -> AdapterResult:
        if self.mode != "live" or not self.enabled:
            return AdapterResult(ok=True, detail="demo mode")
        try:
            raw = json.loads(self.kubectl(["get", "clusterqueues", "-o", "json"]).stdout)
            items = []
            for item in raw.get("items", []):
                spec = item.get("spec", {})
                quotas = {}
                for quota in spec.get("resourceGroups", []):
                    for entry in quota.get("coveredResources", []):
                        for resource in entry.get("resources", []):
                            quotas[resource.get("name", "unknown")] = resource.get("nominalQuota", 0)
                items.append({"name": item.get("metadata", {}).get("name"), "quotas": quotas})
            return AdapterResult(ok=True, detail=f"{len(items)} queues", items=items)
        except Exception as exc:
            return AdapterResult(ok=False, detail="Kueue sync failed", error=str(exc)[:300])
