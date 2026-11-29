"""Harness 可观测性 Trace 上下文包。"""

from time import perf_counter
from uuid import uuid4

from content_agent.schemas import DecisionTrace, TraceSpan


class TraceContext:
    """记录单次请求 run_id 与各阶段 Span 耗时的追踪器。"""

    def __init__(self, run_id: str | None = None) -> None:
        self.run_id = run_id or uuid4().hex
        self.cache_hit = False
        self.loaded_skills: list[str] = []
        self._spans: list[TraceSpan] = []

    def record_span(
        self,
        node: str,
        start_time: float,
        *,
        status: str = "ok",
        detail: str = "",
    ) -> TraceSpan:
        """从 perf_counter 起点记录一个节点耗时 Span。"""
        elapsed_ms = round((perf_counter() - start_time) * 1000, 3)
        span = TraceSpan(
            node=node,
            duration_ms=elapsed_ms,
            status=status,  # type: ignore[arg-type]
            detail=detail,
        )
        self._spans.append(span)
        return span

    def build_trace(self) -> DecisionTrace:
        """导出不可变 DecisionTrace 快照。"""
        return DecisionTrace(
            run_id=self.run_id,
            cache_hit=self.cache_hit,
            loaded_skills=list(self.loaded_skills),
            spans=list(self._spans),
        )


__all__ = ["TraceContext"]
