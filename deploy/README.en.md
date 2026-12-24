# Multi-node Kubernetes deployment and management

**English** · [简体中文](README.md)

Orbit uses a **single control plane + many GPU clusters** topology. The control plane
only owns registration, scheduling decisions, quota and billing; device plugins,
schedulers and inference services run on every node of every GPU cluster.

```text
                       ┌──────────────────────────────┐
   kubectl / browser → │  Management cluster          │
                       │  orbit-control-plane (API+UI)│
                       │  SQLite PVC / external SQL   │
                       └──────────────┬───────────────┘
                                      │ register + sync (kubeconfig / agent)
                 ┌────────────────────┼────────────────────┐
                 │                    │                    │
        ┌────────▼────────┐  ┌────────▼────────┐  ┌────────▼────────┐
        │ prod (on-prem)  │  │ edge (ACK)      │  │ lab (k3s)       │
        │ 4 nodes · 74 GPU│  │ 2 nodes · 10 GPU│  │ 3 nodes · 10 GPU│
        │ HAMi+Kueue+     │  │ HAMi+Kueue+     │  │ HAMi+Volcano    │
        │ Volcano+Kubeflow│  │ GPUStack        │  │ Prometheus      │
        └─────────────────┘  └─────────────────┘  └─────────────────┘
             every node: kubelet + HAMi device-plugin DaemonSet + node-exporter
```

## Prerequisites

| Item | Requirement |
| --- | --- |
| Kubernetes | 1.28+, control plane and workers time-synchronised |
| Container runtime | containerd 1.7+ with NVIDIA / Ascend / DCU runtime hooks configured |
| GPU driver | NVIDIA driver + DCGM exporter; Ascend / Hygon / Cambricon per vendor docs |
| Client | `kubectl` 1.28+, `helm` 3.14+, `kustomize` (built into kubectl) |
| Registry | Able to push `registry.local/orbit/control-plane:0.3.0` and `agent:0.3.0` |
| Storage | A `ReadWriteOnce` StorageClass for the control-plane database |
| Network | Control plane can reach every cluster's API server; pod-to-pod across clusters is not required |

Label nodes so scheduling and billing attribution stay honest:

```bash
kubectl label node gpu-node-01 orbit.dev/cluster=prod topology.kubernetes.io/zone=zone-a
kubectl label node gpu-node-01 accelerator=nvidia,nvidia.com/gpu.product=A100
```

## 1. Deploy the control plane (management cluster)

```bash
# Build and push the image (first time)
docker build -t registry.local/orbit/control-plane:0.3.0 .
docker push registry.local/orbit/control-plane:0.3.0

# Namespace and signing secret
kubectl create namespace orbit-system --dry-run=client -o yaml | kubectl apply -f -
kubectl -n orbit-system create secret generic orbit-secret \
  --from-literal=secret="$(openssl rand -hex 32)"

# Production overlay: single active API + PVC + Ingress
kubectl apply -k deploy/control-plane/overlays/production
kubectl -n orbit-system rollout status deploy/orbit-control-plane

# Local debugging: port-forward first
kubectl -n orbit-system port-forward svc/orbit-control-plane 8600:80
```

`deploy/control-plane/base` makes no environment assumptions: **1 API replica +
`Recreate` + RWO PVC**; `overlays/production` only adds Ingress and TLS.

> **Why single-active**: built-in storage is SQLite, which is single-writer. GPU
> agents, device plugins and schedulers are still spread across all nodes. To scale
> the API horizontally, first point `database.path` at an external SQL database (the
> config layer already allows it), then raise replicas to 2+ and switch to
> `RollingUpdate`; at that point you can also add a PDB with `minAvailable: 1` (with a
> single replica a PDB blocks node drains, which is why the base layer omits it).

`orbit-secret` and `orbit-agent` are **not** kustomize resources — create them out of
band with the commands above so an example value can never overwrite a real secret.
`secret.example.yaml` documents the fields only.

```bash
# Validate the deployment assets (no kubectl / kustomize needed)
uv run python scripts/check_deploy.py --api http://127.0.0.1:8600
```

The same manifests and commands are available in the UI under
**Clusters → Deployment guide**.

## 2. Prepare each GPU cluster

### 2.1 Join worker nodes

Generate the join command on a control-plane node (or copy it from the UI's
*Join command* tab):

```bash
kubeadm token create --print-join-command
# On the new machine run the printed `kubeadm join ...`, then:
kubectl label node <node> orbit.dev/cluster=prod node-role.kubernetes.io/worker= --overwrite
```

### 2.2 Install the GPU components

```bash
# Everything
deploy/components/install.sh --context prod

# Device and scheduling layer only
deploy/components/install.sh --context edge --only hami,kueue

# Print the commands without executing
deploy/components/install.sh --context lab --dry-run
```

| Component | Namespace | Layer | Purpose | Required |
| --- | --- | --- | --- | --- |
| HAMi | `kube-system` | device | Heterogeneous device registration, vGPU slicing, memory isolation | Yes |
| Kueue | `kueue-system` | scheduling | Queue admission, quota, preemption | Yes |
| Volcano | `volcano-system` | scheduling | Gang scheduling, start/stop distributed jobs as a group | No |
| Kubeflow Trainer | `kubeflow` | workload | Notebook / PyTorchJob CRDs | No |
| GPUStack | `gpustack-system` | inference | Model serving, OpenAI-compatible API | No |
| OpenCost | `opencost` | billing | Cost allocation, reconciliation against card-hour bills | No |
| Prometheus | `monitoring` | observability | DCGM / vendor SMI metrics | No |
| ingress-nginx | `ingress-nginx` | networking | Expose notebooks, inference and the console | No |
| cert-manager | `cert-manager` | security | Automatic TLS certificates | No |

Values files live in `deploy/components/values/` and can be overridden per cluster
(replicas, resources, storage).

### 2.3 Deploy the cluster agent (optional)

The agent reports nodes and GPU inventory every minute — useful when you cannot hand
the control plane a kubeconfig:

```bash
kubectl create namespace orbit-system --dry-run=client -o yaml | kubectl apply -f -
kubectl -n orbit-system create secret generic orbit-agent \
  --from-literal=cluster-code=prod \
  --from-literal=control-plane=https://orbit.example.com \
  --from-literal=token="$(openssl rand -hex 24)"
kubectl apply -k deploy/cluster-agent
```

The equivalent manifests and Helm commands are in the UI's **Agent bundle** tab. The
bundle **contains no credentials**: `orbit-agent` is created by the command above (the
UI's first command passes `$ORBIT_AGENT_TOKEN`). The agent's ClusterRole is read-only
(nodes / pods / metrics / device CRs) — it cannot write and cannot read secrets.

## 3. Register and use it from the console

1. **Clusters → Register cluster**: name, `code` (also the kubectl context and the node
   label), provider, region, API endpoint; paste the kubeconfig or give a mounted path.
2. Saving triggers a probe: status becomes `healthy / degraded / pending`, and latency
   plus version land in the list.
3. **Sync now**: pulls nodes and materialises their GPUs into the resource inventory
   (nodes without resource rows are backfilled).
4. **Components**: the nine-chart matrix with install / reinstall / uninstall; `HAMi`
   and `Kueue` are required and cannot be uninstalled.
5. **Join command**: copy `kubeadm join` and the node-label command; in demo mode
   **Register node** registers a machine directly and generates its GPU inventory.
6. **Placement preview**: ask which cluster still has enough free cards before
   submitting work.
7. Pick a target cluster when creating an **environment / job / inference service**, or
   leave it empty and let the platform choose (default cluster first, then most free
   cards). A successful create will:
   - deduct the allocatable count for that card model in that cluster;
   - write `# cluster: <code>` at the top of the manifest plus `orbit.dev/cluster`
     labels and annotations;
   - submit with `kubectl --context <code> apply` in live mode.

Stopping an environment, cancelling a job or scaling an inference service down releases
the capacity; deleting a running environment settles the bill first, then releases.
Bills carry `cluster_id`, so cost can be reconciled per cluster.

## 4. Multi-node scheduling notes

- **Heterogeneous cards**: HAMi registers `nvidia.com/gpu`,
  `huawei.com/Ascend910B3`, `hygon.com/dcunum`, `cambricon.com/vmlu`,
  `metax-tech.com/gpu`, `mthreads.com/vgpu` and friends; manifests emit the matching
  resource key for the requested card model.
- **Whole-machine / distributed training**: Volcano gang scheduling starts and stops
  workers together; cross-node training needs RDMA/IB, node label `rdma=true` and a
  `nodeSelector` in the manifest.
- **Queues and quota**: Kueue `ClusterQueue` per tenant/project combines with the
  platform's card-hour wallets into two-layer quota.
- **Node maintenance**: the UI supports Cordon / Drain / Uncordon; after a drain no new
  workload lands on the node and the cluster reports `degraded`.
- **Capacity accounting**: free cards are `resources.total - allocated`; after a real
  cluster sync the device-plugin inventory is authoritative.

## 5. Security and production considerations

- Inline kubeconfigs are stored in the control-plane database; the API never returns
  the raw value, only `kubeconfig_source` and a preview. Prefer `kubeconfig_path`
  (read-only mount) or an external secret in production.
- `runtime.allow_mutations: false` by default: component install only prints Helm
  commands. Set it to `true` once you have reviewed them.
- Control-plane RBAC: `cluster:manage` and `node:manage` belong to the platform admin;
  tenant admins and developers only get `cluster:view` so they can pick a target cluster.
- Each cluster's agent uses its own ServiceAccount with a read-only ClusterRole; no
  shared kubeconfig.
- Ingress must terminate TLS, and `server.public_url` must match the real domain,
  otherwise agent callbacks point at the wrong address.
- Audit: registration, probes, syncs, component changes and node operations all write
  `events`, visible in the cluster detail panel.

## 6. Verification

```bash
# Control plane
curl -s https://orbit.example.com/api/v1/health
curl -s -H "Authorization: Bearer $TOKEN" https://orbit.example.com/api/v1/clusters/summary

# Cluster side
kubectl --context prod get nodes -L orbit.dev/cluster
kubectl --context prod get pods -n kube-system -l app.kubernetes.io/name=hami
kubectl --context prod get clusterqueues.kueue.x-k8s.io

# Placement preview
curl -s -H "Authorization: Bearer $TOKEN" \
  "https://orbit.example.com/api/v1/clusters/placement?gpu_type=NVIDIA%20A100%2080GB&gpu_count=4"
```

## 7. Troubleshooting

| Symptom | What to check |
| --- | --- |
| Cluster stays `pending` | No nodes yet; join a node, or register one in demo mode |
| `degraded` | A node is NotReady/Draining; `kubectl get nodes` and read the conditions |
| GPU card count is 0 | Device plugin not ready or never synced; check the HAMi DaemonSet and node labels |
| "insufficient capacity" on create | That card model has no free cards in the cluster; choose another cluster or release capacity |
| Component stuck in `installing` | Demo mode flips to installed after ~6 s; in live mode check the Helm release and namespace |
| Agent does not sync | Check the `control-plane` address and token in the secret, and egress policy |
| Data lost after a control-plane restart | Make sure the PVC is mounted at `/app/data` and `GPU_ORBIT_DB` does not point at a temporary path |

## 7.5 k3s single-node live mode

`overlays/k3s` targets the trial setup where the control plane and the managed
cluster are the same k3s (Lima VM, Raspberry Pi, ...):

1. Build `orbit/control-plane:0.4.0` and `orbit/demo-notebook:0.1` (the demo
   runtime for controller-less clusters) locally and load them with
   `k3s ctr -n k8s.io images import` (no registry involved).
2. Out-of-band resources: `orbit-secret` (session signing), `orbit-kubeconfig`
   (server `https://kubernetes.default.svc:443`, user `tokenFile:` pointing at
   the projected ServiceAccount token — no long-lived credentials), and a
   ClusterRoleBinding for `orbit-system:default`.
3. `kubectl apply -k overlays/k3s`: NodePort 30860, kubeconfig mount and a
   numeric-uid securityContext (containerd reports "no users found" when the
   image lacks the user name).
4. **Native-workload fallback**: the adapter checks whether the target cluster
   has both the `notebooks.kubeflow.org` CRD *and* a notebook-controller
   Deployment. Only then does it submit a Notebook CR; without the controller
   it automatically applies a native manifest instead — dev/inference become a
   Deployment + NodePort Service, training a Job. Pods are scheduled by the
   stock scheduler; the control plane writes back real readiness
   (`provisioning → running`), `started_at` is recorded only when the Pod is
   ready, so billing tracks actual runtime. `stop` scales the Deployment to
   zero, `start` re-applies the manifest, `delete` cleans up Deployment,
   Service and any stale CR. Fallback workloads use
   `conventions.fallback_cpu / fallback_memory` (default 500m / 1Gi so a
   single-node cluster can fit them); `registry.local/` placeholder images are
   substituted with `conventions.live_fallback_image` (default
   `orbit/demo-notebook:0.1`), and the NodePort URL is written back to the
   environment endpoint using `conventions.node_port_host`, so the UI link
   opens the running Pod. GPU extended resources are only requested when the
   cluster actually reports inventory for that GPU type, avoiding Pods stuck
   Pending forever on clusters without a device plugin.
5. Register a cluster with code `k3s-self` (same kubeconfig inline); probes
   then run real kubectl.

## 8. Layout

```text
deploy/
  control-plane/
    base/                 Deployment / Service / ConfigMap / PVC (single active)
    overlays/
      production/         Ingress + TLS (recommended)
      single-node/        Single-node trial
  cluster-agent/          Namespace / RBAC / Secret template / CronJob
  components/
    install.sh            One-shot Helm install (supports --only / --dry-run)
    values/               Recommended values per component
```

`scripts/check_deploy.py` validates kustomize references, the single-writer constraint,
embedded configuration, `install.sh` ↔ component parity, and whether the manifests the
API generates match the assets on disk.
