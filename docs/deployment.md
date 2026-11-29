# ContentAgent 部署与演示说明

## 1. 环境要求

- **Python**：3.12（使用 `uv` 管理虚拟环境与锁文件）
- **Node.js**：22+（用于构建 React + Vite 前端工作台）
- **可选缓存**：Docker / Docker Compose（用于启动本地 Redis Stack；未配置时自动降级本地内存模式，不影响完整运行与测试）

## 2. 环境变量配置

复制仓库根目录的 `.env.example` 为 `.env`（请勿提交真实 `.env`）：

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `LLM_PROVIDER` | `mock` | 设为 `mock` 可零密钥运行；设为 `openai` 启用 OpenAI 兼容接口 |
| `LLM_API_KEY` | `your-api-key-here` | OpenAI / DeepSeek / 通义千问兼容密钥（仅本地 `.env` 使用） |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI 兼容接口地址 |
| `LLM_MODEL` | `gpt-4o-mini` | 模型名称 |
| `REDIS_URL` | `redis://localhost:6379/0` | 留空或不可达时自动降级为内存双模 |
| `VITE_API_BASE_URL` | `http://localhost:8000` | 前端开发环境代理目标地址 |

## 3. 快速启动步骤

### 方式 A：零容器快速启动（推荐演示）

```bash
# 1. 后端安装依赖并运行测试/评测
cd backend
uv sync --group dev
uv run ruff check .
uv run pytest -v
uv run python -m content_agent.harness.eval

# 2. 启动 FastAPI 后端
uv run uvicorn content_agent.api.app:app --reload --host 0.0.0.0 --port 8000

# 3. 新开终端启动前端三栏工作台
cd web
npm install
npm run dev
```

打开浏览器访问 Vite 输出的本地地址（默认 `http://localhost:5173`）。

### 方式 B：启用本地 Redis Stack 缓存与历史持久化

```bash
# 在仓库根目录启动 Redis Stack
docker compose up -d
```

随后设置 `REDIS_URL=redis://localhost:6379/0` 启动后端，`/health` 接口中的 `storage_mode` 将显示为 `redis`。

## 4. CLI 交互演示命令

```bash
cd backend
# 查看内置 5 个场景
uv run content-agent-demo --list
# 运行原题油皮刷屏场景
uv run content-agent-demo --scenario oily_skin_burst
# 运行冲突裁决场景
uv run content-agent-demo --scenario promo_vs_qa_conflict
```

## 5. 演示视频建议脚本（2 分钟以内）

1. **0:00–0:20 架构与工程检查**：展示仓库结构、`uv run pytest -v`（24 项全过）与 `uv run python -m content_agent.harness.eval` 评测报告。
2. **0:20–0:50 原题高频刷屏场景**：打开 Web 三栏工作台，选择场景 1（油皮刷屏），点击「SSE 流式推演」，展示左侧输入、中间节点瀑布流与 `tokens_saved`、右侧大字号提词卡。
3. **0:50–1:20 模块冲突裁决演示**：按快捷键 `2` 切换到「福利促单 vs 刷屏答疑」，展示中栏冲突裁决横幅与合并答疑+促单话术。
4. **1:20–1:45 广告法合规护栏与冷却去重**：使用左下角违禁词测试区演示 `全网最低价` 替换与 `根治` 拦截；再次运行非刷屏话题展示命中语义缓存及冷却降权。
5. **1:45–2:00 总结收尾**：展示 CLI Demo 与 `/.well-known/agent.json` A2A 卡片。
