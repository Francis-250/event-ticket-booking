import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import verify_password
from app.models import Booking, BookingItem, Category, Event, Payment, Ticket, TicketType, User
from app.models.enums import BookingStatus, EventStatus, PaymentStatus, TicketStatus, UserRole
from scripts.seed import DEV_ACCOUNTS, seed


def _active_quantity_sold(db: Session, ticket_type_id) -> int:
    return (
        db.scalar(
            select(func.coalesce(func.sum(BookingItem.quantity), 0))
            .join(Booking, BookingItem.booking_id == Booking.id)
            .where(
                BookingItem.ticket_type_id == ticket_type_id,
                Booking.status.in_([BookingStatus.PENDING, BookingStatus.CONFIRMED]),
            )
        )
        or 0
    )


def test_seed_creates_complete_idempotent_dataset(db: Session) -> None:
    first = seed(db)
    assert first == {
        "users": 8,
        "categories": 4,
        "events": 12,
        "ticket_types": 22,
        "bookings": 12,
        "payments": 10,
        "tickets": 91,
        "admins": 1,
        "organizers": 2,
        "attendees": 5,
    }

    second = seed(db)
    assert second == first

    users = list(db.scalars(select(User)).all())
    assert sorted(user.email for user in users) == sorted(account[0] for account in DEV_ACCOUNTS)
    assert sum(user.role == UserRole.ADMIN for user in users) == 1
    assert sum(user.role == UserRole.ORGANIZER for user in users) == 2
    assert sum(user.role == UserRole.ATTENDEE for user in users) == 5

    admin = db.scalar(select(User).where(User.email == "admin@example.com"))
    assert admin is not None
    assert verify_password("Admin123!", admin.password_hash)

    categories = list(db.scalars(select(Category)).all())
    assert sorted(category.name for category in categories) == [
        "Concert",
        "Conference",
        "Sports",
        "Theatre",
    ]

    events = list(db.scalars(select(Event)).all())
    statuses = {status: sum(event.status == status for event in events) for status in EventStatus}
    assert statuses == {
        EventStatus.PUBLISHED: 9,
        EventStatus.DRAFT: 1,
        EventStatus.CANCELLED: 1,
        EventStatus.COMPLETED: 1,
    }

    bookings = list(db.scalars(select(Booking)).all())
    assert {booking.status for booking in bookings} == set(BookingStatus)
    assert {booking.reference for booking in bookings} == {
        f"SEED-BK-{index:02d}" for index in range(1, 13)
    }

    payments = list(db.scalars(select(Payment)).all())
    assert {payment.status for payment in payments} == set(PaymentStatus)

    tickets = list(db.scalars(select(Ticket)).all())
    assert {ticket.status for ticket in tickets} == set(TicketStatus)
    assert any(ticket.status == TicketStatus.USED for ticket in tickets)

    ticket_types = list(db.scalars(select(TicketType)).all())
    for ticket_type in ticket_types:
        assert ticket_type.quantity_sold == _active_quantity_sold(db, ticket_type.id)
        assert ticket_type.quantity_sold <= ticket_type.quantity_total

    assert any(
        ticket_type.quantity_sold == ticket_type.quantity_total > 0 for ticket_type in ticket_types
    )
    assert any(
        ticket_type.quantity_total - ticket_type.quantity_sold == 1 for ticket_type in ticket_types
    )

    free_ticket_types = [ticket_type for ticket_type in ticket_types if ticket_type.price == 0]
    assert free_ticket_types
    free_booking = db.scalar(select(Booking).where(Booking.reference == "SEED-BK-05"))
    assert free_booking is not None
    assert free_booking.total_amount == 0
    assert free_booking.status == BookingStatus.CONFIRMED


def test_seed_refuses_production(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "environment", "production")
    with pytest.raises(RuntimeError, match="production"):
        seed(db)
    assert db.scalar(select(func.count()).select_from(User)) == 0
