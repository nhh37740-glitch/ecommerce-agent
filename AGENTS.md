# Agent 协作规则

## 项目状态

这是 **ContentAgent（直播电商智能提词辅助 Agent）** 仓库。需求来源见 [Discussion #5](https://github.com/nhh37740-glitch/ecommerce-agent/discussions/5)，业务拆解与 M1 技术栈选型见 [Discussion #8](https://github.com/nhh37740-glitch/ecommerce-agent/discussions/8)，面试八股与实测指标见 [Discussion #9](https://github.com/nhh37740-glitch/ecommerce-agent/discussions/9)。当前已完成 **M1 全部核心功能与交付文档**（五大业务模块、原生 `asyncio` DAG、Context/Skills/MCP/A2A、126 词 Aho-Corasick 护栏、24 场景 Eval 评测及 React 三栏工作台），并通过 24 项 `pytest` 与 CI 门禁。

## 技术选型与目录结构

- `backend/`：Python 3.12（`uv` 管理），采用去重型框架的原生 `asyncio` 并行 DAG 编排、`FastAPI`（REST + SSE + A2A）、`Pydantic v2` 结构化输出、`mcp` v2（`MCPServer`）标准工具层、Context Engineering、Skills 渐进加载、Aho-Corasick 确定性 Guardrails 合规护栏和 Harness Trace/Eval 体系；支持 Redis 缓存与无 Redis 内存自动降级双模。
- `web/`：React 19 + TypeScript + Vite + Tailwind CSS v4 三栏直播中控与提词工作台。
- `docs/`：`architecture.md`、`api.md`、`deployment.md`、`repository-setup.md`。
- `docker-compose.yml`：可选本地 Redis Stack 服务。
- 常用检查命令：
  - 仓库合规检查：`python .github/scripts/check_repository.py`
  - 后端检查（`backend/` 目录）：`uv run ruff check .`、`uv run pytest`、`uv run python -m content_agent.harness.eval`
  - 前端检查（`web/` 目录）：`npm run typecheck`、`npm run build`

## Discussions 沉淀规范（强制）

任何 Agent 在推进开发与协作时，必须及时在 GitHub Discussions 围绕以下三类主题发帖讨论并持续沉淀：

1. **业务与需求（`Ideas` / `General`）**：及时讨论并记录业务痛点、直播场景拆解、输入输出契约、边界条件与验收标准。
2. **技术栈与架构设计（`Ideas` / `General`）**：里程碑开工前记录技术选型、模块划分与权衡依据；非纯拼写 PR 合并后及时记录复盘（围绕实际决策、验证结果和后续工作）。
3. **八股与面试沉淀（`Q&A`）**：结合当前设计与已落地模块，及时梳理 27 届秋招 AI Agent 及工程高频面试考点、追问思路与 STAR 量化表达（严禁虚构尚未实测的指标）。

- 开工前先核对相关 Discussions，确保延续既有决策；单条评论不超过 250 字；严禁在 Discussions 中泄露 `SERVER_INFO.md`、服务器地址或任何凭据。

## Git 工作流

- 从最新的 `main` 创建工作分支，使用 `feature/`、`fix/`、`docs/` 或 `chore/` 前缀。
- 修改通过 PR 合并；禁止绕过主线保护、直接推送 `main`、强推主线或删除主线。
- PR 创建后通过评论 `@codex review` 触发代码审查；当 Codex 审查通过（无未解决的高优先级问题）且 `ci-gate` 全部通过、分支与主线保持最新时，可直接执行 Squash 合并，无需再向用户请求合并授权。
- 仅使用 Squash 合并，保持线性历史；合并后自动删除工作分支。
- 一个原子 Issue 对应一个 PR，Issue 明确模块、文件范围、用户结果和可观察的验收条件，任务不超过 5 项。
- PR 首行必须为 `Closes #N` 或 `Fixes #N`，只关闭本仓库一个开放 Issue。
- 提交和 PR 标题使用 `<type>(<scope>): <中文说明>`；Issue 正文不超过 400 字，PR 写作目标不超过 600 字，评论不超过 250 字，代码块不计入正文长度。
- 开始修改前核对分支、完整 HEAD、remote 和未提交变化；不覆盖其他工作。并行修改使用独立副本和不重叠的文件范围，通过提交交接。
- 里程碑开工前通过 Discussions 记录设计，非纯拼写 PR 合并后记录复盘；帖子围绕实际决策、验证和后续工作。
- 修改应聚焦任务，PR 说明目的、影响及实际执行的验证；如未执行检查，应说明原因。

## 凭据与部署

- `SERVER_INFO.md` 是本地服务器记录，不得提交或复制进公开文档、Issue、PR 或工作流日志。
- 不提交私钥、访问令牌、密码、真实 `.env` 或其他凭据；示例配置使用占位符。
- 工作流使用最小权限。部署认证按实际需要通过 GitHub Secrets 或环境配置提供。
- 未经明确要求，不修改 VPS 的现有服务或部署其他项目。

## 实现与验证

- 保持代码符合所在目录的风格；选择满足需求的简单实现。
- 按修改范围运行有意义的检查，新增业务代码时补充对应测试和 CI。
- 不虚构执行结果、部署状态或尚未实现的功能。

由 Claude Code 生成的提交说明末尾包含：

```text
Co-Authored-By: Claude Code <noreply@anthropic.com>
```

由 Claude Code 生成的 PR 描述末尾包含：

```text
🤖 Generated with [Claude Code](https://claude.com/claude-code)
```
