"""Context Engineering：30 秒弹幕滑动窗口去重、冷却记忆与压缩上下文构建。"""

from collections import Counter
from dataclasses import dataclass
from time import time

from content_agent.protocols import MemoryStore
from content_agent.schemas import AgentInput


@dataclass(frozen=True)
class ContextSnapshot:
    """经过降噪与冷却计算的高信噪比上下文快照。"""

    session_id: str
    raw_message_count: int
    unique_message_count: int
    deduplicated_messages: list[tuple[str, int]]
    recent_topics: list[str]
    cooldown_topics: set[str]
    stage_progress_ratio: float
    compressed_summary: str


class SlidingWindowContextManager:
    """负责弹幕去重、阶段压缩与近期提词冷却控制的上下文管理器。"""

    def __init__(self, memory_store: MemoryStore, cooldown_seconds: int = 20) -> None:
        self._memory = memory_store
        self._cooldown_seconds = cooldown_seconds

    async def build_context(
        self,
        payload: AgentInput,
        *,
        session_id: str = "default",
    ) -> ContextSnapshot:
        """实现 ContextManager 协议并构建压缩上下文。"""
        messages = [msg.strip() for msg in payload.danmaku_data.recent_30s_messages if msg.strip()]
        counts = Counter(messages)
        deduped = counts.most_common()

        now = time()
        recent_entries = await self._memory.get_recent(session_id, limit=5)
        recent_topics: list[str] = []
        cooldown_topics: set[str] = set()
        for entry in recent_entries:
            topic = str(entry.get("topic", "")).strip()
            ts = float(entry.get("timestamp", 0.0))
            if topic:
                recent_topics.append(topic)
                if self._cooldown_seconds > 0 and (now - ts) <= self._cooldown_seconds:
                    cooldown_topics.add(topic)

        ratio = round(
            payload.live_state.elapsed_seconds / payload.live_state.planned_duration_seconds,
            3,
        )
        top_preview = "、".join(f"{msg}x{cnt}" for msg, cnt in deduped[:3]) or "暂无高频弹幕"
        compressed_summary = (
            f"阶段={payload.live_state.current_stage}({int(ratio * 100)}%) | "
            f"商品={payload.product_data.product_name} | "
            f"30s弹幕压缩({len(messages)}->{len(deduped)}条)={top_preview} | "
            f"冷却话题={','.join(sorted(cooldown_topics)) or '无'}"
        )
        return ContextSnapshot(
            session_id=session_id,
            raw_message_count=len(messages),
            unique_message_count=len(deduped),
            deduplicated_messages=deduped,
            recent_topics=recent_topics,
            cooldown_topics=cooldown_topics,
            stage_progress_ratio=ratio,
            compressed_summary=compressed_summary,
        )
