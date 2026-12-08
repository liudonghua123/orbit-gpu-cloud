# Orbit GPU Cloud

[English](README.md) · **简体中文**

[![License: MIT](https://img.shields.io/badge/license-MIT-2f6feb.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/API-FastAPI-009688.svg)](backend/api)
[![React 18](https://img.shields.io/badge/UI-React%2018-61dafb.svg)](web/src)
[![Kustomize](https://img.shields.io/badge/deploy-Kustomize-326ce5.svg)](deploy)

一套面向**多厂商 GPU 算力池**的开源控制平面：注册集群、切分显卡（MIG / vGPU / vNPU /
SR-IOV）、创建开发/训练/微调/推理负载，并按租户的卡时预算逐小时计费。

实现路线沿用前期调研收敛出的组件栈——**HAMi** 负责设备共享、**Kueue / Volcano** 负责队列与
Gang 调度、**Kubeflow** 提供 Notebook 与训练 Operator、**GPUStack** 承载推理服务、
**OpenCost + Prometheus** 负责成本对账——但把它们收进同一套 API、同一个容量账本和同一个界面，
运营方不必在五个面板之间来回切换。

平台有两种运行模式。**demo** 模式把一套真实规模的算力池（3 个集群、9 个节点、90 张卡）播种进
SQLite，不接触任何真实集群，一分钟即可点完整个产品；**live** 模式下适配器通过 `kubectl` 与各组件
API 对接真实集群，Manifest 渲染后提交到指定集群。

![总览](docs/screenshots/01-overview.png)

---

## 目录

- [与其他平台的区别](#与其他平台的区别)
- [功能](#功能)
- [截图](#截图)
- [显卡切分](#显卡切分)
- [架构](#架构)
- [快速开始](#快速开始)
- [配置](#配置)
- [多机 Kubernetes 部署](#多机-kubernetes-部署)
- [身份、租户与卡时预算](#身份租户与卡时预算)
- [API 速览](#api-速览)
- [测试](#测试)
- [贡献](#贡献)
- [许可](#许可)

## 与其他平台的区别

| 问题 | Orbit 的做法 |
| --- | --- |
| 每个厂商的设备插件资源名都不一样 | 10 类卡型、24 个切分档位，自动解析成对应资源：`nvidia.com/mig-1g.10gb`、HAMi `gpumem`/`gpucores`、`huawei.com/Ascend910B3` + 显存/算力、`hygon.com/dcu*`、`cambricon.com/vmlu`、`metax-tech.com/*`、`mthreads.com/vgpu*` |
| 容量按整卡计，1/7 的 MIG 也占一张卡 | 账本以**标准卡当量**计量：MIG 1g 分配时扣 `0.1429`，释放时原额退回 `0.1429` |
| 计费与调度各算各的 | 同一个比例同时驱动调度（`需求 = 卡数 × 比例`）、计费（`单价 × 卡数 × 时长 × 权重 × 比例`）与界面配额视图 |
| 配额躺在电子表格里 | 平台管理员 → 租户钱包 → 租户管理员 → 成员钱包，每次变动写入不可修改的流水，透支直接拒绝 |
| 多集群意味着五份 kubeconfig | 集群注册与探活、节点加入/封锁/驱逐、9 组件安装矩阵、Join 命令、Agent 部署包、调度预检 |
| 开通环境要提工单 | 自助创建环境：约定大于配置的默认值，专业用户可展开高级 JSON 覆盖 |

## 功能

| 模块 | 能力 |
| --- | --- |
| **总览** | 集群健康、利用率趋势、已分配/总卡数、今日费用、厂商容量、集成健康度、项目配额 |
| **算力资源** | 10 类卡型（NVIDIA / AMD / 昇腾 / 海光 / 寒武纪 / 沐曦 / 摩尔线程）、节点清单、**显卡切分矩阵**、分配率、按集群筛选 |
| **集群管理** | 任意 K8s 集群注册/探活/同步、节点加入 · 封锁 · 驱逐、9 组件安装矩阵与 Helm 计划、Join 命令、Agent 部署包、调度预检 |
| **环境中心** | 开发 / 训练 / 微调 / 推理四类环境；快速表单 + 高级覆盖；启动 · 停止 · 删除；Manifest 实时预览 |
| **训练任务** | 队列、Gang 调度、进度、框架、重试 · 取消 · 删除；生成 Volcano `Job` Manifest |
| **推理服务** | 多引擎（vLLM / SGLang / MindIE…）、OpenAI 兼容端点、QPS 与 Token 指标、扩容 · 缩容 · 删除 |
| **租户管理** | CRUD、成员、订阅套餐、配额与余额、平台下发的卡时预算 |
| **权限管理** | RBAC（`platform_admin` / `tenant_admin` / `developer` / `viewer`）、角色矩阵、用户与成员、导航**与接口**同时按权限过滤 |
| **计量计费** | 按卡型单价 × 卡时、标准卡权重、日结账单、价格规则在线编辑、Token 与 OpenCost 对账 |
| **卡时预算** | 租户钱包 → 租户管理员二次分配 → 成员钱包；套餐订阅按月自动充值；不可修改的流水与账单 |
| **系统设置** | 站点名、语言、主题、导航位置、运行模式、集成状态、高级配置编辑器 |
| **交互** | 中英双语（默认英文）、系统 / 浅色 / 深色主题、左侧或顶部导航、最小 390 px 响应式、全部为内联 SVG 图标（无 emoji） |

## 截图

| 显卡切分矩阵 | 集群与调度预检 |
| --- | --- |
| ![显卡切分](docs/screenshots/03-gpu-slicing.png) | ![集群](docs/screenshots/04-clusters.png) |

| 集群组件矩阵 | 环境中心 |
| --- | --- |
| ![组件](docs/screenshots/05-cluster-components.png) | ![环境](docs/screenshots/06-environments.png) |

| 训练任务 | 推理服务 |
| --- | --- |
| ![任务](docs/screenshots/07-jobs.png) | ![推理](docs/screenshots/08-inference.png) |

| 计费与流水 | 租户与套餐 |
| --- | --- |
| ![计费](docs/screenshots/09-billing.png) | ![租户](docs/screenshots/10-tenants.png) |

| 算力资源 | 中文界面 |
| --- | --- |
| ![资源](docs/screenshots/02-resources.png) | ![中文](docs/screenshots/11-zh-overview.png) |

移动端布局（390 px）：

<img src="docs/screenshots/12-mobile.png" alt="移动端布局" width="320">

所有截图由脚本在全新播种的数据库上生成，不手工修饰：

```bash
make screenshots   # 在播种数据库上重建 docs/screenshots/*.png
```

## 显卡切分

切分是一等公民，不是标签：它贯穿切分档位表、容量账本、调度、Manifest、计费与界面。

### 档位表

`backend/services/slicing.py` 维护 10 类卡型上的 24 个档位，共四种隔离方式：

| 类型 | 隔离方式 | 档位示例 | Kubernetes 资源 |
| --- | --- | --- | --- |
| `mig` | 硬件分区（NVIDIA MIG） | `mig-1g.10gb`（1/7，10 GB） | `nvidia.com/mig-1g.10gb: 1` |
| `vgpu` | 时间片 + 显存/算力上限（HAMi） | `vgpu-1-4`（1/4） | `nvidia.com/gpumem: 6144`、`nvidia.com/gpucores: 25` |
| `vnpu` | 厂商虚拟 NPU（昇腾） | `vnpu-1-4`（1/4） | `huawei.com/Ascend910B3: 1`、`huawei.com/Ascend910-memory: 16384`、`huawei.com/Ascend910-cores: 25` |
| `sriov` | SR-IOV 虚拟功能（AMD） | `vf-1-4`（1/4，48 GB） | `amd.com/gpu: 1` |

代表性档位（`比例` 即占用的标准卡当量）：

| 卡型 | Key | 档位 | 比例 | 显存 | 每卡片数 | 隔离实现 |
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

运行时查询完整档位表：

```bash
curl http://127.0.0.1:8600/api/v1/gpu/profiles   # 卡型 + 档位 + 资源键
curl http://127.0.0.1:8600/api/v1/gpu/slices     # 各档位实时占用 / 可用
```

### 切分后的 Manifest

在 A100 上申请 `4 × MIG 1g.10gb`，生成的 Notebook 资源请求**就是**切片资源，同时在注解和
头部注释里写清切分信息，`kubectl apply` 之后仍可审计：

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

换成 L4 上的 HAMi 时间片 vGPU，资源变为 `nvidia.com/gpumem: 6144` 与
`nvidia.com/gpucores: 25`；昇腾 vNPU 则输出 `huawei.com/Ascend910*` 三元组。

### 容量、调度与计费共用同一个数字

- **账本**：容量是标准卡当量的浮点数。分配时扣 `卡数 × 比例`，释放时原额退回
  （`EPSILON = 1e-6`，落库保留 4 位小数）。账本是**派生状态**：启动时
  `reconcile_allocations()` 按存活负载重建 `resources.allocated`，播种数据或异常退出都不会造成漂移。
- **调度**：`需求 = 卡数 × 比例`，`可容纳 = floor(空闲 / 比例)`；按剩余空闲容量打分，默认集群加分、
  降级集群减分。
- **计费**：`金额 = 单价 × 卡数 × 时长 × 卡型权重 × 切分比例`。4 片 MIG 1g 跑一小时只算 4/7 张卡时，
  冒烟测试断言 `OK   4 MIG slices charged 0.5714 cards and render nvidia.com/mig-1g.10gb`。

新增档位只需在 `CATALOG` 里加一行，写法见
[CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md#新增显卡切分档位)。

## 架构

```text
web/                          React 管理端
  pages/                      总览 · 资源 · 集群 · 环境 · 任务 · 推理 · 租户 · 权限 · 计费 · 设置
  components/                 Layout（导航位置可配置）、动态 SVG 背景
  ui.jsx / icons.jsx          手绘 SVG 图标与基础组件（无 emoji）
  i18n.jsx                    中英文词典，缺失时按短语回退
backend/
  api/routes/                 REST 层：只做参数校验与路由（不写 SQL）
  services/                   业务层：clusters、cluster、workspace、jobs、billing、slicing、
                              monitoring、settings
  adapters/                   所有外部 I/O：HAMi、Kueue、Volcano、Kubeflow、GPUStack、
                              OpenCost、Prometheus
  security.py                 角色、权限、租户数据范围
  models.py                   Pydantic 领域模型
  db.py / config.py           表结构、迁移、播种、分层配置
config/
  platform.simple.yaml        日常只需要改这里
  platform.advanced.yaml(.example)   专业配置，按需展开
deploy/
  control-plane/              Kustomize base + production 叠加层
  cluster-agent/              各集群只读上报（RBAC / Secret / CronJob）
  components/                 HAMi、Kueue、Volcano、Kubeflow、GPUStack、OpenCost、
                              Prometheus、cert-manager、ingress
scripts/                      bootstrap · dev · start · smoke_test · check_deploy
                              capture_screenshots · ui_iterate（无头浏览器）
```

**分层约定**

- 路由层不含业务逻辑、不碰 SQL；业务层不直接执行命令，外部调用一律走 `adapters/`，
  集群不可达时返回降级状态而不是抛异常。
- 容量与金额是数字不是字符串。任何占用容量的写操作，都必须在失败、停止、取消、删除时
  对称释放；释放前先 `conn.rollback()`，否则未提交的写事务会在 SQLite 单写者下把补偿释放锁死。
- 表结构变更必须同时提供 `COLUMN_MIGRATIONS` 条目，已有数据库原地升级。
- 每个用户可见文案都要有 `en` 与 `zh` 两份。

## 快速开始

环境要求：Python 3.11+、[uv](https://docs.astral.sh/uv/)、Node.js 18+、npm。
只有 live 模式才需要 `kubectl`。

```bash
make bootstrap   # uv sync + npm install（首次执行）
make dev         # 后端 :8600 支持热重载，前端 :5173
```

或构建前端后单端口运行：

```bash
make start       # http://127.0.0.1:8600
```

| 入口 | 地址 |
| --- | --- |
| Web UI（开发） | <http://127.0.0.1:5173> |
| Web UI（单端口） | <http://127.0.0.1:8600> |
| OpenAPI 文档 | <http://127.0.0.1:8600/api/docs> |
| 健康检查 | <http://127.0.0.1:8600/api/v1/health> |

首次启动会在 `data/orbit.db` 建库并播种；`make clean` 会删除数据库与前端构建产物，下次启动重新播种。

## 配置

日常只需关注 `config/platform.simple.yaml`：运行模式、站点名、语言、主题、导航位置、数据库路径、
命名空间/队列前缀、默认镜像与各卡型单价。

专业配置放在 `config/platform.advanced.yaml`（复制 `.example`），也可以在
**设置 → 高级配置** 里在线编辑：

- CPU / 内存默认值、存储类与容量、空闲回收时长、Ingress 类
- 各集成的 endpoint 与 token、`dry_run`、`allow_mutations`
- 特性开关：`gpu_partitioning`、`token_billing`、`idle_reclaim`、`manifest_preview`、
  `advanced_config_editor`
- 安全项：`auth_required`、`read_only_demo`、CORS 来源

优先级：**内置默认 < simple.yaml < advanced.yaml < 环境变量**。

| 环境变量 | 作用 |
| --- | --- |
| `GPU_ORBIT_MODE` | `demo` 或 `live` |
| `GPU_ORBIT_HOST` / `GPU_ORBIT_PORT` | 监听地址与端口 |
| `GPU_ORBIT_DB` | SQLite 路径 |
| `GPU_ORBIT_LANG` | 默认界面语言 |

未显式配置的字段由约定补齐：

| 字段 | 默认约定 |
| --- | --- |
| Notebook / 训练 / 微调镜像 | `registry.local/ai/notebook:latest`、`trainer:latest`、`llama-factory:latest` |
| 命名空间 / 队列 | `gpu-{project}` / `team-{project}` |
| 推理引擎 | 默认 vLLM，昇腾自动切换 MindIE |
| 计费单位 | `卡时 × 卡型单价 × 卡型权重 × 切分比例` |

## 多机 Kubernetes 部署

一个控制面 + 多个 GPU 集群。控制面负责注册、容量、配额与计费；设备插件、调度器与推理引擎
按集群安装，分布在每个节点上。

```bash
# 控制面：生产叠加层 = 单活 API + PVC + Ingress（先创建签名密钥）
kubectl -n orbit-system create secret generic orbit-secret \
  --from-literal=secret="$(openssl rand -hex 32)"
kubectl apply -k deploy/control-plane/overlays/production

# 每个 GPU 集群安装九件套（支持 --only / --dry-run）
deploy/components/install.sh --context prod

# 可选只读 Agent：每分钟上报节点与 GPU 清单
kubectl apply -k deploy/cluster-agent

# 无需 kubectl 的部署资产自检
uv run python scripts/check_deploy.py --api http://127.0.0.1:8600
```

同样的能力也在界面的 **Clusters** 页：注册集群、探活、同步节点、安装组件、复制 Join 命令、
下载 Agent 部署包、执行调度预检。

拓扑、节点标签、加入流程、安全口径与排障见 **[deploy/README.md](deploy/README.md)**。

> SQLite 是单写者，因此基础层就是 1 个 API 副本 + `Recreate` + RWO 卷，生产叠加层只追加
> Ingress/TLS。需要 API 水平扩容时，先把 `database.path` 指向外部 SQL 数据库。

## 身份、租户与卡时预算

demo 模式内置可切换账号（右上角头像）。接口通过 `X-User-Id` 识别调用者——演示足够，
生产应替换为 JWT/OIDC。

| 账号 | 角色 | 范围 |
| --- | --- | --- |
| `admin` | `platform_admin` | 全平台；租户、套餐、价格、发放卡时 |
| `alice` / `bob` / `frank` | `tenant_admin` | 单个租户；只能给本租户成员分配卡时 |
| `carol` / `erin` | `developer` | 自己的钱包、环境、任务、服务 |
| `dave` | `viewer` | 只读 |

**预算链路**：平台管理员 → 租户钱包（`platform_grant` / 套餐 `subscription_grant`）→
租户管理员 → 成员钱包（`tenant_allocation`）→ 停止或取消时扣减（`consumption`）。
每次变动都写入不可修改的流水；会透支的分配直接拒绝，不会悄悄变成负数。

角色与权限定义在 `backend/security.py`，接口用 `Depends(require("..."))` 强制校验；
数据范围由服务层的 `scoped_tenants()` / `visible_user_ids()` 收口，隐藏菜单从来不是唯一防线。

## API 速览

```bash
# 总览
curl http://127.0.0.1:8600/api/v1/dashboard

# 在 MIG 1g.10gb 切片上创建开发环境
curl -X POST http://127.0.0.1:8600/api/v1/environments \
  -H 'Content-Type: application/json' \
  -d '{"name":"qwen-dev","kind":"dev","project":"p-001",
       "gpu_type":"NVIDIA A100 80GB","gpu_count":1,"profile":"mig-1g.10gb"}'

# 查看生成的 Kubernetes Manifest
curl http://127.0.0.1:8600/api/v1/environments/env-001/manifest

# 封锁 / 驱逐节点
curl -X POST -H 'X-User-Id: admin' \
  http://127.0.0.1:8600/api/v1/clusters/c-001/nodes/node-3/cordon

# 调度预检：8 片 L4 vGPU 1/4
curl -H 'X-User-Id: admin' \
  'http://127.0.0.1:8600/api/v1/clusters/placement?gpu_type=NVIDIA%20L4&gpu_count=8&profile=vgpu-1-4'

# 平台管理员给租户发 500 卡时
curl -X POST http://127.0.0.1:8600/api/v1/billing/allocate \
  -H 'Content-Type: application/json' -H 'X-User-Id: admin' \
  -d '{"owner_type":"tenant","owner_id":"t-002","hours":500,"note":"Q1 budget"}'

# 租户管理员把其中 50 卡时分给成员
curl -X POST http://127.0.0.1:8600/api/v1/billing/allocate \
  -H 'Content-Type: application/json' -H 'X-User-Id: bob' \
  -d '{"owner_type":"user","owner_id":"carol","hours":50}'

# 租户订阅套餐（按月自动充值）
curl -X POST http://127.0.0.1:8600/api/v1/subscriptions \
  -H 'Content-Type: application/json' \
  -d '{"tenant_id":"t-002","plan_id":"plan-pro"}'
```

## 测试

| 命令 | 验证内容 | 断言数 |
| --- | --- | --- |
| `make smoke` | 接口、RBAC 拒绝、预算链路、切分账本、Manifest、多集群生命周期、Agent 凭据 | 52 |
| `make ui-test` | 7 轮无头浏览器：导航、资源、计费、权限、任务/服务、集群运维、显卡切分 | 112 |
| `make deploy-check` | Kustomize 引用、不误用示例 Secret、单写者配置、live 模式清单一致性、install.sh ↔ values | 16 |

```bash
make smoke          # 需要后端已启动（make dev / make start）
make ui-test        # 每轮截图在 outputs/ui/
make deploy-check   # 不需要 kubectl
node web/ui_iterate.mjs 3   # 只跑第 3 轮
```

提交 PR 前三项都要全绿，具体断言见
[CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md#提交前测试)。

## 贡献

欢迎提 Issue 与 PR。请先读 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md)
（[English](CONTRIBUTING.md)）：开发流程、测试所强制的分层约定、新增切分档位的写法、
新增适配器的步骤，以及 PR 检查清单。

## 许可

基于 [MIT License](LICENSE) 发布 © 2026 Orbit GPU Cloud contributors。

## 现状

这是一个可运行、可扩展的**控制面骨架**。demo 模式完整可交互；live 模式已具备适配器接口、
Manifest 渲染与提交路径。走向生产仍需补齐 OIDC/LDAP 认证、审批流、支付对账、外部 SQL 与 API
水平扩容，以及各厂商组件的镜像签名供应链。各层可独立替换，这正是设计意图。
