"""
Migration one-shot des données SQLite → Postgres.

Copie les comptes (`users.db` → table users) et le journal de feedback
(`feedback.db` → table responses) vers Postgres via SQLAlchemy.

Pré-requis :
  1. Postgres démarré (docker compose up -d postgres)
  2. Schéma appliqué :  alembic -c backend/alembic.ini upgrade head
  3. DATABASE_URL pointant vers Postgres (cf. .env)

Idempotent : on saute les lignes dont la clé primaire existe déjà côté Postgres.

Usage :
    python -m backend.scripts.migrate_sqlite_to_postgres
    python -m backend.scripts.migrate_sqlite_to_postgres --users path/users.db --feedback path/feedback.db
"""
import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import select

from backend.src.db import get_session
from backend.src.models import User, Response

# users.db / feedback.db sont historiquement à la racine de backend/
_BACKEND_DIR = Path(__file__).resolve().parent.parent  # .../backend
_DEFAULT_USERS = _BACKEND_DIR / "users.db"
_DEFAULT_FEEDBACK = _BACKEND_DIR / "feedback.db"


def _parse_dt(value) -> Optional[datetime]:
    """Parse une date SQLite (ISO ou 'YYYY-MM-DD HH:MM:SS') en datetime tz-aware."""
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value))
        except ValueError:
            try:
                dt = datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")
            except ValueError:
                return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _open_sqlite(path: Path) -> Optional[sqlite3.Connection]:
    if not path.exists():
        print(f"   ⏭️  {path.name} introuvable — ignoré.")
        return None
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def migrate_users(path: Path) -> tuple[int, int]:
    conn = _open_sqlite(path)
    if conn is None:
        return 0, 0
    rows = conn.execute("SELECT * FROM users").fetchall()
    conn.close()

    inserted = skipped = 0
    with get_session() as s:
        for r in rows:
            exists = s.scalar(select(User).where(User.email == r["email"]))
            if exists:
                skipped += 1
                continue
            s.add(User(
                id=r["id"],
                username=r["username"],
                email=r["email"],
                hashed_password=r["hashed_password"],
                role=r["role"] or "user",
                is_active=bool(r["is_active"]),
                must_change_password=bool(r["must_change_password"]),
                created_at=_parse_dt(r["created_at"]) or datetime.now(timezone.utc),
            ))
            inserted += 1
    return inserted, skipped


def migrate_responses(path: Path) -> tuple[int, int]:
    conn = _open_sqlite(path)
    if conn is None:
        return 0, 0
    rows = conn.execute("SELECT * FROM responses").fetchall()
    conn.close()

    inserted = skipped = 0
    with get_session() as s:
        for r in rows:
            exists = s.get(Response, r["response_id"])
            if exists:
                skipped += 1
                continue
            s.add(Response(
                response_id=r["response_id"],
                user_id=r["user_id"],
                question=r["question"],
                answer=r["answer"],
                sources=r["sources"],
                confidence=float(r["confidence"] or 0.0),
                grounded=bool(r["grounded"]),
                blocked=bool(r["blocked"]),
                block_reason=r["block_reason"],
                cached=bool(r["cached"]),
                created_at=_parse_dt(r["created_at"]) or datetime.now(timezone.utc),
                rating=r["rating"],
                comment=r["comment"],
                rated_at=_parse_dt(r["rated_at"]),
            ))
            inserted += 1
    return inserted, skipped


def _fix_user_id_sequence() -> None:
    """Réaligne la séquence Postgres de users.id après insertion d'IDs explicites.

    On a copié les id SQLite tels quels ; la séquence d'auto-increment Postgres
    n'est donc pas à jour → le prochain create_user planterait sur un doublon.
    """
    from sqlalchemy import text
    with get_session() as s:
        s.execute(text(
            "SELECT setval(pg_get_serial_sequence('users', 'id'), "
            "COALESCE((SELECT MAX(id) FROM users), 1))"
        ))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", default=str(_DEFAULT_USERS))
    ap.add_argument("--feedback", default=str(_DEFAULT_FEEDBACK))
    args = ap.parse_args()

    print("🚚 Migration SQLite → Postgres\n")

    print(f"👤 Users    ({args.users})")
    u_ins, u_skip = migrate_users(Path(args.users))
    print(f"   ✅ {u_ins} insérés | {u_skip} déjà présents\n")

    print(f"📊 Feedback ({args.feedback})")
    r_ins, r_skip = migrate_responses(Path(args.feedback))
    print(f"   ✅ {r_ins} insérés | {r_skip} déjà présents\n")

    if u_ins:
        _fix_user_id_sequence()
        print("🔧 Séquence users.id réalignée.\n")

    print(f"🎉 Terminé : {u_ins + r_ins} ligne(s) migrée(s).")


if __name__ == "__main__":
    main()
