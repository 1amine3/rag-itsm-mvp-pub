"""
API FastAPI pour l'assistant GLPI CSV Agent
Version: Prototype rapide avec Pandas Agent
"""
import asyncio
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Depends, UploadFile, File, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.src.api.core.config import settings
from backend.src.api.rate_limit import get_login_limiter
from backend.src.db import check_connection as check_db_connection
from pathlib import Path

from backend.src.api.schemas import (
    QueryRequest,
    QueryResponse,
    FeedbackRequest,
    FeedbackResponse,
    FeedbackStats,
    DocumentUploadResponse,
    IndexedDocument,
    DocumentListResponse,
    DocumentDeleteResponse,
    ConversationSummary,
    ConversationDetail,
    CreateConversationRequest,
    RenameConversationRequest,
)
from backend.src.services.generator import ITSMOrchestrator
from backend.src.services.document_indexer import (
    index_uploaded_file,
    list_indexed_documents,
    delete_document,
)
from backend.src.services.feedback_store import (
    init_feedback_db,
    record_response,
    record_rating,
    get_stats as get_feedback_stats,
    get_recent_negative,
)
from backend.src.services import conversation_store
from langchain_core.messages import AIMessage, HumanMessage

# ─── Auth imports ────────────────────────────────────────
from backend.src.auth.database import (
    init_db,
    get_user_by_email,
    get_all_users,
    create_user,
    delete_user,
    update_password,
)
from backend.src.auth.security import verify_password, create_access_token
from backend.src.auth.schemas import (
    LoginRequest,
    TokenResponse,
    UserResponse,
    RegisterRequest,
    ChangePasswordRequest,
)
from backend.src.auth.dependencies import get_current_user, require_role
from prometheus_fastapi_instrumentator import Instrumentator
from prometheus_fastapi_instrumentator.metrics import default as _default_metrics
from backend.src.api import metrics

# ==========================================
# 3. Variables globales
# ==========================================
orchestrator: ITSMOrchestrator = None

# Intervalle entre deux passes de nettoyage des conversations inactives.
_RETENTION_INTERVAL_SECONDS = 24 * 60 * 60  # 1×/jour


async def _retention_loop():
    """Boucle de rétention : purge les conversations inactives (> 10 j), 1×/jour.

    Tâche asyncio self-contained (aucune dépendance externe). La purge SQL est
    synchrone → exécutée dans un thread pour ne pas bloquer l'event loop.
    Fail-safe : une erreur ne tue jamais la boucle.
    """
    while True:
        try:
            n = await asyncio.to_thread(conversation_store.purge_inactive)
            if n:
                print(f"🧹 [RETENTION] {n} conversation(s) inactive(s) supprimée(s).")
        except Exception as e:
            print(f"⚠️ [RETENTION] passe ignorée : {e}")
        await asyncio.sleep(_RETENTION_INTERVAL_SECONDS)


# ==========================================
# 1. Cycle de vie (lifespan) — remplace @app.on_event déprécié
# ==========================================
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialise les bases + l'Orchestrateur, et lance la tâche de rétention."""
    global orchestrator

    print("🔐 Initialisation de la base utilisateurs...")
    init_db()

    print("📊 Initialisation de la base feedback...")
    init_feedback_db()

    print("🚀 Démarrage du serveur et chargement de l'Orchestrateur ITSM...")
    try:
        # L'orchestrateur charge automatiquement le Routeur et Qdrant.
        orchestrator = ITSMOrchestrator()
        print("🚀 Serveur prêt et Orchestrateur initialisé !")
    except Exception as e:
        print(f"⚠️ Erreur lors de l'initialisation de l'Orchestrateur : {e}")
        import traceback
        traceback.print_exc()

    # Tâche de fond : rétention des conversations (purge 1×/jour, dès le boot).
    retention_task = asyncio.create_task(_retention_loop())
    print("🧹 Tâche de rétention des conversations démarrée (purge > 10 j d'inactivité).")

    yield

    # Arrêt propre de la tâche de rétention.
    retention_task.cancel()
    try:
        await retention_task
    except asyncio.CancelledError:
        pass


# ==========================================
# 1. Initialisation de l'App
# ==========================================
app = FastAPI(
    title="ITSM IA Assistant API",
    description="Agent intelligent avec Routage (Conversation, RAG)",
    version="3.1.0-orchestrator",
    lifespan=lifespan,
)
# Default instrumentator buckets for the per-handler latency histogram are too
# coarse (0.1, 0.5, 1, +Inf) — useless for an LLM app where /chat takes seconds.
# We override `latency_lowr_buckets` so per-route p95/p99 is measurable up to 10s.
# (The label-free `http_request_duration_highr_seconds` keeps its fine defaults and
#  is what the global SLO panels use.)
Instrumentator().add(
    _default_metrics(
        latency_lowr_buckets=(0.1, 0.25, 0.5, 1, 2, 3, 5, 8, 10),
    )
).instrument(app).expose(app)

# ==========================================
# 2. Configuration CORS
# ==========================================
# Autorise n'importe quel port sur localhost / 127.0.0.1 (dev)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ==========================================
# 5. ROUTES AUTH (publiques)
# ==========================================

@app.post("/auth/login", response_model=TokenResponse)
def login(request: LoginRequest, http_request: Request):
    """Authentifie un utilisateur et retourne un JWT.

    Limite anti-brute-force : 10 tentatives / 60s par IP (fail-open si Redis down).
    """
    client_ip = http_request.client.host if http_request.client else "unknown"
    if not get_login_limiter().allow(client_ip):
        raise HTTPException(
            status_code=429,
            detail="Trop de tentatives de connexion. Réessayez dans une minute.",
        )

    user = get_user_by_email(request.email)
    if not user or not verify_password(request.password, user["hashed_password"]):
        raise HTTPException(
            status_code=401,
            detail="Email ou mot de passe incorrect",
        )

    if not user.get("is_active", False):
        raise HTTPException(
            status_code=403,
            detail="Compte désactivé",
        )

    # JWT spec: "sub" must be a string. Encoder l'id en str pour compatibilité.
    token = create_access_token({"sub": str(user["id"]), "role": user["role"]})

    return TokenResponse(
        access_token=token,
        user=UserResponse(
            id=user["id"],
            username=user["username"],
            email=user["email"],
            role=user["role"],
            is_active=bool(user["is_active"]),
            must_change_password=bool(user.get("must_change_password", False)),
        ),
    )


@app.post("/auth/change-password")
def change_password(
    request: ChangePasswordRequest,
    current_user: dict = Depends(get_current_user),
):
    """Change le mot de passe de l'utilisateur connecté."""
    if not verify_password(request.current_password, current_user["hashed_password"]):
        raise HTTPException(status_code=400, detail="Mot de passe actuel incorrect")

    update_password(current_user["id"], request.new_password)
    return {"status": "success", "message": "Mot de passe modifié avec succès"}


# ==========================================
# 6. ROUTES ADMIN (admin uniquement)
# ==========================================

@app.get("/admin/users", response_model=list[UserResponse])
def list_users(user: dict = Depends(require_role("admin"))):
    """Liste tous les utilisateurs. Admin uniquement."""
    users = get_all_users()
    return [
        UserResponse(
            id=u["id"],
            username=u["username"],
            email=u["email"],
            role=u["role"],
            is_active=bool(u["is_active"]),
            must_change_password=bool(u.get("must_change_password", False)),
        )
        for u in users
    ]


@app.post("/admin/users", response_model=UserResponse)
def register_user(
    request: RegisterRequest,
    user: dict = Depends(require_role("admin")),
):
    """Crée un nouvel utilisateur. Admin uniquement."""
    # Check uniqueness
    existing = get_user_by_email(request.email)
    if existing:
        raise HTTPException(status_code=409, detail="Cet email est déjà utilisé")

    new_user = create_user(
        username=request.username,
        email=request.email,
        password=request.password,
        role=request.role,
    )
    return UserResponse(**new_user)


@app.delete("/admin/users/{user_id}")
def remove_user(
    user_id: int,
    user: dict = Depends(require_role("admin")),
):
    """Supprime un utilisateur. Admin uniquement."""
    if user_id == user["id"]:
        raise HTTPException(status_code=400, detail="Impossible de supprimer votre propre compte")

    # Protège le dernier admin — empêche un lockout système
    target = next((u for u in get_all_users() if u["id"] == user_id), None)
    if target and target["role"] == "admin":
        admin_count = sum(1 for u in get_all_users() if u["role"] == "admin")
        if admin_count <= 1:
            raise HTTPException(status_code=400, detail="Impossible de supprimer le dernier administrateur")

    deleted = delete_user(user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Utilisateur non trouvé")
    return {"status": "success", "message": "Utilisateur supprimé"}


# ==========================================
# 7. ROUTES MÉTIER (protégées)
# ==========================================

@app.get("/")
def read_root():
    """Route de base pour vérifier que le serveur fonctionne"""
    return {
        "status": "online",
        "message": "Serveur ITSM Orchestrateur prêt",
        "llm_model": settings.groq_model,
        "agent_type": "Routeur + Text-to-SQL + RAG"
    }


def _history_to_messages(messages: list[dict]) -> list:
    """Convertit les messages Postgres en BaseMessage pour la reformulation."""
    out = []
    for m in messages:
        if m["role"] == "user":
            out.append(HumanMessage(content=m["content"]))
        else:
            out.append(AIMessage(content=m["content"]))
    return out


@app.post("/chat", response_model=QueryResponse)
def chat_endpoint(
    request: QueryRequest,
    user: dict = Depends(get_current_user),
):
    """
    Route principale pour poser des questions à l'IA.

    Persistance par conversation (Postgres) :
      - conversation_id absent → nouvelle conversation créée automatiquement
      - l'historique de CETTE conversation alimente la reformulation
      - les messages user + assistant sont persistés
    L'appartenance de la conversation est vérifiée (un user ne peut pas écrire
    dans le fil d'un autre).
    """
    if not orchestrator:
        raise HTTPException(
            status_code=503,
            detail="Orchestrateur non initialisé. Vérifiez les logs du serveur.",
        )

    user_id = int(user["id"])

    # ── Résoudre / créer la conversation cible ───────────────────────────
    conversation_id = request.conversation_id
    if conversation_id is None:
        conversation_id = conversation_store.create_conversation(user_id)["id"]
        is_first_message = True
    else:
        if not conversation_store.owns_conversation(conversation_id, user_id):
            raise HTTPException(status_code=404, detail="Conversation introuvable.")
        is_first_message = False

    try:
        print(f"\n{'='*60}")
        print(f"📥 [conv {conversation_id}] {user['username']} : {request.question}")
        print(f"{'='*60}")

        # Historique de CETTE conversation (source de vérité Postgres)
        prior = conversation_store.get_recent_messages(conversation_id)
        history = _history_to_messages(prior)

        result = orchestrator.chat(
            request.question,
            session_id=f"user:{user_id}",
            history=history,
        )

        answer = result.get("answer", "Erreur de génération.")
        sources = result.get("sources", [])

        # ── UUID + audit log (feedback ultérieur) ──
        response_id = str(uuid.uuid4())
        record_response(
            response_id=response_id,
            user_id=user_id,
            question=request.question,
            answer=answer,
            sources=sources,
            confidence=float(result.get("confidence", 0.0)),
            grounded=bool(result.get("grounded", True)),
            blocked=bool(result.get("blocked", False)),
            block_reason=result.get("block_reason"),
            cached=bool(result.get("cached", False)),
        )

        # ── Persistance des 2 messages (titre auto au 1er message) ──
        conversation_store.add_message(
            conversation_id, "user", request.question, auto_title=is_first_message
        )
        conversation_store.add_message(
            conversation_id, "assistant", answer, sources=sources, response_id=response_id
        )

        return QueryResponse(
            response_id=response_id,
            conversation_id=conversation_id,
            question=request.question,
            answer=answer,
            sources=sources,
            chunks_info=result.get("chunks_info", []),
            confidence=result.get("confidence", 0.0),
            grounded=result.get("grounded", True),
            blocked=result.get("blocked", False),
            block_reason=result.get("block_reason"),
        )

    except HTTPException:
        raise
    except Exception as e:
        import traceback
        print(f"\n❌ ERREUR lors du traitement de la question")
        print(f"Question : {request.question}")
        print(f"Erreur : {e}")
        traceback.print_exc()

        raise HTTPException(
            status_code=500,
            detail=f"Erreur lors du traitement de la question : {str(e)}",
        )


# ==========================================
# 7bis. CONVERSATIONS (historique durable)
# ==========================================
@app.post("/conversations", response_model=ConversationSummary)
def create_conversation(
    request: CreateConversationRequest,
    user: dict = Depends(get_current_user),
):
    """Crée une conversation vide pour l'utilisateur courant."""
    return ConversationSummary(
        **conversation_store.create_conversation(int(user["id"]), title=request.title)
    )


@app.get("/conversations", response_model=list[ConversationSummary])
def list_conversations(user: dict = Depends(get_current_user)):
    """Liste les conversations du user (plus récemment actives d'abord)."""
    return [ConversationSummary(**c) for c in conversation_store.list_conversations(int(user["id"]))]


@app.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: int, user: dict = Depends(get_current_user)):
    """Détail d'une conversation + ses messages (contrôle de propriété)."""
    conv = conversation_store.get_conversation(conversation_id, int(user["id"]))
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation introuvable.")
    return ConversationDetail(**conv)


@app.patch("/conversations/{conversation_id}", response_model=ConversationSummary)
def rename_conversation(
    conversation_id: int,
    request: RenameConversationRequest,
    user: dict = Depends(get_current_user),
):
    """Renomme une conversation."""
    ok = conversation_store.rename_conversation(conversation_id, int(user["id"]), request.title)
    if not ok:
        raise HTTPException(status_code=404, detail="Conversation introuvable.")
    conv = conversation_store.get_conversation(conversation_id, int(user["id"]))
    return ConversationSummary(**{k: conv[k] for k in ("id", "title", "created_at", "updated_at")})


@app.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: int, user: dict = Depends(get_current_user)):
    """Supprime une conversation et tous ses messages (cascade)."""
    ok = conversation_store.delete_conversation(conversation_id, int(user["id"]))
    if not ok:
        raise HTTPException(status_code=404, detail="Conversation introuvable.")
    return {"status": "success", "message": "Conversation supprimée."}

# ==========================================
# 7ter. FEEDBACK (Thumbs Up / Down)
# ==========================================
@app.post("/chat/{response_id}/feedback", response_model=FeedbackResponse)
def submit_feedback(
    response_id: str,
    request: FeedbackRequest,
    user: dict = Depends(get_current_user),
):
    """Note une réponse précédente (👍 / 👎). L'auteur de la question uniquement.

    L'owner check (`user_id` dans la clause WHERE) empêche un utilisateur de noter
    les réponses d'un autre, même s'il découvre un response_id valide.
    """
    updated = record_rating(
        response_id=response_id,
        user_id=int(user["id"]),
        rating=request.rating,
        comment=request.comment,
    )
    if not updated:
        return FeedbackResponse(
            status="not_found",
            message="Réponse introuvable ou n'appartient pas à cet utilisateur.",
        )
    try:
        metrics.feedback_total.labels(rating="up" if request.rating == 1 else "down").inc()
    except Exception:
        pass
    label = "👍" if request.rating == 1 else "👎"
    return FeedbackResponse(
        status="success",
        message=f"Feedback {label} enregistré. Merci !",
    )


@app.get("/admin/feedback/stats", response_model=FeedbackStats)
def feedback_stats(
    days: int = 30,
    user: dict = Depends(require_role("admin")),
):
    """Métriques de satisfaction agrégées sur les `days` derniers jours."""
    return FeedbackStats(**get_feedback_stats(days=days))


@app.get("/admin/feedback/recent-negative")
def feedback_recent_negative(
    limit: int = 50,
    user: dict = Depends(require_role("admin")),
):
    """Liste des derniers 👎 avec contexte complet pour investigation."""
    return {"items": get_recent_negative(limit=limit)}


# ==========================================
# 7quater. ADMIN — DOCUMENT UPLOAD & INDEXING
# ==========================================
# Allowed extensions mirror what document_loader.load_document() actually handles.
_ALLOWED_DOC_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt"}
_MAX_UPLOAD_BYTES = 50 * 1024 * 1024   # 50 MB hard cap


@app.post("/admin/documents", response_model=DocumentUploadResponse)
async def upload_document(
    file: UploadFile = File(...),
    user: dict = Depends(require_role("admin")),
):
    """Upload a document, deduplicate by content hash, and index in Qdrant.

    Behaviour:
      - Same filename + same content → 200 with status='duplicate', no work done.
      - Same filename + different content → old chunks deleted, new ones indexed
        (status='replaced').
      - New file → indexed (status='indexed').
    Cache is invalidated on every successful index because the KB changed.
    """
    if not orchestrator or orchestrator.vectorstore is None:
        raise HTTPException(
            status_code=503,
            detail="Le vectorstore (Qdrant) n'est pas disponible — impossible d'indexer.",
        )

    filename = Path(file.filename or "").name
    if not filename:
        raise HTTPException(status_code=400, detail="Nom de fichier manquant.")

    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_DOC_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail=f"Type de fichier non supporté ({ext}). Autorisés : {sorted(_ALLOWED_DOC_EXTENSIONS)}",
        )

    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="Le fichier est vide.")
    if len(contents) > _MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Fichier trop volumineux (> {_MAX_UPLOAD_BYTES // (1024*1024)} MB).",
        )

    documents_folder = Path(settings.documents_folder) if getattr(settings, "documents_folder", None) else Path("./documents")

    try:
        result = index_uploaded_file(
            file_bytes=contents,
            filename=filename,
            save_dir=documents_folder,
            vectorstore=orchestrator.vectorstore,
            semantic_cache=orchestrator.cache,
        )
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Indexation échouée : {e}")

    return DocumentUploadResponse(
        status=result.status,
        source=result.source,
        doc_hash=result.doc_hash,
        chunks_indexed=result.chunks_indexed,
        chunks_removed=result.chunks_removed,
        message=result.message,
    )


@app.get("/admin/documents", response_model=DocumentListResponse)
def admin_list_documents(user: dict = Depends(require_role("admin"))):
    """Liste les documents indexés (agrégés par nom de fichier)."""
    if not orchestrator or orchestrator.vectorstore is None:
        raise HTTPException(
            status_code=503,
            detail="Le vectorstore (Qdrant) n'est pas disponible — impossible de lister.",
        )

    documents_folder = Path(settings.documents_folder) if getattr(settings, "documents_folder", None) else Path("./documents")

    try:
        # save_dir permet de retrouver une date d'import pour les documents
        # indexés avant l'ajout de `indexed_at` (fallback sur le mtime disque).
        docs = list_indexed_documents(orchestrator.vectorstore, save_dir=documents_folder)
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Listing échoué : {e}")

    return DocumentListResponse(
        documents=[IndexedDocument(**d) for d in docs],
        total=len(docs),
    )


@app.delete("/admin/documents/{source}", response_model=DocumentDeleteResponse)
def admin_delete_document(
    source: str,
    user: dict = Depends(require_role("admin")),
):
    """Supprime un document : chunks Qdrant + fichier disque + cache invalidé."""
    if not orchestrator or orchestrator.vectorstore is None:
        raise HTTPException(
            status_code=503,
            detail="Le vectorstore (Qdrant) n'est pas disponible — impossible de supprimer.",
        )

    documents_folder = Path(settings.documents_folder) if getattr(settings, "documents_folder", None) else Path("./documents")

    try:
        result = delete_document(
            source=source,
            save_dir=documents_folder,
            vectorstore=orchestrator.vectorstore,
            semantic_cache=orchestrator.cache,
        )
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Suppression échouée : {e}")

    if result.status == "not_found":
        raise HTTPException(status_code=404, detail=result.message)

    return DocumentDeleteResponse(
        status=result.status,
        source=result.source,
        chunks_removed=result.chunks_removed,
        message=result.message,
    )


@app.post("/reset")
def reset_memory(user: dict = Depends(get_current_user)):
    """Vide l'historique conversationnel de l'utilisateur connecté."""
    orchestrator.history_store.clear(f"user:{user['id']}")
    return {"status": "success", "message": "Historique conversationnel effacé."}


@app.get("/info")
async def get_info(user: dict = Depends(get_current_user)):
    """Retourne le statut du moteur RAG (le seul moteur métier)."""
    if not orchestrator:
        raise HTTPException(status_code=503, detail="Agent non initialisé")
    return {"rag_enabled": orchestrator.vectorstore is not None}


@app.get("/health")
async def health_check():
    """Health check pour monitoring.

    Vérifie réellement les dépendances critiques :
      - `agent_ready` : l'orchestrateur a démarré
      - `rag_enabled` : Qdrant joignable (sinon "base indisponible" à chaque Q)
      - `db_connected`: Postgres répond (sinon auth + feedback K.O.)

    Statut :
      - unhealthy : orchestrateur non initialisé OU Postgres injoignable
                    (l'auth ne fonctionne plus → service réellement cassé)
      - degraded  : API + DB OK mais RAG H.S.
      - healthy   : tout est opérationnel
    """
    db_connected = check_db_connection()

    if not orchestrator:
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "agent_ready": False,
                "rag_enabled": False,
                "db_connected": db_connected,
            },
        )

    rag_enabled = orchestrator.vectorstore is not None

    if not db_connected:
        status, http = "unhealthy", 503
    elif not rag_enabled:
        status, http = "degraded", 200
    else:
        status, http = "healthy", 200

    return JSONResponse(
        status_code=http,
        content={
            "status": status,
            "agent_ready": True,
            "rag_enabled": rag_enabled,
            "db_connected": db_connected,
        },
    )


# ==========================================
# 8. GESTION DES ERREURS GLOBALES (optionnel mais pro)
# ==========================================
@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    """Catch toutes les erreurs non gérées"""
    import traceback
    print(f"\n❌ ERREUR NON GÉRÉE")
    print(f"Route : {request.url}")
    traceback.print_exc()

    return JSONResponse(
        status_code=500,
        content={
            "error": "Erreur interne du serveur",
            "detail": str(exc),
            "type": type(exc).__name__,
        },
    )