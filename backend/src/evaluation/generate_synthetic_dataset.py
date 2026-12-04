"""
Génération de Dataset Synthétique RAGAS — 100% OpenRouter
Modèle : meta-llama/llama-3.1-8b-instruct

Génère un fichier JSONL (rag-itsm-eval-v1.jsonl) compatible
avec ton script d'évaluation eval_ragas.py.

Usage :
    uv run python generate_synthetic_dataset.py
"""

import os
import json
import time
import warnings
from pathlib import Path
from dotenv import load_dotenv

warnings.filterwarnings("ignore", category=DeprecationWarning)
load_dotenv()

from ragas.testset import TestsetGenerator
from ragas.llms import LangchainLLMWrapper
from ragas.embeddings import LangchainEmbeddingsWrapper
from langchain_openai import ChatOpenAI

from backend.src.services.document_loader import load_folder
from backend.src.services.model_manager import get_embeddings_model
from backend.src.api.core.config import settings


# ═════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═════════════════════════════════════════════════════════════════════════════

DOCUMENTS_FOLDER   = os.getenv("DOCUMENTS_FOLDER", "./documents")
OUTPUT_JSONL       = Path("rag-itsm-eval-v1.jsonl")
OUTPUT_CSV         = Path("synthetic_dataset.csv")

OPENROUTER_BASE    = "https://openrouter.ai/api/v1"
OPENROUTER_MODEL   = "openai/gpt-4o-mini"

TESTSET_SIZE       = 20
DELAY_BETWEEN_CALLS = 3.0

OPENROUTER_HEADERS = {
    "HTTP-Referer": "https://github.com/rag-itsm-mvp",
    "X-Title": "RAG ITSM Synthetic Dataset Generation",
}


# ═════════════════════════════════════════════════════════════════════════════
# LLM OPENROUTER (même pattern que ton eval script)
# ═════════════════════════════════════════════════════════════════════════════

def _make_openrouter_llm() -> ChatOpenAI:
    class _DelayedOpenRouter(ChatOpenAI):
        def invoke(self, *args, **kwargs):
            time.sleep(DELAY_BETWEEN_CALLS)
            return super().invoke(*args, **kwargs)
        def _generate(self, *args, **kwargs):
            time.sleep(DELAY_BETWEEN_CALLS)
            return super()._generate(*args, **kwargs)

    return _DelayedOpenRouter(
        model=OPENROUTER_MODEL,
        openai_api_key=settings.openrouter_api_key,
        openai_api_base=OPENROUTER_BASE,
        max_tokens=4096,
        temperature=0.3,
        default_headers=OPENROUTER_HEADERS,
    )


# ═════════════════════════════════════════════════════════════════════════════
# ÉTAPE 1 : CHARGER LES DOCUMENTS
# ═════════════════════════════════════════════════════════════════════════════

def load_documents():
    print(f"\n📁 Chargement des documents depuis : {DOCUMENTS_FOLDER}")
    all_docs = load_folder(DOCUMENTS_FOLDER)

    docs = [
        doc for doc in all_docs
        if doc.metadata.get("type") in ["docx_text", "txt"]
        and len(doc.page_content.strip()) > 100
    ]
    print(f"📄 {len(docs)} document(s) texte chargé(s)")

    if not docs:
        print("❌ Aucun document trouvé. Vérifie DOCUMENTS_FOLDER dans .env")
        exit(1)

    return docs


# ═════════════════════════════════════════════════════════════════════════════
# ÉTAPE 2 : GÉNÉRER LE DATASET SYNTHÉTIQUE
# ═════════════════════════════════════════════════════════════════════════════

def generate_dataset(docs):
    print(f"\n🤖 Configuration :")
    print(f"   LLM       : {OPENROUTER_MODEL} (via OpenRouter)")
    print(f"   Embeddings: multilingual-e5-small (local)")
    print(f"   Taille    : {TESTSET_SIZE} questions")
    print(f"   Délai     : {DELAY_BETWEEN_CALLS}s entre appels\n")

    llm = LangchainLLMWrapper(_make_openrouter_llm())
    embeddings = LangchainEmbeddingsWrapper(get_embeddings_model())

    generator = TestsetGenerator(
        llm=llm,
        embedding_model=embeddings,
    )

    estimated_minutes = (TESTSET_SIZE * DELAY_BETWEEN_CALLS * 5) / 60
    print(f"🚀 Génération en cours... (estimé ~{estimated_minutes:.0f} minutes)")
    print(f"   RAGAS construit un knowledge graph puis génère les questions.\n")

    t0 = time.perf_counter()

    dataset = generator.generate_with_langchain_docs(
        docs,
        testset_size=TESTSET_SIZE,
    )

    elapsed = (time.perf_counter() - t0) / 60
    print(f"\n✅ Génération terminée en {elapsed:.1f} minutes")

    return dataset


# ═════════════════════════════════════════════════════════════════════════════
# ÉTAPE 3 : SAUVEGARDER EN JSONL (compatible avec ton eval script)
# ═════════════════════════════════════════════════════════════════════════════

def save_dataset(dataset):
    df = dataset.to_pandas()
    print(f"\n📊 {len(df)} questions générées")
    print(f"   Colonnes : {list(df.columns)}")

    n_saved = 0
    with open(OUTPUT_JSONL, "w", encoding="utf-8") as f:
        for _, row in df.iterrows():
            question = row.get("user_input", row.get("question", ""))
            answer = row.get("reference", row.get("ground_truth", ""))
            contexts = row.get("reference_contexts", row.get("contexts", []))

            if not question or not answer:
                continue

            context = ""
            if isinstance(contexts, list) and contexts:
                context = contexts[0] if isinstance(contexts[0], str) else str(contexts[0])
            elif isinstance(contexts, str):
                context = contexts

            record = {
                "question": question,
                "answer": answer,
                "context": context,
            }

            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            n_saved += 1

    print(f"\n💾 {n_saved} questions sauvegardées → {OUTPUT_JSONL}")

    df.to_csv(OUTPUT_CSV, index=False, encoding="utf-8")
    print(f"💾 CSV complet → {OUTPUT_CSV}")

    return df


# ═════════════════════════════════════════════════════════════════════════════
# ÉTAPE 4 : APERÇU
# ═════════════════════════════════════════════════════════════════════════════

def show_preview(df):
    print(f"\n{'='*60}")
    print(f"APERÇU DES QUESTIONS GÉNÉRÉES")
    print(f"{'='*60}")

    for i, row in df.head(5).iterrows():
        question = row.get("user_input", row.get("question", "N/A"))
        answer = row.get("reference", row.get("ground_truth", "N/A"))

        print(f"\n--- Question {i+1} ---")
        print(f"  Q : {question}")
        if isinstance(answer, str) and len(answer) > 150:
            answer = answer[:150] + "..."
        print(f"  R : {answer}")

    print(f"\n{'='*60}")
    print(f"RÉSUMÉ")
    print(f"{'='*60}")
    print(f"  Total questions    : {len(df)}")
    print(f"  Fichier JSONL      : {OUTPUT_JSONL}")
    print(f"  Fichier CSV        : {OUTPUT_CSV}")
    print(f"\n  Prochaine étape : lance ton eval script :")
    print(f"    uv run python eval_ragas.py")
    print()


# ═════════════════════════════════════════════════════════════════════════════
# MAIN
# ═════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print("="*60)
    print("  GÉNÉRATION DATASET SYNTHÉTIQUE — 100% OpenRouter")
    print(f"  Modèle  : {OPENROUTER_MODEL}")
    print(f"  Taille  : {TESTSET_SIZE} questions")
    print(f"  Output  : {OUTPUT_JSONL}")
    print("="*60)

    docs = load_documents()

    try:
        dataset = generate_dataset(docs)
    except Exception as e:
        print(f"\n❌ Erreur : {e}")
        print(f"\n💡 Solutions :")
        print(f"   1. Vérifie OPENROUTER_API_KEY dans .env")
        print(f"   2. Réduis TESTSET_SIZE à 10")
        print(f"   3. Augmente DELAY_BETWEEN_CALLS à 3.0")
        print(f"   4. Essaie un modèle plus gros :")
        print(f"      OPENROUTER_MODEL = 'meta-llama/llama-3.3-70b-instruct'")
        exit(1)

    df = save_dataset(dataset)
    show_preview(df)