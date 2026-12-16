from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import require_admin
from app.db.session import get_db
from app.models import User
from app.models.enums import UserRole
from app.schemas.common import Page, paginate
from app.schemas.user import UserActiveUpdate, UserRead, UserRoleUpdate
from app.services import user_service

router = APIRouter()


@router.get("", response_model=Page[UserRead])
def list_users(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    search: Annotated[str | None, Query(max_length=200)] = None,
    role: UserRole | None = None,
) -> Page[UserRead]:
    users, total = user_service.list_users(
        db, page=page, page_size=page_size, search=search, role=role
    )
    return paginate([UserRead.model_validate(user) for user in users], total, page, page_size)


@router.get("/{user_id}", response_model=UserRead)
def get_user(
    user_id: UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> User:
    return user_service.get_user_or_404(db, user_id)


@router.patch("/{user_id}/role", response_model=UserRead)
def update_role(
    user_id: UUID,
    payload: UserRoleUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> User:
    return user_service.update_user_role(db, admin, user_id, payload.role)


@router.patch("/{user_id}/active", response_model=UserRead)
def update_active(
    user_id: UUID,
    payload: UserActiveUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> User:
    return user_service.set_user_active(db, admin, user_id, payload.is_active)
