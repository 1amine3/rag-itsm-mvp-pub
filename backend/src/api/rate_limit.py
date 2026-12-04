"""
Limiteur de débit minimaliste basé sur Redis (fenêtre fixe).

Réutilise le ConnectionPool partagé de history_store — pas de connexion en plus.
Fail-open : si Redis est injoignable, on autorise la requête (cohérent avec la
philosophie du reste du projet — un composant cassé ne bloque jamais le service).

Usage :
    limiter = get_login_limiter()
    if not limiter.allow(client_ip):
        raise HTTPException(429, "Trop de tentatives...")
"""
import logging
from typing import Optional

import redis

from backend.src.services.history_store import get_redis_pool

logger = logging.getLogger(__name__)


class RateLimiter:
    """Compteur fenêtre-fixe : `max_attempts` requêtes par `window_seconds`."""

    def __init__(self, prefix: str, max_attempts: int, window_seconds: int):
        self._prefix = prefix
        self._max = max_attempts
        self._window = window_seconds
        try:
            self._client = redis.Redis(connection_pool=get_redis_pool())
        except Exception as e:  # pragma: no cover
            logger.warning(f"[RATELIMIT] Redis indisponible — limiteur désactivé : {e}")
            self._client = None

    def allow(self, identifier: str) -> bool:
        """True si la requête est autorisée, False si le quota est dépassé.

        L'EXPIRE n'est posé qu'au premier hit de la fenêtre → vraie fenêtre fixe
        (le TTL n'est pas réinitialisé à chaque tentative)."""
        if self._client is None:
            return True
        try:
            key = f"ratelimit:{self._prefix}:{identifier}"
            count = self._client.incr(key)
            if count == 1:
                self._client.expire(key, self._window)
            if count > self._max:
                logger.warning(
                    f"[RATELIMIT] Quota dépassé pour '{identifier}' "
                    f"({count}/{self._max} en {self._window}s)"
                )
                return False
            return True
        except Exception as e:
            logger.warning(f"[RATELIMIT] Erreur (fail-open, requête autorisée) : {e}")
            return True


# ---------------------------------------------------------------------- #
# Singleton — limiteur de login (anti-brute-force)
# ---------------------------------------------------------------------- #
_login_limiter: Optional[RateLimiter] = None


def get_login_limiter() -> RateLimiter:
    """10 tentatives de login / 60s par IP."""
    global _login_limiter
    if _login_limiter is None:
        _login_limiter = RateLimiter(prefix="login", max_attempts=10, window_seconds=60)
    return _login_limiter
