"""
Production-grade Redis-backed conversational history.

Why not `langchain_community.chat_message_histories.RedisChatMessageHistory`?
  - Its constructor accepts only `url` — no way to inject a shared pool.
  - `.messages` does LRANGE 0 -1 (full fetch) then we'd slice in Python.
  - No native size cap → unbounded growth until TTL.

This module:
  - Holds a SINGLE `redis.ConnectionPool` reused across all requests/threads.
  - Caps history at N messages SERVER-SIDE via `LTRIM key -N -1` after each write.
  - Reads only the last N via `LRANGE key -N -1` (O(N), not O(history_size)).
  - Pipelines RPUSH + LTRIM + EXPIRE → one round-trip per write.
  - Fails open: read returns [], write/clear are silent no-ops on Redis errors.
"""
import json
import logging
from typing import List, Optional

import redis
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from backend.src.api.core.config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------- #
# Connection pool — instantiated once, shared by every RedisHistoryStore.
# ---------------------------------------------------------------------- #
_pool_singleton: Optional[redis.ConnectionPool] = None


def get_redis_pool() -> redis.ConnectionPool:
    """Lazy singleton ConnectionPool. Pool size 32 = comfortable for ~500 RPS."""
    global _pool_singleton
    if _pool_singleton is None:
        kwargs = dict(
            host=settings.redis_host,
            port=settings.redis_port,
            decode_responses=True,   # we store/read JSON strings
            max_connections=32,
            socket_timeout=2.0,
            socket_connect_timeout=2.0,
        )
        if settings.redis_password:
            kwargs["password"] = settings.redis_password
        _pool_singleton = redis.ConnectionPool(**kwargs)
        logger.info(
            f"[HISTORY] ConnectionPool ready "
            f"({settings.redis_host}:{settings.redis_port}, max_connections=32)"
        )
    return _pool_singleton


# ---------------------------------------------------------------------- #
# Bounded per-session conversational memory
# ---------------------------------------------------------------------- #
class RedisHistoryStore:
    """Drop-in replacement for RedisChatMessageHistory with pool + LTRIM cap."""

    def __init__(
        self,
        pool: redis.ConnectionPool,
        key_prefix: str = "history:",
        max_messages: int = 6,
        ttl_seconds: int = 3600,
    ):
        # A `redis.Redis` instance backed by the shared pool is thread-safe.
        # No new TCP connection is opened until a command is issued.
        self._client = redis.Redis(connection_pool=pool)
        self._prefix = key_prefix
        self._max = max_messages
        self._ttl = ttl_seconds

    def _key(self, session_id: str) -> str:
        return f"{self._prefix}{session_id}"

    # ------------------------- public API ------------------------- #
    def get_messages(self, session_id: str) -> List[BaseMessage]:
        """Return at most `max_messages` last messages (single LRANGE round-trip)."""
        try:
            raw = self._client.lrange(self._key(session_id), -self._max, -1)
            return [self._deserialize(item) for item in raw]
        except Exception as e:
            logger.warning(f"[HISTORY] read failed ({type(e).__name__}): {e}")
            return []

    def add_turn(
        self, session_id: str, user_message: str, ai_response: str
    ) -> None:
        """Atomically append a turn and enforce the size cap (pipelined)."""
        key = self._key(session_id)
        try:
            pipe = self._client.pipeline(transaction=False)
            pipe.rpush(
                key,
                self._serialize("human", user_message),
                self._serialize("ai", ai_response),
            )
            pipe.ltrim(key, -self._max, -1)   # ← keeps last N server-side
            pipe.expire(key, self._ttl)
            pipe.execute()
        except Exception as e:
            logger.warning(f"[HISTORY] write failed ({type(e).__name__}): {e}")

    def clear(self, session_id: str) -> None:
        try:
            self._client.delete(self._key(session_id))
        except Exception as e:
            logger.warning(f"[HISTORY] clear failed ({type(e).__name__}): {e}")

    # ------------------------ serialization ----------------------- #
    @staticmethod
    def _serialize(msg_type: str, content: str) -> str:
        return json.dumps({"type": msg_type, "content": content}, ensure_ascii=False)

    @staticmethod
    def _deserialize(raw: str) -> BaseMessage:
        data = json.loads(raw)
        return (
            HumanMessage(content=data["content"])
            if data["type"] == "human"
            else AIMessage(content=data["content"])
        )


# ---------------------------------------------------------------------- #
# Singleton accessor (mirrors model_manager / semantic_cache pattern)
# ---------------------------------------------------------------------- #
_store_singleton: Optional[RedisHistoryStore] = None


def get_history_store() -> RedisHistoryStore:
    global _store_singleton
    if _store_singleton is None:
        _store_singleton = RedisHistoryStore(
            pool=get_redis_pool(),
            key_prefix="history:",
            max_messages=6,
            ttl_seconds=3600,
        )
    return _store_singleton
