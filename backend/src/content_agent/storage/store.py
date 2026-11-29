"""Redis 与本地内存自动降级双模语义缓存、会话记忆与 Checkpoint 存储。"""

import json
import os
from collections import Counter
from dataclasses import dataclass
from time import time
from typing import Any

from redis.asyncio import Redis

from content_agent.schemas import AgentInput, AgentOutput, DecisionTrace


def build_semantic_signature(
    payload: AgentInput,
    *,
    burst_threshold: int = 3,
    top_topic: str = "",
    is_burst: bool | None = None,
    should_prepare_transition: bool = False,
    promo_urgency: bool = False,
    conflict_detected: bool = False,
) -> str:
    """构建包含完整决策边界（阶段/SKU/焦点话题/刷屏/转场/促单/冲突）的缓存签名。"""
    messages = [m.strip() for m in payload.danmaku_data.recent_30s_messages if m.strip()]
    msg_counts = Counter(messages)
    hot_counts = payload.danmaku_data.sentiment_analysis.hot_keywords
    max_mentions = max(
        [0, *msg_counts.values(), *hot_counts.values()],
    )
    burst_val = is_burst if is_burst is not None else (max_mentions >= burst_threshold)

    hot_part = ",".join(f"{k}:{v}" for k, v in sorted(hot_counts.items()))
    msg_part = "/".join(f"{k}:{v}" for k, v in sorted(msg_counts.items())[:6])

    return (
        f"{payload.live_state.current_stage}|{payload.product_data.sku_id}|"
        f"topic={top_topic}|burst={int(burst_val)}|trans={int(should_prepare_transition)}|"
        f"promo={int(promo_urgency)}|conflict={int(conflict_detected)}|"
        f"{payload.backend_metrics.conversion_rate}|{hot_part}|{msg_part}"
    )


def _char_bigrams(text: str) -> set[str]:
    clean = "".join(text.split())
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i : i + 2] for i in range(len(clean) - 1)}


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    union = len(left | right)
    return len(left & right) / union if union else 0.0


def _signature_header(signature: str) -> tuple[str, ...]:
    """提取必须严格一致的决策边界前缀（阶段/SKU/焦点话题/刷屏/转场/促单/冲突）。"""
    parts = signature.split("|", 7)
    return tuple(parts[:7])


@dataclass
class _CacheEntry:
    signature: str
    header: tuple[str, ...]
    grams: set[str]
    output: AgentOutput
    expires_at: float


class InMemorySemanticCache:
    """本地内存语义缓存，支持精确签名与同决策边界内的二元字符相似度匹配。"""

    def __init__(self, similarity_threshold: float = 0.85) -> None:
        self._items: dict[str, _CacheEntry] = {}
        self._threshold = similarity_threshold

    async def get(self, key: str) -> AgentOutput | None:
        """读取精确命中或同边界语义相似命中的缓存结果。"""
        now = time()
        expired = [k for k, entry in self._items.items() if entry.expires_at <= now]
        for k in expired:
            self._items.pop(k, None)

        if key in self._items:
            return self._items[key].output

        header = _signature_header(key)
        if len(header) < 7:
            return None
        query_grams = _char_bigrams(key)

        best_score = 0.0
        best_output: AgentOutput | None = None
        for entry in self._items.values():
            if entry.header != header:
                continue
            score = _jaccard(query_grams, entry.grams)
            if score >= self._threshold and score > best_score:
                best_score = score
                best_output = entry.output
        return best_output

    async def set(self, key: str, value: AgentOutput, ttl_seconds: int = 30) -> None:
        """写入语义缓存条目。"""
        self._items[key] = _CacheEntry(
            signature=key,
            header=_signature_header(key),
            grams=_char_bigrams(key),
            output=value,
            expires_at=time() + max(1, ttl_seconds),
        )


class InMemoryMemoryStore:
    """本地内存短期记忆、DAG Checkpoint 与 Trace 存储。"""

    def __init__(self) -> None:
        self._sessions: dict[str, list[dict[str, Any]]] = {}
        self._checkpoints: dict[str, dict[str, Any]] = {}
        self._traces: dict[str, DecisionTrace] = {}

    async def append_history(self, session_id: str, entry: dict[str, Any]) -> None:
        """追加会话提词历史。"""
        history = self._sessions.setdefault(session_id, [])
        history.append(entry)
        if len(history) > 50:
            del history[:-50]

    async def get_recent(self, session_id: str, limit: int = 5) -> list[dict[str, Any]]:
        """获取最近的提词历史记录。"""
        history = self._sessions.get(session_id, [])
        return list(reversed(history[-limit:]))

    async def save_checkpoint(self, run_id: str, state: dict[str, Any]) -> None:
        """持久化单次 DAG 节点 Checkpoint 状态。"""
        self._checkpoints[run_id] = state

    async def get_checkpoint(self, run_id: str) -> dict[str, Any] | None:
        """读取指定 run_id 的 Checkpoint 状态。"""
        return self._checkpoints.get(run_id)

    async def save_trace(self, trace: DecisionTrace) -> None:
        """保存全链路 Trace 供查询。"""
        self._traces[trace.run_id] = trace

    async def get_trace(self, run_id: str) -> DecisionTrace | None:
        """按 run_id 查询历史 Trace。"""
        return self._traces.get(run_id)


class DualModeStorage:
    """Redis 优先、不可用时自动无缝降级到本地内存的双模存储包装器。"""

    def __init__(self, redis_url: str | None = None) -> None:
        self._redis_url = redis_url if redis_url is not None else os.getenv("REDIS_URL", "").strip()
        self._redis: Redis | None = None
        self.memory_cache = InMemorySemanticCache()
        self.memory_store = InMemoryMemoryStore()
        self.backend_mode = "memory_fallback"

    async def _get_redis(self) -> Redis | None:
        if not self._redis_url:
            self.backend_mode = "memory_fallback"
            return None
        if self._redis is None:
            self._redis = Redis.from_url(
                self._redis_url,
                decode_responses=True,
                socket_connect_timeout=0.4,
                socket_timeout=0.4,
            )
        try:
            await self._redis.ping()
            self.backend_mode = "redis"
            return self._redis
        except Exception:
            self.backend_mode = "memory_fallback"
            return None

    async def get_cached_decision(self, key: str) -> AgentOutput | None:
        """优先查询内存语义缓存，若启用 Redis 则同步查 Redis。"""
        local_hit = await self.memory_cache.get(key)
        if local_hit is not None:
            return local_hit
        client = await self._get_redis()
        if client is None:
            return None
        try:
            raw = await client.get(f"content_agent:cache:{key}")
            if raw:
                return AgentOutput.model_validate_json(raw)
        except Exception:
            self.backend_mode = "memory_fallback"
        return None

    async def set_cached_decision(
        self, key: str, value: AgentOutput, ttl_seconds: int = 30
    ) -> None:
        """同时写入内存语义缓存与可选 Redis。"""
        await self.memory_cache.set(key, value, ttl_seconds=ttl_seconds)
        client = await self._get_redis()
        if client is None:
            return
        try:
            await client.setex(
                f"content_agent:cache:{key}",
                ttl_seconds,
                value.model_dump_json(by_alias=True),
            )
        except Exception:
            self.backend_mode = "memory_fallback"

    async def append_history(self, session_id: str, entry: dict[str, Any]) -> None:
        """记录会话提词记忆。"""
        await self.memory_store.append_history(session_id, entry)
        client = await self._get_redis()
        if client is None:
            return
        try:
            redis_key = f"content_agent:history:{session_id}"
            await client.lpush(redis_key, json.dumps(entry, ensure_ascii=False))
            await client.ltrim(redis_key, 0, 49)
        except Exception:
            self.backend_mode = "memory_fallback"

    async def get_recent(self, session_id: str, limit: int = 5) -> list[dict[str, Any]]:
        """优先从 Redis 读取近期会话记忆，不可用时回退到本地内存存储。"""
        client = await self._get_redis()
        if client is not None:
            try:
                redis_key = f"content_agent:history:{session_id}"
                raw_items = await client.lrange(redis_key, 0, max(0, limit - 1))
                if raw_items:
                    return [json.loads(item) for item in raw_items]
            except Exception:
                self.backend_mode = "memory_fallback"
        return await self.memory_store.get_recent(session_id, limit=limit)

    async def close(self) -> None:
        """释放 Redis 连接资源。"""
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
