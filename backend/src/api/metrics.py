"""
Custom Prometheus metrics for the RAG/LLM pipeline.

The default `prometheus-fastapi-instrumentator` gives us RED metrics for HTTP
(rate / errors / duration). This module adds the *business* metrics that make
this an AI-observability stack: token usage, cache hit rate, grounding rate,
retrieval latency, guardrail blocks, and user feedback.

Design notes:
  - All increments are wrapped by callers in try/except (see generator.py) so a
    metrics bug can NEVER break a user request.
  - Metric objects are defined once at import time; the prometheus_client default
    registry handles dedup. Re-importing is safe.
  - Histogram buckets are tuned per signal (LLM latencies are multi-second; HTTP
    is sub-second), which is why we don't reuse the instrumentator defaults.
"""
from prometheus_client import Counter, Histogram

# ── LLM ────────────────────────────────────────────────────────────────────────
llm_calls_total = Counter(
    "llm_calls_total",
    "LLM invocations by model and outcome",
    ["model", "outcome"],          # outcome: success | error
)
llm_tokens_total = Counter(
    "llm_tokens_total",
    "Tokens consumed by the LLM",
    ["model", "kind"],             # kind: prompt | completion
)
llm_latency_seconds = Histogram(
    "llm_latency_seconds",
    "LLM call latency in seconds",
    ["model"],
    buckets=[0.5, 1, 2, 3, 5, 8, 13, 21, 34],   # Fibonacci-ish, tuned for LLM calls
)

# ── RAG pipeline ────────────────────────────────────────────────────────────────
rag_requests_total = Counter(
    "rag_requests_total",
    "RAG queries by route and quality flags",
    ["route", "grounded", "blocked", "cached"],
)
rag_retrieval_seconds = Histogram(
    "rag_retrieval_seconds",
    "Qdrant hybrid retrieval latency in seconds",
    buckets=[0.05, 0.1, 0.25, 0.5, 1, 2, 5],
)
rag_confidence = Histogram(
    "rag_confidence",
    "Answer confidence score [0,1]",
    buckets=[0.0, 0.2, 0.4, 0.6, 0.8, 0.9, 1.0],
)
rag_context_chunks = Histogram(
    "rag_context_chunks",
    "Number of context chunks retrieved per query",
    buckets=[0, 1, 2, 4, 6, 8, 12],
)

# ── Semantic cache ──────────────────────────────────────────────────────────────
cache_lookups_total = Counter(
    "cache_lookups_total",
    "Semantic cache lookups by result",
    ["result"],                    # hit | miss
)

# ── Guardrails ────────────────────────────────────────────────────────────────
guardrail_blocks_total = Counter(
    "guardrail_blocks_total",
    "Queries blocked by the prompt-injection guard",
    ["reason"],
)

# ── User feedback ───────────────────────────────────────────────────────────────
feedback_total = Counter(
    "feedback_total",
    "User feedback on answers",
    ["rating"],                    # up | down
)


# ── Helpers ─────────────────────────────────────────────────────────────────────

def record_llm_usage(model: str, ai_message, latency_seconds: float) -> None:
    """Record one successful LLM call: latency + token usage from the AIMessage.

    LangChain AIMessages expose `.usage_metadata` (input_tokens / output_tokens)
    for providers that return it (Groq does). Falls back gracefully if absent.
    """
    try:
        llm_calls_total.labels(model=model, outcome="success").inc()
        llm_latency_seconds.labels(model=model).observe(latency_seconds)

        usage = getattr(ai_message, "usage_metadata", None) or {}
        prompt_tok = usage.get("input_tokens", 0)
        completion_tok = usage.get("output_tokens", 0)
        if prompt_tok:
            llm_tokens_total.labels(model=model, kind="prompt").inc(prompt_tok)
        if completion_tok:
            llm_tokens_total.labels(model=model, kind="completion").inc(completion_tok)
    except Exception:
        # Metrics must never break the request path.
        pass


def record_llm_error(model: str) -> None:
    try:
        llm_calls_total.labels(model=model, outcome="error").inc()
    except Exception:
        pass
