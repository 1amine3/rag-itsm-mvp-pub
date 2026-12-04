from typing import List

from langchain_huggingface import HuggingFaceEmbeddings
from langchain_groq import ChatGroq
from langchain_qdrant import FastEmbedSparse
from backend.src.api.core.config import settings

# Variables globales privées pour stocker les instances uniques (Singletons)
_embeddings_cache = None
_sparse_embeddings_cache = None
_llm_cache = None


class E5Embeddings(HuggingFaceEmbeddings):
    """Wrapper E5 qui respecte la convention de préfixes asymétriques.

    Les modèles `intfloat/e5-*` et `intfloat/multilingual-e5-*` sont entraînés
    avec deux préfixes distincts selon le rôle du texte :
        - documents indexés  → "passage: ..."
        - requêtes utilisateur → "query: ..."

    Sans ces préfixes, le modèle ne distingue plus question et réponse, et la
    qualité de retrieval chute de plusieurs points de nDCG@10. Voir le model
    card officiel : https://huggingface.co/intfloat/multilingual-e5-small
    """

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return super().embed_documents([f"passage: {t}" for t in texts])

    def embed_query(self, text: str) -> List[float]:
        return super().embed_query(f"query: {text}")


def get_embeddings_model():
    """Singleton pour le modèle d'Embedding (HuggingFace).

    Applique automatiquement les préfixes E5 si le nom du modèle contient `e5`.
    """
    global _embeddings_cache
    if _embeddings_cache is None:
        model_name = settings.embedding_model
        is_e5 = "e5" in model_name.lower()
        cls = E5Embeddings if is_e5 else HuggingFaceEmbeddings
        mode = "E5 (préfixes query: / passage:)" if is_e5 else "standard"
        print(f"🔄 [SINGLETON] Initialisation Embeddings — mode {mode}")
        _embeddings_cache = cls(
            model_name=model_name,
            model_kwargs={"device": "cpu"},
            encode_kwargs={"normalize_embeddings": True},
        )
        print("✅ [SINGLETON] Modèle d'Embeddings chargé avec succès.")
    return _embeddings_cache

def get_sparse_embeddings_model():
    """Singleton pour le modèle d'Embeddings sparse BM25 (FastEmbed)"""
    global _sparse_embeddings_cache
    if _sparse_embeddings_cache is None:
        print("🔄 [SINGLETON] Initialisation du modèle BM25 sparse...")
        _sparse_embeddings_cache = FastEmbedSparse(model_name="Qdrant/bm25")
        print("✅ [SINGLETON] Modèle BM25 sparse chargé.")
    return _sparse_embeddings_cache

def get_llm():
    """Singleton pour le LLM (Groq)"""
    global _llm_cache
    if _llm_cache is None:
        print("🔄 [SINGLETON] Initialisation du client LLM Groq...")
        _llm_cache = ChatGroq(
            api_key=settings.groq_api_key, 
            model_name=settings.groq_model,
            temperature=settings.groq_temperature
        )
        print("✅ [SINGLETON] Client LLM Groq prêt.")
    return _llm_cache
