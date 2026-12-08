# 为 Orbit GPU Cloud 贡献

感谢你抽出时间参与。本文覆盖本地开发流程、测试所强制的约定，以及新代码通常该放的位置。

[English](CONTRIBUTING.md) · **简体中文**

- [参与方式](#参与方式)
- [开发环境](#开发环境)
- [项目约定](#项目约定)
- [新增显卡切分档位](#新增显卡切分档位)
- [新增适配器](#新增适配器)
- [提交前测试](#提交前测试)
- [提交与 PR](#提交与-pr)
- [文档与国际化](#文档与国际化)

## 参与方式

- Bug 报告：附上接口响应、浏览器控制台输出，必要时附平台生成的 Manifest
  （**Environments → View manifest**）。
- 功能建议：描述你要支撑的工作流，而不只是想要的界面。这里的多数功能都会牵动容量账本与 RBAC。
- 代码：修 Bug、支持新厂商、新增切分档位、界面打磨、文档。

安全问题请私下联系维护者，不要开公开 Issue。

## 开发环境

要求：Python 3.11+、[uv](https://docs.astral.sh/uv/)、Node.js 18+ 与 npm。

```bash
make bootstrap     # uv sync + npm install
make dev           # 后端 :8600 热重载，Vite :5173
make start         # 单端口：后端托管构建后的前端，:8600
```

后端以 **demo 模式** 启动并播种 SQLite；在你切到 `live` 并启用集成之前，它不会接触任何真实集群。

演示账号（密码 `orbit123`）：`admin`（平台管理员）、`alice` / `bob` / `frank`（租户管理员）、
`carol` / `erin`（开发者）、`dave`（只读）。

重置状态：

```bash
make clean && make dev
```

## 项目约定

分层是刻意设计的，请保持不变：

| 层 | 位置 | 规则 |
| --- | --- | --- |
| 路由 | `backend/api/routes/` | 校验入参、调用服务、返回 JSON，不写 SQL |
| 服务 | `backend/services/` | 业务逻辑、事务、容量账本、Manifest |
| 适配器 | `backend/adapters/` | 所有外部 I/O（`kubectl`、HTTP API）；服务层不直接执行命令 |
| 表结构 | `backend/db.py` | 加表/加列 **同时** 补 `COLUMN_MIGRATIONS` 条目 |
| 界面 | `web/src/` | 页面组合 `ui.jsx` 基础组件；无 emoji，只用内联 SVG 图标 |

其他要求：

- 约定大于配置：新行为先在 `config/platform.simple.yaml` 给一个合理默认值，专业开关放进
  `platform.advanced.yaml`。
- 金额与容量是数字不是字符串。容量以**标准卡当量**计量，允许小数（1/7 MIG 为 `0.1429`）。
- 任何占用容量的写操作，都必须在失败、停止、取消、删除时对称释放。释放前先调用
  `conn.rollback()`，否则未提交的写事务会在第二个连接上把释放操作锁死。
- 每个模块以一行 docstring 开头；公共函数说明它维护的不变量，而不是复述签名。路由处理函数也要写
  docstring——FastAPI 会把它作为 `/api/docs` 里的接口说明发布。
- 每个用户可见文案都要在 `web/src/i18n.jsx` 里补 `en` 与 `zh`。

## 新增显卡切分档位

档位只在一处定义：`backend/services/slicing.py` 的 `CATALOG`。每行是：

```python
(gpu_type, key, name, kind, fraction, memory_mb, per_card, runtime,
 primary_resource, memory_resource, cores_resource, notes)
```

示例——H100 上的 2g.20gb MIG 档位：

```python
("NVIDIA H100 80GB", "mig-2g.20gb", "MIG 2g.20gb", "mig", 2 / 7, 20480, 3,
 "nvidia/mig", "nvidia.com/mig-2g.20gb", None, None, "3 slices per card"),
```

检查清单：

1. `fraction` 必须是该档位占用的标准卡当量（1/7、0.25……）。账本按这个值扣减与退回。
2. `memory_mb` 是单片的显存，用于 `gpumem` 类资源请求。
3. `runtime` 说明隔离由谁实现：`nvidia/mig`、`hami`、`hami-ascend`、
   `amd-gpu-operator`、`device-plugin`。
4. 如果是新卡型，同时补进 `CARD_MEMORY_MB`。
5. `uv run python scripts/smoke_test.py` 必须仍然通过——它断言 4 片 MIG 只扣 4/7 张卡。

## 新增适配器

1. 在 `backend/adapters/` 里实现 `health()` 与 `sync()`（若该适配器能提交负载，再加
   `apply(manifest, context)`）。
2. 在 `backend/adapters/registry.py` 注册。
3. 集群不可达时返回降级结果而不是抛异常；界面通过 `GET /integrations` 渲染适配器健康度。
4. 在 `config/platform.advanced.yaml.example` 里补上配置项说明。

## 提交前测试

三项都应当是绿的：

```bash
make smoke          # 接口 + RBAC + 切分 + 多集群（需要后端已启动）
make ui-test        # 7 轮无头浏览器，截图在 outputs/ui/
make deploy-check   # 部署资产与 API 清单一致性（不需要 kubectl）
```

说明：

- `make smoke` 是有状态的：它注册集群、创建负载，再自行清理。请对着 demo 数据库运行。
- `make ui-test` 依次跑第 1–7 轮。第 5 轮与第 7 轮会先清掉自己产生的 `iter-*` 资源，
  重复运行结果稳定。新增一轮时，请同时加进 `Makefile` 的循环和 README 的测试表。
- 界面改动要在两种主题、390 px 宽度下各看一遍；测试脚本已覆盖中英文标题。

## 提交与 PR

- 一个提交只做一件事；修 Bug 和重构分开。
- 标题用祈使句、不超过 72 字符，例如 `Charge slice fractions in the capacity ledger`。
- 正文写清**为什么**，并列出你执行过的命令。
- PR 检查清单：
  - [ ] `make smoke`、`make ui-test`、`make deploy-check` 全部通过
  - [ ] 没有新的控制台报错或失败请求
  - [ ] 补了 `en` + `zh` 文案
  - [ ] 表结构变更加了迁移
  - [ ] 界面有改动时刷新了截图（`node web/capture_screenshots.mjs`）

## 文档与国际化

- `README.md` 是英文入口，`README.zh-CN.md` 是中文镜像；同一个 PR 里一起改。
- 截图由脚本生成，不手工修图：`cd web && node capture_screenshots.mjs` 写入
  `docs/screenshots/`。
- 界面与文档使用同一套名词：*cluster*（集群）、*slice / GPU slicing*（切分）、
  *environment*（环境）、*job*（任务）、*inference service*（推理服务）、
  *card equivalent*（标准卡当量）。
