from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import APIError
from app.core.security import (
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models import RefreshToken, User
from app.models.enums import UserRole
from app.schemas.auth import RegisterRequest, TokenPair
from app.utils.jwt import create_access_token


def _issue_token_pair(db: Session, user: User) -> TokenPair:
    raw_refresh = generate_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(raw_refresh),
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    return TokenPair(
        access_token=create_access_token(str(user.id), user.role.value),
        refresh_token=raw_refresh,
        expires_in=settings.access_token_expire_minutes * 60,
    )


def register_user(db: Session, payload: RegisterRequest) -> User:
    email = payload.email.lower()
    existing = db.scalar(select(User.id).where(User.email == email))
    if existing is not None:
        raise APIError(409, "An account with this email already exists", code="email_taken")

    user = User(
        full_name=payload.full_name.strip(),
        email=email,
        phone=payload.phone.strip() if payload.phone else None,
        password_hash=hash_password(payload.password),
        role=UserRole.ATTENDEE,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise APIError(
            409, "An account with this email already exists", code="email_taken"
        ) from exc
    db.refresh(user)
    return user


def authenticate_user(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email.lower()))
    if user is None or not verify_password(password, user.password_hash):
        raise APIError(401, "Invalid email or password", code="invalid_credentials")
    if not user.is_active:
        raise APIError(403, "User account is disabled", code="inactive_user")
    return user


def login_user(db: Session, email: str, password: str) -> TokenPair:
    user = authenticate_user(db, email, password)
    pair = _issue_token_pair(db, user)
    db.commit()
    return pair


def rotate_refresh_token(db: Session, raw_token: str) -> TokenPair:
    token_hash = hash_refresh_token(raw_token)
    now = datetime.now(UTC)
    record = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    )
    if record is None or record.revoked_at is not None:
        raise APIError(401, "Invalid refresh token", code="invalid_refresh_token")
    if record.expires_at <= now:
        raise APIError(401, "Refresh token expired", code="refresh_token_expired")

    user = db.get(User, record.user_id)
    if user is None:
        raise APIError(401, "Invalid refresh token", code="invalid_refresh_token")
    if not user.is_active:
        raise APIError(403, "User account is disabled", code="inactive_user")

    record.revoked_at = now
    pair = _issue_token_pair(db, user)
    db.commit()
    return pair


def revoke_refresh_token(db: Session, raw_token: str) -> None:
    token_hash = hash_refresh_token(raw_token)
    record = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    )
    if record is not None and record.revoked_at is None:
        record.revoked_at = datetime.now(UTC)
        db.commit()
