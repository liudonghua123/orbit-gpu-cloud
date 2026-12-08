"""Resource inventory endpoints: models, nodes, summary."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ...security import require
from ...services import cluster
from ...services.cluster import list_nodes, overview

router = APIRouter()


@router.get("/resources")
def resources(vendor: str | None = Query(default=None), cluster_code: str | None = Query(default=None, alias="cluster"),
              _=Depends(require("resource:view"))) -> list[dict]:
    """GPU models with totals, optionally filtered by vendor or cluster."""
    return cluster.list_resources(vendor, cluster_code)


@router.get("/resources/summary")
def summary(_=Depends(require("resource:view"))) -> dict:
    """Fleet summary for the resources page."""
    return overview()


@router.get("/nodes")
def nodes(cluster: str | None = Query(default=None), _=Depends(require("resource:view"))) -> list[dict]:
    """Nodes, optionally for one cluster."""
    return list_nodes(cluster)
