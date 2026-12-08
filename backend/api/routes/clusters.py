"""Cluster endpoints: registry, probes, nodes, component matrix, placement and bundles."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from ...models import ClusterCreate, ClusterUpdate, NodeRegister
from ...security import require
from ...services import clusters

router = APIRouter()


@router.get("/clusters")
def list_clusters(_=Depends(require("cluster:view"))) -> list[dict]:
    """Registered clusters with inventory."""
    return clusters.list_clusters()


@router.get("/clusters/summary")
def summary(_=Depends(require("cluster:view"))) -> dict:
    """Fleet totals across clusters."""
    return clusters.summary()


@router.get("/clusters/placement")
def placement(gpu_type: str = Query(default="NVIDIA A100 80GB"), gpu_count: int = Query(default=1, ge=1),
               cluster: str | None = Query(default=None), profile: str | None = Query(default=None),
               _=Depends(require("cluster:view"))) -> dict:
    """Placement preview for a workload, optionally on a slice profile."""
    try:
        return clusters.placement(gpu_type, gpu_count, cluster, profile or None)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@router.get("/clusters/control-plane/manifest")
def control_plane(_=Depends(require("cluster:manage"))) -> dict:
    """Control-plane deployment bundle."""
    return clusters.control_plane_bundle()


@router.post("/clusters")
def create_cluster(payload: ClusterCreate, _=Depends(require("cluster:manage"))) -> dict:
    """Register a cluster."""
    try:
        return clusters.create_cluster(payload.model_dump())
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@router.get("/clusters/{cluster_id}")
def get_cluster(cluster_id: str, _=Depends(require("cluster:view"))) -> dict:
    """One cluster."""
    item = clusters.get_cluster(cluster_id)
    if not item:
        raise HTTPException(404, "cluster not found")
    return item


@router.patch("/clusters/{cluster_id}")
def update_cluster(cluster_id: str, payload: ClusterUpdate, _=Depends(require("cluster:manage"))) -> dict:
    """Patch a cluster."""
    try:
        return clusters.update_cluster(cluster_id, payload.model_dump(exclude_none=True))
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@router.delete("/clusters/{cluster_id}")
def delete_cluster(cluster_id: str, _=Depends(require("cluster:manage"))) -> dict:
    """Delete a cluster and its nodes."""
    try:
        return {"deleted": clusters.delete_cluster(cluster_id)}
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@router.post("/clusters/{cluster_id}/probe")
def probe(cluster_id: str, _=Depends(require("cluster:manage"))) -> dict:
    """Probe a cluster and record status and latency."""
    try:
        return clusters.probe(cluster_id)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.post("/clusters/{cluster_id}/sync")
def sync(cluster_id: str, _=Depends(require("cluster:manage"))) -> dict:
    """Sync nodes and GPU inventory from a cluster."""
    try:
        return clusters.sync(cluster_id)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/clusters/{cluster_id}/nodes")
def nodes(cluster_id: str, _=Depends(require("cluster:view"))) -> list[dict]:
    """Nodes of a cluster."""
    try:
        return clusters.list_nodes(cluster_id)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.post("/clusters/{cluster_id}/nodes")
def register_node(cluster_id: str, payload: NodeRegister, _=Depends(require("node:manage"))) -> dict:
    """Register a node manually."""
    try:
        return clusters.register_node(cluster_id, payload.model_dump())
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@router.post("/clusters/{cluster_id}/nodes/{node_id}/{action}")
def node_action(cluster_id: str, node_id: str, action: str, _=Depends(require("node:manage"))) -> dict:
    """Cordon, uncordon or drain a node."""
    try:
        return clusters.node_action(cluster_id, node_id, action)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@router.get("/clusters/{cluster_id}/components")
def components(cluster_id: str, _=Depends(require("cluster:view"))) -> list[dict]:
    """Component matrix of a cluster."""
    try:
        return clusters.components(cluster_id)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.post("/clusters/{cluster_id}/components/{key}/{action}")
def component_action(cluster_id: str, key: str, action: str, _=Depends(require("cluster:manage"))) -> dict:
    """Install, reinstall or uninstall a component."""
    if action not in ("install", "uninstall"):
        raise HTTPException(400, "invalid component action")
    try:
        return clusters.component_action(cluster_id, key, action)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@router.get("/clusters/{cluster_id}/join-command")
def join_command(cluster_id: str, _=Depends(require("cluster:manage"))) -> dict:
    """Join command for a new node."""
    try:
        return clusters.join_command(cluster_id)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/clusters/{cluster_id}/bundle")
def bundle(cluster_id: str, _=Depends(require("cluster:manage"))) -> dict:
    """Agent deployment bundle."""
    try:
        return clusters.cluster_bundle(cluster_id)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error
