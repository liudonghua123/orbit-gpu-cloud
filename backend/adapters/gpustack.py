"""GPUStack adapter — model serving and OpenAI-compatible endpoints."""

from __future__ import annotations

from .base import AdapterResult, BaseAdapter


class GPUStackAdapter(BaseAdapter):
    key = "gpustack"
    label = "GPUStack · model serving"

    def health(self) -> dict:
        base = {"key": self.key, "label": self.label, "mode": self.mode, "enabled": self.enabled}
        if self.mode != "live" or not self.enabled or not self.endpoint:
            return {**base, "status": "demo", "detail": "Demo inference services"}
        try:
            response = self.http_get("/health")
            return {**base, "status": "healthy" if response.status_code < 400 else "unavailable",
                    "detail": f"HTTP {response.status_code}"}
        except Exception as exc:
            return {**base, "status": "unavailable", "detail": str(exc)[:160]}

    def sync(self) -> AdapterResult:
        if self.mode != "live" or not self.enabled or not self.endpoint:
            return AdapterResult(ok=True, detail="demo mode")
        try:
            response = self.http_get("/api/v1/workers")
            response.raise_for_status()
            data = response.json()
            rows = data.get("data", data if isinstance(data, list) else [])
            items = [{"name": row.get("name"), "status": row.get("status"),
                      "worker_ip": row.get("ip", "")} for row in rows]
            return AdapterResult(ok=True, detail=f"{len(items)} workers", items=items)
        except Exception as exc:
            return AdapterResult(ok=False, detail="GPUStack sync failed", error=str(exc)[:300])
