"""全链路测试：原生异步 DAG、五模块协同、冲突裁决、语义缓存、冷却抑制、实时流式与 MCP 工具。"""

import asyncio
import json

from content_agent.llm.client import MockRuleLlmClient
from content_agent.mcp_server import create_mcp_server
from content_agent.orchestrator.dag import ContentAgentOrchestrator
from content_agent.schemas import AgentInput, ProductData
from content_agent.skills.registry import ProgressiveSkillRegistry
from content_agent.storage.store import DualModeStorage

SAMPLE_INPUT = {
    "直播状态": {
        "当前阶段": "产品讲解期",
        "已直播时长": 900,
        "计划总时长": 3600,
        "当前产品": "精华液_sku_12345",
    },
    "弹幕数据": {
        "最近30秒消息": [
            "油皮能用吗？",
            "有没有小样？",
            "价格太贵了",
            "油皮能用吗？",
            "和XX大牌比怎么样？",
            "油皮能用吗？",
        ],
        "情绪分析": {
            "高频词": {"油皮": 3, "价格": 2, "小样": 1},
            "负面反馈": ["价格太贵了"],
        },
    },
    "商品数据": {
        "sku_id": "12345",
        "产品名称": "控油修护精华液",
        "规格": "30ml",
        "价格": 350,
        "成分": ["水杨酸", "烟酰胺", "透明质酸"],
        "功效": ["控油", "修护", "保湿"],
    },
    "后台数据": {
        "在线人数": 1250,
        "购物车点击率": "上升5%",
        "转化率": "2.3%",
    },
}


async def test_discussion_5_sample_decision_flow() -> None:
    orchestrator = ContentAgentOrchestrator(
        storage=DualModeStorage(redis_url=""),
        llm_client=MockRuleLlmClient(),
    )
    payload = AgentInput.model_validate(SAMPLE_INPUT)
    result = await orchestrator.decide(payload, session_id="s1")

    directive = result.output.directive
    assert directive.priority == "高"
    assert "水杨酸" in directive.suggested_script
    assert directive.compliance_check == "通过"
    assert "油皮" in directive.trigger_reason
    assert len(result.trace.spans) >= 6
    assert result.debug.tokens_saved > 0
    assert result.debug.storage_mode == "memory_fallback"


async def test_conflict_arbitration_between_promo_and_high_freq_qa() -> None:
    orchestrator = ContentAgentOrchestrator(storage=DualModeStorage(redis_url=""))
    conflict_payload = {
        **SAMPLE_INPUT,
        "直播状态": {
            "当前阶段": "福利促单期",
            "已直播时长": 3100,
            "计划总时长": 3600,
            "当前产品": "精华液_sku_12345",
        },
    }
    result = await orchestrator.decide(
        AgentInput.model_validate(conflict_payload),
        session_id="s-conflict",
    )

    assert result.debug.conflict_detected is True
    assert "冲突裁决" in result.output.directive.trigger_reason
    assert "水杨酸" in result.output.directive.suggested_script
    assert "链接" in result.output.directive.suggested_script


async def test_compliance_rewrites_prohibited_words_in_pipeline() -> None:
    class DirtyDraftLlm(MockRuleLlmClient):
        async def generate_draft(self, payload, **kwargs):  # type: ignore[override]
            draft = await super().generate_draft(payload, **kwargs)
            return draft.model_copy(
                update={
                    "suggested_script": "这款精华全网最低价，绝对有效，两天就不出油！"
                }
            )

    orchestrator = ContentAgentOrchestrator(
        storage=DualModeStorage(redis_url=""),
        llm_client=DirtyDraftLlm(),
    )
    result = await orchestrator.decide(
        AgentInput.model_validate(SAMPLE_INPUT),
        session_id="s-dirty",
    )
    assert result.output.directive.compliance_check == "已替换违规词"
    assert "全网最低价" not in result.output.directive.suggested_script
    assert "绝对有效" not in result.output.directive.suggested_script
    assert "全网最低价" in result.debug.compliance_hits


async def test_semantic_cache_hit_and_cooldown_re_arbitration() -> None:
    orchestrator = ContentAgentOrchestrator(storage=DualModeStorage(redis_url=""))
    non_burst_payload = AgentInput.model_validate(
        {
            **SAMPLE_INPUT,
            "弹幕数据": {
                "最近30秒消息": ["油皮能用吗？"],
                "情绪分析": {"高频词": {"油皮": 1}, "负面反馈": []},
            },
        }
    )

    # 1) 同会话首次非刷屏请求：未命中缓存，正常输出
    first = await orchestrator.decide(non_burst_payload, session_id="s-cache")
    assert first.trace.cache_hit is False
    assert first.debug.cooldown_suppressed is False

    # 2) 同会话再次发送相同请求：即使命中语义缓存，也必须重新执行会话冷却降权
    second = await orchestrator.decide(non_burst_payload, session_id="s-cache")
    assert second.trace.cache_hit is True
    assert second.debug.cooldown_suppressed is True
    assert "冷却期" in second.output.directive.trigger_reason

    # 3) 跨会话请求同一内容：命中缓存但不受 s-cache 会话冷却污染
    third = await orchestrator.decide(non_burst_payload, session_id="s-fresh")
    assert third.trace.cache_hit is True
    assert third.debug.cooldown_suppressed is False

    # 4) 从 1 条升级到 3 条刷屏消息时，缓存必须区分刷屏状态而不是返回低优旧缓存
    burst_res = await orchestrator.decide(
        AgentInput.model_validate(SAMPLE_INPUT),
        session_id="s-cache",
    )
    assert burst_res.trace.cache_hit is False
    assert burst_res.output.directive.priority == "高"

    # 5) 等频话题顺序反转与跨越转场阈值时，严禁误命中旧话题/旧节奏缓存
    oily_first = AgentInput.model_validate(
        {
            **SAMPLE_INPUT,
            "弹幕数据": {
                "最近30秒消息": ["油皮能用吗？", "干皮能用吗？"],
                "情绪分析": {"高频词": {}, "负面反馈": []},
            },
        }
    )
    dry_first = AgentInput.model_validate(
        {
            **SAMPLE_INPUT,
            "弹幕数据": {
                "最近30秒消息": ["干皮能用吗？", "油皮能用吗？"],
                "情绪分析": {"高频词": {}, "负面反馈": []},
            },
        }
    )
    r_oily = await orchestrator.decide(oily_first, session_id="s-topic-1")
    r_dry = await orchestrator.decide(dry_first, session_id="s-topic-2")
    assert r_dry.trace.cache_hit is False
    assert "油皮" in r_oily.output.directive.trigger_reason
    assert "干皮" in r_dry.output.directive.trigger_reason

    before_trans = AgentInput.model_validate(
        {
            **SAMPLE_INPUT,
            "直播状态": {
                "当前阶段": "产品讲解期",
                "已直播时长": 2800,
                "计划总时长": 3600,
                "当前产品": "精华液_sku_12345",
            },
            "弹幕数据": {
                "最近30秒消息": [],
                "情绪分析": {"高频词": {}, "负面反馈": []},
            },
        }
    )
    after_trans = AgentInput.model_validate(
        {
            **before_trans.model_dump(by_alias=True),
            "直播状态": {
                "当前阶段": "产品讲解期",
                "已直播时长": 2820,
                "计划总时长": 3600,
                "当前产品": "精华液_sku_12345",
            },
        }
    )
    r_before = await orchestrator.decide(before_trans, session_id="s-trans-1")
    r_after = await orchestrator.decide(after_trans, session_id="s-trans-2")
    assert r_before.trace.cache_hit is False
    assert r_after.trace.cache_hit is False
    assert "痛点答疑期" in r_after.output.directive.trigger_reason


async def test_decide_stream_emits_steps_incrementally() -> None:
    gate = asyncio.Event()

    class GatedLlm(MockRuleLlmClient):
        async def generate_draft(self, payload: AgentInput, **kwargs):  # type: ignore[override]
            await gate.wait()
            return await super().generate_draft(payload, **kwargs)

    orchestrator = ContentAgentOrchestrator(
        storage=DualModeStorage(redis_url=""),
        llm_client=GatedLlm(),
        node_timeout_seconds=2.0,
    )
    stream = orchestrator.decide_stream(
        AgentInput.model_validate(SAMPLE_INPUT),
        session_id="s-stream",
    )
    first_event = await asyncio.wait_for(anext(stream), timeout=0.5)
    assert first_event["event"] == "step"
    assert first_event["node"] == "context_engineering"

    gate.set()
    events = [first_event]
    async for ev in stream:
        events.append(ev)
    assert events[-1]["event"] == "result"


async def test_node_timeout_triggers_graceful_fallback() -> None:
    class SlowLlm(MockRuleLlmClient):
        async def generate_draft(self, payload: AgentInput, **kwargs):  # type: ignore[override]
            await asyncio.sleep(0.2)
            return await super().generate_draft(payload, **kwargs)

    orchestrator = ContentAgentOrchestrator(
        storage=DualModeStorage(redis_url=""),
        llm_client=SlowLlm(),
        node_timeout_seconds=0.02,
    )
    result = await orchestrator.decide(AgentInput.model_validate(SAMPLE_INPUT), session_id="s-slow")
    selling_spans = [s for s in result.trace.spans if s.node == "selling_point_builder"]
    assert selling_spans and selling_spans[0].status == "fallback"
    assert result.output.directive.compliance_check == "通过"


async def test_progressive_skills_and_mcp_tools() -> None:
    registry = ProgressiveSkillRegistry()
    selected = registry.select_and_load(["question"], "产品讲解期")
    assert [s.name for s in selected.loaded_skills] == ["product-qa"]
    assert selected.tokens_saved > 0

    server = create_mcp_server(ContentAgentOrchestrator(storage=DualModeStorage(redis_url="")))
    tools = await server.list_tools()
    assert {t.name for t in tools} == {
        "get_agent_capabilities",
        "lookup_product_catalog",
        "check_ad_compliance",
        "decide_teleprompter",
    }

    cap_res = await server.call_tool("get_agent_capabilities", {})
    assert "content-agent-tools" in json.dumps(cap_res, default=str)

    prod_res = await server.call_tool("lookup_product_catalog", {"sku_id": "12345"})
    assert "控油修护精华液" in json.dumps(prod_res, ensure_ascii=False, default=str)

    comp_res = await server.call_tool("check_ad_compliance", {"text": "全网最低价"})
    assert "直播间专属优惠价" in json.dumps(comp_res, ensure_ascii=False, default=str)

    dec_res = await server.call_tool(
        "decide_teleprompter",
        {"payload": SAMPLE_INPUT, "session_id": "mcp-test"},
    )
    assert "提词指令" in json.dumps(dec_res, ensure_ascii=False, default=str)
    assert ProductData.model_validate(SAMPLE_INPUT["商品数据"]).sku_id == "12345"
