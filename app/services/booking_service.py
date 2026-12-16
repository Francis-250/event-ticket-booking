import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.errors import APIError
from app.models import Booking, BookingItem, Event, Payment, Ticket, TicketType, User
from app.models.enums import BookingStatus, EventStatus, PaymentStatus, TicketStatus, UserRole
from app.schemas.booking import BookingCreate
from app.services.payment_providers import get_payment_provider

ZERO = Decimal("0.00")


def _booking_load_options():
    return (
        selectinload(Booking.event).selectinload(Event.category),
        selectinload(Booking.items).selectinload(BookingItem.ticket_type),
    )


def get_booking_or_404(db: Session, booking_id: UUID) -> Booking:
    booking = db.scalar(
        select(Booking).where(Booking.id == booking_id).options(*_booking_load_options())
    )
    if booking is None:
        raise APIError(404, "Booking not found", code="booking_not_found")
    return booking


def get_booking_for_user(db: Session, booking_id: UUID, user: User) -> Booking:
    expire_stale_bookings(db)
    booking = get_booking_or_404(db, booking_id)
    if booking.user_id != user.id and user.role != UserRole.ADMIN:
        raise APIError(404, "Booking not found", code="booking_not_found")
    return booking


def list_user_bookings(
    db: Session,
    user: User,
    *,
    page: int,
    page_size: int,
    status: BookingStatus | None = None,
) -> tuple[list[Booking], int]:
    expire_stale_bookings(db)
    filters = [Booking.user_id == user.id]
    if status is not None:
        filters.append(Booking.status == status)
    total = db.scalar(select(func.count()).select_from(Booking).where(*filters)) or 0
    bookings = list(
        db.scalars(
            select(Booking)
            .where(*filters)
            .options(*_booking_load_options())
            .order_by(Booking.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return bookings, total


def _reference() -> str:
    return f"BK-{secrets.token_hex(5).upper()}"


def _ticket_code() -> str:
    return secrets.token_hex(16)


def _lock_ticket_types(db: Session, ticket_type_ids: list[UUID]) -> dict[UUID, TicketType]:
    rows = db.scalars(
        select(TicketType)
        .where(TicketType.id.in_(ticket_type_ids))
        .order_by(TicketType.id)
        .with_for_update()
    ).all()
    return {ticket_type.id: ticket_type for ticket_type in rows}


def _release_ticket_types(db: Session, items: list[BookingItem]) -> None:
    ticket_types = _lock_ticket_types(db, [item.ticket_type_id for item in items])
    for item in items:
        ticket_type = ticket_types.get(item.ticket_type_id)
        if ticket_type is None:
            continue
        ticket_type.quantity_sold = max(0, ticket_type.quantity_sold - item.quantity)


def generate_tickets_for_booking(db: Session, booking: Booking) -> None:
    for item in booking.items:
        for _ in range(item.quantity):
            db.add(
                Ticket(
                    booking_item_id=item.id,
                    code=_ticket_code(),
                    status=TicketStatus.VALID,
                )
            )


def expire_locked_booking(db: Session, booking: Booking) -> None:
    items = list(
        db.scalars(
            select(BookingItem)
            .where(BookingItem.booking_id == booking.id)
            .order_by(BookingItem.ticket_type_id)
        ).all()
    )
    _release_ticket_types(db, items)
    booking.status = BookingStatus.EXPIRED
    booking.expires_at = None


def _cancel_tickets(db: Session, items: list[BookingItem]) -> None:
    if not items:
        return
    db.execute(
        update(Ticket)
        .where(
            Ticket.booking_item_id.in_([item.id for item in items]),
            Ticket.status != TicketStatus.CANCELLED,
        )
        .values(status=TicketStatus.CANCELLED, updated_at=datetime.now(UTC))
    )


def _refund_successful_payments(db: Session, booking: Booking) -> None:
    payments = list(
        db.scalars(
            select(Payment)
            .where(
                Payment.booking_id == booking.id,
                Payment.status == PaymentStatus.SUCCEEDED,
            )
            .order_by(Payment.created_at)
            .with_for_update()
        ).all()
    )
    for payment in payments:
        provider = get_payment_provider(payment.provider)
        refunded = provider.refund(
            provider_reference=payment.provider_reference or str(payment.id),
            amount=payment.amount,
            currency=payment.currency,
        )
        if not refunded:
            raise APIError(
                502,
                "The payment provider could not complete the refund",
                code="refund_failed",
                details={"payment_id": str(payment.id)},
            )
        payment.status = PaymentStatus.REFUNDED


def _cancel_locked_booking(db: Session, booking: Booking) -> None:
    items = list(
        db.scalars(
            select(BookingItem)
            .where(BookingItem.booking_id == booking.id)
            .order_by(BookingItem.ticket_type_id)
        ).all()
    )
    _release_ticket_types(db, items)
    _cancel_tickets(db, items)
    _refund_successful_payments(db, booking)
    booking.status = BookingStatus.CANCELLED
    booking.expires_at = None


def cancel_bookings_for_event(db: Session, event: Event) -> int:
    """Cancel all active bookings for an event. The caller commits."""
    bookings = list(
        db.scalars(
            select(Booking)
            .where(
                Booking.event_id == event.id,
                Booking.status.in_([BookingStatus.PENDING, BookingStatus.CONFIRMED]),
            )
            .order_by(Booking.id)
            .with_for_update()
        ).all()
    )
    for booking in bookings:
        _cancel_locked_booking(db, booking)
    return len(bookings)


def expire_stale_bookings(db: Session) -> int:
    """Expire overdue pending bookings and return their reserved quantity.

    The status check happens while holding a row lock, so each booking releases
    its tickets exactly once even when several requests run concurrently.
    """
    now = datetime.now(UTC)
    stale_ids = db.scalars(
        select(Booking.id)
        .where(Booking.status == BookingStatus.PENDING, Booking.expires_at <= now)
        .order_by(Booking.created_at)
        .limit(500)
    ).all()
    if not stale_ids:
        return 0

    expired = 0
    for booking_id in stale_ids:
        booking = db.scalar(
            select(Booking).where(Booking.id == booking_id).with_for_update(skip_locked=True)
        )
        if booking is None:
            continue
        if (
            booking.status != BookingStatus.PENDING
            or booking.expires_at is None
            or booking.expires_at > now
        ):
            continue

        expire_locked_booking(db, booking)
        expired += 1

    if expired:
        db.commit()
    return expired


def create_booking(db: Session, user: User, payload: BookingCreate) -> Booking:
    expire_stale_bookings(db)
    now = datetime.now(UTC)

    event = db.scalar(select(Event).where(Event.id == payload.event_id).with_for_update(read=True))
    if event is None:
        raise APIError(404, "Event not found", code="event_not_found")
    if event.status != EventStatus.PUBLISHED:
        raise APIError(409, "This event is not open for booking", code="event_not_bookable")
    if event.starts_at <= now:
        raise APIError(409, "This event has already started", code="event_started")

    requested = {item.ticket_type_id: item.quantity for item in payload.items}
    ticket_types = _lock_ticket_types(db, sorted(requested))

    missing = [ticket_type_id for ticket_type_id in requested if ticket_type_id not in ticket_types]
    if missing:
        raise APIError(
            404,
            "One or more ticket types were not found",
            code="ticket_type_not_found",
            details={"ticket_type_ids": [str(ticket_type_id) for ticket_type_id in missing]},
        )

    total = ZERO
    currency: str | None = None
    for ticket_type_id in sorted(requested):
        ticket_type = ticket_types[ticket_type_id]
        quantity = requested[ticket_type_id]

        if ticket_type.event_id != event.id:
            raise APIError(
                422,
                "All ticket types must belong to the selected event",
                code="invalid_ticket_type",
            )
        if not (ticket_type.sales_start_at <= now < ticket_type.sales_end_at):
            raise APIError(
                409,
                f"Sales for {ticket_type.name} are closed",
                code="sales_window_closed",
                details={"ticket_type_id": str(ticket_type.id)},
            )
        if quantity > ticket_type.max_per_booking:
            raise APIError(
                409,
                f"You can book at most {ticket_type.max_per_booking} {ticket_type.name} tickets",
                code="max_per_booking_exceeded",
                details={
                    "ticket_type_id": str(ticket_type.id),
                    "max_per_booking": ticket_type.max_per_booking,
                },
            )
        available = ticket_type.quantity_total - ticket_type.quantity_sold
        if quantity > available:
            raise APIError(
                409,
                f"Not enough {ticket_type.name} tickets available",
                code="insufficient_tickets",
                details={
                    "ticket_type_id": str(ticket_type.id),
                    "requested": quantity,
                    "available": available,
                },
            )
        if currency is None:
            currency = ticket_type.currency
        elif ticket_type.currency != currency:
            raise APIError(
                422,
                "All ticket types in a booking must use the same currency",
                code="currency_mismatch",
            )

        total += ticket_type.price * quantity
        ticket_type.quantity_sold += quantity

    is_free = total == ZERO
    booking = Booking(
        reference=_reference(),
        user_id=user.id,
        event_id=event.id,
        status=BookingStatus.CONFIRMED if is_free else BookingStatus.PENDING,
        total_amount=total,
        currency=currency or "RWF",
        expires_at=None if is_free else now + timedelta(minutes=settings.booking_hold_minutes),
    )
    db.add(booking)
    db.flush()

    for ticket_type_id in sorted(requested):
        ticket_type = ticket_types[ticket_type_id]
        db.add(
            BookingItem(
                booking=booking,
                ticket_type_id=ticket_type.id,
                quantity=requested[ticket_type_id],
                unit_price=ticket_type.price,
            )
        )
    db.flush()
    db.refresh(booking)

    if is_free:
        generate_tickets_for_booking(db, booking)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise APIError(409, "Could not create the booking", code="booking_conflict") from exc

    return get_booking_or_404(db, booking.id)


def cancel_booking(db: Session, booking_id: UUID, user: User) -> Booking:
    expire_stale_bookings(db)
    booking = db.scalar(select(Booking).where(Booking.id == booking_id).with_for_update())
    if booking is None:
        raise APIError(404, "Booking not found", code="booking_not_found")
    if booking.user_id != user.id and user.role != UserRole.ADMIN:
        raise APIError(404, "Booking not found", code="booking_not_found")
    if booking.status == BookingStatus.CANCELLED:
        raise APIError(409, "Booking is already cancelled", code="booking_already_cancelled")
    if booking.status == BookingStatus.EXPIRED:
        raise APIError(409, "Booking has expired", code="booking_expired")

    event = db.get(Event, booking.event_id)
    if event is None:
        raise APIError(404, "Event not found", code="event_not_found")
    if event.starts_at <= datetime.now(UTC):
        raise APIError(
            409,
            "Bookings cannot be cancelled after the event has started",
            code="cancellation_closed",
        )

    _cancel_locked_booking(db, booking)
    db.commit()
    return get_booking_or_404(db, booking.id)
