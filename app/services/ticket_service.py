from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import APIError
from app.models import Booking, BookingItem, Event, Ticket, User
from app.models.enums import BookingStatus, EventStatus, TicketStatus, UserRole


def _ticket_options():
    return (
        selectinload(Ticket.booking_item).selectinload(BookingItem.ticket_type),
        selectinload(Ticket.booking_item)
        .selectinload(BookingItem.booking)
        .selectinload(Booking.event),
    )


def list_user_tickets(
    db: Session,
    user: User,
    *,
    page: int,
    page_size: int,
    status: TicketStatus | None = None,
    event_id: UUID | None = None,
) -> tuple[list[Ticket], int]:
    filters = [Booking.user_id == user.id]
    if status is not None:
        filters.append(Ticket.status == status)
    if event_id is not None:
        filters.append(Booking.event_id == event_id)

    total = (
        db.scalar(
            select(func.count())
            .select_from(Ticket)
            .join(BookingItem, Ticket.booking_item_id == BookingItem.id)
            .join(Booking, BookingItem.booking_id == Booking.id)
            .where(*filters)
        )
        or 0
    )
    tickets = list(
        db.scalars(
            select(Ticket)
            .select_from(Ticket)
            .join(BookingItem, Ticket.booking_item_id == BookingItem.id)
            .join(Booking, BookingItem.booking_id == Booking.id)
            .where(*filters)
            .options(*_ticket_options())
            .order_by(Ticket.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return tickets, total


def get_ticket_or_404(db: Session, ticket_id: UUID, user: User) -> Ticket:
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id).options(*_ticket_options()))
    if ticket is None:
        raise APIError(404, "Ticket not found", code="ticket_not_found")
    if ticket.booking_item.booking.user_id != user.id and user.role != UserRole.ADMIN:
        raise APIError(404, "Ticket not found", code="ticket_not_found")
    return ticket


def check_in_ticket(db: Session, code: str, user: User) -> Ticket:
    ticket = db.scalar(select(Ticket).where(Ticket.code == code.strip()).with_for_update())
    if ticket is None:
        raise APIError(404, "Ticket not found", code="ticket_not_found")

    item = db.get(BookingItem, ticket.booking_item_id)
    booking = db.get(Booking, item.booking_id) if item is not None else None
    event = db.get(Event, booking.event_id) if booking is not None else None
    if item is None or booking is None or event is None:
        raise APIError(404, "Ticket not found", code="ticket_not_found")

    if user.role == UserRole.ATTENDEE:
        raise APIError(
            403,
            "Attendees cannot check in tickets",
            code="forbidden",
        )
    if user.role != UserRole.ADMIN and event.organizer_id != user.id:
        raise APIError(
            403,
            "Only this event's organizer or an admin can check in tickets",
            code="not_event_owner",
        )
    if ticket.status == TicketStatus.USED:
        raise APIError(
            409,
            "Ticket has already been checked in",
            code="ticket_already_used",
            details={
                "checked_in_at": ticket.checked_in_at.isoformat() if ticket.checked_in_at else None
            },
        )
    if ticket.status == TicketStatus.CANCELLED:
        raise APIError(409, "Ticket is cancelled", code="ticket_cancelled")
    if booking.status != BookingStatus.CONFIRMED:
        raise APIError(409, "Booking is not confirmed", code="booking_not_confirmed")
    if event.status == EventStatus.CANCELLED:
        raise APIError(409, "Event is cancelled", code="event_cancelled")

    ticket.status = TicketStatus.USED
    ticket.checked_in_at = datetime.now(UTC)
    db.commit()

    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket.id).options(*_ticket_options()))
    assert ticket is not None
    return ticket
