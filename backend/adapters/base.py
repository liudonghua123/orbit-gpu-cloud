"""Adapter contract: health, sync, HTTP and kubectl helpers."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass
class AdapterResult:
    ok: bool
    detail: str = ""
    items: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""


class BaseAdapter:
    key = "base"
    label = "Base"

    def __init__(self, config: dict[str, Any], mode: str = "demo") -> None:
        self.config = config or {}
        self.mode = mode
        self.endpoint = str(self.config.get("endpoint") or "").rstrip("/")
        self.token = str(self.config.get("token") or "")

    @property
    def enabled(self) -> bool:
        return bool(self.config.get("enabled"))

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def health(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "mode": self.mode,
                "enabled": self.enabled, "status": "demo", "detail": "Demo mode, no live connection"}

    def sync(self) -> AdapterResult:
        return AdapterResult(ok=True, detail="noop in demo mode")

    def http_get(self, path: str, params: dict[str, Any] | None = None) -> httpx.Response:
        return httpx.get(f"{self.endpoint}{path}", headers=self.headers, params=params, timeout=15)

    def apply(self, manifest: str, context: str | None = None) -> AdapterResult:
        return AdapterResult(ok=False, detail="apply not implemented", error="adapter is read-only")

    @staticmethod
    def kubectl(args: list[str], input_text: str | None = None,
                context: str | None = None) -> subprocess.CompletedProcess[str]:
        command = ["kubectl"] + (["--context", context] if context else []) + args
        return subprocess.run(command, input=input_text, capture_output=True,
                              text=True, timeout=20, check=True)
