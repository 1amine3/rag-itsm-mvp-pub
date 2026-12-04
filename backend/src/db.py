"""
Infrastructure SQLAlchemy partagée (Postgres, sync + psycopg v3).

- `engine`        : moteur synchrone, pool pré-ping (reconnexion transparente).
- `SessionLocal`  : factory de sessions.
- `get_session()` : context manager — commit auto, rollback sur exception, close.
- `Base`          : base déclarative dont héritent tous les modèles ORM.

Le moteur est créé paresseusement (create_engine n'ouvre pas de connexion),
donc importer ce module ne nécessite pas que Postgres soit déjà joignable.
"""
import logging
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.src.api.core.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base déclarative — `Base.metadata` est la cible des migrations Alembic."""
    pass


engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,      # détecte les connexions mortes avant usage
    pool_size=10,
    max_overflow=20,
    future=True,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,  # les objets restent lisibles après commit
    future=True,
)


@contextmanager
def get_session() -> Iterator[Session]:
    """Yield une session transactionnelle. Commit si OK, rollback sinon."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_connection() -> bool:
    """Ping Postgres (SELECT 1). Retourne True si joignable, False sinon.

    Utilisé par /health pour distinguer un service pleinement sain d'un service
    dont la base est tombée (auth + feedback K.O.). Ne lève jamais.
    """
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as e:
        logger.warning(f"[DB] health check KO : {type(e).__name__}: {e}")
        return False
