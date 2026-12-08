"""HAMi adapter — device sharing, vGPU slicing, memory isolation."""

from __future__ import annotations

import json

from .base import AdapterResult, BaseAdapter

RESOURCE_HINTS = {
    "nvidia.com/gpu": "NVIDIA",
    "amd.com/gpu": "AMD",
    "huawei.com/ascend": "Ascend",
    "hygon.com/dcunum": "Hygon",
    "cambricon.com/vmlu": "Cambricon",
    "metax-tech.com/gpu": "MetaX",
    "mthreads.com/vgpu": "Moore Threads",
    "kunlunxin.com/vxpu": "Kunlunxin",
    "enflame.com/gcu": "Enflame",
    "iluvatar.ai": "Iluvatar",
}


class HAMiAdapter(BaseAdapter):
    key = "hami"
    label = "HAMi · heterogeneous device layer"

    def health(self) -> dict:
        base = {"key": self.key, "label": self.label, "mode": self.mode, "enabled": self.enabled}
        if self.mode != "live" or not self.enabled:
            return {**base, "status": "demo", "detail": "Demo data from local store"}
        try:
            self.kubectl(["get", "nodes", "-o", "name"])
            return {**base, "status": "healthy", "detail": "kubectl reachable"}
        except Exception as exc:
            return {**base, "status": "unavailable", "detail": str(exc)[:160]}

    def sync(self) -> AdapterResult:
        if self.mode != "live" or not self.enabled:
            return AdapterResult(ok=True, detail="demo mode")
        try:
            raw = json.loads(self.kubectl(["get", "nodes", "-o", "json"]).stdout)
            items: list[dict] = []
            for node in raw.get("items", []):
                meta = node.get("metadata", {})
                allocatable = node.get("status", {}).get("allocatable", {})
                for key, value in allocatable.items():
                    vendor = next((v for hint, v in RESOURCE_HINTS.items() if key.lower().startswith(hint)), None)
                    if vendor:
                        items.append({"node": meta.get("name"), "resource": key,
                                      "vendor": vendor, "total": int(float(value))})
            return AdapterResult(ok=True, detail=f"{len(items)} device entries", items=items)
        except Exception as exc:
            return AdapterResult(ok=False, detail="HAMi sync failed", error=str(exc)[:300])
