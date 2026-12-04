"""
RAG ITSM Evaluation — LangSmith + RAGAS
=========================================
Flow:
  1. Upload the JSONL dataset to LangSmith (idempotent — skipped if already exists).
  2. Run the RAG pipeline against every example (same hybrid search as production).
  3. Score each answer with 4 RAGAS metrics using Groq as judge.
  4. Push results to a named LangSmith Experiment — view scores in the UI.

Prerequisites (.env):
    LANGCHAIN_API_KEY     = ls-...        (smith.langchain.com → Settings → API Keys)
    LANGCHAIN_PROJECT     = rag-itsm-mvp  (project that groups traces & experiments)
    LANGCHAIN_TRACING_V2  = true          (enables automatic LangChain trace upload)
    GROQ_API_KEY          = gsk_...        (console.groq.com)
    GROQ_MODEL            = llama-3.3-70b-versatile  (optional; this is the default)

Usage:
    # First run — uploads dataset then evaluates
    uv run python -m backend.src.evaluation.eval_langsmith

    # Named experiment (useful for comparing configurations)
    uv run python -m backend.src.evaluation.eval_langsmith --experiment "hybrid-k8"

    # Skip dataset re-upload (dataset already in LangSmith)
    uv run python -m backend.src.evaluation.eval_langsmith --skip-push --experiment "bm25-only"
"""

import os
import json
import time
import argparse
import warnings
from datetime import datetime
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

warnings.filterwarnings("ignore", category=DeprecationWarning)
load_dotenv()

# ── LangSmith ──────────────────────────────────────────────────────────────────
from langsmith import Client
from langsmith.evaluation import evaluate as ls_evaluate

# ── LangChain / Groq ─────────────────────────────────────────────────────────
from langchain_groq import ChatGroq
from langchain_core.messages import HumanMessage, SystemMessage

# ── RAGAS ──────────────────────────────────────────────────────────────────────
from ragas.metrics import (
    faithfulness,
    answer_relevancy,
    context_recall,
    context_precision,
)
from ragas.llms import LangchainLLMWrapper
from ragas.embeddings import LangchainEmbeddingsWrapper
from ragas.dataset_schema import SingleTurnSample

# ── Project internals ──────────────────────────────────────────────────────────
from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue
from langchain_qdrant import QdrantVectorStore, RetrievalMode
from backend.src.services.model_manager import get_embeddings_model, get_sparse_embeddings_model
from backend.src.services.prompt_loader import load_prompt
from backend.src.api.core.config import settings


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════════════════════════════════════

DATASET_JSONL    = Path("rag-itsm-eval-v1.jsonl")
LS_DATASET_NAME  = "rag-itsm-eval-v1"
# Groq free tier (llama-3.3-70b-versatile): 30 req/min | 12k tokens/min.
# The 12k TPM is the binding limit → keep delays generous to avoid 429s.
GROQ_MODEL       = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
MAX_TOKENS_RAG   = 1024
MAX_TOKENS_JUDGE = 2048
DELAY_RAG        = 6.0    # seconds between RAG calls (Groq 30 RPM)
DELAY_JUDGE      = 10.0   # seconds between judge calls (heavier prompts → TPM bound)

VISUAL_KEYWORDS = {
    "schéma", "schema", "diagramme", "logigramme", "capture", "image",
    "illustration", "figure", "montre-moi", "affiche", "flux", "flow",
    "tableau de bord", "dashboard", "organigramme", "flowchart",
    "comment se déroule", "étapes du processus", "processus visuel",
}


# ═══════════════════════════════════════════════════════════════════════════════
# 1.  DATASET UPLOAD  — push JSONL to LangSmith (idempotent)
# ═══════════════════════════════════════════════════════════════════════════════

def push_dataset(client: Client, jsonl_path: Path, dataset_name: str) -> None:
    """
    Creates a LangSmith Dataset from the local JSONL file.
    Skips silently if the dataset already exists.

    LangSmith schema:
      inputs  = {"question": str}
      outputs = {"ground_truth": str, "context": str}
    """
    # Check if dataset already exists
    try:
        ds = client.read_dataset(dataset_name=dataset_name)
        print(f"✅ Dataset '{dataset_name}' already in LangSmith (id={ds.id}) — skipping upload")
        return
    except Exception:
        pass

    if not jsonl_path.exists():
        raise FileNotFoundError(f"Dataset not found: {jsonl_path}")

    examples = []
    with open(jsonl_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                q   = item.get("question", "").strip()
                ans = item.get("answer", "").strip()
                ctx = item.get("context", "").strip()
                if q and ans:
                    examples.append((q, ans, ctx))
            except Exception:
                continue

    if not examples:
        raise RuntimeError(f"No valid examples found in {jsonl_path}")

    ds = client.create_dataset(
        dataset_name=dataset_name,
        description="RAG ITSM evaluation — French ITSM support chatbot (hybrid E5+BM25)",
    )
    client.create_examples(
        inputs=[{"question": q} for q, _, _ in examples],
        outputs=[{"ground_truth": a, "context": ctx} for _, a, ctx in examples],
        dataset_id=ds.id,
    )
    print(f"✅ Dataset '{dataset_name}' created — {len(examples)} examples (id={ds.id})")


# ═══════════════════════════════════════════════════════════════════════════════
# 2.  RAG TARGET FUNCTION
# ═══════════════════════════════════════════════════════════════════════════════

def _make_groq_llm(max_tokens: int, delay: float) -> ChatGroq:
    import re

    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY missing in .env")

    class _ThrottledGroq(ChatGroq):
        def _throttled(self, fn, *args, **kwargs):
            for attempt in range(3):
                try:
                    time.sleep(delay)
                    return fn(*args, **kwargs)
                except Exception as e:
                    msg = str(e)
                    if "429" in msg or "rate_limit" in msg.lower():
                        wait = 30
                        # Groq returns e.g. "Please try again in 12.5s"
                        m = re.search(r"try again in ([\d.]+)s", msg)
                        if m:
                            wait = int(float(m.group(1))) + 5
                        print(f"   ⏳ 429 — retry in {wait}s (attempt {attempt + 1}/3)")
                        time.sleep(wait)
                    else:
                        raise
            raise RuntimeError("Persistent rate limit after 3 retries")

        def invoke(self, *args, **kwargs):
            return self._throttled(super().invoke, *args, **kwargs)

        # Override generate (used by RAGAS internally) in a stable way
        def generate(self, *args, **kwargs):
            return self._throttled(super().generate, *args, **kwargs)

    return _ThrottledGroq(
        model=GROQ_MODEL,
        api_key=api_key,
        max_tokens=max_tokens,
        temperature=0,
    )


# Singletons — initialised once, reused across all examples
_vectorstore: Optional[QdrantVectorStore] = None
_rag_llm: Optional[ChatGroq] = None


def _singletons():
    global _vectorstore, _rag_llm
    if _vectorstore is None:
        client = QdrantClient(
            host=settings.qdrant_host,
            port=settings.qdrant_port,
            timeout=120.0,
        )
        _vectorstore = QdrantVectorStore(
            client=client,
            collection_name=settings.qdrant_collection,
            embedding=get_embeddings_model(),
            sparse_embedding=get_sparse_embeddings_model(),
            retrieval_mode=RetrievalMode.HYBRID,
            sparse_vector_name=settings.qdrant_sparse_vector_name,
        )
    if _rag_llm is None:
        _rag_llm = _make_groq_llm(MAX_TOKENS_RAG, DELAY_RAG)
    return _vectorstore, _rag_llm


def rag_target(inputs: dict) -> dict:
    """
    LangSmith target function — called once per dataset example.

    inputs  (from LangSmith dataset) : {"question": str}
    returns (logged to LangSmith run) : {"answer": str, "contexts": list[str]}
    """
    question = inputs["question"]
    vs, llm = _singletons()

    # Hybrid retrieval
    retriever = vs.as_retriever(search_type="similarity", search_kwargs={"k": 8})
    docs = retriever.invoke(question)

    # Visual-query boost (same logic as generator.py)
    q_lower = question.lower()
    if any(kw in q_lower for kw in VISUAL_KEYWORDS):
        has_image = any(d.metadata.get("content_type") == "image_caption" for d in docs)
        if not has_image:
            try:
                img_filter = Filter(must=[FieldCondition(
                    key="metadata.content_type",
                    match=MatchValue(value="image_caption"),
                )])
                image_docs = vs.similarity_search(question, k=5, filter=img_filter)
                if image_docs:
                    docs = image_docs + [
                        d for d in docs
                        if d.metadata.get("content_type") != "image_caption"
                    ][:5]
            except Exception:
                pass

    if not docs:
        return {"answer": "Je ne sais pas.", "contexts": []}

    context_text = ""
    contexts = []
    for i, doc in enumerate(docs, 1):
        src     = os.path.basename(doc.metadata.get("source", "Inconnu"))
        section = doc.metadata.get("section_title", "N/A")
        context_text += (
            f"\n--- [Document {i} | Source: {src} | Section: {section}] ---\n"
            f"{doc.page_content}\n"
        )
        contexts.append(doc.page_content)

    try:
        system_prompt = load_prompt("rag_prompt", context_text=context_text)
    except Exception:
        system_prompt = (
            "Tu es un assistant ITSM expert. Réponds en français, "
            "uniquement à partir du contexte fourni.\n\n"
            f"Contexte :\n{context_text}"
        )

    response = llm.invoke([
        SystemMessage(content=system_prompt),
        HumanMessage(content=question),
    ])

    return {"answer": response.content.strip(), "contexts": contexts}


# ═══════════════════════════════════════════════════════════════════════════════
# 3.  RAGAS EVALUATORS  — one LangSmith evaluator per metric
# ═══════════════════════════════════════════════════════════════════════════════

def _configure_ragas_judge() -> None:
    """Point all RAGAS metrics at the Groq judge (sequential, n=1)."""
    judge_llm = _make_groq_llm(MAX_TOKENS_JUDGE, DELAY_JUDGE)
    ragas_llm = LangchainLLMWrapper(judge_llm)
    ragas_emb = LangchainEmbeddingsWrapper(get_embeddings_model())

    for m in [faithfulness, answer_relevancy, context_recall, context_precision]:
        if hasattr(m, "strictness"):
            m.strictness = 1   # force n=1 — Groq free tier doesn't support n>1
        m.llm = ragas_llm
    answer_relevancy.embeddings = ragas_emb


def _ragas_evaluator(metric_name: str, metric):
    """
    Wraps a single RAGAS metric as a LangSmith evaluator function.

    LangSmith evaluator contract:
      (run, example) -> {"key": str, "score": float | None}
    """
    def evaluator(run, example) -> dict:
        answer   = (run.outputs or {}).get("answer", "")
        contexts = (run.outputs or {}).get("contexts", [])
        question = (run.inputs  or {}).get("question", "")
        reference = (example.outputs or {}).get("ground_truth", "")

        if not answer or not question:
            return {"key": metric_name, "score": None, "comment": "empty output"}

        sample = SingleTurnSample(
            user_input=question,
            response=answer,
            retrieved_contexts=contexts if contexts else [" "],
            reference=reference,
        )
        try:
            score = metric.single_turn_score(sample)
            return {"key": metric_name, "score": float(score) if score is not None else None}
        except Exception as e:
            return {"key": metric_name, "score": None, "comment": str(e)[:120]}

    evaluator.__name__ = metric_name
    return evaluator


# ═══════════════════════════════════════════════════════════════════════════════
# 4.  MAIN
# ═══════════════════════════════════════════════════════════════════════════════

_ALL_METRICS = {
    "faithfulness":      faithfulness,
    "answer_relevancy":  answer_relevancy,
    "context_recall":    context_recall,
    "context_precision": context_precision,
}


def main() -> None:
    parser = argparse.ArgumentParser(description="RAG ITSM — LangSmith + RAGAS Evaluation")
    parser.add_argument("--dataset",    default=str(DATASET_JSONL), help="Path to local JSONL dataset")
    parser.add_argument("--experiment", default=None,               help="Experiment name prefix (e.g. 'hybrid-k8')")
    parser.add_argument("--skip-push",  action="store_true",        help="Skip dataset upload (already in LangSmith)")
    parser.add_argument("--limit",      type=int, default=None,     help="Evaluate only the first N examples (fast iteration)")
    parser.add_argument("--metrics",    default=None,
                        help="Comma-separated subset, e.g. 'faithfulness,answer_relevancy'. Default: all 4.")
    args = parser.parse_args()

    # Resolve metric selection
    if args.metrics:
        wanted = [m.strip() for m in args.metrics.split(",") if m.strip()]
        unknown = [m for m in wanted if m not in _ALL_METRICS]
        if unknown:
            raise SystemExit(f"Unknown metric(s): {unknown}. Choose from {list(_ALL_METRICS)}")
        selected_metrics = {m: _ALL_METRICS[m] for m in wanted}
    else:
        selected_metrics = dict(_ALL_METRICS)

    # Accept both naming conventions (LangSmith SDK supports both)
    api_key = os.getenv("LANGCHAIN_API_KEY") or os.getenv("LANGSMITH_API_KEY")
    if not api_key:
        raise RuntimeError(
            "LANGCHAIN_API_KEY (or LANGSMITH_API_KEY) missing in .env\n"
            "  → Get it from: https://smith.langchain.com → Settings → API Keys"
        )

    os.environ.setdefault("LANGCHAIN_TRACING_V2", "true")
    os.environ.setdefault("LANGCHAIN_PROJECT", "rag-itsm-mvp")

    client = Client(api_key=api_key)

    # ── Step 1 : Upload dataset ────────────────────────────────────────────
    if not args.skip_push:
        push_dataset(client, Path(args.dataset), LS_DATASET_NAME)

    # ── Step 2 : Configure RAGAS judge ────────────────────────────────────
    print("\n🔧 Configuring RAGAS judge (Groq)...")
    _configure_ragas_judge()

    # ── Step 3 : Experiment name ───────────────────────────────────────────
    timestamp  = datetime.now().strftime("%Y%m%d-%H%M")
    exp_prefix = args.experiment or "ragas"
    exp_name   = f"{exp_prefix}-{timestamp}"

    # Data source: full dataset by name, or a capped subset of examples
    if args.limit:
        data_source = list(client.list_examples(dataset_name=LS_DATASET_NAME, limit=args.limit))
        n_examples = len(data_source)
    else:
        data_source = LS_DATASET_NAME
        n_examples = client.read_dataset(dataset_name=LS_DATASET_NAME).example_count

    print(f"\n🚀 Starting experiment: '{exp_name}'")
    print(f"   Dataset  : {LS_DATASET_NAME}  ({n_examples} examples{' — LIMITED' if args.limit else ''})")
    print(f"   Judge    : Groq {GROQ_MODEL}")
    print(f"   Metrics  : {' | '.join(selected_metrics)}")
    print(f"   Mode     : sequential (max_concurrency=1) — Groq rate-limit safe")
    est_min = n_examples * len(selected_metrics) * 3 * DELAY_JUDGE / 60
    print(f"   ETA      : ~{est_min:.0f} min (rough; 429 retries add time)\n")

    # ── Step 4 : Run evaluation ────────────────────────────────────────────
    evaluators = [_ragas_evaluator(name, metric) for name, metric in selected_metrics.items()]

    results = ls_evaluate(
        rag_target,
        data=data_source,
        evaluators=evaluators,
        experiment_prefix=exp_name,
        max_concurrency=1,
        client=client,
        metadata={
            "model":     GROQ_MODEL,
            "retrieval": "hybrid-e5-bm25",
            "k":         8,
            "dataset":   LS_DATASET_NAME,
        },
    )

    # ── Step 5 : Print summary ─────────────────────────────────────────────
    print("\n📊 RESULTS SUMMARY")
    print("-" * 55)

    df = results.to_pandas()
    scores = []
    for col in selected_metrics:
        if col in df.columns:
            score = df[col].dropna().mean()
            scores.append(score)
            icon = "✅" if score > 0.8 else ("⚠️" if score > 0.6 else "❌")
            print(f"  {col.replace('_', ' ').title():<24} : {score:.4f}  {icon}")

    if scores:
        global_score = sum(scores) / len(scores)
        icon_g = "✅" if global_score > 0.8 else ("⚠️" if global_score > 0.6 else "❌")
        print(f"  {'─' * 48}")
        print(f"  {'Global Score':<24} : {global_score:.4f}  {icon_g}")

    project = os.getenv("LANGCHAIN_PROJECT", "default")
    print("-" * 55)
    print(f"\n🔗 LangSmith UI → https://smith.langchain.com")
    print(f"   Project: {project}  →  Experiments  →  {exp_name}")
    print(f"   (each row = one question + RAGAS scores + full trace)\n")


if __name__ == "__main__":
    main()
