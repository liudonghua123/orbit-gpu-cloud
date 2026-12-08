"""Append-only activity log shown on the overview and cluster pages."""

from __future__ import annotations

import sqlite3

from ..config import settings
from ..db import execute, now


def event(source: str, message: str, level: str = "info", actor: str | None = None) -> None:
    """Append a platform event; used by audit surfaces and the activity feed."""
    conn = sqlite3.connect(settings.db_path, timeout=10, check_same_thread=False)
    try:
        suffix = f" · by {actor}" if actor else ""
        execute(conn, "INSERT INTO events (ts,level,source,message) VALUES (?,?,?,?)",
                (now(), level, source, f"{message}{suffix}"))
    finally:
        conn.close()
