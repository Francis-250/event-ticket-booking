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


def test_sales_summary(client: TestClient, admin_token: str, organizer_token: str) -> None:
    category = create_category(client, admin_token, "Sales")
    event = create_event(client, organizer_token, category["id"])
    publish_event(client, organizer_token, event["id"])
    regular = create_ticket_type(
        client, organizer_token, event["id"], name="Regular", price="5000.00", quantity_total=100
    )
    vip = create_ticket_type(
        client, organizer_token, event["id"], name="VIP", price="20000.00", quantity_total=10
    )

    first = register_user(client, email="sales-a@example.com")
    second = register_user(client, email="sales-b@example.com")
    first_token = login_user(client, email=first["email"])["access_token"]
    second_token = login_user(client, email=second["email"])["access_token"]

    paid_regular = create_booking(client, first_token, event["id"], regular["id"], 2)
    pay_booking(client, first_token, paid_regular["id"], "sales-regular")

    paid_vip = create_booking(client, second_token, event["id"], vip["id"], 1)
    pay_booking(client, second_token, paid_vip["id"], "sales-vip")

    pending = create_booking(client, first_token, event["id"], regular["id"], 3)
    assert pending["status"] == "pending"

    refunded = create_booking(client, second_token, event["id"], vip["id"], 1)
    pay_booking(client, second_token, refunded["id"], "sales-refund")
    client.post(f"/api/v1/bookings/{refunded['id']}/cancel", headers=auth_headers(second_token))

    ticket = client.get("/api/v1/tickets", headers=auth_headers(first_token)).json()["items"][0]
    checked = client.post(
        "/api/v1/tickets/check-in",
        json={"code": ticket["code"]},
        headers=auth_headers(organizer_token),
    )
    assert checked.status_code == 200

    response = client.get(
        f"/api/v1/events/{event['id']}/sales", headers=auth_headers(organizer_token)
    )
    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["total_bookings"] == 4
    assert summary["confirmed_bookings"] == 2
    assert summary["pending_bookings"] == 1
    assert summary["cancelled_bookings"] == 1
    assert summary["expired_bookings"] == 0
    assert summary["tickets_reserved"] == 6
    assert summary["tickets_confirmed"] == 3
    assert summary["checked_in"] == 1
    assert summary["gross_revenue"] == "30000.00"
    assert summary["refunded_revenue"] == "20000.00"
    assert summary["currency"] == "RWF"

    by_name = {item["name"]: item for item in summary["ticket_types"]}
    assert by_name["Regular"]["quantity_reserved"] == 5
    assert by_name["Regular"]["quantity_confirmed"] == 2
    assert by_name["Regular"]["revenue"] == "10000.00"
    assert by_name["Regular"]["checked_in"] == 1
    assert by_name["VIP"]["quantity_reserved"] == 1
    assert by_name["VIP"]["quantity_confirmed"] == 1
    assert by_name["VIP"]["revenue"] == "20000.00"
    assert by_name["VIP"]["checked_in"] == 0

    attendee = register_user(client, email="sales-outsider@example.com")
    attendee_token = login_user(client, email=attendee["email"])["access_token"]
    forbidden = client.get(
        f"/api/v1/events/{event['id']}/sales", headers=auth_headers(attendee_token)
    )
    assert forbidden.status_code == 403

    admin_view = client.get(
        f"/api/v1/events/{event['id']}/sales", headers=auth_headers(admin_token)
    )
    assert admin_view.status_code == 200


def test_sales_summary_for_empty_event(
    client: TestClient, admin_token: str, organizer_token: str
) -> None:
    category = create_category(client, admin_token, "Empty Sales")
    event = create_event(client, organizer_token, category["id"])

    response = client.get(
        f"/api/v1/events/{event['id']}/sales", headers=auth_headers(organizer_token)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total_bookings"] == 0
    assert body["gross_revenue"] == "0.00"
    assert body["ticket_types"] == []
