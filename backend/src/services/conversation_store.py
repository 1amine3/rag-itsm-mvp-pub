"""
Gestion des conversations durables (Postgres via SQLAlchemy).

Source de vérité des fils de discussion utilisateur :
  - create / list / get / delete (avec contrôle de propriété user_id)
  - add_message : ajoute un message ET touche updated_at de la conversation
  - get_recent_messages : fenêtre pour la reformulation (remplace la mémoire Redis)
  - purge_inactive : rétention — supprime les conversations inactives > N jours

Tous les accès "par conversation" passent un user_id et filtrent dessus
(prévention IDOR : un user ne peut pas lire/modifier le fil d'un autre).
"""
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from sqlalchemy import delete as sa_delete, func, select, update as sa_update

from backend.src.db import get_session
from backend.src.models import Conversation, Message

logger = logging.getLogger(__name__)

# Fenêtre de messages relue pour la reformulation multi-tour.
_HISTORY_WINDOW = 6
# Rétention : suppression au-delà de N jours d'inactivité.
RETENTION_DAYS = 10
# Longueur max d'un titre auto-dérivé du 1er message.
_TITLE_MAX = 60


# ---------------------------------------------------------------------- #
# Helpers de sérialisation
# ---------------------------------------------------------------------- #
def _conv_summary(c: Conversation) -> dict:
    return {
        "id": c.id,
        "title": c.title,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


def _message_dict(m: Message) -> dict:
    return {
        "id": m.id,
        "role": m.role,
        "content": m.content,
        "sources": json.loads(m.sources) if m.sources else [],
        "response_id": m.response_id,
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


def _derive_title(first_message: str) -> str:
    title = " ".join(first_message.strip().split())
    if len(title) > _TITLE_MAX:
        title = title[:_TITLE_MAX].rstrip() + "…"
    return title or "Nouvelle conversation"


# ---------------------------------------------------------------------- #
# CRUD
# ---------------------------------------------------------------------- #
def create_conversation(user_id: int, title: Optional[str] = None) -> dict:
    with get_session() as s:
        c = Conversation(user_id=user_id, title=title or "Nouvelle conversation")
        s.add(c)
        s.flush()
        return _conv_summary(c)


def list_conversations(user_id: int) -> List[dict]:
    """Conversations d'un user, les plus récemment actives d'abord."""
    with get_session() as s:
        rows = s.scalars(
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.updated_at.desc())
        ).all()
        return [_conv_summary(c) for c in rows]


def get_conversation(conversation_id: int, user_id: int) -> Optional[dict]:
    """Détail + messages. None si introuvable OU n'appartient pas au user."""
    with get_session() as s:
        c = s.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )
        if c is None:
            return None
        msgs = s.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at)
        ).all()
        return {**_conv_summary(c), "messages": [_message_dict(m) for m in msgs]}


def delete_conversation(conversation_id: int, user_id: int) -> bool:
    """Supprime la conversation (et ses messages via cascade). Owner check."""
    with get_session() as s:
        result = s.execute(
            sa_delete(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )
        return result.rowcount > 0


def rename_conversation(conversation_id: int, user_id: int, title: str) -> bool:
    with get_session() as s:
        result = s.execute(
            sa_update(Conversation)
            .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
            .values(title=title[:200])
        )
        return result.rowcount > 0


def owns_conversation(conversation_id: int, user_id: int) -> bool:
    with get_session() as s:
        return s.scalar(
            select(func.count())
            .select_from(Conversation)
            .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
        ) > 0


# ---------------------------------------------------------------------- #
# Messages
# ---------------------------------------------------------------------- #
def add_message(
    conversation_id: int,
    role: str,
    content: str,
    *,
    sources: Optional[List[str]] = None,
    response_id: Optional[str] = None,
    auto_title: bool = False,
) -> None:
    """Ajoute un message et touche updated_at de la conversation (1 transaction).

    Si `auto_title` et que la conversation a encore le titre par défaut, on dérive
    le titre depuis ce message (typiquement le 1er message utilisateur).
    """
    with get_session() as s:
        s.add(Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            sources=json.dumps(sources, ensure_ascii=False) if sources else None,
            response_id=response_id,
        ))
        values = {"updated_at": datetime.now(timezone.utc)}
        if auto_title:
            conv = s.get(Conversation, conversation_id)
            if conv is not None and conv.title == "Nouvelle conversation":
                values["title"] = _derive_title(content)
        s.execute(
            sa_update(Conversation).where(Conversation.id == conversation_id).values(**values)
        )


def get_recent_messages(conversation_id: int, limit: int = _HISTORY_WINDOW) -> List[dict]:
    """Derniers messages (ordre chronologique) pour la reformulation multi-tour."""
    with get_session() as s:
        rows = s.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        ).all()
        return [_message_dict(m) for m in reversed(rows)]


# ---------------------------------------------------------------------- #
# Rétention
# ---------------------------------------------------------------------- #
def purge_inactive(days: int = RETENTION_DAYS) -> int:
    """Supprime les conversations inactives depuis > `days` jours.

    Les messages partent en cascade (ON DELETE CASCADE). Retourne le nombre
    de conversations supprimées.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with get_session() as s:
        result = s.execute(
            sa_delete(Conversation).where(Conversation.updated_at < cutoff)
        )
        n = result.rowcount or 0
    if n:
        logger.info(f"[RETENTION] {n} conversation(s) inactive(s) (> {days}j) supprimée(s).")
    return n
