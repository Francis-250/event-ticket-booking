from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import APIError
from app.models import Category, Event
from app.schemas.category import CategoryCreate, CategoryUpdate
from app.utils.slug import unique_slug


def list_categories(db: Session) -> list[Category]:
    return list(db.scalars(select(Category).order_by(Category.name)).all())


def get_category_or_404(db: Session, category_id: UUID) -> Category:
    category = db.get(Category, category_id)
    if category is None:
        raise APIError(404, "Category not found", code="category_not_found")
    return category


def _ensure_name_available(db: Session, name: str, exclude_id: UUID | None = None) -> None:
    statement = select(Category.id).where(func.lower(Category.name) == name.lower())
    if exclude_id is not None:
        statement = statement.where(Category.id != exclude_id)
    if db.scalar(statement) is not None:
        raise APIError(409, "A category with this name already exists", code="category_exists")


def create_category(db: Session, payload: CategoryCreate) -> Category:
    name = payload.name.strip()
    _ensure_name_available(db, name)
    category = Category(name=name, slug=unique_slug(db, Category, name))
    db.add(category)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise APIError(
            409, "A category with this name already exists", code="category_exists"
        ) from exc
    db.refresh(category)
    return category


def update_category(db: Session, category_id: UUID, payload: CategoryUpdate) -> Category:
    category = get_category_or_404(db, category_id)
    if payload.name is not None:
        name = payload.name.strip()
        _ensure_name_available(db, name, exclude_id=category.id)
        category.name = name
        category.slug = unique_slug(db, Category, name, exclude_id=category.id)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise APIError(
            409, "A category with this name already exists", code="category_exists"
        ) from exc
    db.refresh(category)
    return category


def delete_category(db: Session, category_id: UUID) -> None:
    category = get_category_or_404(db, category_id)
    event_count = db.scalar(
        select(func.count()).select_from(Event).where(Event.category_id == category.id)
    )
    if event_count:
        raise APIError(
            409,
            "This category is still used by events",
            code="category_in_use",
            details={"event_count": event_count},
        )
    db.delete(category)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise APIError(409, "This category is still in use", code="category_in_use") from exc
