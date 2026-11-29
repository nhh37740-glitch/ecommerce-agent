"""Redis 与本地内存自动降级双模语义缓存、会话记忆与 Checkpoint 存储。"""

import json
import os
from dataclasses import dataclass
from time import time
from typing import Any

from redis.asyncio import Redis

from content_agent.schemas import AgentInput, AgentOutput, DecisionTrace


def build_semantic_signature(payload: AgentInput) -> str:
    """构建用于语义缓存查重的标准化请求签名（含阶段进度分桶与转化指标）。"""
    unique_msgs = sorted(
        {m.strip() for m in payload.danmaku_data.recent_30s_messages if m.strip()}
    )
    hot = sorted(payload.danmaku_data.sentiment_analysis.hot_keywords.keys())
    ratio = payload.live_state.elapsed_seconds / payload.live_state.planned_duration_seconds
    progress_quartile = min(3, int(ratio * 4))
    return (
        f"{payload.live_state.current_stage}|{payload.product_data.sku_id}|"
        f"q{progress_quartile}|{payload.backend_metrics.conversion_rate}|"
        f"{','.join(hot)}|{'/'.join(unique_msgs[:6])}"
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


@dataclass
class _CacheEntry:
    signature: str
    stage: str
    sku_id: str
    grams: set[str]
    output: AgentOutput
    expires_at: float


class InMemorySemanticCache:
    """本地内存语义缓存，支持精确签名与二元字符相似度匹配。"""

    def __init__(self, similarity_threshold: float = 0.82) -> None:
        self._items: dict[str, _CacheEntry] = {}
        self._threshold = similarity_threshold

    async def get(self, key: str) -> AgentOutput | None:
        """读取精确命中或语义相似命中的缓存结果。"""
        now = time()
        expired = [k for k, entry in self._items.items() if entry.expires_at <= now]
        for k in expired:
            self._items.pop(k, None)

        if key in self._items:
            return self._items[key].output

        parts = key.split("|", 2)
        if len(parts) < 2:
            return None
        stage, sku_id = parts[0], parts[1]
        query_grams = _char_bigrams(key)

        best_score = 0.0
        best_output: AgentOutput | None = None
        for entry in self._items.values():
            if entry.stage != stage or entry.sku_id != sku_id:
                continue
            score = _jaccard(query_grams, entry.grams)
            if score >= self._threshold and score > best_score:
                best_score = score
                best_output = entry.output
        return best_output

    async def set(self, key: str, value: AgentOutput, ttl_seconds: int = 30) -> None:
        """写入语义缓存条目。"""
        parts = key.split("|", 2)
        stage = parts[0] if len(parts) > 0 else ""
        sku_id = parts[1] if len(parts) > 1 else ""
        self._items[key] = _CacheEntry(
            signature=key,
            stage=stage,
            sku_id=sku_id,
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
        """读取近期会话记忆。"""
        return await self.memory_store.get_recent(session_id, limit=limit)

    async def close(self) -> None:
        """释放 Redis 连接资源。"""
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
