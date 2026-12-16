from fastapi.testclient import TestClient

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


def _paid_booking(
    client: TestClient,
    admin_token: str,
    organizer_token: str,
    attendee_token: str,
    *,
    quantity: int = 2,
    free: bool = False,
):
    category = create_category(client, admin_token, "Tickets")
    event = create_event(client, organizer_token, category["id"])
    publish_event(client, organizer_token, event["id"])
    overrides = {"name": "Free", "price": "0.00"} if free else {}
    ticket_type = create_ticket_type(
        client, organizer_token, event["id"], quantity_total=20, **overrides
    )
    booking = create_booking(client, attendee_token, event["id"], ticket_type["id"], quantity)
    if not free:
        pay_booking(client, attendee_token, booking["id"], f"ticket-key-{booking['id']}")
    return event, ticket_type, booking


def test_list_my_tickets_and_detail(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str
) -> None:
    event, _, booking = _paid_booking(client, admin_token, organizer_token, attendee_token)

    response = client.get("/api/v1/tickets", headers=auth_headers(attendee_token))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 2
    ticket = body["items"][0]
    assert len(ticket["code"]) == 32
    assert ticket["status"] == "valid"
    assert ticket["ticket_type_name"] == "Regular"
    assert ticket["event"]["id"] == event["id"]
    assert ticket["event"]["title"] == event["title"]

    detail = client.get(f"/api/v1/tickets/{ticket['id']}", headers=auth_headers(attendee_token))
    assert detail.status_code == 200
    assert detail.json()["code"] == ticket["code"]

    other = register_user(client, email="ticket-other@example.com")
    other_token = login_user(client, email=other["email"])["access_token"]
    hidden = client.get(f"/api/v1/tickets/{ticket['id']}", headers=auth_headers(other_token))
    assert hidden.status_code == 404
    empty = client.get("/api/v1/tickets", headers=auth_headers(other_token))
    assert empty.json()["total"] == 0

    filtered = client.get(
        "/api/v1/tickets", params={"event_id": event["id"]}, headers=auth_headers(attendee_token)
    )
    assert filtered.json()["total"] == 2

    assert booking["status"] in {"pending", "confirmed"}


def test_organizer_can_check_in_ticket_once(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str
) -> None:
    _, _, _ = _paid_booking(client, admin_token, organizer_token, attendee_token, quantity=1)
    ticket = client.get("/api/v1/tickets", headers=auth_headers(attendee_token)).json()["items"][0]

    response = client.post(
        "/api/v1/tickets/check-in",
        json={"code": ticket["code"]},
        headers=auth_headers(organizer_token),
    )
    assert response.status_code == 200, response.text
    checked_in = response.json()
    assert checked_in["status"] == "used"
    assert checked_in["checked_in_at"] is not None

    repeat = client.post(
        "/api/v1/tickets/check-in",
        json={"code": ticket["code"]},
        headers=auth_headers(organizer_token),
    )
    assert repeat.status_code == 409
    assert repeat.json()["error"]["code"] == "ticket_already_used"


def test_check_in_permissions(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str, user_factory
) -> None:
    _paid_booking(client, admin_token, organizer_token, attendee_token, quantity=2)
    tickets = client.get("/api/v1/tickets", headers=auth_headers(attendee_token)).json()["items"]

    attendee_attempt = client.post(
        "/api/v1/tickets/check-in",
        json={"code": tickets[0]["code"]},
        headers=auth_headers(attendee_token),
    )
    assert attendee_attempt.status_code == 403
    assert attendee_attempt.json()["error"]["code"] == "forbidden"

    from app.models.enums import UserRole

    other_organizer = user_factory(email="wrong-organizer@example.com", role=UserRole.ORGANIZER)
    other_token = login_user(client, email=other_organizer.email)["access_token"]
    other_attempt = client.post(
        "/api/v1/tickets/check-in",
        json={"code": tickets[0]["code"]},
        headers=auth_headers(other_token),
    )
    assert other_attempt.status_code == 403
    assert other_attempt.json()["error"]["code"] == "not_event_owner"

    admin_attempt = client.post(
        "/api/v1/tickets/check-in",
        json={"code": tickets[1]["code"]},
        headers=auth_headers(admin_token),
    )
    assert admin_attempt.status_code == 200
    assert admin_attempt.json()["status"] == "used"

    missing = client.post(
        "/api/v1/tickets/check-in",
        json={"code": "0" * 32},
        headers=auth_headers(admin_token),
    )
    assert missing.status_code == 404


def test_cancelled_ticket_cannot_be_checked_in(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str
) -> None:
    _, _, booking = _paid_booking(
        client, admin_token, organizer_token, attendee_token, quantity=1, free=True
    )
    ticket = client.get("/api/v1/tickets", headers=auth_headers(attendee_token)).json()["items"][0]

    client.post(f"/api/v1/bookings/{booking['id']}/cancel", headers=auth_headers(attendee_token))

    response = client.post(
        "/api/v1/tickets/check-in",
        json={"code": ticket["code"]},
        headers=auth_headers(organizer_token),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ticket_cancelled"

    status = client.get(f"/api/v1/tickets/{ticket['id']}", headers=auth_headers(attendee_token))
    assert status.json()["status"] == "cancelled"


def test_ticket_check_in_requires_auth(client: TestClient) -> None:
    response = client.post("/api/v1/tickets/check-in", json={"code": "0" * 32})
    assert response.status_code == 401
