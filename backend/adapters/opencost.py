"""OpenCost adapter — cost allocation used to reconcile card-hour bills."""

from __future__ import annotations

from .base import AdapterResult, BaseAdapter


class OpenCostAdapter(BaseAdapter):
    key = "opencost"
    label = "OpenCost · cost allocation"

    def health(self) -> dict:
        base = {"key": self.key, "label": self.label, "mode": self.mode, "enabled": self.enabled}
        if self.mode != "live" or not self.enabled or not self.endpoint:
            return {**base, "status": "demo", "detail": "Local billing engine"}
        try:
            response = self.http_get("/healthz")
            return {**base, "status": "healthy" if response.status_code < 400 else "unavailable",
                    "detail": f"HTTP {response.status_code}"}
        except Exception as exc:
            return {**base, "status": "unavailable", "detail": str(exc)[:160]}

    def sync(self) -> AdapterResult:
        if self.mode != "live" or not self.enabled or not self.endpoint:
            return AdapterResult(ok=True, detail="demo mode")
        try:
            response = self.http_get("/allocation", {"window": "24h"})
            response.raise_for_status()
            data = response.json()
            allocations = data.get("data", [{}])[0].get("allocations", {})
            items = [{"namespace": name, "cost": value.get("totalCost", 0)}
                     for name, value in allocations.items()]
            return AdapterResult(ok=True, detail=f"{len(items)} allocations", items=items)
        except Exception as exc:
            return AdapterResult(ok=False, detail="OpenCost sync failed", error=str(exc)[:300])
