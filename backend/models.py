"""Pydantic request models shared by the REST layer."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class EnvironmentCreate(BaseModel):
    name: str
    kind: str = Field(default="dev", pattern="^(dev|training|finetune|inference)$")
    project: str = "p-001"
    cluster: str | None = None
    gpu_type: str = "NVIDIA A100 80GB"
    gpu_count: int = Field(default=1, ge=0, le=64)
    gpu_memory_mb: int = Field(default=0, ge=0)
    profile: str | None = None
    image: str | None = None
    command: str | None = None
    advanced: dict[str, Any] = Field(default_factory=dict)


class JobCreate(BaseModel):
    name: str
    kind: str = "training"
    project: str = "p-001"
    cluster: str | None = None
    queue: str | None = None
    gpu_type: str = "NVIDIA A100 80GB"
    gpu_count: int = 2
    profile: str | None = None
    framework: str = "PyTorch"
    script: str | None = None
    advanced: dict[str, Any] = Field(default_factory=dict)


class ServiceCreate(BaseModel):
    name: str
    model: str
    engine: str = "vLLM"
    project: str = "p-001"
    cluster: str | None = None
    gpu_type: str = "NVIDIA L4"
    replicas: int = 1
    profile: str | None = None
    advanced: dict[str, Any] = Field(default_factory=dict)


class ClusterCreate(BaseModel):
    name: str
    code: str | None = None
    provider: str = "on-premise"
    region: str = "default"
    endpoint: str = ""
    version: str | None = None
    kubeconfig: str | None = None
    kubeconfig_path: str | None = None
    role: str = Field(default="workload", pattern="^(management|workload)$")
    labels: dict[str, str] = Field(default_factory=dict)
    control_plane: dict[str, Any] = Field(default_factory=dict)
    is_default: bool = False
    notes: str | None = None


class ClusterUpdate(BaseModel):
    name: str | None = None
    provider: str | None = None
    region: str | None = None
    endpoint: str | None = None
    version: str | None = None
    kubeconfig: str | None = None
    kubeconfig_path: str | None = None
    role: str | None = None
    labels: dict[str, str] | None = None
    control_plane: dict[str, Any] | None = None
    is_default: bool | None = None
    notes: str | None = None
    status: str | None = None


class NodeRegister(BaseModel):
    name: str
    ip: str | None = None
    role: str = Field(default="worker", pattern="^(worker|control-plane)$")
    zone: str | None = None
    cpu: int = 64
    memory_gb: int = 256
    gpu_vendor: str = "NVIDIA"
    gpu_model: str = "A100 80GB"
    gpu_count: int = Field(default=1, ge=0, le=16)


class PriceUpdate(BaseModel):
    unit_price: float


class SettingsPatch(BaseModel):
    patch: dict[str, Any] = Field(default_factory=dict)


class ActionResult(BaseModel):
    ok: bool = True
    message: str = ""
    data: dict[str, Any] | None = None


class LoginRequest(BaseModel):
    username: str
    password: str


class UserCreate(BaseModel):
    username: str
    display_name: str | None = None
    email: str | None = None
    password: str | None = None
    role: str = Field(default="developer", pattern="^(platform_admin|tenant_admin|developer|viewer)$")
    tenant_id: str | None = None
    status: str = "active"


class UserUpdate(BaseModel):
    display_name: str | None = None
    email: str | None = None
    password: str | None = None
    role: str | None = None
    tenant_id: str | None = None
    status: str | None = None


class RoleUpdate(BaseModel):
    permissions: list[str] = Field(default_factory=list)


class TenantCreate(BaseModel):
    name: str
    code: str
    id: str | None = None
    owner_id: str | None = None
    plan_id: str | None = None
    description: str | None = None
    status: str = "active"


class PlanCreate(BaseModel):
    name: str
    code: str
    description: str | None = None
    monthly_hours: float = 0
    price: float = 0
    currency: str = "CNY"
    features: list[str] = Field(default_factory=list)
    status: str = "active"


class SubscriptionCreate(BaseModel):
    tenant_id: str
    plan_id: str
    auto_renew: bool = True


class AllocationCreate(BaseModel):
    owner_type: str = Field(default="user", pattern="^(user|tenant)$")
    owner_id: str
    hours: float = Field(gt=0)
    tenant_id: str | None = None
    note: str | None = None


class ChargeCreate(BaseModel):
    tenant_id: str
    user_id: str | None = None
    gpu_type: str
    gpu_count: int = 1
    hours: float
    kind: str = "environment"
    detail: dict[str, Any] = Field(default_factory=dict)
