
"""
Évaluation RAGAS ITSM — 100% Groq (llama-3.3-70b-versatile)
Pipeline RAG identique à generator.py (hybrid search + recherche visuelle)
⚠️  Quotas Groq Free Tier — llama-3.3-70b-versatile :
       30 req/min | 12 000 tokens/min | 1 000 req/jour | 100 000 tokens/jour
   → Un run complet (15 Q × 4 métriques ≈ 75 appels juge + 15 appels RAG)
     consomme ~80–100k tokens. Soit le quota JOURNALIER complet.
   → Si tu dois relancer plusieurs fois, attends 24h ou réduis le dataset.
"""
import os
import json
import time
import warnings
from pathlib import Path
from dotenv import load_dotenv
warnings.filterwarnings("ignore", category=DeprecationWarning)
load_dotenv()
from ragas import evaluate
from ragas.dataset_schema import EvaluationDataset, SingleTurnSample
from ragas.llms import LangchainLLMWrapper
from ragas.embeddings import LangchainEmbeddingsWrapper
#from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage
from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue
from langchain_qdrant import QdrantVectorStore, RetrievalMode
from backend.src.services.model_manager import get_embeddings_model, get_sparse_embeddings_model
from backend.src.services.prompt_loader import load_prompt
from backend.src.api.core.config import settings
# ═════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═════════════════════════════════════════════════════════════════════════════
EVAL_DATASET_PATH  = Path("rag-itsm-eval-v1.jsonl")
RESULTS_PATH       = Path("eval_ragas_results.json")
CEREBRAS_MODEL = "llama3.1-8b"
MAX_TOKENS_RAG     = 1024
MAX_TOKENS_JUDGE   = 2048   # 70B coûteux en tokens → on plafonne le juge
# 12k TPM = 200 tok/sec. Un appel juge ~3k input + 1k output = ~4k tokens.
# → minimum 20s entre appels juge pour rester sous le TPM.
# Délais conservateurs pour minimiser les 429.
DELAY_RAG_CALLS    = 6.0
DELAY_RAGAS_CALLS  = 10.0
# ── Mots-clés visuels (copié de ton generator.py) ────────────────────────
VISUAL_KEYWORDS = {
    "schéma", "schema", "diagramme", "logigramme", "capture", "image",
    "illustration", "figure", "montre-moi", "affiche", "flux", "flow",
    "tableau de bord", "dashboard", "organigramme", "flowchart",
    "comment se déroule", "étapes du processus", "processus visuel",
}
def _is_visual_query(query: str) -> bool:
    q = query.lower()
    return any(kw in q for kw in VISUAL_KEYWORDS)

# ═════════════════════════════════════════════════════════════════════════════
# LLM GROQ — wrapper avec délai + retry sur 429 (TPM et quota journalier)
# ═════════════════════════════════════════════════════════════════════════════
def _make_cerebras_llm(max_tokens: int, delay: float) -> ChatOpenAI:
    api_key = os.getenv("CEREBRAS_API_KEY")
    if not api_key:
        raise RuntimeError("❌ CEREBRAS_API_KEY manquant dans .env")
    class _DelayedCerebras(ChatOpenAI):
        def _do_with_retry(self, fn, *args, **kwargs):
            import re
            for attempt in range(3):
                try:
                    time.sleep(delay)
                    return fn(*args, **kwargs)
                except Exception as e:
                    msg = str(e)
                    if "429" in msg or "rate_limit" in msg.lower():
                        wait_s = 30
                        m = re.search(r"try again in (\d+)s", msg)
                        if m:
                            wait_s = int(m.group(1)) + 5
                        print(f"   ⏳ 429 Cerebras — attente {wait_s}s (tentative {attempt+1}/3)")
                        time.sleep(wait_s)
                    else:
                        raise
            raise RuntimeError("Rate limit Cerebras persistant après 3 tentatives")
        def invoke(self, *args, **kwargs):
            return self._do_with_retry(super().invoke, *args, **kwargs)
        def _generate(self, *args, **kwargs):
            return self._do_with_retry(super()._generate, *args, **kwargs)
    return _DelayedCerebras(
        model="llama3.1-8b",
        api_key=api_key,
        base_url="https://api.cerebras.ai/v1",
        max_tokens=max_tokens,
        temperature=0,
    )
# ═════════════════════════════════════════════════════════════════════════════
# DATASET
# ═════════════════════════════════════════════════════════════════════════════
def _is_polluted(item: dict) -> bool:
    ctx = item.get("context", "").strip()
    ans = item.get("answer", "")
    if not ctx or ctx in ("-->", "", ""):
        return True
    if any(kw in ans for kw in ("JSON valide", "UNIQUEMENT du texte", "RÈGLES :")):
        return True
    return False

def load_ground_truth() -> list[dict]:
    if not EVAL_DATASET_PATH.exists():
        raise FileNotFoundError(f"Dataset introuvable : {EVAL_DATASET_PATH}")
    examples, skipped = [], 0
    with open(EVAL_DATASET_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                if _is_polluted(item):
                    skipped += 1
                    continue
                examples.append(item)
            except Exception:
                continue
    print(f"✅ {len(examples)} exemples valides ({skipped} filtrés)")
    return examples

# ═════════════════════════════════════════════════════════════════════════════
# VECTORSTORE — Hybrid (dense + BM25), identique à generator.py
# ═════════════════════════════════════════════════════════════════════════════
def get_hybrid_vectorstore() -> QdrantVectorStore:
    embeddings        = get_embeddings_model()
    sparse_embeddings = get_sparse_embeddings_model()
    client = QdrantClient(
        host=settings.qdrant_host,
        port=settings.qdrant_port,
        timeout=120.0,
    )
    return QdrantVectorStore(
        client=client,
        collection_name=settings.qdrant_collection,
        embedding=embeddings,
        sparse_embedding=sparse_embeddings,
        retrieval_mode=RetrievalMode.HYBRID,
        sparse_vector_name=settings.qdrant_sparse_vector_name,
    )

# ═════════════════════════════════════════════════════════════════════════════
# PHASE 1 — RAG IDENTIQUE À TON generator.py (avec Cerebras)
# ═════════════════════════════════════════════════════════════════════════════
def _ask_rag(
    question: str,
    vectorstore: QdrantVectorStore,
    llm: ChatOpenAI,
) -> dict:
    """
    Réplique EXACTE de ask_rag() de generator.py,
    avec le LLM Cerebras qwen-3-235b-a22b-instruct-2507 pour l'éval.
    """
    # ── Étape 1 : Hybrid search (dense + BM25) — IDENTIQUE à generator.py ──
    retriever = vectorstore.as_retriever(
        search_type="similarity",
        search_kwargs={"k": 8},
    )
    docs = retriever.invoke(question)
    # ── Étape 2 : Recherche ciblée pour les requêtes visuelles ───────────
    if _is_visual_query(question):
        has_image = any(
            d.metadata.get("content_type") == "image_caption" for d in docs
        )
        if not has_image:
            try:
                img_filter = Filter(must=[FieldCondition(
                    key="metadata.content_type",
                    match=MatchValue(value="image_caption"),
                )])
                image_docs = vectorstore.similarity_search(
                    question, k=5, filter=img_filter
                )
                if image_docs:
                    docs = image_docs + [
                        d for d in docs
                        if d.metadata.get("content_type") != "image_caption"
                    ][:5]
            except Exception:
                pass
    if not docs:
        return {"answer": "", "chunks_info": []}
    # ── Étape 3 : Construction du contexte (identique à generator.py) ────
    context_text = ""
    chunks_info  = []
    for i, doc in enumerate(docs, 1):
        source_name = os.path.basename(doc.metadata.get("source", "Inconnu"))
        c_type      = doc.metadata.get("content_type", "texte")
        section     = doc.metadata.get("section_title", "N/A")
        label = "📝 TEXTE"
        if c_type == "tableau":
            label = "📊 TABLEAU"
        elif c_type == "image_caption":
            label = "🖼️ DESCRIPTION D'IMAGE"
        context_text += (
            f"\n--- [Document {i} | {label} | Source: {source_name} "
            f"| Section: {section}] ---\n"
            f"{doc.page_content}\n"
        )
        chunks_info.append({
            "source":  source_name,
            "type":    c_type,
            "content": doc.page_content,
        })
    # ── Étape 4 : Génération LLM (même prompt que generator.py) ──────────
    try:
        system_prompt = load_prompt("rag_prompt", context_text=context_text)
    except Exception:
        # Fallback si load_prompt n'est pas disponible dans l'eval
        system_prompt = (
            "Tu es un assistant ITSM expert. "
            "Réponds en français, de façon concise, "
            "uniquement à partir du contexte fourni. "
            "Si le contexte est insuffisant, dis-le.\n\n"
            f"Contexte documentaire :\n{context_text}"
        )
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=question),
    ]
    response = llm.invoke(messages)
    answer   = response.content.strip()
    return {
        "answer": answer,
        "chunks_info": chunks_info,
    }

def run_rag_pipeline(
    examples: list[dict],
    vectorstore: QdrantVectorStore,
) -> EvaluationDataset:
    samples = []
    rag_llm = _make_cerebras_llm(max_tokens=MAX_TOKENS_RAG, delay=DELAY_RAG_CALLS)

    print(f"\n🚀 Phase 1 : RAG via Cerebras ({CEREBRAS_MODEL})...")
    print(f"   ℹ️  {len(examples)} questions | délai {DELAY_RAG_CALLS}s/appel")
    print(f"   📡 Hybrid search (dense + BM25) + recherche visuelle\n")
    for i, ex in enumerate(examples, 1):
        question     = ex["question"]
        ground_truth = ex["answer"]
        print(f"  [{i:02d}/{len(examples)}] {question[:60]}...")
        try:
            t0     = time.perf_counter()
            result = _ask_rag(question, vectorstore, rag_llm)
            elapsed = (time.perf_counter() - t0) * 1000
            ans      = result.get("answer", "").strip()
            contexts = [
                c["content"] for c in result.get("chunks_info", [])
                if c.get("content")
            ]
            # Afficher le type de chunks récupérés
            types = [c.get("type", "?") for c in result.get("chunks_info", [])]
            print(f"         ⏱  {elapsed:.0f} ms | {types} | {ans[:50]}...")
            if not ans:
                print(f"         ⚠️  Réponse vide → ignorée")
                continue
            samples.append(SingleTurnSample(
                user_input=question,
                response=ans,
                retrieved_contexts=contexts if contexts else [" "],
                reference=ground_truth,
            ))
        except Exception as e:
            print(f"         ❌ Erreur : {str(e)[:100]}")
    print(f"\n✅ {len(samples)}/{len(examples)} samples générés")
    if not samples:
        raise RuntimeError("❌ Aucun sample valide.")
    return EvaluationDataset(samples=samples)

# ═════════════════════════════════════════════════════════════════════════════
# PHASE 2 — Évaluation RAGAS via Cerebras
# ═════════════════════════════════════════════════════════════════════════════
def run_ragas_evaluation(dataset: EvaluationDataset):
    """
    Évaluation RAGAS adaptée au Cerebras Free Tier :
      1. strictness=1 sur chaque métrique → force n=1 par appel API
         (Cerebras gratuit ne supporte pas n>1, sinon BadRequestError).
      2. RunConfig(max_workers=1) → désactive le parallélisme RAGAS
         (sinon les requêtes simultanées dépassent le TPM).
      3. Évaluation métrique-par-métrique avec pause anti-burst.
      4. raise_exceptions=False → mode dégradé : si le juge produit du
         JSON malformé, le sample est marqué NaN au lieu de tout crasher.
    """
    n = len(dataset.samples)
    print(f"\n⚖️  Phase 2 : RAGAS — Juge : {CEREBRAS_MODEL} (Cerebras Free Tier safe)")
    print(f"   ℹ️  {n} samples | n=1 forcé | exécution séquentielle | mode dégradé\n")
    judge_llm = _make_cerebras_llm(max_tokens=MAX_TOKENS_JUDGE, delay=DELAY_RAGAS_CALLS)

    ragas_llm        = LangchainLLMWrapper(judge_llm)
    ragas_embeddings = LangchainEmbeddingsWrapper(get_embeddings_model())
    from ragas.metrics import (
        faithfulness,
        answer_relevancy,
        context_recall,
        context_precision,
    )
    from ragas.run_config import RunConfig
    # ── 1. Forcer n=1 sur chaque métrique (compat Groq Free Tier) ────────
    for m in [faithfulness, answer_relevancy, context_recall, context_precision]:
        if hasattr(m, "strictness"):
            m.strictness = 1
        m.llm = ragas_llm
    answer_relevancy.embeddings = ragas_embeddings
    # ── 2. RunConfig : 1 worker (pas de parallélisme), retry transparent ─
    run_config = RunConfig(
        max_workers=1,
        timeout=180,
        max_retries=3,
        max_wait=60,
    )
    # ── 3. Évaluation métrique-par-métrique avec pause anti-burst ────────
    metrics_list = [
        ("faithfulness",      faithfulness),
        ("answer_relevancy",  answer_relevancy),
        ("context_recall",    context_recall),
        ("context_precision", context_precision),
    ]
    partial_results: list[tuple[str, any]] = []
    for name, metric in metrics_list:
        print(f"   ➤ {name}...")
        try:
            result = evaluate(
                dataset=dataset,
                metrics=[metric],
                run_config=run_config,
                raise_exceptions=False,  # ← mode dégradé
            )
            partial_results.append((name, result))
            print(f"     ✅ {name} terminé")
        except Exception as e:
            print(f"     ❌ {name} échec global : {str(e)[:100]}")
        time.sleep(2)  # pause entre métriques
    if not partial_results:
        raise RuntimeError("❌ Aucune métrique évaluée avec succès")
    # ── 4. Fusion des DataFrames en un seul résultat ─────────────────────
    base_df = partial_results[0][1].to_pandas().copy()
    score_cols = {n for n, _ in metrics_list}
    # Garder les colonnes de base + la métrique du premier
    first_name = partial_results[0][0]
    for col in list(base_df.columns):
        if col in score_cols and col != first_name:
            base_df = base_df.drop(columns=[col])
    # Merger les colonnes de score des métriques suivantes
    for name, r in partial_results[1:]:
        df = r.to_pandas()
        if name in df.columns:
            base_df[name] = df[name].values
    class _MergedResult:
        """Wrapper minimal pour rester compatible avec result.to_pandas() côté main."""
        def __init__(self, df):
            self._df = df
        def to_pandas(self):
            return self._df
    return _MergedResult(base_df)

# ═════════════════════════════════════════════════════════════════════════════
# MAIN
# ═════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 65)
    print("  RAG ITSM EVALUATION — 100% Cerebras Free Tier")
    print(f"  Modèle     : {CEREBRAS_MODEL}")
    print(f"  Dataset    : {EVAL_DATASET_PATH}")
    print(f"  RAG tokens : {MAX_TOKENS_RAG} | Judge tokens : {MAX_TOKENS_JUDGE}")
    print("=" * 65)
    examples    = load_ground_truth()
    vectorstore = get_hybrid_vectorstore()
    # Phase 1
    eval_ds = run_rag_pipeline(examples, vectorstore)
    # Phase 2
    results = run_ragas_evaluation(eval_ds)
    # Affichage
    df = results.to_pandas()
    print("\n📊 SYNTHÈSE DES SCORES :")
    print("-" * 50)
    cols = ["faithfulness", "answer_relevancy", "context_recall", "context_precision"]
    scores = []
    for col in cols:
        if col in df.columns:
            score = df[col].mean()
            scores.append(score)
            icon  = "✅" if score > 0.8 else ("⚠️" if score > 0.6 else "❌")
            print(f"  {col.replace('_', ' ').title():<22} : {score:.4f}  {icon}")
    if scores:
        global_score = sum(scores) / len(scores)
        icon_g = "✅" if global_score > 0.8 else ("⚠️" if global_score > 0.6 else "❌")
        print(f"  {'─' * 45}")
        print(f"  {'Score Global':<22} : {global_score:.4f}  {icon_g}")
    print("-" * 50)
    df.to_json(RESULTS_PATH, orient="records", force_ascii=False, indent=2)
    print(f"\n💾 Résultats → {RESULTS_PATH}")
