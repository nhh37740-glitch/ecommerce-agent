# ContentAgent API 与协议接口文档

## 1. 基础信息

- 默认服务地址：`http://localhost:8000`
- 数据校验：全部请求与响应均采用 `Pydantic v2` 强类型校验（字段支持中文别名及英文属性名双向映射）。

## 2. REST 与 SSE 接口清单

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `GET` | `/health` | 健康检查（返回运行模式、LLM Provider 与词库规模） |
| `POST` | `/api/v1/decide` | 执行完整 DAG，返回 `output`、`trace` 与 `debug` |
| `POST` | `/api/v1/decide/raw` | 返回极简标准格式 `{ "提词指令": { ... } }` |
| `POST` | `/api/v1/decide/stream` | SSE（`text/event-stream`）实时增量推送 `step` 与 `result` 事件 |
| `POST` | `/api/v1/compliance/check` | 独立运行 Aho-Corasick 广告法违禁词检测与替换 |
| `GET` | `/api/v1/scenarios` | 获取内置 5 个直播演示场景 |
| `GET` | `/api/v1/products` | 获取已加载的商品参数库 |
| `GET` | `/api/v1/rules` | 获取当前生效的决策规则权重与冲突策略 |
| `GET` | `/api/v1/traces/{run_id}` | 按 `run_id` 查询全链路节点耗时 Trace |
| `GET` | `/.well-known/agent.json` | A2A 发现卡片 |

## 3. 核心输入与输出契约示例

### 请求体（`POST /api/v1/decide/raw`）

查询参数（可选）：`session_id`（默认 `api-raw`）、`bypass_cache`（默认 `false`）。

```json
{
  "直播状态": {
    "当前阶段": "产品讲解期",
    "已直播时长": 900,
    "计划总时长": 3600,
    "当前产品": "精华液_sku_12345"
  },
  "弹幕数据": {
    "最近30秒消息": [
      "油皮能用吗？",
      "有没有小样？",
      "价格太贵了",
      "油皮能用吗？",
      "和XX大牌比怎么样？",
      "油皮能用吗？"
    ],
    "情绪分析": {
      "高频词": { "油皮": 3, "价格": 2, "小样": 1 },
      "负面反馈": ["价格太贵了"]
    }
  },
  "商品数据": {
    "sku_id": "12345",
    "产品名称": "控油修护精华液",
    "规格": "30ml",
    "价格": 350,
    "成分": ["水杨酸", "烟酰胺", "透明质酸"],
    "功效": ["控油", "修护", "保湿"]
  },
  "后台数据": {
    "在线人数": 1250,
    "购物车点击率": "上升5%",
    "转化率": "2.3%"
  }
}
```

### 极简响应（`200 OK`）

```json
{
  "提词指令": {
    "优先级": "高",
    "建议话术": "很多宝宝在问油皮适用性，这款控油修护精华液特意添加了水杨酸、烟酰胺，核心添加水杨酸搭配烟酰胺，专为容易出油的肤质调配，控油同时配合透明质酸保持水润不拔干。",
    "动作建议": "拿起产品展示成分表与质地流动性",
    "触发原因": "弹幕高频问题:油皮适用性",
    "合规检查": "通过"
  }
}
```

## 4. 流式推送（`POST /api/v1/decide/stream`）

响应类型为 `text/event-stream`，按节点完成顺序逐条推送事件：

```text
event: step
data: {"event":"step","run_id":"...","node":"context_engineering","detail":"...","duration_ms":0.09}

event: step
data: {"event":"step","run_id":"...","node":"parallel_analysis","detail":"...","duration_ms":0.16}

event: result
data: {"event":"result","run_id":"...","data":{"output":{"提词指令":{...}},"trace":{...},"debug":{...}}}
```

## 5. 独立合规检测与错误码

`POST /api/v1/compliance/check` 请求体 `{ "text": "这款精华全网最低价，绝对有效！" }`，返回 `status`（`通过` / `已替换违规词` / `拦截`）、`safe_text` 与命中的 `hits` 明细。

- `422 Unprocessable Entity`：请求 JSON 缺少必填字段或数值越界（如 `已直播时长 < 0` 或 `计划总时长 <= 0`）。
- `404 Not Found`：调用 `GET /api/v1/traces/{run_id}` 时未找到对应追踪记录。

## 6. MCP 标准工具清单（`MCPServer`）

通过 `content_agent.mcp_server.create_mcp_server()` 注册以下 4 个标准工具：

1. `get_agent_capabilities()`：返回版本、存储模式、五大核心模块及 Skills 列表。
2. `lookup_product_catalog(sku_id)`：检索商品参数、成分利益点与高频 FAQ 话术锚点。
3. `check_ad_compliance(text)`：运行 AC 自动机广告法检测与安全替换。
4. `decide_teleprompter(payload, session_id)`：执行完整 DAG 并返回提词指令与 `DecisionTrace`。
