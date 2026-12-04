"""
Journal d'audit & feedback — Postgres via SQLAlchemy (sync).

Design inchangé :
  - chaque réponse est enregistrée à la génération (avant toute note) ;
  - la note (👍/👎) est un UPDATE de la même ligne ;
  - on en tire : audit complet, taux de couverture (rated/total), satisfaction.

⚠️ Le SCHÉMA est géré par Alembic. `init_feedback_db()` est conservé pour
   compatibilité d'import mais ne crée plus de table (no-op).
"""
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from sqlalchemy import select, update as sa_update, func, case

from backend.src.db import get_session
from backend.src.models import Response

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------- #
# Bootstrap (no-op : schéma géré par Alembic)
# ---------------------------------------------------------------------- #
def init_feedback_db() -> None:
    """Conservé pour compat d'import. Le schéma vient des migrations Alembic."""
    logger.info("[FEEDBACK] Schéma géré par Alembic (init no-op).")


# ---------------------------------------------------------------------- #
# Writes
# ---------------------------------------------------------------------- #
def record_response(
    *,
    response_id: str,
    user_id: int,
    question: str,
    answer: str,
    sources: List[str],
    confidence: float,
    grounded: bool,
    blocked: bool,
    block_reason: Optional[str],
    cached: bool = False,
) -> None:
    """Audit-log une réponse. Fail-open (log et continue)."""
    try:
        with get_session() as s:
            s.add(Response(
                response_id=response_id,
                user_id=user_id,
                question=question,
                answer=answer,
                sources=json.dumps(sources, ensure_ascii=False),
                confidence=float(confidence),
                grounded=bool(grounded),
                blocked=bool(blocked),
                block_reason=block_reason,
                cached=bool(cached),
            ))
    except Exception as e:
        logger.warning(f"[FEEDBACK] record_response failed (ignored): {e}")


def record_rating(
    *,
    response_id: str,
    user_id: int,
    rating: int,
    comment: Optional[str] = None,
) -> bool:
    """Attache une note à une réponse existante.

    Retourne True si une ligne a été modifiée (la réponse existe ET appartient
    à cet utilisateur). Le filtre user_id empêche de noter la réponse d'autrui.
    """
    if rating not in (-1, 1):
        raise ValueError("rating must be -1 or +1")
    with get_session() as s:
        result = s.execute(
            sa_update(Response)
            .where(Response.response_id == response_id, Response.user_id == user_id)
            .values(rating=rating, comment=comment, rated_at=datetime.now(timezone.utc))
        )
        return result.rowcount > 0


# ---------------------------------------------------------------------- #
# Analytics (admin-only)
# ---------------------------------------------------------------------- #
def get_stats(days: int = 30) -> dict:
    """Métriques de satisfaction agrégées sur les `days` derniers jours."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=int(days))
    with get_session() as s:
        row = s.execute(
            select(
                func.count().label("total"),
                func.coalesce(func.sum(case((Response.rating == 1, 1), else_=0)), 0).label("up"),
                func.coalesce(func.sum(case((Response.rating == -1, 1), else_=0)), 0).label("down"),
                func.coalesce(func.sum(case((Response.rating.is_not(None), 1), else_=0)), 0).label("rated"),
                func.coalesce(func.sum(case((Response.cached.is_(True), 1), else_=0)), 0).label("cached_count"),
                func.coalesce(func.sum(case((Response.blocked.is_(True), 1), else_=0)), 0).label("blocked_count"),
                func.coalesce(func.avg(Response.confidence), 0.0).label("avg_confidence"),
                func.coalesce(func.avg(case((Response.grounded.is_(False), 1.0), else_=0.0)), 0.0).label("ungrounded_rate"),
            ).where(Response.created_at >= cutoff)
        ).one()

    total = row.total or 0
    rated = row.rated or 0
    up = row.up or 0
    down = row.down or 0
    return {
        "period_days": days,
        "total_responses": total,
        "rated_responses": rated,
        "thumbs_up": up,
        "thumbs_down": down,
        "cached_responses": row.cached_count or 0,
        "blocked_responses": row.blocked_count or 0,
        "rating_coverage": round(rated / total, 3) if total else 0.0,
        "satisfaction_rate": round(up / rated, 3) if rated else None,
        "avg_confidence": round(float(row.avg_confidence or 0.0), 3),
        "ungrounded_rate": round(float(row.ungrounded_rate or 0.0), 3),
    }


def get_recent_negative(limit: int = 50) -> List[dict]:
    """Dernières réponses 👎 avec contexte complet pour investigation."""
    limit = max(1, min(int(limit), 500))
    with get_session() as s:
        rows = s.scalars(
            select(Response)
            .where(Response.rating == -1)
            .order_by(Response.rated_at.desc())
            .limit(limit)
        ).all()
        return [
            {
                "response_id": r.response_id,
                "user_id": r.user_id,
                "question": r.question,
                "answer": r.answer,
                "comment": r.comment,
                "confidence": r.confidence,
                "grounded": bool(r.grounded),
                "sources": json.loads(r.sources) if r.sources else [],
                "cached": bool(r.cached),
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "rated_at": r.rated_at.isoformat() if r.rated_at else None,
            }
            for r in rows
        ]
