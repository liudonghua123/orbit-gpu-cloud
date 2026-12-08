"""Prometheus adapter — DCGM / vendor SMI utilisation metrics."""

from __future__ import annotations

from .base import AdapterResult, BaseAdapter


class PrometheusAdapter(BaseAdapter):
    key = "prometheus"
    label = "Prometheus · DCGM telemetry"

    def health(self) -> dict:
        base = {"key": self.key, "label": self.label, "mode": self.mode, "enabled": self.enabled}
        if self.mode != "live" or not self.enabled or not self.endpoint:
            return {**base, "status": "demo", "detail": "Synthetic telemetry"}
        try:
            response = self.http_get("/-/healthy")
            return {**base, "status": "healthy" if response.status_code < 400 else "unavailable",
                    "detail": f"HTTP {response.status_code}"}
        except Exception as exc:
            return {**base, "status": "unavailable", "detail": str(exc)[:160]}

    def query(self, expression: str) -> AdapterResult:
        if self.mode != "live" or not self.enabled or not self.endpoint:
            return AdapterResult(ok=True, detail="demo mode")
        try:
            response = self.http_get("/api/v1/query", {"query": expression})
            response.raise_for_status()
            result = response.json().get("data", {}).get("result", [])
            return AdapterResult(ok=True, detail=f"{len(result)} series", items=result)
        except Exception as exc:
            return AdapterResult(ok=False, detail="Prometheus query failed", error=str(exc)[:300])
