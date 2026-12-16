from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Booking, Payment, Ticket, TicketType
from app.models.enums import BookingStatus, PaymentStatus, TicketStatus
from tests.conftest import (
    auth_headers,
    create_booking,
    create_category,
    create_event,
    create_ticket_type,
    login_user,
    pay_booking,
    publish_event,
    register_user,
)


def _published_event(client: TestClient, admin_token: str, organizer_token: str):
    category = create_category(client, admin_token, "Payments")
    event = create_event(client, organizer_token, category["id"])
    publish_event(client, organizer_token, event["id"])
    return event


def test_pay_pending_booking_confirms_and_generates_tickets(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str, db: Session
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"], quantity_total=10)
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"], 2)

    payment = pay_booking(client, attendee_token, booking["id"], "pay-once")
    assert payment["status"] == "succeeded"
    assert payment["provider"] == "mock"
    assert payment["provider_reference"].startswith("mock_BK-")
    assert payment["amount"] == "10000.00"
    assert payment["currency"] == "RWF"
    assert payment["paid_at"] is not None
    assert "idempotency_key" not in payment

    detail = client.get(f"/api/v1/bookings/{booking['id']}", headers=auth_headers(attendee_token))
    assert detail.json()["status"] == "confirmed"
    assert detail.json()["expires_at"] is None

    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Payment)) == 1
    tickets = list(db.scalars(select(Ticket)).all())
    assert len(tickets) == 2
    assert all(ticket.status == TicketStatus.VALID for ticket in tickets)
    stored_type = db.get(TicketType, ticket_type["id"])
    assert stored_type is not None and stored_type.quantity_sold == 2


def test_same_idempotency_key_does_not_charge_twice(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str, db: Session
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"], quantity_total=10)
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"])

    first = pay_booking(client, attendee_token, booking["id"], "stable-key")
    second = pay_booking(client, attendee_token, booking["id"], "stable-key")
    assert second["id"] == first["id"]
    assert second["status"] == "succeeded"

    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Payment)) == 1
    assert db.scalar(select(func.count()).select_from(Ticket)) == 1

    # A different key cannot charge an already confirmed booking.
    already = client.post(
        f"/api/v1/bookings/{booking['id']}/pay",
        headers={**auth_headers(attendee_token), "Idempotency-Key": "another-key"},
    )
    assert already.status_code == 409
    assert already.json()["error"]["code"] == "booking_already_confirmed"


def test_idempotency_key_cannot_be_reused_for_another_booking(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"], quantity_total=10)
    first_booking = create_booking(client, attendee_token, event["id"], ticket_type["id"])
    second_booking = create_booking(client, attendee_token, event["id"], ticket_type["id"])

    pay_booking(client, attendee_token, first_booking["id"], "shared-key")
    response = client.post(
        f"/api/v1/bookings/{second_booking['id']}/pay",
        headers={**auth_headers(attendee_token), "Idempotency-Key": "shared-key"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "idempotency_key_reused"


def test_expired_booking_cannot_be_paid(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str, db: Session
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"], quantity_total=10)
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"], 2)

    stored = db.get(Booking, booking["id"])
    assert stored is not None
    stored.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()

    response = client.post(
        f"/api/v1/bookings/{booking['id']}/pay",
        headers={**auth_headers(attendee_token), "Idempotency-Key": "expired-key"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "booking_expired"

    db.expire_all()
    stored_type = db.get(TicketType, ticket_type["id"])
    assert stored_type is not None and stored_type.quantity_sold == 0
    assert db.scalar(select(func.count()).select_from(Payment)) == 0
    assert db.scalar(select(func.count()).select_from(Ticket)) == 0


def test_cancelled_booking_cannot_be_paid(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"])
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"])

    client.post(f"/api/v1/bookings/{booking['id']}/cancel", headers=auth_headers(attendee_token))
    response = client.post(
        f"/api/v1/bookings/{booking['id']}/pay",
        headers={**auth_headers(attendee_token), "Idempotency-Key": "cancelled-key"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "booking_cancelled"


def test_payment_requires_idempotency_key(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"])
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"])

    response = client.post(
        f"/api/v1/bookings/{booking['id']}/pay", headers=auth_headers(attendee_token)
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_payment_status_permissions(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"])
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"])
    payment = pay_booking(client, attendee_token, booking["id"], "status-key")

    own = client.get(f"/api/v1/payments/{payment['id']}", headers=auth_headers(attendee_token))
    assert own.status_code == 200
    assert own.json()["status"] == "succeeded"

    other = register_user(client, email="payment-other@example.com")
    other_token = login_user(client, email=other["email"])["access_token"]
    hidden = client.get(f"/api/v1/payments/{payment['id']}", headers=auth_headers(other_token))
    assert hidden.status_code == 404

    admin_view = client.get(f"/api/v1/payments/{payment['id']}", headers=auth_headers(admin_token))
    assert admin_view.status_code == 200


def test_cancellation_refunds_payment_and_cancels_tickets(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str, db: Session
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"], quantity_total=10)
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"], 2)
    payment = pay_booking(client, attendee_token, booking["id"], "refund-key")

    cancelled = client.post(
        f"/api/v1/bookings/{booking['id']}/cancel", headers=auth_headers(attendee_token)
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"

    status = client.get(f"/api/v1/payments/{payment['id']}", headers=auth_headers(attendee_token))
    assert status.status_code == 200
    assert status.json()["status"] == "refunded"

    db.expire_all()
    stored_type = db.get(TicketType, ticket_type["id"])
    assert stored_type is not None and stored_type.quantity_sold == 0
    tickets = list(db.scalars(select(Ticket)).all())
    assert tickets and all(ticket.status == TicketStatus.CANCELLED for ticket in tickets)
    stored_payment = db.get(Payment, payment["id"])
    assert stored_payment is not None and stored_payment.status == PaymentStatus.REFUNDED


def test_event_cancellation_cancels_bookings_and_refunds(
    client: TestClient, admin_token: str, organizer_token: str, db: Session
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"], quantity_total=20)

    paid_user = register_user(client, email="paid@example.com")
    pending_user = register_user(client, email="pending@example.com")
    paid_token = login_user(client, email=paid_user["email"])["access_token"]
    pending_token = login_user(client, email=pending_user["email"])["access_token"]

    paid_booking = create_booking(client, paid_token, event["id"], ticket_type["id"], 2)
    pending_booking = create_booking(client, pending_token, event["id"], ticket_type["id"], 3)
    payment = pay_booking(client, paid_token, paid_booking["id"], "event-cancel-key")

    response = client.post(
        f"/api/v1/events/{event['id']}/cancel", headers=auth_headers(organizer_token)
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"

    for token, booking in ((paid_token, paid_booking), (pending_token, pending_booking)):
        detail = client.get(f"/api/v1/bookings/{booking['id']}", headers=auth_headers(token))
        assert detail.status_code == 200
        assert detail.json()["status"] == "cancelled"

    status = client.get(f"/api/v1/payments/{payment['id']}", headers=auth_headers(paid_token))
    assert status.json()["status"] == "refunded"

    db.expire_all()
    stored_type = db.get(TicketType, ticket_type["id"])
    assert stored_type is not None and stored_type.quantity_sold == 0
    tickets = list(db.scalars(select(Ticket)).all())
    assert len(tickets) == 2
    assert all(ticket.status == TicketStatus.CANCELLED for ticket in tickets)
    bookings = list(db.scalars(select(Booking)).all())
    assert all(booking.status == BookingStatus.CANCELLED for booking in bookings)
