from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.errors import APIError
from app.models import Category, Event, User
from app.models.enums import EventStatus, UserRole
from app.schemas.event import EventCreate, EventUpdate
from app.services import booking_service
from app.utils.slug import unique_slug


def get_event_or_404(db: Session, event_id: UUID) -> Event:
    event = db.scalar(
        select(Event)
        .where(Event.id == event_id)
        .options(selectinload(Event.category), selectinload(Event.ticket_types))
    )
    if event is None:
        raise APIError(404, "Event not found", code="event_not_found")
    return event


def get_event_by_slug(db: Session, slug: str) -> Event:
    event = db.scalar(
        select(Event)
        .where(Event.slug == slug)
        .options(selectinload(Event.category), selectinload(Event.ticket_types))
    )
    if event is None:
        raise APIError(404, "Event not found", code="event_not_found")
    return event


def get_event_by_identifier(db: Session, identifier: str) -> Event:
    """Resolve an event by slug, falling back to its UUID for clients that prefer IDs."""
    try:
        event_id = UUID(identifier)
    except ValueError:
        return get_event_by_slug(db, identifier)
    return get_event_or_404(db, event_id)


def ensure_can_manage(event: Event, user: User) -> None:
    if user.role == UserRole.ADMIN:
        return
    if event.organizer_id != user.id:
        raise APIError(403, "You do not manage this event", code="not_event_owner")


def ensure_can_view(event: Event, user: User | None) -> None:
    if event.status in (EventStatus.PUBLISHED, EventStatus.CANCELLED):
        return
    if user is not None and (user.role == UserRole.ADMIN or event.organizer_id == user.id):
        return
    raise APIError(404, "Event not found", code="event_not_found")


def _base_filters(
    *,
    search: str | None,
    city: str | None,
    category: str | None,
    category_id: UUID | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> list:
    filters = []
    if search:
        pattern = f"%{search.strip().lower()}%"
        filters.append(
            or_(
                func.lower(Event.title).like(pattern),
                func.lower(Event.description).like(pattern),
                func.lower(Event.venue).like(pattern),
                func.lower(Event.city).like(pattern),
            )
        )
    if city:
        filters.append(func.lower(Event.city) == city.strip().lower())
    if category:
        filters.append(Category.slug == category.strip().lower())
    if category_id is not None:
        filters.append(Event.category_id == category_id)
    if date_from is not None:
        filters.append(Event.starts_at >= date_from)
    if date_to is not None:
        filters.append(Event.starts_at <= date_to)
    return filters


def list_public_events(
    db: Session,
    *,
    page: int,
    page_size: int,
    search: str | None = None,
    city: str | None = None,
    category: str | None = None,
    category_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> tuple[list[Event], int]:
    filters = [Event.status == EventStatus.PUBLISHED]
    filters.extend(
        _base_filters(
            search=search,
            city=city,
            category=category,
            category_id=category_id,
            date_from=date_from,
            date_to=date_to,
        )
    )
    statement = select(Event).join(Event.category).where(*filters)
    total = (
        db.scalar(select(func.count()).select_from(Event).join(Event.category).where(*filters)) or 0
    )
    events = list(
        db.scalars(
            statement.options(selectinload(Event.category))
            .order_by(Event.starts_at, Event.title)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return events, total


def list_events_for_user(
    db: Session,
    user: User,
    *,
    page: int,
    page_size: int,
    status: EventStatus | None = None,
) -> tuple[list[Event], int]:
    filters = [] if user.role == UserRole.ADMIN else [Event.organizer_id == user.id]
    if status is not None:
        filters.append(Event.status == status)
    total = db.scalar(select(func.count()).select_from(Event).where(*filters)) or 0
    events = list(
        db.scalars(
            select(Event)
            .where(*filters)
            .options(selectinload(Event.category))
            .order_by(Event.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return events, total


def _get_category(db: Session, category_id: UUID) -> Category:
    category = db.get(Category, category_id)
    if category is None:
        raise APIError(404, "Category not found", code="category_not_found")
    return category


def create_event(db: Session, organizer: User, payload: EventCreate) -> Event:
    category = _get_category(db, payload.category_id)
    event = Event(
        organizer_id=organizer.id,
        category_id=category.id,
        title=payload.title.strip(),
        slug=unique_slug(db, Event, payload.title),
        description=payload.description,
        venue=payload.venue.strip(),
        city=payload.city.strip(),
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        banner_url=payload.banner_url,
        status=EventStatus.DRAFT,
    )
    db.add(event)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise APIError(409, "Could not create the event", code="event_conflict") from exc
    return get_event_or_404(db, event.id)


def update_event(db: Session, event_id: UUID, user: User, payload: EventUpdate) -> Event:
    event = get_event_or_404(db, event_id)
    ensure_can_manage(event, user)
    if event.status in (EventStatus.CANCELLED, EventStatus.COMPLETED):
        raise APIError(409, "This event can no longer be edited", code="event_not_editable")

    data = payload.model_dump(exclude_unset=True)
    if "category_id" in data:
        _get_category(db, data["category_id"])
    for field in ("title", "venue", "city"):
        if field in data and data[field] is not None:
            data[field] = data[field].strip()

    starts_at = data.get("starts_at", event.starts_at)
    ends_at = data.get("ends_at", event.ends_at)
    if ends_at <= starts_at:
        raise APIError(422, "ends_at must be after starts_at", code="invalid_time_range")

    if "title" in data and data["title"]:
        data["slug"] = unique_slug(db, Event, data["title"], exclude_id=event.id)
    for field, value in data.items():
        setattr(event, field, value)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise APIError(409, "Could not update the event", code="event_conflict") from exc
    return get_event_or_404(db, event.id)


def publish_event(db: Session, event_id: UUID, user: User) -> Event:
    event = db.scalar(select(Event).where(Event.id == event_id).with_for_update())
    if event is None:
        raise APIError(404, "Event not found", code="event_not_found")
    ensure_can_manage(event, user)
    if event.status == EventStatus.PUBLISHED:
        raise APIError(409, "Event is already published", code="event_already_published")
    if event.status != EventStatus.DRAFT:
        raise APIError(409, "Only draft events can be published", code="event_not_publishable")
    event.status = EventStatus.PUBLISHED
    db.commit()
    return get_event_or_404(db, event.id)


def cancel_event(db: Session, event_id: UUID, user: User) -> Event:
    event = db.scalar(select(Event).where(Event.id == event_id).with_for_update())
    if event is None:
        raise APIError(404, "Event not found", code="event_not_found")
    ensure_can_manage(event, user)
    if event.status == EventStatus.CANCELLED:
        raise APIError(409, "Event is already cancelled", code="event_already_cancelled")
    if event.status == EventStatus.COMPLETED:
        raise APIError(409, "Completed events cannot be cancelled", code="event_completed")
    event.status = EventStatus.CANCELLED
    booking_service.cancel_bookings_for_event(db, event)
    db.commit()
    return get_event_or_404(db, event.id)
