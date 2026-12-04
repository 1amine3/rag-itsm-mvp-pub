# src/api/schemas.py
from pydantic import BaseModel, Field
from typing import List, Literal, Optional


class QueryRequest(BaseModel):
    question: str = Field(
        ...,
        description="La question de l'utilisateur sur l'ITSM",
        example="Comment réinitialiser mon mot de passe ?",
    )
    conversation_id: Optional[int] = Field(
        default=None,
        description="Conversation cible. Si absent, une nouvelle conversation est créée.",
    )


class ChunkInfo(BaseModel):
    source: str
    type: Literal["texte", "tableau", "image_caption","liste"] = "texte"
    preview: str
    content: str


class QueryResponse(BaseModel):
    response_id: str = Field(
        ...,
        description="UUID unique de cette réponse — utilisé pour POST /chat/{response_id}/feedback",
    )
    conversation_id: int = Field(
        ...,
        description="Conversation à laquelle ce tour appartient (créée si nécessaire).",
    )
    question: str
    answer: str
    sources: List[str] = Field(
        default_factory=list,
        description="Liste dédoublonnée des documents sources utilisés",
    )
    chunks_info: List[ChunkInfo] = Field(
        default_factory=list,
        description="Détail des chunks récupérés (source, type, contenu)",
    )

    # ── Guardrails & quality metadata ─────────────────────────────────────
    confidence: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Score de confiance dérivé des similarités Qdrant",
    )
    grounded: bool = Field(
        default=True,
        description="True si la réponse est entièrement supportée par le contexte (judge LLM)",
    )
    blocked: bool = Field(
        default=False,
        description="True si la requête a été bloquée par le guard (injection détectée)",
    )
    block_reason: Optional[str] = Field(
        default=None,
        description="Motif du blocage (prompt_injection_detected, input_too_long...)",
    )


# ──────────────────────────────────────────────────────────────────────
# Feedback (Thumbs Up / Down)
# ──────────────────────────────────────────────────────────────────────
class FeedbackRequest(BaseModel):
    rating: Literal[1, -1] = Field(
        ..., description="+1 = thumbs up, -1 = thumbs down"
    )
    comment: Optional[str] = Field(
        default=None, max_length=2000,
        description="Commentaire libre optionnel (raison du 👎, suggestion, etc.)",
    )


class FeedbackResponse(BaseModel):
    status: Literal["success", "not_found"]
    message: str


class DocumentUploadResponse(BaseModel):
    status: Literal["indexed", "duplicate", "replaced", "empty"]
    source: str
    doc_hash: str
    chunks_indexed: int = 0
    chunks_removed: int = 0
    message: str


class IndexedDocument(BaseModel):
    source: str
    chunks: int
    doc_hash: Optional[str] = None
    indexed_at: Optional[str] = Field(
        None, description="Date d'import ISO-8601 — null si inconnue (doc legacy)"
    )
    content_types: dict[str, int]


class DocumentListResponse(BaseModel):
    documents: List[IndexedDocument]
    total: int


class DocumentDeleteResponse(BaseModel):
    status: Literal["deleted", "not_found"]
    source: str
    chunks_removed: int = 0
    message: str


class FeedbackStats(BaseModel):
    period_days: int
    total_responses: int
    rated_responses: int
    thumbs_up: int
    thumbs_down: int
    cached_responses: int
    blocked_responses: int
    rating_coverage: float = Field(..., description="rated / total")
    satisfaction_rate: Optional[float] = Field(
        None, description="thumbs_up / (thumbs_up + thumbs_down) — null si aucun rating"
    )
    avg_confidence: float
    ungrounded_rate: float


# ──────────────────────────────────────────────────────────────────────
# Conversations (historique durable)
# ──────────────────────────────────────────────────────────────────────
class ConversationSummary(BaseModel):
    id: int
    title: str
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class MessageOut(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    sources: List[str] = Field(default_factory=list)
    response_id: Optional[str] = None
    created_at: Optional[str] = None


class ConversationDetail(ConversationSummary):
    messages: List[MessageOut] = Field(default_factory=list)


class CreateConversationRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=200)


class RenameConversationRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
