from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Booking, Event, Ticket, TicketType
from app.models.enums import BookingStatus, TicketStatus
from tests.conftest import (
    auth_headers,
    booking_payload,
    create_booking,
    create_category,
    create_event,
    create_ticket_type,
    login_user,
    publish_event,
    register_user,
)


def _published_event(client: TestClient, admin_token: str, organizer_token: str, **event_overrides):
    category = create_category(
        client, admin_token, f"Music {event_overrides.get('title', 'Default')}"
    )
    event = create_event(client, organizer_token, category["id"], **event_overrides)
    publish_event(client, organizer_token, event["id"])
    return event


def test_create_pending_booking_reserves_tickets(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str, db: Session
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"], quantity_total=5)

    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"], 2)
    assert booking["status"] == "pending"
    assert booking["reference"].startswith("BK-")
    assert booking["total_amount"] == "10000.00"
    assert booking["currency"] == "RWF"
    assert booking["expires_at"] is not None
    assert booking["event"]["id"] == event["id"]
    assert booking["items"][0]["ticket_type_name"] == "Regular"
    assert booking["items"][0]["quantity"] == 2
    assert booking["items"][0]["subtotal"] == "10000.00"

    db.expire_all()
    stored = db.get(TicketType, ticket_type["id"])
    assert stored is not None
    assert stored.quantity_sold == 2
    assert db.scalar(select(func.count()).select_from(Ticket)) == 0


def test_free_booking_is_confirmed_and_generates_tickets(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str, db: Session
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(
        client, organizer_token, event["id"], name="Free", price="0.00", quantity_total=10
    )

    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"], 3)
    assert booking["status"] == "confirmed"
    assert booking["total_amount"] == "0.00"
    assert booking["expires_at"] is None

    db.expire_all()
    tickets = list(db.scalars(select(Ticket)).all())
    assert len(tickets) == 3
    assert all(ticket.status == TicketStatus.VALID for ticket in tickets)
    assert all(len(ticket.code) == 32 for ticket in tickets)
    stored = db.get(TicketType, ticket_type["id"])
    assert stored is not None and stored.quantity_sold == 3


def test_booking_rejects_invalid_requests(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str
) -> None:
    category = create_category(client, admin_token, "Music")
    draft = create_event(client, organizer_token, category["id"])
    early_type = create_ticket_type(client, organizer_token, draft["id"], quantity_total=5)

    not_published = client.post(
        "/api/v1/bookings",
        json=booking_payload(draft["id"], early_type["id"]),
        headers=auth_headers(attendee_token),
    )
    assert not_published.status_code == 409
    assert not_published.json()["error"]["code"] == "event_not_bookable"

    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"], quantity_total=2)

    over_max = client.post(
        "/api/v1/bookings",
        json=booking_payload(event["id"], ticket_type["id"], 5),
        headers=auth_headers(attendee_token),
    )
    assert over_max.status_code == 409
    assert over_max.json()["error"]["code"] == "max_per_booking_exceeded"

    available = client.post(
        "/api/v1/bookings",
        json=booking_payload(event["id"], ticket_type["id"], 4),
        headers=auth_headers(attendee_token),
    )
    assert available.status_code == 409
    assert available.json()["error"]["code"] == "insufficient_tickets"

    upcoming = create_ticket_type(
        client,
        organizer_token,
        event["id"],
        name="Upcoming",
        sales_start_at=(datetime.now(UTC) + timedelta(days=2)).isoformat(),
    )
    closed = client.post(
        "/api/v1/bookings",
        json=booking_payload(event["id"], upcoming["id"]),
        headers=auth_headers(attendee_token),
    )
    assert closed.status_code == 409
    assert closed.json()["error"]["code"] == "sales_window_closed"

    missing = client.post(
        "/api/v1/bookings",
        json=booking_payload(event["id"], str(uuid4())),
        headers=auth_headers(attendee_token),
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "ticket_type_not_found"

    duplicate = client.post(
        "/api/v1/bookings",
        json={
            "event_id": event["id"],
            "items": [
                {"ticket_type_id": ticket_type["id"], "quantity": 1},
                {"ticket_type_id": ticket_type["id"], "quantity": 1},
            ],
        },
        headers=auth_headers(attendee_token),
    )
    assert duplicate.status_code == 422


def test_booking_items_must_belong_to_one_event(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str
) -> None:
    first = _published_event(client, admin_token, organizer_token)
    second = _published_event(client, admin_token, organizer_token, title="Other Event")
    first_type = create_ticket_type(client, organizer_token, first["id"])
    second_type = create_ticket_type(client, organizer_token, second["id"])

    response = client.post(
        "/api/v1/bookings",
        json={
            "event_id": first["id"],
            "items": [
                {"ticket_type_id": first_type["id"], "quantity": 1},
                {"ticket_type_id": second_type["id"], "quantity": 1},
            ],
        },
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_ticket_type"


def test_event_must_not_have_started(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str
) -> None:
    start = datetime.now(UTC) - timedelta(days=2)
    category = create_category(client, admin_token, "Music")
    event = create_event(
        client,
        organizer_token,
        category["id"],
        starts_at=start,
        ends_at=start + timedelta(hours=3),
    )
    publish_event(client, organizer_token, event["id"])
    ticket_type = create_ticket_type(client, organizer_token, event["id"])

    response = client.post(
        "/api/v1/bookings",
        json=booking_payload(event["id"], ticket_type["id"]),
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "event_started"


def test_booking_access_is_limited_to_owner(
    client: TestClient,
    admin_token: str,
    organizer_token: str,
    attendee_token: str,
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"])
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"])

    other = register_user(client, email="other@example.com")
    other_token = login_user(client, email=other["email"])["access_token"]

    forbidden = client.get(f"/api/v1/bookings/{booking['id']}", headers=auth_headers(other_token))
    assert forbidden.status_code == 404

    listing = client.get("/api/v1/bookings", headers=auth_headers(other_token))
    assert listing.status_code == 200
    assert listing.json()["total"] == 0

    mine = client.get("/api/v1/bookings", headers=auth_headers(attendee_token))
    assert mine.json()["total"] == 1
    assert mine.json()["items"][0]["id"] == booking["id"]

    admin_view = client.get(f"/api/v1/bookings/{booking['id']}", headers=auth_headers(admin_token))
    assert admin_view.status_code == 200

    other_cancel = client.post(
        f"/api/v1/bookings/{booking['id']}/cancel", headers=auth_headers(other_token)
    )
    assert other_cancel.status_code == 404


def test_pending_booking_expires_and_releases_once(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str, db: Session
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"], quantity_total=5)
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"], 2)

    db_booking = db.get(Booking, booking["id"])
    assert db_booking is not None
    db_booking.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()

    first = client.get("/api/v1/bookings", headers=auth_headers(attendee_token))
    assert first.status_code == 200
    assert first.json()["items"][0]["status"] == "expired"

    db.expire_all()
    stored = db.get(TicketType, ticket_type["id"])
    assert stored is not None and stored.quantity_sold == 0

    stored.quantity_sold = 1
    db.commit()
    second = client.get("/api/v1/bookings", headers=auth_headers(attendee_token))
    assert second.json()["items"][0]["status"] == "expired"
    db.expire_all()
    stored = db.get(TicketType, ticket_type["id"])
    assert stored is not None and stored.quantity_sold == 1


def test_cancel_booking_releases_and_cancels_tickets(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str, db: Session
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(
        client, organizer_token, event["id"], name="Free", price="0.00", quantity_total=5
    )
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"], 2)
    assert booking["status"] == "confirmed"

    response = client.post(
        f"/api/v1/bookings/{booking['id']}/cancel", headers=auth_headers(attendee_token)
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"

    db.expire_all()
    stored = db.get(TicketType, ticket_type["id"])
    assert stored is not None and stored.quantity_sold == 0
    tickets = list(db.scalars(select(Ticket)).all())
    assert tickets and all(ticket.status == TicketStatus.CANCELLED for ticket in tickets)

    again = client.post(
        f"/api/v1/bookings/{booking['id']}/cancel", headers=auth_headers(attendee_token)
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "booking_already_cancelled"


def test_cancellation_closes_when_event_starts(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str, db: Session
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"])
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"])

    stored_event = db.get(Event, event["id"])
    assert stored_event is not None
    stored_event.starts_at = datetime.now(UTC) - timedelta(minutes=1)
    stored_event.ends_at = datetime.now(UTC) + timedelta(hours=2)
    db.commit()

    response = client.post(
        f"/api/v1/bookings/{booking['id']}/cancel", headers=auth_headers(attendee_token)
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "cancellation_closed"


def test_expired_booking_cannot_be_cancelled(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str, db: Session
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"])
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"])

    stored = db.get(Booking, booking["id"])
    assert stored is not None
    stored.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()

    response = client.post(
        f"/api/v1/bookings/{booking['id']}/cancel", headers=auth_headers(attendee_token)
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "booking_expired"


def test_concurrent_booking_of_last_ticket(
    client: TestClient, admin_token: str, organizer_token: str, db: Session
) -> None:
    event = _published_event(client, admin_token, organizer_token)
    ticket_type = create_ticket_type(client, organizer_token, event["id"], quantity_total=1)

    tokens = []
    for index in range(2):
        user = register_user(client, email=f"racer{index}@example.com")
        tokens.append(login_user(client, email=user["email"])["access_token"])

    barrier = Barrier(2)

    def attempt(token: str) -> int:
        barrier.wait(timeout=10)
        response = client.post(
            "/api/v1/bookings",
            json=booking_payload(event["id"], ticket_type["id"], 1),
            headers=auth_headers(token),
        )
        return response.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        statuses = sorted(executor.map(attempt, tokens))

    assert statuses == [201, 409]

    db.expire_all()
    stored = db.get(TicketType, ticket_type["id"])
    assert stored is not None and stored.quantity_sold == 1
    pending = db.scalar(
        select(func.count())
        .select_from(Booking)
        .where(Booking.event_id == event["id"], Booking.status == BookingStatus.PENDING)
    )
    assert pending == 1


def test_booking_requires_authentication(client: TestClient) -> None:
    response = client.get("/api/v1/bookings")
    assert response.status_code == 401
