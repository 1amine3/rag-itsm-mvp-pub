"""
FastAPI dependencies for authentication and role-based access control.
"""
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError

from backend.src.auth.security import decode_token
from backend.src.auth.database import get_user_by_id

# Bearer scheme — expects "Authorization: Bearer <token>" header.
# Plus simple que OAuth2PasswordBearer pour Swagger UI : suffit de coller le JWT.
bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict:
    """
    Dependency that extracts and validates the current user from the JWT token.
    Returns the full user dict from the database.
    Raises 401 if token is invalid or user not found.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token invalide ou expiré",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = credentials.credentials

    try:
        payload = decode_token(token)
        sub = payload.get("sub")
        if sub is None:
            print("⚠️ JWT auth: 'sub' claim manquant dans le token")
            raise credentials_exception
        user_id = int(sub)  # sub est encodé en str (JWT spec) → reconvertit en int
    except JWTError as e:
        print(f"⚠️ JWT auth: échec de décodage — {type(e).__name__}: {e}")
        raise credentials_exception
    except (ValueError, TypeError) as e:
        print(f"⚠️ JWT auth: 'sub' invalide — {e}")
        raise credentials_exception

    user = get_user_by_id(user_id)
    if user is None:
        print(f"⚠️ JWT auth: utilisateur id={user_id} introuvable en DB")
        raise credentials_exception

    if not user.get("is_active", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Compte désactivé",
        )

    return user


def require_role(*roles: str):
    """
    Factory that returns a dependency checking if the current user
    has one of the required roles.
    
    Usage:
        @app.get("/admin/users")
        def list_users(user=Depends(require_role("admin"))):
            ...
    """
    async def role_checker(current_user: dict = Depends(get_current_user)) -> dict:
        if current_user.get("role") not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Accès refusé. Rôle requis : {', '.join(roles)}",
            )
        return current_user

    return role_checker
