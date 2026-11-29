# ContentAgent 架构设计文档

## 1. 背景与系统目标

面向直播电商场景，解决传统直播中“内容不可控、转化节奏依赖主播个人经验、广告法合规风险高、弹幕热点响应滞后”四大痛点。系统接收多源实时输入（直播阶段与时长、30 秒弹幕窗口、商品参数、后台转化指标），通过五大模块并行协同与原生异步 DAG 编排，输出可直接口播的结构化提词指令。

## 2. 模块划分与核心职责

| 模块 | 实现文件 | 核心职责 |
| --- | --- | --- |
| 直播内容结构引擎 | `backend/src/content_agent/modules/structure.py` | 阶段序列管理（开场/讲解/答疑/促单/尾声）、进度占比计算、转场阈值提醒及低转化/低点击预警 |
| 互动理解与内容调整 | `backend/src/content_agent/modules/interaction.py` | 弹幕实时语义意图识别（提问/价格异议/对比/小样/购买意向）、高频问题聚合与刷屏高优标记 |
| 商品成交卖点拆解 | `backend/src/content_agent/modules/selling_point.py` | 对接商品库参数向消费利益点映射，结合渐进加载的 Skill SOP 调用多模型客户端生成话术与动作建议 |
| 内容合规约束模块 | `backend/src/content_agent/modules/compliance.py` | 基于纯 Python Aho-Corasick 自动机与 126 条广告法违禁词库执行毫秒级拦截（`block`）与安全替换（`rewrite`） |
| 决策融合中枢与编排器 | `backend/src/content_agent/modules/decision_hub.py`<br>`backend/src/content_agent/orchestrator/dag.py` | 可配置 YAML 权重打分、模块冲突裁决、会话冷却去重与原生 `asyncio` 并行 DAG 执行 |

## 3. 原生异步 DAG 数据流转图

```mermaid
flowchart TD
    IN["多源输入 (直播状态 / 弹幕 / 商品 / 后台)"] --> CTX["1. Context Engineering (30s窗口去重与冷却状态)"]
    CTX --> PAR["2. asyncio.gather 并行扇出 (含节点超时降级)"]
    PAR --> INT["互动理解模块 (意图与刷屏识别)"]
    PAR --> STR["直播结构引擎 (阶段进度与转化预警)"]
    INT --> HUB["3. Decision Hub (权重打分 / 冲突裁决 / 冷却抑制)"]
    STR --> HUB
    HUB --> CACHE{"4. 语义缓存查重 (严格决策边界前缀)"}
    CACHE -- "HIT (跳过LLM生成)" --> RE["复用合规话术并应用当前会话冷却结果"]
    CACHE -- "MISS" --> SKILL["5. Skills 渐进加载 (按意图按需注入 SOP)"]
    SKILL --> SELL["6. 卖点拆解与多模型生成 (JSON 自愈与规则降级)"]
    SELL --> GUARD["7. Aho-Corasick 确定性合规双门禁 (126 词库)"]
    GUARD --> PERSIST["8. Checkpoint / 会话记忆 / 缓存持久化"]
    RE --> OUT["输出提词指令 + run_id Trace + 透视调试"]
    PERSIST --> OUT
```

## 4. 关键工程设计与技术权衡

1. **去重型框架，原生 `asyncio` 编排**：不引入黑盒胶水层，手写 `_run_node` 超时熔断降级（`asyncio.wait_for`）、`decide_stream` 队列增量事件推送（`asyncio.Queue`）与 Checkpoint 状态保存，确保节点耗时、错误路径与可控性完全透明。
2. **Context Engineering 与会话冷却**：`SlidingWindowContextManager` 对 30 秒弹幕做 Counter 去重压缩并注入会话冷却窗口；相同非刷屏话题在 20 秒冷却期内自动降权，避免反复提示干扰主播，但若弹幕升级为刷屏（`>= 3` 次）则立即解除冷却恢复高优。
3. **语义缓存边界隔离**：`build_semantic_signature` 在缓存键前缀中严格固化直播阶段、SKU、解析后焦点话题、刷屏标记、转场阈值状态、促单紧迫度与冲突标记，且缓存仅保存会话无关的话术模板；跨会话或同会话命中缓存后仍会执行亚毫秒级的 `Decision Hub` 冷却重裁决。
4. **Skills 渐进加载（Progressive Loading）**：将直播 SOP 拆分为 `product-qa`、`price-objection`、`promo-closing`、`compliance-rewrite`、`stage-transition` 五个独立 YAML Skill，先扫描轻量索引，路由命中后再按需注入上下文。
5. **双协议外部暴露（MCP + A2A）**：通过官方 `mcp` v2 `MCPServer` 对内暴露能力查询、商品查询、广告法检测与实时提词 4 个工具；通过 `/.well-known/agent.json` 对外声明 A2A 能力卡片与流式端点。
6. **双模存储与多模型抽象**：`DualModeStorage` 优先连接 Redis（语义缓存与历史记忆），未配置或不可达时无缝回退本地内存；`OpenAICompatibleLlmClient` 支持 JSON Schema 校验失败自愈重试并在异常时自动降级至零密钥 `MockRuleLlmClient`。

## 5. 自动化 Eval 实测指标

在 Mock 规则生成 + 内存双模条件下，运行 `uv run python -m content_agent.harness.eval`（24 场景金标数据集）实测结果如下：

| 指标 | 实测结果 |
| --- | --- |
| 总评测场景数 | 24（DAG 20 + 合规专项 4） |
| 全用例通过率 | 24/24 (100.0%) |
| 优先级判定准确率 | 100.0% |
| 触发原因与意图匹配率 | 100.0% |
| 模块冲突裁决准确率 | 100.0% |
| 广告法违禁词拦截/改写召回率 | 100.0% |
| 语义缓存命中准确率（重复场景） | 100.0% |
| 会话冷却防重复准确率 | 100.0% |
| 渐进 Skills 平均节省 Token（缓存未命中路径） | 569.7 tokens/req |
| P50 端到端决策延迟（Mock 规则路径） | 0.374 ms |
| P95 端到端决策延迟（Mock 规则路径） | 0.515 ms |
