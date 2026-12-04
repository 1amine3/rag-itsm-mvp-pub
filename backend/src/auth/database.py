"""
Couche d'accès aux utilisateurs — Postgres via SQLAlchemy (sync).

⚠️ Le SCHÉMA est désormais géré par Alembic (`alembic upgrade head`), plus par
   ce module. `init_db()` ne fait que seeder l'admin par défaut.

Les fonctions publiques conservent leur signature et renvoient des `dict`
(comme l'ancienne version SQLite) pour ne rien casser côté routes/dépendances.
"""
import logging
import os
from typing import Optional

from sqlalchemy import select, update as sa_update, delete as sa_delete
from sqlalchemy.exc import ProgrammingError, OperationalError

from backend.src.db import get_session
from backend.src.models import User
from backend.src.auth.security import hash_password

logger = logging.getLogger(__name__)


# ─── Helpers ────────────────────────────────────────────
def _user_dict(u: User, include_hash: bool = True) -> dict:
    d = {
        "id": u.id,
        "username": u.username,
        "email": u.email,
        "role": u.role,
        "is_active": u.is_active,
        "must_change_password": u.must_change_password,
        "created_at": u.created_at.isoformat() if u.created_at else None,
    }
    if include_hash:
        d["hashed_password"] = u.hashed_password
    return d


# ─── Bootstrap ──────────────────────────────────────────
def init_db():
    """Seed l'admin par défaut (le schéma est créé par Alembic).

    Identifiants pilotés par l'env : ADMIN_SEED_EMAIL / _USERNAME / _PASSWORD.
    À défaut de mot de passe, fallback dev avec avertissement.
    """
    seed_email = os.getenv("ADMIN_SEED_EMAIL", "admin@itsm.local")
    seed_username = os.getenv("ADMIN_SEED_USERNAME", "admin")
    seed_password = os.getenv("ADMIN_SEED_PASSWORD")

    try:
        with get_session() as s:
            existing = s.scalar(select(User).where(User.email == seed_email))
            if existing is not None:
                return
            if not seed_password:
                seed_password = "admin333"
                print(
                    "⚠️  ADMIN_SEED_PASSWORD non défini — admin créé avec un mot de passe "
                    "de DÉVELOPPEMENT par défaut. Définissez ADMIN_SEED_PASSWORD avant la prod."
                )
            s.add(User(
                username=seed_username,
                email=seed_email,
                hashed_password=hash_password(seed_password),
                role="admin",
                is_active=True,
                must_change_password=True,
            ))
            print(f"✅ Admin par défaut créé : {seed_email} (changement requis à la 1ère connexion)")
    except (ProgrammingError, OperationalError) as e:
        # Table absente → migrations pas encore appliquées.
        logger.error(
            f"[DB] Seed admin impossible ({type(e).__name__}). "
            f"Avez-vous lancé `alembic upgrade head` ? Détail : {e}"
        )


# ─── CRUD ───────────────────────────────────────────────
def get_user_by_email(email: str) -> Optional[dict]:
    with get_session() as s:
        u = s.scalar(select(User).where(User.email == email))
        return _user_dict(u) if u else None


def get_user_by_id(user_id: int) -> Optional[dict]:
    with get_session() as s:
        u = s.get(User, user_id)
        return _user_dict(u) if u else None


def get_all_users() -> list[dict]:
    with get_session() as s:
        users = s.scalars(select(User).order_by(User.id)).all()
        return [_user_dict(u, include_hash=False) for u in users]


def create_user(username: str, email: str, password: str, role: str = "user") -> dict:
    with get_session() as s:
        u = User(
            username=username,
            email=email,
            hashed_password=hash_password(password),
            role=role,
            is_active=True,
            must_change_password=True,  # nouveau user → doit changer son mdp
        )
        s.add(u)
        s.flush()          # peuple u.id avant la fin de la transaction
        return _user_dict(u, include_hash=False)


def delete_user(user_id: int) -> bool:
    with get_session() as s:
        result = s.execute(sa_delete(User).where(User.id == user_id))
        return result.rowcount > 0


def update_password(user_id: int, new_password: str) -> bool:
    with get_session() as s:
        result = s.execute(
            sa_update(User)
            .where(User.id == user_id)
            .values(hashed_password=hash_password(new_password), must_change_password=False)
        )
        return result.rowcount > 0
