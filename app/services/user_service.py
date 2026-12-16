from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.errors import APIError
from app.models import RefreshToken, User
from app.models.enums import UserRole


def get_user_or_404(db: Session, user_id: UUID) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise APIError(404, "User not found", code="user_not_found")
    return user


def list_users(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None = None,
    role: UserRole | None = None,
) -> tuple[list[User], int]:
    filters = []
    if search:
        pattern = f"%{search.strip().lower()}%"
        filters.append(or_(func.lower(User.full_name).like(pattern), User.email.like(pattern)))
    if role is not None:
        filters.append(User.role == role)

    total = db.scalar(select(func.count()).select_from(User).where(*filters)) or 0
    users = list(
        db.scalars(
            select(User)
            .where(*filters)
            .order_by(User.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return users, total


def update_user_role(db: Session, admin: User, user_id: UUID, role: UserRole) -> User:
    user = get_user_or_404(db, user_id)
    if user.id == admin.id and role != UserRole.ADMIN:
        raise APIError(409, "You cannot change your own admin role", code="cannot_change_own_role")
    user.role = role
    db.commit()
    db.refresh(user)
    return user


def set_user_active(db: Session, admin: User, user_id: UUID, is_active: bool) -> User:
    user = get_user_or_404(db, user_id)
    if user.id == admin.id and not is_active:
        raise APIError(409, "You cannot deactivate your own account", code="cannot_deactivate_self")

    user.is_active = is_active
    if not is_active:
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
    db.commit()
    db.refresh(user)
    return user
