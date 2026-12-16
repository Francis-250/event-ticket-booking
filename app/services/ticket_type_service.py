from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import APIError
from app.models import BookingItem, TicketType, User
from app.models.enums import EventStatus
from app.schemas.ticket_type import TicketTypeCreate, TicketTypeUpdate
from app.services.event_service import ensure_can_manage, ensure_can_view, get_event_or_404


def get_ticket_type_or_404(db: Session, ticket_type_id: UUID) -> TicketType:
    ticket_type = db.get(TicketType, ticket_type_id)
    if ticket_type is None:
        raise APIError(404, "Ticket type not found", code="ticket_type_not_found")
    return ticket_type


def list_ticket_types(db: Session, event_id: UUID, user: User | None) -> list[TicketType]:
    event = get_event_or_404(db, event_id)
    ensure_can_view(event, user)
    return sorted(event.ticket_types, key=lambda item: (item.price, item.name))


def _ensure_name_available(
    db: Session, event_id: UUID, name: str, exclude_id: UUID | None = None
) -> None:
    statement = select(TicketType.id).where(
        TicketType.event_id == event_id,
        func.lower(TicketType.name) == name.lower(),
    )
    if exclude_id is not None:
        statement = statement.where(TicketType.id != exclude_id)
    if db.scalar(statement) is not None:
        raise APIError(
            409, "A ticket type with this name already exists", code="ticket_type_exists"
        )


def create_ticket_type(
    db: Session, event_id: UUID, user: User, payload: TicketTypeCreate
) -> TicketType:
    event = get_event_or_404(db, event_id)
    ensure_can_manage(event, user)
    if event.status in (EventStatus.CANCELLED, EventStatus.COMPLETED):
        raise APIError(409, "Cannot add ticket types to this event", code="event_not_editable")

    name = payload.name.strip()
    _ensure_name_available(db, event.id, name)
    ticket_type = TicketType(
        event_id=event.id,
        name=name,
        price=payload.price,
        currency=payload.currency,
        quantity_total=payload.quantity_total,
        max_per_booking=payload.max_per_booking,
        sales_start_at=payload.sales_start_at,
        sales_end_at=payload.sales_end_at,
    )
    db.add(ticket_type)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise APIError(
            409, "A ticket type with this name already exists", code="ticket_type_exists"
        ) from exc
    db.refresh(ticket_type)
    return ticket_type


def update_ticket_type(
    db: Session,
    ticket_type_id: UUID,
    user: User,
    payload: TicketTypeUpdate,
    *,
    event_id: UUID | None = None,
) -> TicketType:
    ticket_type = db.scalar(
        select(TicketType).where(TicketType.id == ticket_type_id).with_for_update()
    )
    if ticket_type is None or (event_id is not None and ticket_type.event_id != event_id):
        raise APIError(404, "Ticket type not found", code="ticket_type_not_found")
    event = get_event_or_404(db, ticket_type.event_id)
    ensure_can_manage(event, user)
    if event.status in (EventStatus.CANCELLED, EventStatus.COMPLETED):
        raise APIError(409, "This ticket type can no longer be edited", code="event_not_editable")

    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        name = data["name"].strip()
        _ensure_name_available(db, event.id, name, exclude_id=ticket_type.id)
        data["name"] = name

    if (
        data.get("quantity_total") is not None
        and data["quantity_total"] < ticket_type.quantity_sold
    ):
        raise APIError(
            409,
            "quantity_total cannot be lower than tickets already sold",
            code="quantity_below_sold",
        )

    sales_start = data.get("sales_start_at", ticket_type.sales_start_at)
    sales_end = data.get("sales_end_at", ticket_type.sales_end_at)
    if sales_end <= sales_start:
        raise APIError(
            422, "sales_end_at must be after sales_start_at", code="invalid_sales_window"
        )

    for field, value in data.items():
        setattr(ticket_type, field, value)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise APIError(
            409, "A ticket type with this name already exists", code="ticket_type_exists"
        ) from exc
    db.refresh(ticket_type)
    return ticket_type


def delete_ticket_type(
    db: Session, ticket_type_id: UUID, user: User, *, event_id: UUID | None = None
) -> None:
    ticket_type = db.scalar(
        select(TicketType).where(TicketType.id == ticket_type_id).with_for_update()
    )
    if ticket_type is None or (event_id is not None and ticket_type.event_id != event_id):
        raise APIError(404, "Ticket type not found", code="ticket_type_not_found")
    event = get_event_or_404(db, ticket_type.event_id)
    ensure_can_manage(event, user)

    if ticket_type.quantity_sold > 0:
        raise APIError(
            409,
            "Cannot delete a ticket type that has sold or reserved tickets",
            code="ticket_type_in_use",
        )
    booking_count = db.scalar(
        select(func.count())
        .select_from(BookingItem)
        .where(BookingItem.ticket_type_id == ticket_type.id)
    )
    if booking_count:
        raise APIError(
            409,
            "Cannot delete a ticket type that belongs to bookings",
            code="ticket_type_in_use",
        )

    db.delete(ticket_type)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise APIError(409, "Ticket type is in use", code="ticket_type_in_use") from exc
