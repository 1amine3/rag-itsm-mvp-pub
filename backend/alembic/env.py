"""Environnement de migration Alembic.

Réutilise le moteur applicatif (configuré depuis settings.database_url) et la
métadonnée des modèles ORM → `alembic revision --autogenerate` fonctionne.
"""
from logging.config import fileConfig

from alembic import context

# Moteur + métadonnée applicatifs (import des modèles → enregistre les tables)
from backend.src.db import Base, engine
from backend.src import models  # noqa: F401  (force l'enregistrement des tables)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Mode offline : génère le SQL sans connexion (utilise l'URL du moteur)."""
    context.configure(
        url=str(engine.url),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Mode online : exécute les migrations via le moteur applicatif."""
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
