# ContentAgent 直播电商智能提词辅助 Agent

面向直播电商场景的多源融合智能提词辅助 Agent（需求定义见 [Discussion #5](https://github.com/nhh37740-glitch/ecommerce-agent/discussions/5)，业务拆解与技术选型见 [Discussion #8](https://github.com/nhh37740-glitch/ecommerce-agent/discussions/8)，面试八股映射见 [Discussion #9](https://github.com/nhh37740-glitch/ecommerce-agent/discussions/9)）。

已完成 **M1 完整功能与文档交付**：五大核心业务模块、原生 `asyncio` 并行 DAG、Context Engineering、5 个渐进加载 SOP Skill、126 词 Aho-Corasick 广告法合规护栏、`MCPServer` 4 个标准工具、Redis/内存双模缓存、FastAPI REST/SSE/A2A 接口、CLI Demo、React 三栏实时工作台，以及纳入 CI 的 24 场景自动化 Eval 评测体系。

## Web 提词工作台预览

三栏直播中控与提词工作台（左栏：直播间模拟与 Aho-Corasick 违禁词测试；中栏：原生 DAG Trace、渐进 Skills 省 Token 与冲突裁决透视；右栏：高对比度主播大屏提词卡与已口播记录）：

![ContentAgent 直播电商智能提词三栏工作台](docs/assets/web-workbench.png)

## 24 场景 Eval 实测表现

在 Mock 规则路径 + 内存双模下，通过 `uv run python -m content_agent.harness.eval` 实测：

- **全用例通过率**：`24/24 (100.0%)`
- **优先级 / 意图 / 冲突裁决准确率**：`100.0%` / `100.0%` / `100.0%`
- **广告法违禁词拦截/改写召回率**：`100.0%`（内置 126 条违禁词）
- **渐进 Skills 平均节省 Token（缓存未命中路径）**：`569.7 tokens/req`
- **端到端决策延迟（Mock 规则路径）**：P50 `0.374 ms` / P95 `0.515 ms`

## 目录结构

```text
.
├── backend/                # Python 3.12 原生异步 Agent 后端（uv + FastAPI + MCPServer）
│   ├── evals/              # 24 场景自动化 Eval 金标数据集
│   ├── src/content_agent/
│   │   ├── api/            # FastAPI REST / SSE / A2A 接口
│   │   ├── configs/        # 违禁词库（126 词）、决策规则、商品库与 5 个 Skill YAML
│   │   ├── context/        # 30s 弹幕滑动窗口去重与冷却管理
│   │   ├── harness/        # run_id 全链路 Trace 与自动化 Eval 评测
│   │   ├── llm/            # 零密钥规则客户端 + OpenAI 兼容 JSON 自愈客户端
│   │   ├── mcp_server/     # MCPServer 4 工具暴露层
│   │   ├── modules/        # 五大核心业务模块（结构/互动/卖点/AC护栏/决策融合）
│   │   ├── orchestrator/   # 原生 asyncio 并行 DAG 编排器（含流式队列与 Checkpoint）
│   │   ├── skills/         # Skills 渐进加载注册表
│   │   └── storage/        # Redis / 本地内存自动降级双模缓存与会话记忆
│   └── tests/              # 24 项 pytest 单元、集成、SSE 与 Eval 门禁测试
├── web/                    # React 19 + TypeScript + Vite + Tailwind CSS v4 三栏提词工作台
├── docs/
│   ├── architecture.md     # 系统架构设计、Mermaid 流转图与 Eval 实测报告
│   ├── api.md              # REST / SSE / A2A / MCP 接口契约文档
│   ├── deployment.md       # 部署说明、CLI/Web 演示步骤与 2 分钟录屏脚本
│   └── repository-setup.md # 仓库主线保护与 CI 说明
├── docker-compose.yml      # 可选本地 Redis Stack 容器配置
└── .env.example            # 环境变量示例（不含真实凭据）
```

## 快速启动与检查

```bash
# 后端检查与 24 场景 Eval（在 backend/ 目录）
uv sync --group dev
uv run ruff check .
uv run pytest -v
uv run python -m content_agent.harness.eval
uv run content-agent-demo --scenario oily_skin_burst

# 启动前后端联调（分别在 backend/ 与 web/ 目录）
uv run uvicorn content_agent.api.app:app --reload --port 8000
npm install && npm run dev

# 前端静态检查与构建（在 web/ 目录）
npm run typecheck
npm run build

# 仓库合规检查（仓库根目录）
python .github/scripts/check_repository.py
```

## 开发协作与文档

- [架构设计文档](docs/architecture.md) · [API 接口文档](docs/api.md) · [部署与演示说明](docs/deployment.md)
- [Agent 协作规则](AGENTS.md) · [贡献指南](CONTRIBUTING.md) · [安全问题报告](SECURITY.md) · [仓库配置说明](docs/repository-setup.md)

服务器连接记录保存在本地 `SERVER_INFO.md`，由 Git 忽略。仓库不包含真实服务器凭据。
