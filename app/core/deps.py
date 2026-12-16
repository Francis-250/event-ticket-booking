import uuid
from collections.abc import Callable

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.errors import APIError
from app.db.session import get_db
from app.models import User
from app.models.enums import UserRole
from app.services.ai_rate_limit import ai_rate_limiter
from app.utils.jwt import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise APIError(
            401,
            "Authentication required",
            code="unauthorized",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(credentials.credentials)
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except (ValueError, KeyError) as exc:
        raise APIError(401, "Invalid token", code="invalid_token") from exc

    user = db.get(User, user_id)
    if user is None:
        raise APIError(401, "Invalid token", code="invalid_token")
    if not user.is_active:
        raise APIError(403, "User account is disabled", code="inactive_user")
    return user


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    if credentials is None or credentials.scheme.lower() != "bearer":
        return None
    payload = decode_access_token(credentials.credentials)
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except (ValueError, KeyError):
        return None
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        return None
    return user


def require_roles(*roles: UserRole) -> Callable[..., User]:
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise APIError(
                403, "You do not have permission to perform this action", code="forbidden"
            )
        return user

    return dependency


require_admin = require_roles(UserRole.ADMIN)
require_organizer = require_roles(UserRole.ORGANIZER, UserRole.ADMIN)
require_attendee = require_roles(UserRole.ATTENDEE)


def rate_limit_ai(user: User = Depends(get_current_user)) -> User:
    """Apply the per-user AI quota and return the authenticated user."""
    ai_rate_limiter.check(str(user.id))
    return user
