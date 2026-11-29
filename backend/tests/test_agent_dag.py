"""全链路测试：原生异步 DAG、五模块协同、冲突裁决、语义缓存、冷却抑制、超时降级与 MCP 工具。"""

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


async def test_semantic_cache_hit_and_cooldown_suppression() -> None:
    orchestrator = ContentAgentOrchestrator(storage=DualModeStorage(redis_url=""))
    payload = AgentInput.model_validate(SAMPLE_INPUT)

    first = await orchestrator.decide(payload, session_id="s-cache")
    second = await orchestrator.decide(payload, session_id="s-cache")
    assert first.trace.cache_hit is False
    assert second.trace.cache_hit is True

    # 同一话题但只有 1 条非刷屏弹幕且 bypass_cache=True 时，应触发冷却降权
    non_burst_payload = AgentInput.model_validate(
        {
            **SAMPLE_INPUT,
            "弹幕数据": {
                "最近30秒消息": ["油皮能用吗？"],
                "情绪分析": {"高频词": {"油皮": 1}, "负面反馈": []},
            },
        }
    )
    third = await orchestrator.decide(
        non_burst_payload,
        session_id="s-cache",
        bypass_cache=True,
    )
    assert third.debug.cooldown_suppressed is True
    assert "冷却期" in third.output.directive.trigger_reason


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
