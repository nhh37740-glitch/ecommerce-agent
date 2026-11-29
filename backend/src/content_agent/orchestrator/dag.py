"""去重型框架的原生 asyncio 并行 DAG 编排器（支持实时流式透出、超时降级与 Checkpoint）。"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from time import perf_counter, time
from typing import Any, TypeVar

from pydantic import BaseModel, Field

from content_agent.config_loader import (
    DecisionRulesConfig,
    ProductsConfig,
    load_decision_rules,
    load_products_catalog,
)
from content_agent.context.manager import SlidingWindowContextManager
from content_agent.harness import TraceContext
from content_agent.llm.client import MockRuleLlmClient, OpenAICompatibleLlmClient, build_llm_client
from content_agent.modules.compliance import RuleComplianceGuardrail
from content_agent.modules.decision_hub import ConflictRecord, RuleDecisionHub, ScoreBreakdown
from content_agent.modules.interaction import InteractionAnalysis, RuleInteractionModule
from content_agent.modules.selling_point import SellingPointDraft, SellingPointEngine
from content_agent.modules.structure import LiveStructureEngine, StructureRecommendation
from content_agent.schemas import (
    AgentInput,
    AgentOutput,
    DecisionTrace,
    TeleprompterDirective,
)
from content_agent.skills.registry import ProgressiveSkillRegistry
from content_agent.storage.store import DualModeStorage, build_semantic_signature

T = TypeVar("T")


class DecisionDebug(BaseModel):
    """前端与评估器消费的决策透视详情。"""

    storage_mode: str
    llm_provider: str
    llm_model: str = "rule-mock"
    llm_fallback_used: bool = False
    context_summary: str
    raw_danmaku_count: int
    unique_danmaku_count: int
    tokens_loaded: int
    tokens_saved: int
    cooldown_suppressed: bool
    conflict_detected: bool
    conflict_detail: str
    scores: dict[str, float] = Field(default_factory=dict)
    compliance_hits: list[str] = Field(default_factory=list)
    draft_before_compliance: str = ""


class DecisionResult(BaseModel):
    """单次编排执行完整返回对象。"""

    output: AgentOutput
    trace: DecisionTrace
    debug: DecisionDebug


class ContentAgentOrchestrator:
    """原生 asyncio 并行 DAG 决策中枢（含会话无关语义缓存与实时冷却重裁决）。"""

    def __init__(
        self,
        *,
        rules: DecisionRulesConfig | None = None,
        products: ProductsConfig | None = None,
        guardrail: RuleComplianceGuardrail | None = None,
        storage: DualModeStorage | None = None,
        llm_client: MockRuleLlmClient | OpenAICompatibleLlmClient | None = None,
        skill_registry: ProgressiveSkillRegistry | None = None,
        node_timeout_seconds: float = 5.0,
        llm_node_timeout_seconds: float | None = None,
    ) -> None:
        self.rules = rules or load_decision_rules()
        self.products = products or load_products_catalog()
        self.guardrail = guardrail or RuleComplianceGuardrail()
        self.storage = storage or DualModeStorage()
        self.llm = llm_client or build_llm_client()
        self.skill_registry = skill_registry or ProgressiveSkillRegistry()
        self.node_timeout = node_timeout_seconds
        if llm_node_timeout_seconds is not None:
            self.llm_node_timeout = llm_node_timeout_seconds
        elif isinstance(self.llm, OpenAICompatibleLlmClient):
            self.llm_node_timeout = max(self.node_timeout, self.llm.timeout_seconds + 2.0)
        else:
            self.llm_node_timeout = self.node_timeout

        self.context_manager = SlidingWindowContextManager(
            self.storage,
            cooldown_seconds=self.rules.cooldown_seconds,
        )
        self.interaction_module = RuleInteractionModule(self.rules)
        self.structure_engine = LiveStructureEngine(self.rules)
        self.selling_engine = SellingPointEngine(self.products, self.llm)
        self.decision_hub = RuleDecisionHub(self.rules)

    async def _run_node(
        self,
        trace: TraceContext,
        node_name: str,
        coro: Awaitable[T],
        fallback_factory: Callable[[], T],
        *,
        timeout_seconds: float | None = None,
        detail_formatter: Callable[[T], str] | None = None,
    ) -> T:
        start = perf_counter()
        effective_timeout = self.node_timeout if timeout_seconds is None else timeout_seconds
        try:
            result = await asyncio.wait_for(coro, timeout=effective_timeout)
            detail = detail_formatter(result) if detail_formatter is not None else ""
            trace.record_span(node_name, start, status="ok", detail=detail)
            return result
        except Exception as exc:
            trace.record_span(node_name, start, status="fallback", detail=str(exc))
            return fallback_factory()

    async def _execute_dag(
        self,
        payload: AgentInput,
        *,
        session_id: str,
        bypass_cache: bool,
        event_queue: asyncio.Queue[dict[str, Any] | None] | None = None,
    ) -> DecisionResult:
        trace = TraceContext()

        def emit(step_name: str, detail: str, duration_ms: float) -> None:
            if event_queue is not None:
                event_queue.put_nowait(
                    {
                        "event": "step",
                        "run_id": trace.run_id,
                        "node": step_name,
                        "detail": detail,
                        "duration_ms": duration_ms,
                    }
                )

        # 1. Context Engineering
        ctx_start = perf_counter()
        context = await self.context_manager.build_context(payload, session_id=session_id)
        ctx_span = trace.record_span(
            "context_engineering",
            ctx_start,
            detail=context.compressed_summary,
        )
        emit("context_engineering", context.compressed_summary, ctx_span.duration_ms)

        # 2. Parallel Fan-Out: Interaction Analysis || Structure Engine (always runs <1ms)
        interaction, structure = await asyncio.gather(
            self._run_node(
                trace,
                "interaction_analyzer",
                self.interaction_module.analyze(payload.danmaku_data),
                lambda: InteractionAnalysis(
                    intents=["general"],
                    top_topic="",
                    top_count=0,
                    is_burst=False,
                    has_negative_feedback=False,
                    has_purchase_intent=False,
                    negative_items=[],
                    aggregated_topics={},
                ),
            ),
            self._run_node(
                trace,
                "structure_engine",
                self.structure_engine.evaluate(payload.live_state, payload.backend_metrics),
                lambda: StructureRecommendation(
                    current_stage=payload.live_state.current_stage,
                    next_stage="福利促单期",
                    progress_ratio=context.stage_progress_ratio,
                    should_prepare_transition=False,
                    promo_urgency=False,
                    low_conversion_alert=False,
                    low_ctr_alert=False,
                    stage_directive="超时降级：保持当前产品介绍节奏",
                ),
            ),
        )
        emit(
            "parallel_analysis",
            f"互动热点={interaction.top_topic or '无'} | 阶段={structure.current_stage}",
            trace.build_trace().spans[-1].duration_ms,
        )

        # 3. Decision Hub Arbitration (evaluates session cooldown freshly on every request)
        hub_start = perf_counter()
        hub_plan = self.decision_hub.arbitrate(
            context=context,
            interaction=interaction,
            structure=structure,
        )
        hub_span = trace.record_span(
            "decision_hub",
            hub_start,
            detail=f"priority={hub_plan.priority}, conflict={hub_plan.conflict.detected}",
        )
        emit("decision_hub", hub_plan.conflict.resolution, hub_span.duration_ms)

        # 4. Semantic Cache Check (skips LLM generation while keeping fresh session arbitration)
        sig = build_semantic_signature(
            payload,
            burst_threshold=self.rules.burst_threshold,
            top_topic=interaction.top_topic,
            is_burst=interaction.is_burst,
            should_prepare_transition=structure.should_prepare_transition,
            promo_urgency=structure.promo_urgency,
            conflict_detected=hub_plan.conflict.detected,
        )
        cache_start = perf_counter()
        cached: AgentOutput | None = None
        if not bypass_cache:
            cached = await self.storage.get_cached_decision(sig)
        if cached is not None:
            trace.cache_hit = True
            cache_span = trace.record_span("semantic_cache_lookup", cache_start, detail="hit")
            emit(
                "semantic_cache_lookup",
                "语义缓存命中，复用合规话术并应用当前会话冷却策略",
                cache_span.duration_ms,
            )
            re_arbitrated_output = AgentOutput(
                提词指令=TeleprompterDirective(
                    优先级=hub_plan.priority,
                    建议话术=cached.directive.suggested_script,
                    动作建议=cached.directive.action_suggestion,
                    触发原因=hub_plan.trigger_reason,
                    合规检查=cached.directive.compliance_check,
                )
            )
            if interaction.top_topic:
                await self.storage.append_history(
                    session_id,
                    {
                        "topic": interaction.top_topic,
                        "timestamp": time(),
                        "priority": hub_plan.priority,
                    },
                )
            final_trace = trace.build_trace()
            await self.storage.memory_store.save_trace(final_trace)
            return DecisionResult(
                output=re_arbitrated_output,
                trace=final_trace,
                debug=DecisionDebug(
                    storage_mode=self.storage.backend_mode,
                    llm_provider=self.llm.provider_name,
                    llm_model=self.llm.model_name,
                    llm_fallback_used=False,
                    context_summary=context.compressed_summary,
                    raw_danmaku_count=context.raw_message_count,
                    unique_danmaku_count=context.unique_message_count,
                    tokens_loaded=0,
                    tokens_saved=sum(
                        m.estimated_tokens for m in self.skill_registry.list_metadata()
                    ),
                    cooldown_suppressed=hub_plan.cooldown_suppressed,
                    conflict_detected=hub_plan.conflict.detected,
                    conflict_detail=hub_plan.conflict.resolution,
                    scores={
                        "interaction": hub_plan.scores.interaction_score,
                        "structure": hub_plan.scores.structure_score,
                        "sentiment": hub_plan.scores.sentiment_score,
                        "conversion": hub_plan.scores.conversion_score,
                        "total": hub_plan.scores.total_score,
                    },
                    compliance_hits=[],
                    draft_before_compliance=cached.directive.suggested_script,
                ),
            )
        cache_span = trace.record_span("semantic_cache_lookup", cache_start, detail="miss")
        emit(
            "semantic_cache_lookup",
            "缓存未命中，进入渐进 Skill 加载与生成",
            cache_span.duration_ms,
        )

        # 5. Progressive Skill Loading
        skill_start = perf_counter()
        skill_intents = list(interaction.intents)
        if structure.low_conversion_alert or structure.promo_urgency:
            skill_intents.append("stage_closing")
        if structure.should_prepare_transition:
            skill_intents.append("stage_transition")
        skill_selection = self.skill_registry.select_and_load(
            skill_intents,
            structure.current_stage,
        )
        trace.loaded_skills = [item.name for item in skill_selection.loaded_skills]
        skill_span = trace.record_span(
            "skill_progressive_loader",
            skill_start,
            detail=f"loaded={trace.loaded_skills}, saved_tokens={skill_selection.tokens_saved}",
        )
        emit(
            "skill_progressive_loader",
            f"按需加载 {trace.loaded_skills}（节省 {skill_selection.tokens_saved} tokens）",
            skill_span.duration_ms,
        )

        # 6. Selling Point & Script Generation
        conflict_note = hub_plan.conflict.resolution if hub_plan.conflict.detected else ""
        draft = await self._run_node(
            trace,
            "selling_point_builder",
            self.selling_engine.build_draft(
                payload,
                interaction=interaction,
                structure=structure,
                skills=skill_selection.loaded_skills,
                conflict_note=conflict_note,
            ),
            lambda: SellingPointDraft(
                matched_anchor=payload.product_data.product_name,
                matched_benefit="、".join(payload.product_data.benefits) or "日常护肤",
                action_cue=f"展示{payload.product_data.product_name}",
                suggested_script=(
                    f"这款{payload.product_data.product_name}（{payload.product_data.spec}）"
                    f"适合关注{'、'.join(payload.product_data.benefits[:2]) or '日常护理'}的宝宝。"
                ),
                reasoning="selling_point_fallback",
                llm_model="rule-mock",
                llm_fallback_used=True,
            ),
            timeout_seconds=self.llm_node_timeout,
            detail_formatter=lambda item: (
                f"model={item.llm_model}, fallback={item.llm_fallback_used}"
            ),
        )
        selling_ms = trace.build_trace().spans[-1].duration_ms
        emit(
            "selling_point_builder",
            f"卖点锚点={draft.matched_anchor} | model={draft.llm_model}",
            selling_ms,
        )

        # 7. Deterministic Ad-Law Compliance Guardrail
        comp_start = perf_counter()
        compliance_result = self.guardrail.inspect(draft.suggested_script)
        hit_terms = [h.term for h in compliance_result.hits]
        comp_span = trace.record_span(
            "compliance_guardrail",
            comp_start,
            detail=f"status={compliance_result.status}, hits={hit_terms}",
        )
        emit(
            "compliance_guardrail",
            f"合规检查={compliance_result.status}",
            comp_span.duration_ms,
        )

        output = AgentOutput(
            提词指令=TeleprompterDirective(
                优先级=hub_plan.priority,
                建议话术=compliance_result.safe_text,
                动作建议=draft.action_cue,
                触发原因=hub_plan.trigger_reason,
                合规检查=compliance_result.status,
            )
        )

        # 8. Persist Checkpoint, Session Cooldown Memory & Session-Independent Cache Template
        persist_start = perf_counter()
        await self.storage.memory_store.save_checkpoint(
            trace.run_id,
            {
                "session_id": session_id,
                "stage": structure.current_stage,
                "top_topic": interaction.top_topic,
                "priority": hub_plan.priority,
            },
        )
        if interaction.top_topic:
            await self.storage.append_history(
                session_id,
                {
                    "topic": interaction.top_topic,
                    "timestamp": time(),
                    "priority": hub_plan.priority,
                },
            )
        # 写入缓存时不把会话冷却降权固化进公共缓存，跨会话复用时由第 3 步重新裁决优先级。
        cache_payload = output
        if hub_plan.cooldown_suppressed:
            base_plan = self.decision_hub.arbitrate(
                context=context.__class__(
                    session_id=context.session_id,
                    raw_message_count=context.raw_message_count,
                    unique_message_count=context.unique_message_count,
                    deduplicated_messages=context.deduplicated_messages,
                    recent_topics=[],
                    cooldown_topics=set(),
                    stage_progress_ratio=context.stage_progress_ratio,
                    compressed_summary=context.compressed_summary,
                ),
                interaction=interaction,
                structure=structure,
            )
            cache_payload = AgentOutput(
                提词指令=TeleprompterDirective(
                    优先级=base_plan.priority,
                    建议话术=compliance_result.safe_text,
                    动作建议=draft.action_cue,
                    触发原因=base_plan.trigger_reason,
                    合规检查=compliance_result.status,
                )
            )
        await self.storage.set_cached_decision(sig, cache_payload, ttl_seconds=30)
        trace.record_span(
            "memory_and_cache_persist",
            persist_start,
            detail=self.storage.backend_mode,
        )

        final_trace = trace.build_trace()
        await self.storage.memory_store.save_trace(final_trace)

        return DecisionResult(
            output=output,
            trace=final_trace,
            debug=DecisionDebug(
                storage_mode=self.storage.backend_mode,
                llm_provider=self.llm.provider_name,
                llm_model=draft.llm_model,
                llm_fallback_used=draft.llm_fallback_used,
                context_summary=context.compressed_summary,
                raw_danmaku_count=context.raw_message_count,
                unique_danmaku_count=context.unique_message_count,
                tokens_loaded=skill_selection.tokens_loaded,
                tokens_saved=skill_selection.tokens_saved,
                cooldown_suppressed=hub_plan.cooldown_suppressed,
                conflict_detected=hub_plan.conflict.detected,
                conflict_detail=hub_plan.conflict.resolution,
                scores={
                    "interaction": hub_plan.scores.interaction_score,
                    "structure": hub_plan.scores.structure_score,
                    "sentiment": hub_plan.scores.sentiment_score,
                    "conversion": hub_plan.scores.conversion_score,
                    "total": hub_plan.scores.total_score,
                },
                compliance_hits=[hit.term for hit in compliance_result.hits],
                draft_before_compliance=draft.suggested_script,
            ),
        )

    async def decide(
        self,
        payload: AgentInput,
        *,
        session_id: str = "default",
        bypass_cache: bool = False,
    ) -> DecisionResult:
        """执行原生异步 DAG 并返回完整提词决策、Trace 与透视调试信息。"""
        return await self._execute_dag(
            payload,
            session_id=session_id,
            bypass_cache=bypass_cache,
        )

    async def decide_stream(
        self,
        payload: AgentInput,
        *,
        session_id: str = "default",
        bypass_cache: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        """在 DAG 执行过程中实时流式产出各阶段事件，最终输出完整结果（支持取消与异常透传）。"""
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        async def _runner() -> None:
            try:
                result = await self._execute_dag(
                    payload,
                    session_id=session_id,
                    bypass_cache=bypass_cache,
                    event_queue=queue,
                )
                await queue.put(
                    {
                        "event": "result",
                        "run_id": result.trace.run_id,
                        "data": result.model_dump(by_alias=True),
                    }
                )
            except BaseException as exc:
                await queue.put({"event": "error", "error": exc})
            finally:
                await queue.put(None)

        task = asyncio.create_task(_runner())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                if item.get("event") == "error":
                    raise item["error"]
                yield item
        finally:
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass


__all__ = [
    "ConflictRecord",
    "ContentAgentOrchestrator",
    "DecisionDebug",
    "DecisionResult",
    "ScoreBreakdown",
]
