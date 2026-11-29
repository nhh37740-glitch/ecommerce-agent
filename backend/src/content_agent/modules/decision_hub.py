"""决策融合中枢：多源输入优先级打分、模块冲突消解与提词冷却抑制。"""

from dataclasses import dataclass
from typing import Literal

from content_agent.config_loader import DecisionRulesConfig
from content_agent.context.manager import ContextSnapshot
from content_agent.modules.interaction import InteractionAnalysis
from content_agent.modules.structure import StructureRecommendation


@dataclass(frozen=True)
class ConflictRecord:
    """模块间冲突及裁决依据。"""

    detected: bool
    conflict_type: str
    policy_used: str
    resolution: str


@dataclass(frozen=True)
class ScoreBreakdown:
    """多源输入优先级打分明细。"""

    interaction_score: float
    structure_score: float
    sentiment_score: float
    conversion_score: float
    total_score: float


@dataclass(frozen=True)
class HubPlan:
    """决策中枢输出的优先级、冲突裁决与触发原因。"""

    priority: Literal["高", "中", "低"]
    trigger_reason: str
    cooldown_suppressed: bool
    conflict: ConflictRecord
    scores: ScoreBreakdown


_QA_OR_OBJECTION_INTENTS = frozenset(
    {
        "question",
        "ingredient",
        "skin_type",
        "sample_request",
        "negative_price",
        "comparison",
    }
)


class RuleDecisionHub:
    """基于可配置 YAML 权重与冲突策略的决策融合中枢。"""

    def __init__(self, rules: DecisionRulesConfig) -> None:
        self._rules = rules

    def arbitrate(
        self,
        *,
        context: ContextSnapshot,
        interaction: InteractionAnalysis,
        structure: StructureRecommendation,
    ) -> HubPlan:
        """融合多源打分、检测阶段与互动冲突并输出优先级计划。"""
        weights = self._rules.scoring_weights
        stage_factor = self._rules.stage_weights.get(structure.current_stage, 0.8)

        interaction_score = round(
            (weights.burst_bonus if interaction.is_burst else 0.0)
            + interaction.top_count * weights.question_per_mention,
            2,
        )
        structure_score = round(
            (weights.stage_urgency_boost if structure.promo_urgency else 12.0) * stage_factor,
            2,
        )
        sentiment_score = round(
            weights.negative_sentiment_boost if interaction.has_negative_feedback else 0.0,
            2,
        )
        conversion_score = round(
            (weights.purchase_intent_boost if interaction.has_purchase_intent else 0.0)
            + (
                weights.low_conversion_boost
                if (structure.low_conversion_alert or structure.low_ctr_alert)
                else 0.0
            ),
            2,
        )

        raw_total = round(
            interaction_score + structure_score + sentiment_score + conversion_score,
            2,
        )

        # 检测冲突：结构引擎要求促单/转场 vs 互动模块出现高频答疑或价格异议（排除纯下单意向）。
        has_qa_intent = bool(set(interaction.intents) & _QA_OR_OBJECTION_INTENTS)
        has_qa_need = (
            bool(interaction.top_topic)
            and has_qa_intent
            and (
                interaction.is_burst
                or interaction.top_count >= 2
                or interaction.has_negative_feedback
            )
        )
        conflict_detected = structure.promo_urgency and has_qa_need
        policy = self._rules.conflict_policies.stage_promo_vs_high_freq_qa

        if conflict_detected:
            if policy == "qa_first":
                resolution = f"优先回应弹幕热点「{interaction.top_topic}」，暂缓硬切换促单"
            elif policy == "promo_first":
                resolution = f"以阶段目标为准推进「{structure.next_stage}」，话术保留简短承接"
            else:
                resolution = (
                    f"融合策略：先精准回应「{interaction.top_topic}」再顺势引导"
                    f"「{structure.current_stage}」下单转化"
                )
            conflict = ConflictRecord(
                detected=True,
                conflict_type="阶段促单节奏 vs 弹幕高频答疑",
                policy_used=policy,
                resolution=resolution,
            )
        else:
            conflict = ConflictRecord(
                detected=False,
                conflict_type="无冲突",
                policy_used=policy,
                resolution="各模块信号一致，按最高权重信号输出提词",
            )

        # 冷却去重抑制：若同一非刷屏话题在冷却窗口内刚刚提示过，降低优先级避免刷屏干扰主播。
        cooldown_suppressed = (
            bool(interaction.top_topic)
            and interaction.top_topic in context.cooldown_topics
            and not interaction.is_burst
        )
        effective_score = max(0.0, round(raw_total - (30.0 if cooldown_suppressed else 0.0), 2))

        if effective_score >= self._rules.priority_thresholds.high or interaction.is_burst:
            priority: Literal["高", "中", "低"] = "高"
        elif effective_score >= self._rules.priority_thresholds.medium:
            priority = "中"
        else:
            priority = "低"

        if cooldown_suppressed:
            priority = "低" if effective_score < self._rules.priority_thresholds.medium else "中"

        if conflict.detected:
            trigger_reason = (
                f"冲突裁决({policy}): 弹幕热点({interaction.top_topic}) + "
                f"{structure.current_stage}转化引导"
            )
        elif interaction.is_burst and interaction.top_topic:
            trigger_reason = f"弹幕高频问题:{interaction.top_topic}"
        elif interaction.has_negative_feedback and interaction.negative_items:
            trigger_reason = f"负面反馈响应:{interaction.negative_items[0]}"
        elif structure.low_conversion_alert:
            trigger_reason = "后台转化率偏低:触发促单与卖点强化"
        elif structure.should_prepare_transition:
            pct = int(structure.progress_ratio * 100)
            trigger_reason = f"直播进度{pct}%:准备进入{structure.next_stage}"
        elif interaction.top_topic:
            trigger_reason = f"弹幕关注话题:{interaction.top_topic}"
        else:
            trigger_reason = f"阶段常规节奏:{structure.current_stage}"

        if cooldown_suppressed:
            trigger_reason = f"{trigger_reason}（冷却期降权防重复）"

        return HubPlan(
            priority=priority,
            trigger_reason=trigger_reason,
            cooldown_suppressed=cooldown_suppressed,
            conflict=conflict,
            scores=ScoreBreakdown(
                interaction_score=interaction_score,
                structure_score=structure_score,
                sentiment_score=sentiment_score,
                conversion_score=conversion_score,
                total_score=effective_score,
            ),
        )
