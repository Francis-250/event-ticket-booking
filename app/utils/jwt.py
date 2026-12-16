import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from jose import JWTError, jwt

from app.core.config import settings
from app.core.errors import APIError


def create_access_token(subject: str, role: str) -> str:
    """Create a signed access JWT for a user."""
    now = datetime.now(UTC)
    payload = {
        "sub": subject,
        "role": role,
        "type": "access",
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
        "iat": now,
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode an access JWT or raise a 401 API error."""
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    except JWTError as exc:
        raise APIError(401, "Invalid or expired token", code="invalid_token") from exc

    if not payload.get("sub") or payload.get("type") != "access":
        raise APIError(401, "Invalid token", code="invalid_token")
    return payload
