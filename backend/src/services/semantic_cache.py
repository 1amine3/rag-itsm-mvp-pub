"""
Semantic cache layer over Redis Stack (RediSearch HNSW + COSINE).

Sits in front of the RAG pipeline:
  query → embed → KNN search in Redis → if cosine_similarity >= threshold,
  return cached answer; otherwise run the pipeline and store the result.

Graceful degradation: if Redis is unreachable, lookups return None and the
RAG pipeline runs normally — no crash, no fallback path needed in callers.
"""
import json
import time
import hashlib
import logging
from typing import Optional

import numpy as np
import redis
from redis.commands.search.field import VectorField, TextField, NumericField
try:
    # redis-py >= 5.x
    from redis.commands.search.index_definition import IndexDefinition, IndexType
except ImportError:
    # redis-py < 5.x (legacy camelCase module)
    from redis.commands.search.indexDefinition import IndexDefinition, IndexType  # type: ignore
from redis.commands.search.query import Query

from backend.src.api.core.config import settings
from backend.src.services.model_manager import get_embeddings_model

# Phrases that flag a cached "Je ne sais pas" answer — must be re-run, never served from cache.
_DEAD_END_PHRASES = (
    "je ne trouve pas",
    "je n'ai pas",
    "je ne peux pas répondre",
    "aucune information",
    "pas d'information",
    "pas disponible dans",
    "pas dans la documentation",
    "pas dans les documents",
    "introuvable dans",
    "ne contient pas cette",
    "ne figure pas",
    "n'est pas mentionné",
    "n'est pas disponible",
)

logger = logging.getLogger(__name__)


class SemanticCache:
    INDEX_NAME = "rag_cache_idx"
    KEY_PREFIX = "ragcache:"

    def __init__(self):
        self.enabled: bool = settings.cache_enabled
        self.threshold: float = settings.cache_similarity_threshold
        self.ttl: int = settings.cache_ttl_seconds
        self.client: Optional[redis.Redis] = None
        self.embeddings = None
        self._dim: Optional[int] = None

        if not self.enabled:
            logger.info("[CACHE] Disabled (cache_enabled=False)")
            return

        try:
            self.client = redis.Redis(
                host=settings.redis_host,
                port=settings.redis_port,
                password=settings.redis_password or None,
                decode_responses=False,
                socket_timeout=2.0,
                socket_connect_timeout=2.0,
            )
            self.client.ping()
            self.embeddings = get_embeddings_model()
            # Probe embedding dimension once. Used to build the HNSW index schema.
            self._dim = len(self.embeddings.embed_query("dimension probe"))
            self._ensure_index()
            logger.info(
                f"[CACHE] Redis ready ({settings.redis_host}:{settings.redis_port}) "
                f"| dim={self._dim} | threshold={self.threshold} | ttl={self.ttl}s"
            )
        except Exception as e:
            logger.warning(f"[CACHE] Redis unreachable — cache disabled at runtime: {e}")
            self.client = None
            self.enabled = False

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #
    def _ensure_index(self) -> None:
        try:
            info = self.client.ft(self.INDEX_NAME).info()
            # If dim changed (e.g. embedding model swapped), drop and recreate.
            attrs = {a[0].decode() if isinstance(a[0], bytes) else a[0]: a for a in info.get("attributes", [])}
            embedding_attr = attrs.get("embedding")
            if embedding_attr:
                flat = [x.decode() if isinstance(x, bytes) else x for x in embedding_attr]
                if "DIM" in flat:
                    idx_dim = int(flat[flat.index("DIM") + 1])
                    if idx_dim != self._dim:
                        logger.warning(
                            f"[CACHE] Index dim={idx_dim} ≠ model dim={self._dim} — recreating index"
                        )
                        self.client.ft(self.INDEX_NAME).dropindex(delete_documents=True)
                        raise redis.exceptions.ResponseError("dim mismatch")
        except redis.exceptions.ResponseError:
            schema = (
                VectorField(
                    "embedding",
                    "HNSW",
                    {
                        "TYPE": "FLOAT32",
                        "DIM": self._dim,
                        "DISTANCE_METRIC": "COSINE",
                    },
                ),
                TextField("query"),
                NumericField("created_at"),
            )
            self.client.ft(self.INDEX_NAME).create_index(
                schema,
                definition=IndexDefinition(prefix=[self.KEY_PREFIX], index_type=IndexType.HASH),
            )
            logger.info(f"[CACHE] Index '{self.INDEX_NAME}' created (HNSW/COSINE/dim={self._dim})")

    def _embed_bytes(self, text: str) -> bytes:
        vec = np.asarray(self.embeddings.embed_query(text), dtype=np.float32)
        return vec.tobytes()

    @staticmethod
    def _decode(value) -> str:
        return value.decode() if isinstance(value, bytes) else value

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def lookup(self, query: str) -> Optional[dict]:
        """Return cached entry if similarity ≥ threshold, else None."""
        if not self.enabled or self.client is None:
            return None

        t0 = time.perf_counter()
        try:
            vec_bytes = self._embed_bytes(query)
            knn = (
                Query("(*)=>[KNN 1 @embedding $vec AS dist]")
                .return_fields("query", "answer", "sources", "chunks_info",
                               "confidence", "grounded", "dist")
                .sort_by("dist")
                .dialect(2)
            )
            res = self.client.ft(self.INDEX_NAME).search(knn, query_params={"vec": vec_bytes})
            elapsed_ms = (time.perf_counter() - t0) * 1000

            if not res.docs:
                logger.info(f"[CACHE MISS] empty | {elapsed_ms:.1f}ms | '{query[:60]}'")
                return None

            top = res.docs[0]
            similarity = 1.0 - float(top.dist)  # COSINE distance → similarity
            print(f"DEBUG CACHE: Similarity trouvée = {similarity:.4f} | Seuil requis = {self.threshold}")

            if similarity < self.threshold:
                logger.info(
                    f"[CACHE MISS] sim={similarity:.3f} < {self.threshold} "
                    f"| {elapsed_ms:.1f}ms | '{query[:60]}'"
                )
                return None

            sources = json.loads(self._decode(top.sources))
            confidence = float(getattr(top, "confidence", 0.0) or 0.0)
            answer_text = self._decode(top.answer)

            # Discard stale error / dead-end entries that bypassed earlier guards
            is_dead_end = any(p in answer_text.lower() for p in _DEAD_END_PHRASES)
            if not sources or confidence <= 0.0 or is_dead_end:
                logger.warning(
                    f"[CACHE] Stale bad entry discarded "
                    f"(sources={bool(sources)}, conf={confidence:.3f}, dead_end={is_dead_end}) "
                    f"— treating as miss: '{self._decode(top.query)[:60]}'"
                )
                return None

            logger.info(
                f"[CACHE HIT] sim={similarity:.3f} | {elapsed_ms:.1f}ms "
                f"| cached_q='{self._decode(top.query)[:60]}'"
            )
            return {
                "answer": self._decode(top.answer),
                "sources": sources,
                "chunks_info": json.loads(self._decode(top.chunks_info)),
                "confidence": confidence,
                "grounded": bool(int(getattr(top, "grounded", 1) or 1)),
                "cached": True,
                "cache_similarity": similarity,
            }
        except Exception as e:
            logger.warning(f"[CACHE] Lookup error (ignored): {e}")
            return None

    def store(self, query: str, result: dict) -> None:
        """Persist a query/result pair with TTL. Never caches error/fallback responses."""
        if not self.enabled or self.client is None:
            return
        # Guard: only cache real, sourced, grounded, informative answers
        if not result.get("sources"):
            logger.debug("[CACHE] store skipped: no sources")
            return
        if not result.get("grounded", True):
            logger.debug("[CACHE] store skipped: not grounded")
            return
        if result.get("blocked"):
            logger.debug("[CACHE] store skipped: request was blocked")
            return
        if float(result.get("confidence", 0.0)) <= 0.0:
            logger.debug("[CACHE] store skipped: zero confidence")
            return
        answer = result.get("answer", "")
        if any(p in answer.lower() for p in _DEAD_END_PHRASES):
            logger.debug("[CACHE] store skipped: dead-end 'Je ne sais pas' response")
            return
        if not result.get("cacheable", True):
            logger.debug("[CACHE] store skipped: cacheable=False")
            return
        try:
            key = self.KEY_PREFIX + hashlib.sha256(query.encode("utf-8")).hexdigest()[:16]
            vec_bytes = self._embed_bytes(query)
            mapping = {
                "embedding": vec_bytes,
                "query": query,
                "answer": result.get("answer", ""),
                "sources": json.dumps(result.get("sources", []), ensure_ascii=False),
                "chunks_info": json.dumps(result.get("chunks_info", []), ensure_ascii=False),
                "confidence": float(result.get("confidence", 0.0)),
                "grounded": 1 if result.get("grounded", True) else 0,
                "created_at": int(time.time()),
            }
            pipe = self.client.pipeline()
            pipe.hset(key, mapping=mapping)
            pipe.expire(key, self.ttl)
            pipe.execute()
            logger.info(f"[CACHE STORE] '{query[:60]}' (ttl={self.ttl}s)")
        except Exception as e:
            logger.warning(f"[CACHE] Store error (ignored): {e}")

    def invalidate_all(self) -> int:
        """Drop every cached entry — call this after re-indexing the KB."""
        if not self.enabled or self.client is None:
            return 0
        try:
            removed = 0
            for batch in self._scan_batches():
                if batch:
                    removed += self.client.delete(*batch)
            logger.info(f"[CACHE INVALIDATE] {removed} entries removed")
            return removed
        except Exception as e:
            logger.warning(f"[CACHE] Invalidate error: {e}")
            return 0

    def _scan_batches(self, batch_size: int = 500):
        batch: list = []
        for k in self.client.scan_iter(match=f"{self.KEY_PREFIX}*", count=batch_size):
            batch.append(k)
            if len(batch) >= batch_size:
                yield batch
                batch = []
        if batch:
            yield batch

    def stats(self) -> dict:
        if not self.enabled or self.client is None:
            return {"enabled": False, "reason": "disabled or unreachable"}
        try:
            count = sum(1 for _ in self.client.scan_iter(match=f"{self.KEY_PREFIX}*"))
            return {
                "enabled": True,
                "entries": count,
                "threshold": self.threshold,
                "ttl_seconds": self.ttl,
                "index": self.INDEX_NAME,
                "embedding_dim": self._dim,
            }
        except Exception as e:
            return {"enabled": True, "error": str(e)}


# ---------------------------------------------------------------------- #
# Singleton accessor (mirrors model_manager pattern)
# ---------------------------------------------------------------------- #
_cache_singleton: Optional[SemanticCache] = None


def get_semantic_cache() -> SemanticCache:
    global _cache_singleton
    if _cache_singleton is None:
        _cache_singleton = SemanticCache()
    return _cache_singleton
