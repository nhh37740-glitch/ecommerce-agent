"""互动理解与内容调整模块：弹幕实时语义意图识别、高频问题聚合与刷屏优先级标记。"""

from collections import Counter
from dataclasses import dataclass

from content_agent.config_loader import DecisionRulesConfig
from content_agent.schemas import DanmakuData

_INTENT_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("negative_price", ("太贵", "贵了", "价格", "优惠", "划算", "降价", "便宜")),
    ("comparison", ("大牌", "对比", "区别", "比怎么样", "平替")),
    ("sample_request", ("小样", "试用", "赠品", "正装")),
    ("purchase_intent", ("怎么买", "拍下", "链接", "下单", "已拍", "抢", "库存", "几号")),
    ("question", ("能用吗", "适合", "成分", "怎么用", "效果", "油皮", "干皮", "敏感肌")),
)

_TOPIC_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("油皮适用性", ("油皮", "出油", "控油", "痘肌")),
    ("干皮适用性", ("干皮", "起皮", "卡粉", "保湿")),
    ("敏感肌适用性", ("敏感", "刺激", "泛红", "温和")),
    ("价格与性价比", ("太贵", "价格", "贵了", "划算", "优惠")),
    ("大牌对比", ("大牌", "比怎么样", "对比", "平替")),
    ("小样与赠品", ("小样", "试用", "赠品")),
    ("下单与链接指引", ("链接", "怎么买", "下单", "几号", "库存")),
)


@dataclass(frozen=True)
class InteractionAnalysis:
    """互动理解模块输出摘要。"""

    intents: list[str]
    top_topic: str
    top_count: int
    is_burst: bool
    has_negative_feedback: bool
    has_purchase_intent: bool
    negative_items: list[str]
    aggregated_topics: dict[str, int]


def _classify_message_intents(text: str) -> list[str]:
    matched: list[str] = []
    for intent, keywords in _INTENT_KEYWORDS:
        if any(kw in text for kw in keywords):
            matched.append(intent)
    if not matched and ("？" in text or "?" in text):
        matched.append("question")
    return matched or ["general"]


def _extract_topic(text: str) -> str:
    for topic, keywords in _TOPIC_KEYWORDS:
        if any(kw in text for kw in keywords):
            return topic
    return text.rstrip("？?！!。 ")[:16]


class RuleInteractionModule:
    """基于语义关键词映射与滑动窗口聚合的实时弹幕分析模块。"""

    def __init__(self, rules: DecisionRulesConfig) -> None:
        self._rules = rules

    async def analyze(self, danmaku: DanmakuData) -> InteractionAnalysis:
        """分析最近 30 秒弹幕、情绪高频词与负面反馈。"""
        intent_counts: Counter[str] = Counter()
        topic_counts: Counter[str] = Counter()

        for msg in danmaku.recent_30s_messages:
            clean = msg.strip()
            if not clean:
                continue
            for intent in _classify_message_intents(clean):
                intent_counts[intent] += 1
            topic_counts[_extract_topic(clean)] += 1

        # 融合上游传入的情绪分析高频词，避免遗漏窗口边缘热点。
        for word, count in danmaku.sentiment_analysis.hot_keywords.items():
            mapped_topic = _extract_topic(word)
            if count > topic_counts[mapped_topic]:
                topic_counts[mapped_topic] = count
            for intent in _classify_message_intents(word):
                if intent != "general":
                    intent_counts[intent] += 1

        for neg in danmaku.sentiment_analysis.negative_feedback:
            for intent in _classify_message_intents(neg):
                intent_counts[intent] += 1

        top_topic = ""
        top_count = 0
        if topic_counts:
            top_topic, top_count = topic_counts.most_common(1)[0]

        intents = [intent for intent, _ in intent_counts.most_common() if intent != "general"]
        if not intents:
            intents = ["general"]

        is_burst = top_count >= self._rules.burst_threshold
        has_negative = bool(danmaku.sentiment_analysis.negative_feedback) or (
            "negative_price" in intents
        )
        has_purchase = "purchase_intent" in intents

        return InteractionAnalysis(
            intents=intents,
            top_topic=top_topic,
            top_count=top_count,
            is_burst=is_burst,
            has_negative_feedback=has_negative,
            has_purchase_intent=has_purchase,
            negative_items=list(danmaku.sentiment_analysis.negative_feedback),
            aggregated_topics=dict(topic_counts),
        )
