# Orbit GPU Cloud

**English** · [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/license-MIT-2f6feb.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/API-FastAPI-009688.svg)](backend/api)
[![React 18](https://img.shields.io/badge/UI-React%2018-61dafb.svg)](web/src)
[![Kustomize](https://img.shields.io/badge/deploy-Kustomize-326ce5.svg)](deploy)

An open-source control plane for **multi-vendor GPU fleets**: register clusters, slice
cards (MIG / vGPU / vNPU / SR-IOV), create development, training, fine-tuning and
inference workloads, and bill every hour against a per-tenant capacity budget.

The implementation follows one component stack — **HAMi** for device sharing,
**Kueue / Volcano** for queueing and gang scheduling, **Kubeflow** for notebooks and
training operators, **GPUStack** for inference serving, **OpenCost + Prometheus** for
cost reconciliation — but wraps it in one opinionated API, one capacity ledger and one
UI, so operators do not have to stitch five dashboards together.

It runs in two modes. **Demo** mode seeds a realistic fleet (3 clusters, 9 nodes,
90 cards) into SQLite and never touches a real cluster, so you can click through the
whole product in a minute. **Live** mode points adapters at real clusters over
`kubectl` and HTTP; manifests are then rendered and applied to the selected cluster.

![Overview](docs/screenshots/01-overview.png)

---

## Table of contents

- [Why another GPU platform](#why-another-gpu-platform)
- [Features](#features)
- [Screenshots](#screenshots)
- [GPU slicing](#gpu-slicing)
- [Architecture](#architecture)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Multi-cluster Kubernetes deployment](#multi-cluster-kubernetes-deployment)
- [Identity, tenants and card-hour budgets](#identity-tenants-and-card-hour-budgets)
- [API tour](#api-tour)
- [Testing](#testing)
- [Contributing](#contributing)
- [License](#license)

## Why another GPU platform

| Problem | What Orbit does instead |
| --- | --- |
| Every vendor exposes a different device-plugin resource name | 24 slice profiles across 10 GPU models resolve to the right Kubernetes resources — `nvidia.com/mig-1g.10gb`, HAMi `gpumem`/`gpucores`, `huawei.com/Ascend910B3` + memory/cores, `hygon.com/dcu*`, `cambricon.com/vmlu`, `metax-tech.com/*`, `mthreads.com/vgpu*` |
| Capacity is counted in whole cards, so a 1/7 MIG slice costs a full card | The ledger is measured in **card equivalents**; a MIG 1g slice is charged `0.1429` on allocation and refunded exactly `0.1429` on release |
| Billing and scheduling disagree | The same fraction drives placement (`need = count × fraction`), billing (`price × count × hours × weight × fraction`) and the UI matrix |
| Quotas are a spreadsheet | Platform admin → tenant wallet → tenant admin → member wallet, every movement an immutable ledger row, overdraft rejected |
| Multi-cluster means five kubeconfigs and five terminals | Cluster registry with probes, node join/cordon/drain, a 9-chart component matrix, join commands, agent bundles and placement preview |
| Onboarding needs a ticket | Self-service environment creation with convention-over-configuration defaults and an advanced JSON escape hatch |

## Features

| Area | Capability |
| --- | --- |
| **Overview** | Fleet health, GPU utilisation trend, cards allocated vs total, today's spend, vendor capacity, integration health, quota per project |
| **Resources** | 10 GPU models (NVIDIA / AMD / Ascend / Hygon / Cambricon / MetaX / Moore Threads), node inventory, **GPU slicing matrix** per model, allocation ratio, cluster filter |
| **Clusters** | Register / probe / sync any K8s cluster, node join · cordon · drain, 9-component install matrix with Helm plans, join command, agent bundle, placement preview |
| **Environments** | Dev / training / fine-tuning / inference; quick form plus advanced overrides; start · stop · delete; live manifest preview |
| **Jobs** | Queues, gang scheduling, progress, framework, retry · cancel · delete; Volcano `Job` manifest |
| **Inference** | Multi-engine (vLLM / SGLang / MindIE…), OpenAI-compatible endpoint, QPS and token metrics, scale up · down · delete |
| **Tenants** | CRUD, members, subscription plan, quota and balance, card-hour budget handed down by the platform |
| **Access control** | RBAC (`platform_admin` / `tenant_admin` / `developer` / `viewer`), role matrix, users and memberships, navigation *and* API filtered by permission |
| **Billing** | Price per card model × card-hours, standard-card weight, daily bills, editable price rules, token and OpenCost reconciliation |
| **Card-hour budgets** | Tenant wallet → tenant admin re-allocation → member wallet; plan subscriptions auto top-up; immutable ledger plus bills |
| **Settings** | Site name, language, theme, nav position, run mode, integration status, advanced config editor |
| **UX** | English and Chinese (English default), system / light / dark theme, left or top navigation, responsive down to 390 px, inline SVG icons only (no emoji) |

## Screenshots

| GPU slicing matrix | Cluster fleet and placement |
| --- | --- |
| ![GPU slicing](docs/screenshots/03-gpu-slicing.png) | ![Clusters](docs/screenshots/04-clusters.png) |

| Component matrix per cluster | Environments |
| --- | --- |
| ![Components](docs/screenshots/05-cluster-components.png) | ![Environments](docs/screenshots/06-environments.png) |

| Training jobs | Inference services |
| --- | --- |
| ![Jobs](docs/screenshots/07-jobs.png) | ![Inference](docs/screenshots/08-inference.png) |

| Billing and ledger | Tenants and plans |
| --- | --- |
| ![Billing](docs/screenshots/09-billing.png) | ![Tenants](docs/screenshots/10-tenants.png) |

| Resources | Chinese UI |
| --- | --- |
| ![Resources](docs/screenshots/02-resources.png) | ![Chinese](docs/screenshots/11-zh-overview.png) |

Mobile layout (390 px):

<img src="docs/screenshots/12-mobile.png" alt="Mobile layout" width="320">

All screenshots are generated from a freshly seeded database, never hand-edited:

```bash
make screenshots   # rebuilds docs/screenshots/*.png from a seeded database
```

## GPU slicing

Slicing is a first-class concept, not a label: it flows through the catalogue, the
capacity ledger, placement, manifests, billing and the UI.

### The catalogue

`backend/services/slicing.py` holds 24 profiles over 10 GPU models. Kinds:

| Kind | Isolation | Example profile | Kubernetes resources |
| --- | --- | --- | --- |
| `mig` | Hardware partition (NVIDIA MIG) | `mig-1g.10gb` (1/7, 10 GB) | `nvidia.com/mig-1g.10gb: 1` |
| `vgpu` | Time-slicing with a memory and core cap (HAMi) | `vgpu-1-4` (1/4) | `nvidia.com/gpumem: 6144`, `nvidia.com/gpucores: 25` |
| `vnpu` | Vendor virtual NPU (Ascend) | `vnpu-1-4` (1/4) | `huawei.com/Ascend910B3: 1`, `huawei.com/Ascend910-memory: 16384`, `huawei.com/Ascend910-cores: 25` |
| `sriov` | SR-IOV virtual function (AMD) | `vf-1-4` (1/4, 48 GB) | `amd.com/gpu: 1` |

Representative rows (`fraction` is the cost in card equivalents):

| GPU model | Key | Slice | Fraction | Memory | Per card | Enforced by |
| --- | --- | --- | --- | --- | --- | --- |
| NVIDIA A100 80GB | `mig-1g.10gb` | MIG 1g.10gb | 0.1429 | 10240 MB | 7 | `nvidia/mig` |
| NVIDIA A100 80GB | `mig-3g.40gb` | MIG 3g.40gb | 0.4286 | 40960 MB | 2 | `nvidia/mig` |
| NVIDIA H100 80GB | `mig-2g.20gb` | MIG 2g.20gb | 0.2857 | 20480 MB | 3 | `nvidia/mig` |
| NVIDIA L4 | `vgpu-1-4` | vGPU 1/4 | 0.2500 | 6144 MB | 4 | `hami` |
| NVIDIA L40S | `vgpu-1-2` | vGPU 1/2 | 0.5000 | 24576 MB | 2 | `hami` |
| AMD MI300X | `vf-1-8` | VF 1/8 | 0.1250 | 24576 MB | 8 | `amd.com/gpu` |
| Ascend 910B | `vnpu-1-2` | vNPU 1/2 | 0.5000 | 32768 MB | 2 | `hami-ascend` |
| Hygon DCU | `vgpu-1-4` | vGPU 1/4 | 0.2500 | 16384 MB | 4 | `device-plugin` |
| Cambricon MLU590 | `vgpu-1-4` | vMLU 1/4 | 0.2500 | 8192 MB | 4 | `device-plugin` |
| MetaX C500 | `vgpu-1-2` | vGPU 1/2 | 0.5000 | 32768 MB | 2 | `device-plugin` |
| Moore Threads S4000 | `vgpu-1-4` | vGPU 1/4 | 0.2500 | 8192 MB | 4 | `device-plugin` |

Discover the full catalogue at runtime:

```bash
curl http://127.0.0.1:8600/api/v1/gpu/profiles   # models + profiles + resources
curl http://127.0.0.1:8600/api/v1/gpu/slices     # live in-use / available per profile
```

### What a sliced manifest looks like

Requesting `4 × MIG 1g.10gb` on an A100 renders a Notebook whose resource **is** the
slice resource, with the slice documented in annotations and in a header comment so
`kubectl apply` is auditable:

```yaml
# cluster: prod (https://k8s-prod.orbit.local:6443)
# gpu: NVIDIA A100 80GB · MIG 1g.10gb (10240 MB, 14% of a card)
apiVersion: kubeflow.org/v1
kind: Notebook
metadata:
  annotations:
    orbit.dev/gpu-slice: MIG 1g.10gb
    orbit.dev/gpu-slice-runtime: nvidia/mig
    orbit.dev/gpu-slice-fraction: '0.1429'
    orbit.dev/gpu-slice-memory: '10240'
    orbit.dev/gpu-profile: mig-1g.10gb
spec:
  template:
    spec:
      containers:
        - name: notebook
          resources:
            requests: { nvidia.com/mig-1g.10gb: 1 }
            limits:   { nvidia.com/mig-1g.10gb: 1 }
```

A HAMi time-sliced vGPU on an L4 instead emits `nvidia.com/gpumem: 6144` and
`nvidia.com/gpucores: 25`; an Ascend vNPU emits the `huawei.com/Ascend910*` triple.

### Capacity, placement and billing use the same number

- **Ledger** — capacity is a float in card equivalents. Allocating `n × fraction`
  charges exactly that; releasing refunds the identical amount (`EPSILON = 1e-6`,
  stored with 4 decimals). The ledger is *derived* state: `reconcile_allocations()`
  rebuilds `resources.allocated` from live workloads on start-up, so a seeded or
  crashed database cannot drift.
- **Placement** — `need = count × fraction`, `fit = floor(free / fraction)`; clusters
  are scored by remaining free capacity, with a bonus for the default cluster and a
  penalty for degraded ones.
- **Billing** —
  `amount = unit_price × gpu_count × hours × card_weight × slice_fraction`.
  Four MIG 1g slices for an hour cost `4/7` of a card-hour, verified by
  `OK   4 MIG slices charged 0.5714 cards and render nvidia.com/mig-1g.10gb`.

Adding a profile is a one-line change to `CATALOG`; see
[CONTRIBUTING.md](CONTRIBUTING.md#adding-a-gpu-slice-profile).

## Architecture

```text
web/                          React admin UI
  pages/                      Overview · Resources · Clusters · Environments · Jobs
                              · Inference · Tenants · Access · Billing · Settings
  components/                 Layout (nav position), animated SVG background
  ui.jsx / icons.jsx          hand-drawn SVG icon set and primitives — no emoji
  i18n.jsx                    en / zh dictionaries with phrase fallback
backend/
  api/routes/                 REST layer: validation + routing only (no SQL)
  services/                   Business layer: clusters, cluster, workspace, jobs,
                              billing, slicing, monitoring, settings
  adapters/                   All external I/O: HAMi, Kueue, Volcano, Kubeflow,
                              GPUStack, OpenCost, Prometheus
  security.py                 Roles, permissions, tenant scoping
  models.py                   Pydantic domain models
  db.py / config.py           Schema, migrations, seeds, layered settings
config/
  platform.simple.yaml        The only file you normally edit
  platform.advanced.yaml(.example)   Expert knobs, expanded on demand
deploy/
  control-plane/              Kustomize base + production overlay
  cluster-agent/              Read-only per-cluster reporter (RBAC / secret / CronJob)
  components/                 HAMi, Kueue, Volcano, Kubeflow, GPUStack, OpenCost,
                              Prometheus, cert-manager, ingress
scripts/                      bootstrap · dev · start · smoke_test · check_deploy
                       capture_screenshots · ui_iterate (headless browser)
```

**Layering rules**

- Routes never contain business logic and never touch SQL; services never shell out —
  external calls go through `adapters/`, which return a *degraded* status instead of
  raising when a cluster is unreachable.
- Capacity and money are numbers, never strings. Any write that reserves capacity must
  release it symmetrically on failure, stop, cancel or delete — and must
  `conn.rollback()` first, otherwise the open write transaction deadlocks the
  compensating release on SQLite's single writer.
- Schema changes ship with a `COLUMN_MIGRATIONS` entry, so existing databases upgrade
  in place.
- Every user-visible string has an `en` and a `zh` entry.

## Quick start

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js 18+, npm.
`kubectl` is only needed for live mode.

```bash
make bootstrap   # uv sync + npm install (first run only)
make dev         # API on :8600 with reload, Vite on :5173
```

Or build the UI and serve everything from one port:

```bash
make start       # http://127.0.0.1:8600
```

| Entry point | URL |
| --- | --- |
| Web UI (dev) | <http://127.0.0.1:5173> |
| Web UI (single port) | <http://127.0.0.1:8600> |
| OpenAPI docs | <http://127.0.0.1:8600/api/docs> |
| Health check | <http://127.0.0.1:8600/api/v1/health> |

The database is created and seeded on first start at `data/orbit.db`.
`make clean` removes it (and the UI build) so the next start re-seeds.

## Configuration

Only `config/platform.simple.yaml` matters day to day: mode, site name, language,
theme, nav position, database path, namespace/queue prefixes, default images and the
price per card model.

Expert settings live in `config/platform.advanced.yaml` (copy the `.example`), or edit
them live in **Settings → Advanced config**:

- CPU / memory defaults, storage class and size, idle timeout, ingress class
- adapter endpoints and tokens per integration, `dry_run`, `allow_mutations`
- feature switches: `gpu_partitioning`, `token_billing`, `idle_reclaim`,
  `manifest_preview`, `advanced_config_editor`
- security: `auth_required`, `read_only_demo`, CORS origins

Precedence is **built-in defaults < simple.yaml < advanced.yaml < environment
variables**:

| Variable | Effect |
| --- | --- |
| `GPU_ORBIT_MODE` | `demo` or `live` |
| `GPU_ORBIT_HOST` / `GPU_ORBIT_PORT` | Bind address and port |
| `GPU_ORBIT_DB` | SQLite path |
| `GPU_ORBIT_LANG` | Default UI language |

Convention over configuration applies to everything that is not set:

| Field | Default convention |
| --- | --- |
| Notebook / training / fine-tune image | `registry.local/ai/notebook:latest`, `trainer:latest`, `llama-factory:latest` |
| Namespace / queue | `gpu-{project}` / `team-{project}` |
| Inference engine | vLLM, or MindIE for Ascend |
| Billing unit | `gpu_hour × card price × card weight × slice fraction` |

## Multi-cluster Kubernetes deployment

One control plane, many GPU clusters. The control plane owns registration, capacity,
quota and billing; device plugins, schedulers and inference engines run in each
cluster on every node.

```bash
# Control plane — single active API + PVC + Ingress in the production overlay
kubectl -n orbit-system create secret generic orbit-secret \
  --from-literal=secret="$(openssl rand -hex 32)"
kubectl apply -k deploy/control-plane/overlays/production

# Nine charts per GPU cluster (supports --only / --dry-run)
deploy/components/install.sh --context prod

# Optional read-only agent: reports nodes and GPU inventory every minute
kubectl apply -k deploy/cluster-agent

# Validate the deployment assets without kubectl
uv run python scripts/check_deploy.py --api http://127.0.0.1:8600
```

The same operations are available in the UI under **Clusters**: register, probe,
sync nodes, install components, copy the join command, download the agent bundle and
run a placement preview.

Topology, node labels, join flow, security posture and troubleshooting live in
**[deploy/README.en.md](deploy/README.en.md)**.

> SQLite is single-writer, so the base layer is one API replica with `Recreate` and a
> RWO volume; the production overlay only adds Ingress/TLS. Horizontal API scaling
> requires pointing `database.path` at an external SQL database first.

## Identity, tenants and card-hour budgets

Demo mode ships with switchable accounts (avatar, top right). The API identifies the
caller by `X-User-Id` — fine for a demo, replace with JWT/OIDC in production.

| Account | Role | Scope |
| --- | --- | --- |
| `admin` | `platform_admin` | Everything; tenants, plans, prices, grants |
| `alice` / `bob` / `frank` | `tenant_admin` | One tenant; may fund own members only |
| `carol` / `erin` | `developer` | Own wallets, environments, jobs, services |
| `dave` | `viewer` | Read-only |

**Budget chain**: platform admin → tenant wallet (`platform_grant` / plan
`subscription_grant`) → tenant admin → member wallet (`tenant_allocation`) → charged on
stop or cancel (`consumption`). Every movement appends an immutable ledger row, and an
allocation that would overdraw is rejected instead of silently going negative.

Roles and permissions are defined in `backend/security.py` and enforced with
`Depends(require("..."))`; data scope is narrowed in the service layer by
`scoped_tenants()` / `visible_user_ids()`, so hiding a menu item is never the only
protection.

## API tour

```bash
# Dashboard
curl http://127.0.0.1:8600/api/v1/dashboard

# Create a development environment on a MIG 1g.10gb slice
curl -X POST http://127.0.0.1:8600/api/v1/environments \
  -H 'Content-Type: application/json' \
  -d '{"name":"qwen-dev","kind":"dev","project":"p-001",
       "gpu_type":"NVIDIA A100 80GB","gpu_count":1,"profile":"mig-1g.10gb"}'

# Inspect the generated Kubernetes manifest
curl http://127.0.0.1:8600/api/v1/environments/env-001/manifest

# Cordon a node / drain it
curl -X POST -H 'X-User-Id: admin' \
  http://127.0.0.1:8600/api/v1/clusters/c-001/nodes/node-3/cordon

# Placement preview for 8 vGPU 1/4 slices
curl -H 'X-User-Id: admin' \
  'http://127.0.0.1:8600/api/v1/clusters/placement?gpu_type=NVIDIA%20L4&gpu_count=8&profile=vgpu-1-4'

# Platform admin grants 500 card-hours to a tenant
curl -X POST http://127.0.0.1:8600/api/v1/billing/allocate \
  -H 'Content-Type: application/json' -H 'X-User-Id: admin' \
  -d '{"owner_type":"tenant","owner_id":"t-002","hours":500,"note":"Q1 budget"}'

# Tenant admin splits 50 of them to a member
curl -X POST http://127.0.0.1:8600/api/v1/billing/allocate \
  -H 'Content-Type: application/json' -H 'X-User-Id: bob' \
  -d '{"owner_type":"user","owner_id":"carol","hours":50}'

# Subscribe a tenant to a plan (auto top-up by month)
curl -X POST http://127.0.0.1:8600/api/v1/subscriptions \
  -H 'Content-Type: application/json' \
  -d '{"tenant_id":"t-002","plan_id":"plan-pro"}'
```

## Testing

| Command | What it proves | Checks |
| --- | --- | --- |
| `make smoke` | API, RBAC denials, budget chain, slicing ledger, manifests, multi-cluster lifecycle, agent bundle credentials | 52 |
| `make ui-test` | Seven headless-browser phases: navigation, resources, billing, permissions, jobs/services, cluster ops, slicing | 112 |
| `make deploy-check` | Kustomize references, no example secrets applied, single-writer config, live-mode manifest parity, install.sh ↔ values | 16 |

```bash
make smoke          # server must be running (make dev / make start)
make ui-test        # screenshots of each phase in outputs/ui/
make deploy-check   # no kubectl required
node web/ui_iterate.mjs 3   # a single phase
```

All three are expected to be green before a pull request; the exact assertions are
listed in [CONTRIBUTING.md](CONTRIBUTING.md#testing-before-you-push).

## Contributing

Issues and pull requests are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md)
(also available in [简体中文](CONTRIBUTING.zh-CN.md)) — it covers the local workflow,
the layering rules the tests enforce, the recipe for a new GPU slice profile, how to
add an adapter, and the PR checklist.

## License

Released under the [MIT License](LICENSE) © 2026 Orbit GPU Cloud contributors.

## Status

This is a runnable, extensible **control-plane skeleton**. Demo mode is complete and
fully interactive; live mode ships the adapter interfaces, manifest rendering and the
apply path. Production readiness still needs OIDC/LDAP authentication, approval
workflows, payment reconciliation, external SQL with a horizontally scaled API, and a
fully signed image supply chain for every vendor component. Each layer is replaceable
in isolation, which is the point.
