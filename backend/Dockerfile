# syntax=docker/dockerfile:1.7

# ═══════════════════════════════════════════════════════════════════════
# Stage 1 — Builder : résout & installe les deps Python dans un venv isolé
# ═══════════════════════════════════════════════════════════════════════
FROM python:3.12-slim AS builder

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never

# uv : 10-100× plus rapide que pip
RUN pip install --no-cache-dir uv

# 1) Manifests d'abord → layer Docker cachée tant que les deps ne changent pas
COPY pyproject.toml uv.lock ./

# 2) uv sync (PAS uv pip install !) — respecte [tool.uv.sources]
#    - --frozen           : utilise uv.lock exactement, échec si stale
#    - --no-dev           : skip les deps de dev (groupe [dev-dependencies])
#    - --no-install-project : ne tente pas d'installer le projet lui-même
#                             (on n'a pas de [build-system] et c'est voulu)
#    - BuildKit cache mount : rebuilds incrémentaux quasi-instantanés
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# 3) Sanity check : vérifie que torch est bien la version CPU (pas de nvidia-*)
#    Échoue le build si jamais une wheel CUDA a fuité.
RUN /app/.venv/bin/python -c "import torch, sys; \
    assert '+cpu' in torch.__version__, \
    f'FATAL: CUDA torch leaked into image ({torch.__version__})'; \
    print(f'✅ torch={torch.__version__} (CPU-only)')"


# ═══════════════════════════════════════════════════════════════════════
# Stage 2 — Runtime : image minimale, uniquement venv + code applicatif
# ═══════════════════════════════════════════════════════════════════════
FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

# Récupère le virtualenv déjà construit (avec torch CPU + toutes les deps)
COPY --from=builder /app/.venv /app/.venv

# Code applicatif (Python package + prompts YAML)
COPY backend/ ./backend/

EXPOSE 8000

# Module path = exactement ce que les imports utilisent
CMD ["uvicorn", "backend.src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
