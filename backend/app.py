"""FastAPI application: routers, CORS, request identity and the static UI.

The database is created and seeded on import (``db.initialize()``) so a fresh
checkout is usable with a single ``uvicorn`` command.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from . import db
from .api.routes import (billing, clusters, environments, iam, inference, jobs,
                          resources, settings, system)
from .config import ROOT, settings as app_settings
from .security import resolve_identity

db.initialize()

app = FastAPI(title="Orbit GPU Control Plane", version="0.2.0",
              docs_url="/api/docs", redoc_url=None,
              dependencies=[Depends(resolve_identity)])

app.add_middleware(
    CORSMiddleware,
    allow_origins=app_settings.get("runtime", "cors_origins", default=["*"]),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

prefix = "/api/v1"
for router in (system.router, iam.router, resources.router, clusters.router, environments.router,
               jobs.router, inference.router, billing.router, settings.router):
    app.include_router(router, prefix=prefix)

dist = ROOT / "web" / "dist"
if dist.exists():
    app.mount("/", StaticFiles(directory=dist, html=True), name="web")
else:
    @app.get("/")
    def fallback() -> dict:
        return {"service": "Orbit GPU Control Plane", "web": "not built",
                "api": f"{prefix}/health", "docs": "/api/docs"}
