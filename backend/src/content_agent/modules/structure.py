"""直播内容结构引擎：管理直播阶段划分、时间进度与后台指标节奏信号。"""

import re
from dataclasses import dataclass

from content_agent.config_loader import DecisionRulesConfig
from content_agent.schemas import BackendMetrics, LiveStreamState

STAGE_SEQUENCE: tuple[str, ...] = (
    "开场引流期",
    "产品讲解期",
    "痛点答疑期",
    "福利促单期",
    "尾声复盘期",
)


@dataclass(frozen=True)
class StructureRecommendation:
    """结构引擎输出的当前阶段状态与节奏提醒。"""

    current_stage: str
    next_stage: str
    progress_ratio: float
    should_prepare_transition: bool
    promo_urgency: bool
    low_conversion_alert: bool
    low_ctr_alert: bool
    stage_directive: str


def _parse_percent(raw: str) -> float | None:
    match = re.search(r"(\d+(?:\.\d+)?)\s*%", raw)
    return float(match.group(1)) if match else None


class LiveStructureEngine:
    """直播阶段划分与转化节奏规划引擎。"""

    def __init__(self, rules: DecisionRulesConfig) -> None:
        self._rules = rules

    def _next_stage(self, current: str) -> str:
        if current in STAGE_SEQUENCE:
            idx = STAGE_SEQUENCE.index(current)
            if idx + 1 < len(STAGE_SEQUENCE):
                return STAGE_SEQUENCE[idx + 1]
            return "本场总结收尾"
        return "福利促单期"

    async def evaluate(
        self,
        live_state: LiveStreamState,
        metrics: BackendMetrics,
    ) -> StructureRecommendation:
        """评估直播时间占比与转化指标，输出阶段准备或促单提醒。"""
        ratio = round(live_state.elapsed_seconds / live_state.planned_duration_seconds, 3)
        next_stage = self._next_stage(live_state.current_stage)
        should_transition = ratio >= self._rules.stage_transition_ratio

        conversion_val = _parse_percent(metrics.conversion_rate)
        ctr_val = _parse_percent(metrics.cart_click_rate)
        low_conversion = (
            conversion_val is not None and conversion_val < self._rules.low_conversion_threshold
        )
        low_ctr = (
            ctr_val is not None
            and "上升" not in metrics.cart_click_rate
            and ctr_val < self._rules.low_ctr_threshold
        )

        promo_urgency = (
            "促单" in live_state.current_stage
            or should_transition
            or low_conversion
        )

        if "促单" in live_state.current_stage:
            directive = f"当前处于{live_state.current_stage}，建议突出限时组合权益引导下单"
        elif should_transition:
            directive = f"直播进度已达{int(ratio * 100)}%，建议准备切换至{next_stage}"
        elif low_conversion:
            directive = f"当前转化率({metrics.conversion_rate})偏低，建议强化价值锚点并引导加购"
        elif low_ctr:
            directive = f"购物车点击偏弱({metrics.cart_click_rate})，建议口播引导点击1号链接"
        else:
            directive = f"保持{live_state.current_stage}节奏，围绕核心卖点承接公屏反馈"

        return StructureRecommendation(
            current_stage=live_state.current_stage,
            next_stage=next_stage,
            progress_ratio=ratio,
            should_prepare_transition=should_transition,
            promo_urgency=promo_urgency,
            low_conversion_alert=low_conversion,
            low_ctr_alert=low_ctr,
            stage_directive=directive,
        )
