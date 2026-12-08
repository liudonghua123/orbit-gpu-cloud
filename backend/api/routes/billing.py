"""Billing endpoints: summary, bills, prices, wallets, ledger, plans, subscriptions, invoices."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from ...models import (AllocationCreate, ChargeCreate, PlanCreate, PriceUpdate,
                       SubscriptionCreate)
from ...security import identity, require
from ...services import billing

router = APIRouter()


@router.get("/billing/summary")
def summary(_=Depends(require("billing:view"))) -> dict:
    """Billing KPIs."""
    return billing.summary()


@router.get("/billing/bills")
def bills(limit: int = Query(default=100, le=1000), _=Depends(require("billing:view"))) -> list[dict]:
    """Recent bills."""
    return billing.list_bills(limit)


@router.get("/billing/prices")
def prices(_=Depends(require("billing:view"))) -> list[dict]:
    """Price and weight per GPU model."""
    return billing.price_rules()


@router.put("/billing/prices/{gpu_type:path}")
def update_price(gpu_type: str, payload: PriceUpdate, weight: float | None = None,
                 _=Depends(require("billing:price"))) -> dict:
    """Change the price of a GPU model."""
    return billing.update_price(gpu_type, payload.unit_price, weight)


@router.get("/billing/estimate")
def estimate(gpu_type: str, gpu_count: int = 1, hours: float = 1.0,
             _=Depends(require("billing:view"))) -> dict:
    """Cost estimate for a workload."""
    return billing.estimate(gpu_type, gpu_count, hours)


@router.get("/billing/wallets")
def wallets(tenant_id: str | None = None, _=Depends(require("billing:view"))) -> list[dict]:
    """Wallets with balances."""
    return billing.wallets(tenant_id)


@router.get("/billing/ledger")
def ledger(limit: int = Query(default=200, le=1000), tenant_id: str | None = None,
           _=Depends(require("billing:view"))) -> list[dict]:
    """Card-hour movements."""
    return billing.ledger(limit, tenant_id)


@router.post("/billing/allocate")
def allocate(payload: AllocationCreate, actor=Depends(require("quota:allocate"))) -> dict:
    """Move card-hours between wallets."""
    if actor.get("global_role") != "platform_admin":
        payload.tenant_id = actor.get("home_tenant")
        if payload.owner_type == "tenant":
            raise HTTPException(status_code=403, detail="Tenant admins can only allocate to users")
    try:
        return billing.allocate(payload.model_dump(), actor)
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/billing/usage")
def usage(_=Depends(require("billing:view"))) -> list[dict]:
    """Card-hours consumed per tenant and model."""
    return billing.usage_report()


@router.get("/billing/invoices")
def invoices(_=Depends(require("billing:view"))) -> list[dict]:
    """Invoices per billing period."""
    return billing.invoices()


@router.post("/billing/invoices/generate")
def generate_invoice(period: str, _=Depends(require("billing:manage"))) -> list[dict]:
    """Aggregate a period into invoices."""
    return billing.generate_invoice(period)


@router.post("/billing/charge")
def charge(payload: ChargeCreate, actor=Depends(require("billing:manage"))) -> dict:
    """Charge a workload directly (used by the adapters and tests)."""
    record = payload.model_dump()
    record.update({"user_id": payload.user_id or actor.get("id"), "owner": payload.user_id or actor.get("id"),
                   "start": record.get("start") or None, "end": None})
    return billing.consume(record)


@router.get("/plans")
def plans(_=Depends(require("billing:view"))) -> list[dict]:
    """Subscription plans."""
    return billing.plans()


@router.post("/plans")
def create_plan(payload: PlanCreate, _=Depends(require("plan:manage"))) -> dict:
    """Create a plan."""
    try:
        return billing.create_plan(payload.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.put("/plans/{plan_id}")
def update_plan(plan_id: str, payload: dict, _=Depends(require("plan:manage"))) -> dict:
    """Patch a plan."""
    try:
        return billing.update_plan(plan_id, payload)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.delete("/plans/{plan_id}")
def delete_plan(plan_id: str, _=Depends(require("plan:manage"))) -> dict:
    """Delete a plan."""
    return {"ok": billing.delete_plan(plan_id)}


@router.get("/subscriptions")
def subscriptions(_=Depends(require("billing:view"))) -> list[dict]:
    """Active subscriptions."""
    return billing.subscriptions()


@router.post("/subscriptions")
def subscribe(payload: SubscriptionCreate, actor=Depends(require("billing:manage"))) -> dict:
    """Subscribe a tenant to a plan."""
    try:
        return billing.subscribe(payload.model_dump(), actor)
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.delete("/subscriptions/{sub_id}")
def cancel_subscription(sub_id: str, _=Depends(require("billing:manage"))) -> dict:
    """Cancel a subscription."""
    return {"ok": billing.cancel_subscription(sub_id)}
