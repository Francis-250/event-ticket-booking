from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import TicketType
from tests.conftest import (
    auth_headers,
    create_category,
    create_event,
    create_ticket_type,
    event_payload,
    publish_event,
    ticket_type_payload,
)


def test_category_crud_and_permissions(
    client: TestClient, admin_token: str, attendee_token: str
) -> None:
    assert client.get("/api/v1/categories").json() == []

    forbidden = client.post(
        "/api/v1/categories", json={"name": "Music"}, headers=auth_headers(attendee_token)
    )
    assert forbidden.status_code == 403

    created = client.post(
        "/api/v1/categories", json={"name": "Music"}, headers=auth_headers(admin_token)
    )
    assert created.status_code == 201, created.text
    category = created.json()
    assert category["slug"] == "music"

    duplicate = client.post(
        "/api/v1/categories", json={"name": "MUSIC"}, headers=auth_headers(admin_token)
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "category_exists"

    updated = client.patch(
        f"/api/v1/categories/{category['id']}",
        json={"name": "Live Music"},
        headers=auth_headers(admin_token),
    )
    assert updated.status_code == 200
    assert updated.json()["slug"] == "live-music"

    listing = client.get("/api/v1/categories")
    assert listing.status_code == 200
    assert [item["name"] for item in listing.json()] == ["Live Music"]

    deleted = client.delete(
        f"/api/v1/categories/{category['id']}", headers=auth_headers(admin_token)
    )
    assert deleted.status_code == 204
    assert client.get("/api/v1/categories").json() == []


def test_category_in_use_cannot_be_deleted(
    client: TestClient, admin_token: str, organizer_token: str
) -> None:
    category = create_category(client, admin_token, "Music")
    create_event(client, organizer_token, category["id"])

    response = client.delete(
        f"/api/v1/categories/{category['id']}", headers=auth_headers(admin_token)
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "category_in_use"


def test_create_event_draft_and_visibility(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str
) -> None:
    category = create_category(client, admin_token, "Music")
    forbidden = client.post(
        "/api/v1/events",
        json=event_payload(category["id"]),
        headers=auth_headers(attendee_token),
    )
    assert forbidden.status_code == 403

    event = create_event(client, organizer_token, category["id"])
    assert event["status"] == "draft"
    assert event["slug"] == "lagos-live-night"
    assert event["category"]["id"] == category["id"]
    assert event["ticket_types"] == []

    public_list = client.get("/api/v1/events")
    assert public_list.status_code == 200
    assert public_list.json()["total"] == 0

    anonymous_detail = client.get(f"/api/v1/events/{event['slug']}")
    assert anonymous_detail.status_code == 404
    assert anonymous_detail.json()["error"]["code"] == "event_not_found"

    owner_detail = client.get(
        f"/api/v1/events/{event['slug']}", headers=auth_headers(organizer_token)
    )
    assert owner_detail.status_code == 200
    assert owner_detail.json()["id"] == event["id"]

    admin_detail = client.get(f"/api/v1/events/{event['slug']}", headers=auth_headers(admin_token))
    assert admin_detail.status_code == 200

    published = publish_event(client, organizer_token, event["id"])
    assert published["status"] == "published"

    public_list = client.get("/api/v1/events")
    assert public_list.json()["total"] == 1
    assert public_list.json()["items"][0]["id"] == event["id"]

    published_detail = client.get(f"/api/v1/events/{event['slug']}")
    assert published_detail.status_code == 200
    assert published_detail.json()["status"] == "published"

    by_id = client.get(f"/api/v1/events/{event['id']}")
    assert by_id.status_code == 200
    assert by_id.json()["slug"] == event["slug"]

    again = client.post(
        f"/api/v1/events/{event['id']}/publish", headers=auth_headers(organizer_token)
    )
    assert again.status_code == 409


def test_event_update_rules(
    client: TestClient, admin_token: str, organizer_token: str, user_factory
) -> None:
    category = create_category(client, admin_token, "Music")
    event = create_event(client, organizer_token, category["id"])

    other = user_factory(email="other-organizer@example.com")
    from app.models.enums import UserRole

    other.role = UserRole.ORGANIZER
    # User is persisted through the shared test session; refresh through API login.
    from tests.conftest import login_user

    other_token = login_user(client, email=other.email)["access_token"]

    forbidden = client.patch(
        f"/api/v1/events/{event['id']}",
        json={"venue": "New Venue"},
        headers=auth_headers(other_token),
    )
    assert forbidden.status_code == 403

    updated = client.patch(
        f"/api/v1/events/{event['id']}",
        json={"title": "Lagos Live Night 2027", "venue": "New Venue"},
        headers=auth_headers(organizer_token),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["slug"] == "lagos-live-night-2027"
    assert updated.json()["venue"] == "New Venue"

    admin_update = client.patch(
        f"/api/v1/events/{event['id']}",
        json={"city": "Huye"},
        headers=auth_headers(admin_token),
    )
    assert admin_update.status_code == 200
    assert admin_update.json()["city"] == "Huye"

    invalid = client.patch(
        f"/api/v1/events/{event['id']}",
        json={
            "starts_at": (datetime.now(UTC) + timedelta(days=5)).isoformat(),
            "ends_at": (datetime.now(UTC) + timedelta(days=4)).isoformat(),
        },
        headers=auth_headers(organizer_token),
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_time_range"


def test_event_create_validation(
    client: TestClient, admin_token: str, organizer_token: str
) -> None:
    category = create_category(client, admin_token, "Music")
    start = datetime.now(UTC) + timedelta(days=5)

    invalid_range = client.post(
        "/api/v1/events",
        json=event_payload(category["id"], starts_at=start, ends_at=start - timedelta(hours=1)),
        headers=auth_headers(organizer_token),
    )
    assert invalid_range.status_code == 422

    missing_category = client.post(
        "/api/v1/events",
        json=event_payload(str(uuid4())),
        headers=auth_headers(organizer_token),
    )
    assert missing_category.status_code == 404
    assert missing_category.json()["error"]["code"] == "category_not_found"


def test_event_filters_and_pagination(
    client: TestClient, admin_token: str, organizer_token: str
) -> None:
    music = create_category(client, admin_token, "Music")
    tech = create_category(client, admin_token, "Technology")
    base = datetime.now(UTC) + timedelta(days=10)

    first = create_event(
        client,
        organizer_token,
        music["id"],
        title="Kigali Jazz Evening",
        city="Kigali",
        starts_at=base,
        ends_at=base + timedelta(hours=3),
    )
    second = create_event(
        client,
        organizer_token,
        tech["id"],
        title="Huye Tech Summit",
        city="Huye",
        starts_at=base + timedelta(days=10),
        ends_at=base + timedelta(days=10, hours=3),
    )
    publish_event(client, organizer_token, first["id"])
    publish_event(client, organizer_token, second["id"])

    by_city = client.get("/api/v1/events", params={"city": "kigali"})
    assert by_city.json()["total"] == 1
    assert by_city.json()["items"][0]["id"] == first["id"]

    by_search = client.get("/api/v1/events", params={"search": "summit"})
    assert by_search.json()["total"] == 1
    assert by_search.json()["items"][0]["id"] == second["id"]

    by_category = client.get("/api/v1/events", params={"category": "music"})
    assert by_category.json()["total"] == 1
    assert by_category.json()["items"][0]["id"] == first["id"]

    by_category_id = client.get("/api/v1/events", params={"category_id": music["id"]})
    assert by_category_id.json()["total"] == 1
    assert by_category_id.json()["items"][0]["id"] == first["id"]

    by_date = client.get(
        "/api/v1/events",
        params={
            "date_from": (base + timedelta(days=5)).isoformat(),
            "date_to": (base + timedelta(days=20)).isoformat(),
        },
    )
    assert by_date.json()["total"] == 1
    assert by_date.json()["items"][0]["id"] == second["id"]

    paged = client.get("/api/v1/events", params={"page": 1, "page_size": 1})
    assert paged.json()["total"] == 2
    assert paged.json()["pages"] == 2
    assert len(paged.json()["items"]) == 1

    mine = client.get("/api/v1/events/mine", headers=auth_headers(organizer_token))
    assert mine.status_code == 200
    assert mine.json()["total"] == 2
    published_mine = client.get(
        "/api/v1/events/mine",
        params={"status": "published"},
        headers=auth_headers(organizer_token),
    )
    assert published_mine.json()["total"] == 2


def test_cancel_event(client: TestClient, admin_token: str, organizer_token: str) -> None:
    category = create_category(client, admin_token, "Music")
    event = create_event(client, organizer_token, category["id"])
    publish_event(client, organizer_token, event["id"])

    cancelled = client.post(
        f"/api/v1/events/{event['id']}/cancel", headers=auth_headers(organizer_token)
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"

    detail = client.get(f"/api/v1/events/{event['slug']}")
    assert detail.status_code == 200
    assert detail.json()["status"] == "cancelled"

    assert client.get("/api/v1/events").json()["total"] == 0

    update = client.patch(
        f"/api/v1/events/{event['id']}",
        json={"venue": "Elsewhere"},
        headers=auth_headers(organizer_token),
    )
    assert update.status_code == 409

    publish = client.post(
        f"/api/v1/events/{event['id']}/publish", headers=auth_headers(organizer_token)
    )
    assert publish.status_code == 409

    again = client.post(
        f"/api/v1/events/{event['id']}/cancel", headers=auth_headers(organizer_token)
    )
    assert again.status_code == 409


def test_ticket_type_create_list_and_permissions(
    client: TestClient, admin_token: str, organizer_token: str, attendee_token: str
) -> None:
    category = create_category(client, admin_token, "Music")
    event = create_event(client, organizer_token, category["id"])

    forbidden = client.post(
        f"/api/v1/events/{event['id']}/ticket-types",
        json=ticket_type_payload(),
        headers=auth_headers(attendee_token),
    )
    assert forbidden.status_code == 403

    created = create_ticket_type(client, organizer_token, event["id"])
    assert created["name"] == "Regular"
    assert created["quantity_sold"] == 0
    assert created["available_quantity"] == 100
    assert created["price"] == "5000.00"

    draft_public = client.get(f"/api/v1/events/{event['id']}/ticket-types")
    assert draft_public.status_code == 404

    owner_list = client.get(
        f"/api/v1/events/{event['id']}/ticket-types",
        headers=auth_headers(organizer_token),
    )
    assert owner_list.status_code == 200
    assert len(owner_list.json()) == 1

    publish_event(client, organizer_token, event["id"])
    public_list = client.get(f"/api/v1/events/{event['id']}/ticket-types")
    assert public_list.status_code == 200
    assert public_list.json()[0]["id"] == created["id"]

    detail = client.get(f"/api/v1/events/{event['slug']}")
    assert detail.json()["ticket_types"][0]["id"] == created["id"]

    duplicate = client.post(
        f"/api/v1/events/{event['id']}/ticket-types",
        json=ticket_type_payload(name="REGULAR"),
        headers=auth_headers(organizer_token),
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "ticket_type_exists"

    invalid_price = client.post(
        f"/api/v1/events/{event['id']}/ticket-types",
        json=ticket_type_payload(name="VIP", price="-1"),
        headers=auth_headers(organizer_token),
    )
    assert invalid_price.status_code == 422

    invalid_window = client.post(
        f"/api/v1/events/{event['id']}/ticket-types",
        json=ticket_type_payload(
            name="VIP",
            sales_start_at=(datetime.now(UTC) + timedelta(days=2)).isoformat(),
            sales_end_at=(datetime.now(UTC) + timedelta(days=1)).isoformat(),
        ),
        headers=auth_headers(organizer_token),
    )
    assert invalid_window.status_code == 422


def test_ticket_type_update_and_delete(
    client: TestClient, admin_token: str, organizer_token: str, db: Session
) -> None:
    category = create_category(client, admin_token, "Music")
    event = create_event(client, organizer_token, category["id"])
    regular = create_ticket_type(client, organizer_token, event["id"])
    vip = create_ticket_type(
        client, organizer_token, event["id"], name="VIP", price="15000.00", quantity_total=10
    )

    updated = client.patch(
        f"/api/v1/ticket-types/{regular['id']}",
        json={"price": "7000.00", "quantity_total": 120},
        headers=auth_headers(organizer_token),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["price"] == "7000.00"
    assert updated.json()["quantity_total"] == 120

    invalid_update = client.patch(
        f"/api/v1/ticket-types/{regular['id']}",
        json={
            "sales_start_at": (datetime.now(UTC) + timedelta(days=2)).isoformat(),
            "sales_end_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
        headers=auth_headers(organizer_token),
    )
    assert invalid_update.status_code == 422

    ticket_type = db.get(TicketType, vip["id"])
    assert ticket_type is not None
    ticket_type.quantity_sold = 5
    db.commit()

    too_small = client.patch(
        f"/api/v1/ticket-types/{vip['id']}",
        json={"quantity_total": 4},
        headers=auth_headers(organizer_token),
    )
    assert too_small.status_code == 409
    assert too_small.json()["error"]["code"] == "quantity_below_sold"

    in_use = client.delete(
        f"/api/v1/ticket-types/{vip['id']}", headers=auth_headers(organizer_token)
    )
    assert in_use.status_code == 409

    nested_update = client.patch(
        f"/api/v1/events/{event['id']}/ticket-types/{regular['id']}",
        json={"price": "7500.00"},
        headers=auth_headers(organizer_token),
    )
    assert nested_update.status_code == 200
    assert nested_update.json()["price"] == "7500.00"

    wrong_event = client.patch(
        f"/api/v1/events/{uuid4()}/ticket-types/{regular['id']}",
        json={"price": "1.00"},
        headers=auth_headers(organizer_token),
    )
    assert wrong_event.status_code == 404

    deleted = client.delete(
        f"/api/v1/events/{event['id']}/ticket-types/{regular['id']}",
        headers=auth_headers(organizer_token),
    )
    assert deleted.status_code == 204

    missing = client.patch(
        f"/api/v1/ticket-types/{uuid4()}",
        json={"price": "100.00"},
        headers=auth_headers(organizer_token),
    )
    assert missing.status_code == 404


def test_organizer_cannot_manage_other_event_ticket_types(
    client: TestClient, admin_token: str, organizer_token: str, user_factory
) -> None:
    category = create_category(client, admin_token, "Music")
    event = create_event(client, organizer_token, category["id"])
    ticket_type = create_ticket_type(client, organizer_token, event["id"])

    from app.models.enums import UserRole
    from tests.conftest import login_user

    other = user_factory(email="intruder@example.com", role=UserRole.ORGANIZER)
    other_token = login_user(client, email=other.email)["access_token"]

    create = client.post(
        f"/api/v1/events/{event['id']}/ticket-types",
        json=ticket_type_payload(name="VIP"),
        headers=auth_headers(other_token),
    )
    assert create.status_code == 403

    update = client.patch(
        f"/api/v1/ticket-types/{ticket_type['id']}",
        json={"price": "1.00"},
        headers=auth_headers(other_token),
    )
    assert update.status_code == 403

    delete = client.delete(
        f"/api/v1/ticket-types/{ticket_type['id']}", headers=auth_headers(other_token)
    )
    assert delete.status_code == 403


def test_duplicate_event_slugs_get_suffix(
    client: TestClient, admin_token: str, organizer_token: str
) -> None:
    category = create_category(client, admin_token, "Music")
    first = create_event(client, organizer_token, category["id"])
    second = create_event(client, organizer_token, category["id"])
    assert first["slug"] == "lagos-live-night"
    assert second["slug"] == "lagos-live-night-2"
