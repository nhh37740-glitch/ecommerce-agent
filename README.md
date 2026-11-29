# ContentAgent 直播电商智能提词辅助 Agent

面向直播电商场景的多源融合智能提词辅助 Agent（需求定义见 [Discussion #5](https://github.com/nhh37740-glitch/ecommerce-agent/discussions/5)，架构设计见 [Discussion #8](https://github.com/nhh37740-glitch/ecommerce-agent/discussions/8)）。

当前处于 **M1.1 工程骨架阶段**：已完成技术选型、基础输入输出 Pydantic 契约、核心协议接口、最小 FastMCP 工具注册、Trace 追踪上下文、`GET /health` 健康检查接口及三栏 React 预览壳层；五大业务决策模块与自动化 Eval 评测将在后续原子 Issue 中逐步落地。

## 目录结构

```text
.
├── backend/                # Python 3.12 原生异步 Agent 后端（uv + FastAPI + FastMCP）
│   ├── src/content_agent/
│   │   ├── api/            # FastAPI 应用与 /health 接口
│   │   ├── harness/        # run_id Trace 追踪上下文（后续扩展自动化 Eval）
│   │   ├── mcp_server/     # FastMCP 标准工具暴露层
│   │   ├── skills/         # 渐进加载直播 SOP Skill 元数据
│   │   ├── protocols.py    # 五大核心模块与双模存储 Protocol 接口
│   │   └── schemas.py      # 对齐直播状态/弹幕/商品/后台/提词指令的 Pydantic v2 模型
│   └── tests/              # pytest 契约与接口测试
├── web/                    # React 19 + TypeScript + Vite + Tailwind CSS v4 工作台
├── docs/                   # 仓库配置与工程文档
├── docker-compose.yml      # 可选本地 Redis Stack 容器配置
└── .env.example            # 环境变量示例（不含真实凭据）
```

## 技术栈

- **后端编排与服务**：Python 3.12（`uv`）、原生 `asyncio` DAG 调度、`FastAPI`、`Pydantic v2`、`mcp`（`FastMCP`）、`PyYAML`、`httpx`、`redis`（无 Redis 时预留内存降级）。
- **前端工作台**：React 19、TypeScript、Vite 7、Tailwind CSS v4。
- **质量与工程化**：`ruff`、`pytest`、`pytest-asyncio`、`tsc --noEmit`、`vite build`、GitHub Actions `ci-gate`。

## 本地开发与检查

```bash
# 1. 可选：启动本地 Redis Stack
docker compose up -d

# 2. 后端安装依赖与测试（在 backend/ 目录）
uv sync --group dev
uv run ruff check .
uv run pytest

# 3. 前端安装依赖与构建（在 web/ 目录）
npm install
npm run typecheck
npm run build

# 4. 仓库合规检查（仓库根目录）
python .github/scripts/check_repository.py
```

## 开发协作

1. 从最新的 `main` 创建 `feature/<名称>`、`fix/<名称>`、`docs/<名称>` 或 `chore/<名称>` 分支。
2. 及时在 [GitHub Discussions](https://github.com/nhh37740-glitch/ecommerce-agent/discussions) 讨论业务拆解、技术栈选型、PR 复盘与面试八股沉淀。
3. 一个原子 Issue 对应一个 PR，PR 首行写 `Closes #N` 或 `Fixes #N`。
4. 提交 PR 后评论 `@codex review`，待审查通过且 `ci-gate` 全部通过后以 Squash 方式合并。

## 文档与配置

- [贡献指南](CONTRIBUTING.md)
- [Agent 协作规则](AGENTS.md)
- [安全问题报告](SECURITY.md)
- [仓库配置说明](docs/repository-setup.md)
- [持续集成工作流](.github/workflows/ci.yml)

服务器连接记录保存在本地 `SERVER_INFO.md`，由 Git 忽略。仓库不包含真实服务器凭据。
