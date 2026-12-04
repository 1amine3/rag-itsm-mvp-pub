import os
import time
from typing import List, Optional
from langchain_core.messages import HumanMessage, AIMessage, BaseMessage
from langsmith import traceable
from backend.src.api.core.config import settings
from backend.src.api import metrics
from backend.src.services.model_manager import get_embeddings_model, get_sparse_embeddings_model, get_llm
from backend.src.services.prompt_loader import load_prompt
from backend.src.services.router import ITSMRouter
from backend.src.services.guardrails import (
    get_prompt_injection_guard,
    get_hallucination_judge,
)
from backend.src.services.history_store import get_history_store
from backend.src.services.semantic_cache import get_semantic_cache
from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue
from langchain_qdrant import QdrantVectorStore, FastEmbedSparse, RetrievalMode


_UNGROUNDED_FALLBACK = (
    "Désolé, je ne peux pas répondre avec certitude à partir de la documentation fournie."
)

# Phrases that signal a "dead-end" LLM answer — honest but empty responses that must
# never be cached (a re-index or a different query angle might yield a real answer).
_NO_INFO_PHRASES = (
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


def _is_dead_end(answer: str) -> bool:
    """True when the LLM honestly admits it has no useful answer from the context."""
    lower = answer.lower()
    return any(phrase in lower for phrase in _NO_INFO_PHRASES)


def _compute_confidence(scores: List[float], grounded: bool) -> float:
    """Aggregate Qdrant similarity scores into a single [0, 1] confidence.
    Penalize by 50% if the judge marked the answer as not grounded."""
    if not scores:
        return 0.0
    avg = sum(scores) / len(scores)
    # Hybrid RRF scores can exceed 1.0 in some fusion modes — clamp defensively.
    avg = max(0.0, min(1.0, avg))
    if not grounded:
        avg *= 0.5
    return round(avg, 3)


VISUAL_KEYWORDS = {
    "schéma", "schema", "diagramme", "logigramme", "capture", "image",
    "illustration", "figure", "montre-moi", "affiche", "flux", "flow",
    "tableau de bord", "dashboard", "organigramme", "flowchart",
    "comment se déroule", "étapes du processus", "processus visuel",
}

def _is_visual_query(query: str) -> bool:
    q = query.lower()
    return any(kw in q for kw in VISUAL_KEYWORDS)


@traceable(name="Pipeline_RAG_ITSM")
def ask_rag(query: str, vectorstore):
    """
    Pipeline RAG multimodal avec guardrails :
      1. Recherche hybride Qdrant (k=4) AVEC scores
      2. Recherche ciblée pour les requêtes visuelles (image_caption)
      3. Génération LLM
      4. LLM-as-judge : valide que la réponse est grounded
      5. Retry 1× avec prompt strict si not grounded
      6. Fallback sûr si toujours not grounded après retry
    """
    print(f"\n🔍 Recherche dans Qdrant pour : {query}...")

    # ── Étape 1 : Hybrid search avec scores ──────────────────────────────────
    _t_retrieval = time.perf_counter()
    try:
        docs_with_scores = vectorstore.similarity_search_with_score(query, k=4)
        docs = [d for d, _ in docs_with_scores]
        scores = [float(s) for _, s in docs_with_scores]
    except Exception as e:
        print(f"⚠️ similarity_search_with_score indisponible ({e}) — fallback sans scores")
        docs = vectorstore.as_retriever(
            search_type="similarity", search_kwargs={"k": 4}
        ).invoke(query)
        scores = []
    finally:
        try:
            metrics.rag_retrieval_seconds.observe(time.perf_counter() - _t_retrieval)
            metrics.rag_context_chunks.observe(len(docs))
        except Exception:
            pass

    # ── Étape 2 : Recherche ciblée pour requêtes visuelles ───────────────────
    if _is_visual_query(query):
        has_image = any(d.metadata.get("content_type") == "image_caption" for d in docs)
        if not has_image:
            print("🖼️ Requête visuelle : aucune image dans MMR → recherche ciblée...")
            try:
                img_filter = Filter(must=[FieldCondition(
                    key="metadata.content_type",
                    match=MatchValue(value="image_caption"),
                )])
                image_docs = vectorstore.similarity_search(query, k=3, filter=img_filter)
                if image_docs:
                    print(f"   ✅ {len(image_docs)} caption(s) trouvée(s)")
                    docs = image_docs + [d for d in docs if d.metadata.get("content_type") != "image_caption"][:5]
                else:
                    print("   ⚠️ Aucune caption d'image dans Qdrant.")
            except Exception as e:
                print(f"   ⚠️ Recherche ciblée échouée : {e}")

    if not docs:
        return {
            "answer": "Désolé, je ne trouve pas cette information dans la documentation ITSM fournie.",
            "sources": [],
            "chunks_info": [],
            "confidence": 0.0,
            "grounded": True,
            "unsupported_claims": [],
        }

    # ── Étape 3 : Construction du contexte LLM ───────────────────────────────
    context_text = ""
    sources      = set()
    chunks_info  = []

    for i, doc in enumerate(docs, 1):
        source_name = os.path.basename(doc.metadata.get("source", "Inconnu"))
        sources.add(source_name)

        c_type  = doc.metadata.get("content_type", "texte")
        section = doc.metadata.get("section_title", "N/A")

        label = "📝 TEXTE"
        if c_type == "tableau":
            label = "📊 TABLEAU"
        elif c_type == "image_caption":
            label = "🖼️ DESCRIPTION D'IMAGE"

        context_text += f"\n--- [Document {i} | {label} | Source: {source_name} | Section: {section}] ---\n"
        context_text += f"{doc.page_content}\n"
        chunks_info.append({
            "source":  source_name,
            "type":    c_type,
            "preview": doc.page_content[:100] + "...",
            "content": doc.page_content,
        })
        print(f"📄 Chunk {i} [{c_type}] {source_name}")

    # ── Étape 4-5 : Génération + Judge + Retry ───────────────────────────────
    llm = get_llm()
    judge = get_hallucination_judge()
    base_system_prompt = load_prompt("rag_prompt", context_text=context_text)

    answer = ""
    grounded = True
    unsupported: List[str] = []
    system_prompt = base_system_prompt

    for attempt in range(settings.judge_max_retries + 1):
        _t_llm = time.perf_counter()
        try:
            ai_msg = llm.invoke([("system", system_prompt), ("human", query)])
            metrics.record_llm_usage(settings.groq_model, ai_msg, time.perf_counter() - _t_llm)
        except Exception:
            metrics.record_llm_error(settings.groq_model)
            raise
        answer = ai_msg.content
        verdict = judge.check(context_text, answer)
        grounded = verdict.grounded
        unsupported = verdict.unsupported_claims

        if grounded or attempt == settings.judge_max_retries:
            break

        # Retry: strengthen the prompt with the judge's feedback
        print(f"🔁 Retry #{attempt + 1} — réponse non groundée, prompt renforcé")
        claims_block = "\n".join(f"  - {c}" for c in unsupported[:5]) or "  (non détaillé)"
        system_prompt = (
            base_system_prompt
            + "\n\nIMPORTANT : La précédente réponse contenait des affirmations NON supportées "
            f"par le contexte :\n{claims_block}\n"
            "Reformule en restant STRICTEMENT dans le contexte fourni. "
            "Si une information manque, dis-le explicitement."
        )

    # ── Étape 6 : Fallback sûr si toujours non grounded ──────────────────────
    if not grounded:
        print(f"⛔ Réponse rejetée après {settings.judge_max_retries + 1} tentative(s) — fallback sûr")
        answer = _UNGROUNDED_FALLBACK

    confidence = _compute_confidence(scores, grounded)
    try:
        metrics.rag_confidence.observe(confidence)
    except Exception:
        pass

    return {
        "answer":      answer,
        "sources":     list(sources),
        "chunks_info": chunks_info,
        "confidence":  confidence,
        "grounded":    grounded,
        "unsupported_claims": unsupported,
        # False when the LLM honestly said "I don't know" — never cache those.
        "cacheable":   grounded and bool(sources) and not _is_dead_end(answer),
    }

# =====================================================================
# 2. L'ORCHESTRATEUR (Le nouveau Cerveau Central)
# =====================================================================

class ITSMOrchestrator:
    def __init__(self):
        print("⚙️ Initialisation de l'Orchestrateur ITSM...")
        self.router = ITSMRouter()
        self.guard = get_prompt_injection_guard()
        self.cache = get_semantic_cache()
        # Pool Redis partagé pour l'historique conversationnel (singleton).
        self.history_store = get_history_store()

        # --- INITIALISATION CONDITIONNELLE DU RAG (Qdrant) ---
        try:
            embeddings = get_embeddings_model()
            sparse_embeddings = get_sparse_embeddings_model()
            client = QdrantClient(host=settings.qdrant_host, port=settings.qdrant_port, timeout=120.0)
            self.vectorstore = QdrantVectorStore(
                client=client,
                collection_name=settings.qdrant_collection,
                embedding=embeddings,
                sparse_embedding=sparse_embeddings,
                retrieval_mode=RetrievalMode.HYBRID,
                sparse_vector_name=settings.qdrant_sparse_vector_name,
            )
            print("✅ VectorStore Qdrant hybride (dense + BM25) prêt.")
        except Exception as e:
            print(f"⚠️ Mode RAG désactivé : {e}")
            self.vectorstore = None  # On ne crash plus, on met à None
        
    @traceable(name="Orchestrateur_Principal")
    def chat(
        self,
        user_message: str,
        session_id: str = "default_user",
        history: Optional[List[BaseMessage]] = None,
    ) -> dict:
        """Point d'entrée unique pour l'interface utilisateur.

        `history` : si fourni (ex. messages d'une conversation Postgres), il sert
        de mémoire de reformulation et la persistance est gérée par l'appelant
        (on NE touche PAS Redis). Si None, on retombe sur la mémoire Redis
        legacy indexée par session_id (CLI / rétro-compat).
        """
        external_history = history is not None
        # ==============================================================
        # 0. GUARDRAIL — bloque l'injection AVANT tout LLM call
        # ==============================================================
        verdict = self.guard.check(user_message)
        if verdict.blocked:
            print(f"⛔ [GUARD] Requête bloquée : {verdict.reason}")
            try:
                metrics.guardrail_blocks_total.labels(reason=str(verdict.reason)[:40]).inc()
                metrics.rag_requests_total.labels(
                    route="blocked", grounded="true", blocked="true", cached="false"
                ).inc()
            except Exception:
                pass
            return {
                "answer": "Votre requête ne peut pas être traitée car elle a été identifiée comme potentiellement malveillante.",
                "sources": [],
                "chunks_info": [],
                "confidence": 0.0,
                "grounded": True,
                "blocked": True,
                "block_reason": verdict.reason,
            }

        llm = get_llm() 

        # ==============================================================
        # 1. MÉMOIRE MULTI-TURN
        #    - history fourni (Postgres) → on l'utilise tel quel
        #    - sinon → mémoire Redis legacy (LRANGE -6 -1), fail-open
        # ==============================================================
        active_history = history if external_history else self.history_store.get_messages(session_id)

        question_a_traiter = user_message
        chunks_info_final = []
        sources_final = []
        confidence_final = 0.0
        grounded_final = True
        cached_final = False

        # Reformulation si un historique existe pour CETTE session spécifique
        if len(active_history) > 0:
            print(f"🧠 [SESSION: {session_id}] Analyse de l'historique pour reformuler la question...")
            history_text = "\n".join([f"{msg.type}: {msg.content}" for msg in active_history])
            prompt_reformulation = load_prompt(
                "reformulation_prompt",
                history_text=history_text,
                user_message=user_message,
            )
            _t_ref = time.perf_counter()
            _ref_msg = llm.invoke(prompt_reformulation)
            metrics.record_llm_usage(settings.groq_model, _ref_msg, time.perf_counter() - _t_ref)
            question_a_traiter = _ref_msg.content.strip()
            print(f"🔄 Question reformulée : {question_a_traiter}")

        # ==============================================================
        # 2. LE ROUTEUR PREND LA DÉCISION (sur la question reformulée)
        # ==============================================================
        route = self.router.get_route(question_a_traiter)
        
        # ==============================================================
        # 3. AIGUILLAGE
        # ==============================================================
        if route == "conversation":
            print("➡️ Route choisie : Conversation (Salutations ou Hors-sujet)")
            system_conv = load_prompt("conversation_prompt")
            _t_conv = time.perf_counter()
            _conv_msg = llm.invoke([("system", system_conv), ("human", question_a_traiter)])
            metrics.record_llm_usage(settings.groq_model, _conv_msg, time.perf_counter() - _t_conv)
            response = _conv_msg.content

        elif route == "rag":
            if self.vectorstore:
                # Cache key = raw user message (not the reformulated version).
                # The reformulated question embeds history context, which makes
                # vectors drift across turns and produces false-positive hits.
                cached = self.cache.lookup(user_message)
                try:
                    metrics.cache_lookups_total.labels(
                        result="hit" if cached is not None else "miss"
                    ).inc()
                except Exception:
                    pass
                if cached is not None:
                    print("➡️ Route : RAG (CACHE HIT)")
                    response = cached["answer"]
                    chunks_info_final = cached.get("chunks_info", [])
                    sources_final = cached.get("sources", [])
                    confidence_final = cached.get("confidence", 0.0)
                    grounded_final = cached.get("grounded", True)
                    cached_final = True
                else:
                    print("➡️ Route : RAG")
                    # Qdrant search uses the reformulated question (enriched with history)
                    result = ask_rag(question_a_traiter, self.vectorstore)
                    response = result["answer"]
                    chunks_info_final = result.get("chunks_info", [])
                    sources_final = result.get("sources", [])
                    confidence_final = result.get("confidence", 0.0)
                    grounded_final = result.get("grounded", True)

                    # Cache only real, grounded, confident answers — never "I don't know"
                    if result.get("cacheable", False):
                        self.cache.store(user_message, result)
            else:
                response = "Désolé, la base de connaissances (documents) est actuellement indisponible."

        # ==============================================================
        # 4. SAUVEGARDE — uniquement en mode Redis legacy.
        #    Si l'historique vient de l'appelant (Postgres), c'est LUI qui
        #    persiste les messages → on ne double-écrit pas dans Redis.
        # ==============================================================
        if not external_history:
            self.history_store.add_turn(session_id, user_message, response)

        try:
            metrics.rag_requests_total.labels(
                route=route,
                grounded=str(grounded_final).lower(),
                blocked="false",
                cached=str(cached_final).lower(),
            ).inc()
        except Exception:
            pass

        return {
            "answer": response,
            "sources": sources_final,
            "chunks_info": chunks_info_final,
            "confidence": confidence_final,
            "grounded": grounded_final,
            "cached": cached_final,
            "blocked": False,
            "block_reason": None,
        }





if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    orchestrator = ITSMOrchestrator()

    #--- SCÉNARIO MULTI-UTILISATEUR ISOLÉ ---
    
    # 1. L'utilisateur 1 pose une question sur un problème réseau
    print("\n👥 [Utilisateur Tech_01]")
    res1 = orchestrator.chat(
        user_message="Qu'est-ce qu'un SLA ?", 
        session_id="technicien_reseau_42"
    )
    print(f"🤖 IA : {res1['answer']}\n" + "-"*40)

    # 2. L'utilisateur 2 arrive en même temps et pose une question générique
    print("\n👥 [Utilisateur Tech_02 - Session Différente]")
    res2 = orchestrator.chat(
        user_message="Comment réinitialiser le mot de passe ?", 
        session_id="technicien_support_07"
    )
    # ICI : L'IA ne sait pas de quel mot de passe on parle (pas de VPN mentionné) car l'historique est isolé !
    print(f"🤖 IA : {res2['answer']}\n" + "-"*40)

    # 3. L'utilisateur 1 fait un suivi ("multi-turn")
    print("\n👥 [Utilisateur Tech_01 - Retour sur Session 42]")
    res3 = orchestrator.chat(
        user_message="Donne-moi les étapes pour réinitialiser son mot de passe.", 
        session_id="technicien_reseau_42"
    )
    # ICI : Grâce à Redis, l'IA se souvient qu'on parlait du "VPN Cisco" au tour 1 !
    print(f"🤖 IA : {res3['answer']}\n" + "-"*40)