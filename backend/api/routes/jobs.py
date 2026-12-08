"""Training job endpoints: list, create, cancel, retry, delete."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ...models import JobCreate
from ...security import can_access_tenant, require
from ...services import jobs

router = APIRouter()


@router.get("/jobs")
def list_jobs(status: str | None = None, _=Depends(require("job:view"))) -> list[dict]:
    """Training jobs, optionally by status."""
    return jobs.list_jobs(status)


@router.post("/jobs")
def create_job(payload: JobCreate, _=Depends(require("job:create"))) -> dict:
    """Create a training job."""
    try:
        return jobs.create_job(payload)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@router.post("/jobs/{job_id}/{action}")
def action(job_id: str, action: str, _=Depends(require("job:operate"))) -> dict:
    """Cancel, retry or delete a job."""
    rows = jobs.list_jobs()
    target = next((row for row in rows if row["id"] == job_id), None)
    if target and not can_access_tenant(target.get("tenant_id")):
        raise HTTPException(404, "job not found")
    try:
        row = jobs.job_action(job_id, action)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    if not row:
        raise HTTPException(404, "job not found or invalid action")
    return row
