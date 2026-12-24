# 多机 Kubernetes 集群部署与管理

[English](README.en.md) · **简体中文**

Orbit 采用 **一个控制面 + 多个 GPU 集群** 的拓扑。控制面只负责注册、调度决策、配额与计费；真正的 GPU 设备插件、调度器和推理服务运行在每个集群的每个节点上。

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
             每节点：kubelet + HAMi device-plugin DaemonSet + node-exporter
```

## 前置条件

| 项 | 要求 |
|---|---|
| Kubernetes | 1.28+，控制面与工作节点时间同步 |
| 容器运行时 | containerd 1.7+，配置 NVIDIA / Ascend / DCU 等 runtime hook |
| GPU 驱动 | NVIDIA driver + DCGM exporter；昇腾/海光/寒武纪按厂商文档安装 |
| 客户端 | `kubectl` 1.28+、`helm` 3.14+、`kustomize`（kubectl 内置） |
| 镜像仓库 | 可推送 `registry.local/orbit/control-plane:0.3.0` 与 `agent:0.3.0` |
| 存储 | 支持 `ReadWriteOnce` 的 StorageClass（控制面数据库） |
| 网络 | 控制面能访问各集群 API Server；集群间不要求 Pod 互通 |

节点建议打标签，便于调度与计费归属：

```bash
kubectl label node gpu-node-01 orbit.dev/cluster=prod topology.kubernetes.io/zone=zone-a
kubectl label node gpu-node-01 accelerator=nvidia,nvidia.com/gpu.product=A100
```

## 1. 部署控制面（管理集群）

```bash
# 构建并推送镜像（首次）
docker build -t registry.local/orbit/control-plane:0.3.0 .
docker push registry.local/orbit/control-plane:0.3.0

# 创建命名空间与签名密钥
kubectl create namespace orbit-system --dry-run=client -o yaml | kubectl apply -f -
kubectl -n orbit-system create secret generic orbit-secret \
  --from-literal=secret="$(openssl rand -hex 32)"

# 生产叠加层：单活 API + PVC + Ingress
kubectl apply -k deploy/control-plane/overlays/production
kubectl -n orbit-system rollout status deploy/orbit-control-plane

# 本地调试可先端口转发
kubectl -n orbit-system port-forward svc/orbit-control-plane 8600:80
```

`deploy/control-plane/base` 是不含环境假设的基础层：**1 个 API 副本 + `Recreate` + RWO PVC**；`overlays/production` 只追加 Ingress 与 TLS。

> **为什么是单活**：内置存储是 SQLite，单写者模型。GPU Agent、设备插件、调度器仍然分布在所有节点。需要 API 水平扩容时，先把 `database.path` 指向外部 SQL 数据库（配置层已预留），再把副本数提高到 2+ 并切换为 `RollingUpdate`；此时可另外补一个 `minAvailable: 1` 的 PDB（单副本下 PDB 会阻塞节点驱逐，所以基础层不带）。

`orbit-secret` 与 `orbit-agent` 都**不在 kustomize 资源里**，必须用上面的命令现场创建，避免把示例值误 apply 覆盖真实密钥。`secret.example.yaml` 只作为字段清单参考。

```bash
# 校验部署资产（无需 kubectl / kustomize）
uv run python scripts/check_deploy.py --api http://127.0.0.1:8600
```

也可以直接在 UI **Clusters → Deployment guide** 里复制同一份清单与命令。

## 2. 准备每个 GPU 集群

### 2.1 加入工作节点

在控制面节点生成加入命令（或在 UI 的 Join command 标签页复制）：

```bash
kubeadm token create --print-join-command
# 在新机器上执行输出的 kubeadm join ...，然后：
kubectl label node <node> orbit.dev/cluster=prod node-role.kubernetes.io/worker= --overwrite
```

### 2.2 安装 GPU 组件

```bash
# 全部组件
deploy/components/install.sh --context prod

# 仅设备层与调度层
deploy/components/install.sh --context edge --only hami,kueue

# 先看命令不执行
deploy/components/install.sh --context lab --dry-run
```

| 组件 | 命名空间 | 层 | 作用 | 必需 |
|---|---|---|---|---|
| HAMi | `kube-system` | device | 异构设备注册、vGPU 切分、显存隔离 | 是 |
| Kueue | `kueue-system` | scheduling | 队列准入、配额、抢占 | 是 |
| Volcano | `volcano-system` | scheduling | Gang 调度，分布式训练整组起停 | 否 |
| Kubeflow Trainer | `kubeflow` | workload | Notebook / PyTorchJob CRD | 否 |
| GPUStack | `gpustack-system` | inference | 模型服务、OpenAI 兼容接口 | 否 |
| OpenCost | `opencost` | billing | 成本分摊、与卡时账单对账 | 否 |
| Prometheus | `monitoring` | observability | DCGM / 厂商 SMI 指标 | 否 |
| ingress-nginx | `ingress-nginx` | networking | 暴露 Notebook、推理与管理端 | 否 |
| cert-manager | `cert-manager` | security | 自动签发 TLS 证书 | 否 |

每个 values 文件位于 `deploy/components/values/`，可按集群覆盖副本数、资源与存储。

### 2.3 部署集群 Agent（可选）

Agent 每分钟上报节点与 GPU 清单，适合无法把 kubeconfig 交给控制面的场景：

```bash
kubectl create namespace orbit-system --dry-run=client -o yaml | kubectl apply -f -
kubectl -n orbit-system create secret generic orbit-agent \
  --from-literal=cluster-code=prod \
  --from-literal=control-plane=https://orbit.example.com \
  --from-literal=token="$(openssl rand -hex 24)"
kubectl apply -k deploy/cluster-agent
```

也可以直接在 UI 的 **Agent bundle** 标签页复制等价清单与 Helm 命令。清单本身**不含任何凭据**，`orbit-agent` 密钥由上面的命令现场创建（UI 给出的第一条命令用 `$ORBIT_AGENT_TOKEN` 传入）。Agent 的 ClusterRole 只读（nodes / pods / metrics / 设备 CR），不授予写入权限，也不读取 Secret。

## 3. 在控制台注册与使用

1. **Clusters → Register cluster**：填写名称、`code`（同时作为 kubectl context 与标签）、供应商、区域、API 地址；粘贴 kubeconfig 或填写服务器上的挂载路径。
2. 保存后自动探活：状态 `healthy / degraded / pending`，时延与版本写入列表。
3. **Sync now**：拉取节点并把节点的 GPU 卡型物化为资源清单（没有资源行的节点会被补齐）。
4. **Components**：查看九件套的安装状态，按需安装/重装/卸载；`HAMi`、`Kueue` 为必需组件，禁止卸载。
5. **Join command**：复制 `kubeadm join` 与节点标签命令；演示模式可用 **Register node** 直接登记机器并生成 GPU 清单。
6. **Placement preview**：提交工作负载前查询哪个集群还有足够空闲卡。
7. 在 **Environments / Jobs / Inference** 创建时选择目标集群，或留空由平台自动选择（默认集群优先、空闲卡最多优先）。创建成功会：
   - 扣减该集群对应卡型的可分配数量；
   - 在 Manifest 顶部写入 `# cluster: <code>`，并加 `orbit.dev/cluster` 标签与注解；
   - live 模式下使用 `kubectl --context <code> apply` 提交。

停止环境、取消任务、缩容推理服务时会释放容量；删除运行中的环境会先结算再释放。账单记录包含 `cluster_id`，因此可以按集群对账。

## 4. 多机调度要点

- **异构卡型**：HAMi 将 `nvidia.com/gpu`、`huawei.com/Ascend910B3`、`hygon.com/dcunum`、`cambricon.com/vmlu`、`metax-tech.com/gpu`、`mthreads.com/vgpu` 等资源统一注册；Manifest 按卡型生成对应的 resource key。
- **整机 / 多机训练**：Volcano Gang 调度保证 worker 同时起停；跨节点训练需 RDMA/IB，节点标签 `rdma=true`，Manifest 可加 `nodeSelector`。
- **队列与配额**：Kueue 的 `ClusterQueue` 按租户/项目划分，配合平台的租户卡时钱包形成双层配额。
- **节点维护**：UI 支持 Cordon / Drain / Uncordon；Drain 后新工作负载不会再落到该节点，集群状态显示 `degraded`。
- **容量口径**：平台按 `resources.total - allocated` 计算空闲卡；真实集群同步后以设备插件上报为准。

## 5. 安全与生产注意事项

- 内联 kubeconfig 保存在控制面数据库，API 永不回传原文，只返回 `kubeconfig_source` 与预览；生产更推荐 `kubeconfig_path`（只读挂载）或 External Secret。
- 默认 `runtime.allow_mutations: false`，组件安装只生成 Helm 命令不执行；确认后改为 `true` 才会真正调用 Helm。
- 控制面 RBAC：`cluster:manage`、`node:manage` 仅平台管理员；租户管理员与开发者只有 `cluster:view`，用于选择目标集群。
- 每个集群的 Agent 使用独立 ServiceAccount + 只读 ClusterRole，不共享 kubeconfig。
- Ingress 必须启用 TLS；`server.public_url` 要与实际域名一致，否则 Agent 回调地址错误。
- 审计：注册、探活、同步、组件变更、节点操作都会写入 `events`，UI 的集群详情可查看最近记录。

## 6. 验证

```bash
# 控制面
curl -s https://orbit.example.com/api/v1/health
curl -s -H "Authorization: Bearer $TOKEN" https://orbit.example.com/api/v1/clusters/summary

# 集群侧
kubectl --context prod get nodes -L orbit.dev/cluster
kubectl --context prod get pods -n kube-system -l app.kubernetes.io/name=hami
kubectl --context prod get clusterqueues.kueue.x-k8s.io

# 调度预检
curl -s -H "Authorization: Bearer $TOKEN" \
  "https://orbit.example.com/api/v1/clusters/placement?gpu_type=NVIDIA%20A100%2080GB&gpu_count=4"
```

## 7. 常见问题

| 现象 | 排查 |
|---|---|
| 集群 `pending` | 还没有节点；先 join 节点或在演示模式登记节点 |
| `degraded` | 有节点 NotReady/Draining；`kubectl get nodes` 查看 Condition |
| GPU 卡数为 0 | 设备插件未就绪或未 Sync；检查 HAMi DaemonSet 与节点标签 |
| 创建环境提示容量不足 | 该集群该卡型空闲卡不够；换集群或先释放环境 |
| 组件一直 `installing` | 演示模式约 6 秒后转为已安装；live 模式检查 Helm Release 与命名空间 |
| Agent 不同步 | 检查 Secret 中的 `control-plane` 地址、Token 与出网策略 |
| 控制面重启后数据丢失 | 确认 PVC 已挂载到 `/app/data`，且 `GPU_ORBIT_DB` 未指向临时目录 |

## 7.5 k3s 单节点 live 模式

`overlays/k3s` 面向“控制面与被管集群是同一个 k3s”的试用场景（Lima/树莓派等）：

1. 镜像构建与导入：本地构建 `orbit/control-plane:0.4.0` 与
   `orbit/demo-notebook:0.1`（无控制器集群的演示运行时）后
   `k3s ctr -n k8s.io images import` 导入（无 registry 场景）。
2. 创建 out-of-band 资源：`orbit-secret`（会话签名）、`orbit-kubeconfig`
   （server 指向 `https://kubernetes.default.svc:443`，user 使用
   `tokenFile: /var/run/secrets/kubernetes.io/serviceaccount/token`，无需长期凭据）、
   以及给 `orbit-system:default` 的 ClusterRoleBinding。
3. `kubectl apply -k overlays/k3s`：NodePort 30860 + 挂载 kubeconfig + 数值 uid 的
   securityContext（镜像内未收录用户名时 containerd 会报 no users found）。
4. **原生工作负载回退**：适配器会检测目标集群是否同时具备
   `notebooks.kubeflow.org` CRD **与** notebook-controller Deployment——
   两者齐备才提交 Notebook CR；缺控制器时自动改用原生清单：
   dev/inference → Deployment + NodePort Service，training → Job。
   Pod 由标准调度器直接拉起，环境状态由控制面按真实 Pod 就绪度回写
   （`provisioning → running`），`started_at` 在 Pod 就绪后才写入，计费只统计
   真实运行时长；`stop` 将 Deployment 缩到 0，`start` 重新 apply，`delete`
   连同 Service/CR 一起清理。回退资源走 `conventions.fallback_cpu /
   fallback_memory`（默认 500m / 1Gi，保证单节点也能排下），
   镜像若为 `registry.local/` 占位符则替换为
   `conventions.live_fallback_image`（默认 `orbit/demo-notebook:0.1`），
   NodePort 的访问地址按 `conventions.node_port_host` 生成并写回环境
   endpoint，UI 可直接点击打开。GPU 扩展资源仅在集群确有该卡型清单时
   才写入请求，避免无设备插件集群 Pod 永远 Pending。
5. 在控制面里注册 code 为 `k3s-self` 的集群（内联同一份 kubeconfig），探测即走
   真实 kubectl。

## 8. 目录

```text
deploy/
  control-plane/
    base/                 Deployment / Service / ConfigMap / PVC（单活）
    overlays/
      production/         Ingress + TLS（推荐）
      single-node/        单节点试用
      k3s/                k3s 单节点（NodePort 30860 + 本地镜像 + kubeconfig 挂载）
  cluster-agent/          Namespace / RBAC / Secret 模板 / CronJob
  components/
    install.sh            Helm 一键安装（支持 --only / --dry-run）
    values/               各组件推荐 values
```

`scripts/check_deploy.py` 会校验 kustomize 引用、单写者约束、嵌入配置、`install.sh` 与组件清单的一致性，以及 API 生成的清单是否与资产同构。
