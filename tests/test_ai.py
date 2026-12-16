import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import APIError
from app.models import Category, Event, TicketType, User
from app.models.enums import EventStatus, UserRole
from app.services import llm_service
from tests.conftest import (
    auth_headers,
    create_booking,
    create_category,
    create_event,
    create_ticket_type,
    login_user,
    pay_booking,
    publish_event,
)


@pytest.fixture
def fake_llm(monkeypatch):
    calls: list[dict[str, str]] = []

    def install(*replies):
        queue = list(replies)

        def fake(*, system: str, user: str) -> str:
            calls.append({"system": system, "user": user})
            if not queue:
                raise AssertionError("Unexpected LLM call")
            reply = queue.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply if isinstance(reply, str) else json.dumps(reply)

        monkeypatch.setattr(llm_service, "_create_completion", fake)
        return calls

    return install


@pytest.fixture
def concert_category(client: TestClient, admin_token: str) -> dict:
    return create_category(client, admin_token, "Concerts")


def _create_concert(
    client: TestClient,
    token: str,
    category_id: str,
    *,
    title: str = "Kigali Concert",
    city: str = "Kigali",
    days: int = 10,
    price: str = "5000.00",
    quantity_total: int = 50,
    starts_at: datetime | None = None,
) -> tuple[dict, dict]:
    if starts_at is None:
        starts_at = datetime.now(UTC) + timedelta(days=days)
    event = create_event(client, token, category_id, title=title, city=city, starts_at=starts_at)
    ticket_type = create_ticket_type(
        client, token, event["id"], price=price, quantity_total=quantity_total
    )
    publish_event(client, token, event["id"])
    return event, ticket_type


def _insert_concert(
    db: Session,
    *,
    category: Category,
    organizer: User,
    title: str,
    days: int,
    status: EventStatus = EventStatus.PUBLISHED,
    total: int = 10,
    sold: int = 0,
    price: Decimal = Decimal("5000.00"),
    sales_start_days: int = -1,
    sales_end_days: int = 10,
    city: str = "Kigali",
) -> Event:
    now = datetime.now(UTC)
    starts_at = now + timedelta(days=days)
    event = Event(
        organizer_id=organizer.id,
        category_id=category.id,
        title=title,
        slug=f"seed-{uuid4().hex}",
        description=f"{title} description",
        venue="Venue",
        city=city,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(hours=3),
        status=status,
    )
    db.add(event)
    db.flush()
    db.add(
        TicketType(
            event_id=event.id,
            name="Regular",
            price=price,
            currency="RWF",
            quantity_total=total,
            quantity_sold=sold,
            max_per_booking=10,
            sales_start_at=now + timedelta(days=sales_start_days),
            sales_end_at=now + timedelta(days=sales_end_days),
        )
    )
    return event


def test_recommendations_use_database_data_and_drop_unknown_ids(
    client: TestClient,
    admin_token: str,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
    fake_llm,
) -> None:
    first, _ = _create_concert(
        client,
        organizer_token,
        concert_category["id"],
        title="Jazz Under the Stars",
        days=8,
        price="7000.00",
    )
    second, _ = _create_concert(
        client,
        organizer_token,
        concert_category["id"],
        title="Gospel Night",
        days=12,
        price="4000.00",
    )
    calls = fake_llm(
        {
            "recommendations": [
                {"event_id": first["id"], "reason": "  Live jazz   matches your taste. "},
                {"event_id": str(uuid4()), "reason": "An invented event"},
                {"event_id": first["id"], "reason": "A duplicate"},
            ]
        }
    )

    response = client.post(
        "/api/v1/ai/recommendations",
        json={"preferences": "live jazz and good seats", "limit": 5},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["candidates_considered"] == 2
    assert len(body["recommendations"]) == 1

    item = body["recommendations"][0]
    assert item["event"]["id"] == first["id"]
    assert item["event"]["title"] == "Jazz Under the Stars"
    assert item["event"]["min_price"] == "7000.00"
    assert item["event"]["currency"] == "RWF"
    assert item["event"]["available_tickets"] == 50
    assert item["event"]["category"]["name"] == "Concerts"
    assert item["reason"] == "Live jazz matches your taste."

    assert len(calls) == 1
    assert calls[0]["system"].startswith(settings.llm_system_prompt)
    prompt = calls[0]["user"]
    assert "user@example.com" not in prompt
    assert "Test User" not in prompt
    assert second["id"] in prompt


def test_recommendations_use_past_bookings_as_taste_signal(
    client: TestClient,
    admin_token: str,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
    fake_llm,
) -> None:
    past, past_type = _create_concert(
        client,
        organizer_token,
        concert_category["id"],
        title="Past Jazz Gala",
        days=5,
    )
    _create_concert(
        client,
        organizer_token,
        concert_category["id"],
        title="Upcoming Jazz Gala",
        days=15,
    )
    booking = create_booking(client, attendee_token, past["id"], past_type["id"])
    pay_booking(client, attendee_token, booking["id"], "taste-key")

    calls = fake_llm({"recommendations": []})
    response = client.post(
        "/api/v1/ai/recommendations",
        json={"preferences": "more jazz"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 200, response.text
    assert "Past Jazz Gala (Concerts)" in calls[0]["user"]
    assert "taste-key" not in calls[0]["user"]


def test_recommendations_without_candidates_skip_llm(
    client: TestClient,
    admin_token: str,
    organizer_token: str,
    attendee_token: str,
    fake_llm,
) -> None:
    technology = create_category(client, admin_token, "Technology")
    _create_concert(client, organizer_token, technology["id"], title="Tech Meetup")
    calls = fake_llm()

    response = client.post(
        "/api/v1/ai/recommendations",
        json={"preferences": "live jazz"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"recommendations": [], "candidates_considered": 0}
    assert calls == []


def test_candidate_filters_and_thirty_candidate_cap(
    client: TestClient,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
    organizer: User,
    db: Session,
    fake_llm,
) -> None:
    category = db.get(Category, concert_category["id"])
    assert category is not None

    for day in range(1, 33):
        _insert_concert(
            db,
            category=category,
            organizer=organizer,
            title=f"Valid Concert {day:02d}",
            days=day,
        )
    _insert_concert(
        db,
        category=category,
        organizer=organizer,
        title="Draft Concert",
        days=1,
        status=EventStatus.DRAFT,
    )
    _insert_concert(db, category=category, organizer=organizer, title="Past Concert", days=-1)
    _insert_concert(
        db,
        category=category,
        organizer=organizer,
        title="Sold Out Concert",
        days=2,
        total=10,
        sold=10,
    )
    _insert_concert(
        db,
        category=category,
        organizer=organizer,
        title="Future Sales Concert",
        days=3,
        sales_start_days=2,
    )
    _insert_concert(
        db,
        category=category,
        organizer=organizer,
        title="Closed Sales Concert",
        days=3,
        sales_end_days=-1,
    )
    _insert_concert(
        db,
        category=category,
        organizer=organizer,
        title="Expensive Concert",
        days=4,
        price=Decimal("20000.00"),
    )
    _insert_concert(
        db,
        category=category,
        organizer=organizer,
        title="Musanze Concert",
        days=5,
        city="Musanze",
    )

    technology = Category(name="Technology", slug="technology")
    db.add(technology)
    db.flush()
    _insert_concert(
        db,
        category=technology,
        organizer=organizer,
        title="Tech Concert",
        days=6,
    )
    db.commit()

    calls = fake_llm({"recommendations": []})
    response = client.post(
        "/api/v1/ai/recommendations",
        json={"preferences": "anything", "city": "Kigali", "max_price": "10000.00"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 200, response.text
    assert response.json()["candidates_considered"] == 30

    prompt = calls[0]["user"]
    for excluded in (
        "Draft Concert",
        "Past Concert",
        "Sold Out Concert",
        "Future Sales Concert",
        "Closed Sales Concert",
        "Expensive Concert",
        "Musanze Concert",
        "Tech Concert",
    ):
        assert excluded not in prompt
    assert "Valid Concert 01" in prompt
    assert "Valid Concert 30" in prompt
    assert "Valid Concert 31" not in prompt
    assert "Valid Concert 32" not in prompt


def test_invalid_llm_json_retries_once_then_returns_502(
    client: TestClient,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
    fake_llm,
) -> None:
    _create_concert(client, organizer_token, concert_category["id"])
    calls = fake_llm("not json", "still not json")

    response = client.post(
        "/api/v1/ai/recommendations",
        json={"preferences": "jazz"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "llm_invalid_response"
    assert len(calls) == 2
    assert "previous reply could not be parsed" in calls[1]["system"]


def test_invalid_llm_json_can_recover_on_retry(
    client: TestClient,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
    fake_llm,
) -> None:
    event, _ = _create_concert(client, organizer_token, concert_category["id"])
    calls = fake_llm(
        "not json",
        {"recommendations": [{"event_id": event["id"], "reason": "A good fit"}]},
    )

    response = client.post(
        "/api/v1/ai/recommendations",
        json={"preferences": "jazz"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 200, response.text
    assert response.json()["recommendations"][0]["event"]["id"] == event["id"]
    assert len(calls) == 2


def test_recommendations_with_only_unknown_ids_return_empty(
    client: TestClient,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
    fake_llm,
) -> None:
    _create_concert(client, organizer_token, concert_category["id"])
    fake_llm(
        {
            "recommendations": [
                {"event_id": str(uuid4()), "reason": "Invented one"},
                {"event_id": "not-a-uuid", "reason": "Invented two"},
            ]
        }
    )

    response = client.post(
        "/api/v1/ai/recommendations",
        json={"preferences": "jazz"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 200, response.text
    assert response.json()["recommendations"] == []


def test_recommendations_respect_requested_limit(
    client: TestClient,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
    fake_llm,
) -> None:
    first, _ = _create_concert(
        client, organizer_token, concert_category["id"], title="First", days=4
    )
    second, _ = _create_concert(
        client, organizer_token, concert_category["id"], title="Second", days=6
    )
    fake_llm(
        {
            "recommendations": [
                {"event_id": first["id"], "reason": "First reason"},
                {"event_id": second["id"], "reason": "Second reason"},
            ]
        }
    )

    response = client.post(
        "/api/v1/ai/recommendations",
        json={"preferences": "jazz", "limit": 1},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["recommendations"]) == 1


def test_ask_event_answers_from_event_data_without_personal_data(
    client: TestClient,
    organizer: User,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
    fake_llm,
) -> None:
    event, _ = _create_concert(
        client,
        organizer_token,
        concert_category["id"],
        title="Acoustic Evening",
        days=12,
    )
    calls = fake_llm(
        {
            "answer": (
                "It takes place at the Kigali Convention Centre. Regular tickets cost 5000.00 RWF."
            ),
            "answered": True,
        }
    )

    response = client.post(
        f"/api/v1/ai/events/{event['id']}/ask",
        json={"question": "Where is it and how much are tickets?"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["event_id"] == event["id"]
    assert body["answered"] is True
    assert "Kigali Convention Centre" in body["answer"]

    prompt = calls[0]["user"]
    assert event["venue"] in prompt
    assert "5000.00" in prompt
    assert organizer.email not in prompt
    assert "user@example.com" not in prompt


def test_ask_event_reports_when_data_is_missing(
    client: TestClient,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
    fake_llm,
) -> None:
    event, _ = _create_concert(client, organizer_token, concert_category["id"])
    fake_llm(
        {
            "answer": "The event information does not include parking details.",
            "answered": False,
        }
    )

    response = client.post(
        f"/api/v1/ai/events/{event['id']}/ask",
        json={"question": "Is parking available?"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 200, response.text
    assert response.json()["answered"] is False


def test_ask_event_hides_draft_cancelled_and_unknown_events(
    client: TestClient,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
    fake_llm,
) -> None:
    calls = fake_llm()
    draft = create_event(client, organizer_token, concert_category["id"])
    response = client.post(
        f"/api/v1/ai/events/{draft['id']}/ask",
        json={"question": "When is it?"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 404

    cancelled, _ = _create_concert(client, organizer_token, concert_category["id"])
    client.post(f"/api/v1/events/{cancelled['id']}/cancel", headers=auth_headers(organizer_token))
    response = client.post(
        f"/api/v1/ai/events/{cancelled['id']}/ask",
        json={"question": "When is it?"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 404

    response = client.post(
        f"/api/v1/ai/events/{uuid4()}/ask",
        json={"question": "When is it?"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 404
    assert calls == []


def test_event_description_is_returned_but_not_saved(
    client: TestClient,
    organizer_token: str,
    concert_category: dict,
    fake_llm,
) -> None:
    event = create_event(client, organizer_token, concert_category["id"], title="Original Title")
    calls = fake_llm(
        {
            "title": "A Night to Remember",
            "description": "Join local artists for an unforgettable evening.",
        }
    )

    response = client.post(
        "/api/v1/ai/event-description",
        json={
            "event_id": event["id"],
            "tone": "exciting",
            "notes": "Mention the local artists",
        },
        headers=auth_headers(organizer_token),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["title"] == "A Night to Remember"
    assert body["description"].startswith("Join local artists")
    assert calls[0]["system"].startswith(settings.llm_system_prompt)
    assert "Mention the local artists" in calls[0]["user"]

    detail = client.get(f"/api/v1/events/{event['id']}", headers=auth_headers(organizer_token))
    assert detail.status_code == 200
    assert detail.json()["title"] == "Original Title"


def test_admin_can_write_description_for_any_event(
    client: TestClient,
    admin_token: str,
    organizer_token: str,
    concert_category: dict,
    fake_llm,
) -> None:
    event = create_event(client, organizer_token, concert_category["id"])
    fake_llm({"title": "Admin Suggested", "description": "Suggested copy."})

    response = client.post(
        "/api/v1/ai/event-description",
        json={"event_id": event["id"], "tone": "formal"},
        headers=auth_headers(admin_token),
    )
    assert response.status_code == 200, response.text
    assert response.json()["title"] == "Admin Suggested"


def test_event_description_requires_ownership(
    client: TestClient,
    organizer_token: str,
    concert_category: dict,
    user_factory,
    fake_llm,
) -> None:
    event = create_event(client, organizer_token, concert_category["id"])
    other = user_factory(email="other-organizer@example.com", role=UserRole.ORGANIZER)
    other_token = login_user(client, email=other.email)["access_token"]
    calls = fake_llm({"title": "Nope", "description": "Nope"})

    response = client.post(
        "/api/v1/ai/event-description",
        json={"event_id": event["id"], "tone": "fun"},
        headers=auth_headers(other_token),
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "not_event_owner"
    assert calls == []


def test_ai_endpoints_require_authentication(client: TestClient, concert_category: dict) -> None:
    assert (
        client.post("/api/v1/ai/recommendations", json={"preferences": "jazz"}).status_code == 401
    )
    assert (
        client.post(f"/api/v1/ai/events/{uuid4()}/ask", json={"question": "When?"}).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/ai/event-description",
            json={"event_id": str(uuid4()), "tone": "fun"},
        ).status_code
        == 401
    )


def test_role_permissions(
    client: TestClient,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
) -> None:
    organizer_attempt = client.post(
        "/api/v1/ai/recommendations",
        json={"preferences": "jazz"},
        headers=auth_headers(organizer_token),
    )
    assert organizer_attempt.status_code == 403
    assert organizer_attempt.json()["error"]["code"] == "forbidden"

    attendee_attempt = client.post(
        "/api/v1/ai/event-description",
        json={"event_id": str(uuid4()), "tone": "fun"},
        headers=auth_headers(attendee_token),
    )
    assert attendee_attempt.status_code == 403


def test_free_text_length_limit(
    client: TestClient,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
    fake_llm,
) -> None:
    event = create_event(client, organizer_token, concert_category["id"])
    calls = fake_llm()
    too_long = "x" * (settings.llm_max_question_length + 1)

    response = client.post(
        "/api/v1/ai/recommendations",
        json={"preferences": too_long},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 422

    response = client.post(
        f"/api/v1/ai/events/{event['id']}/ask",
        json={"question": too_long},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 422

    response = client.post(
        "/api/v1/ai/event-description",
        json={"event_id": event["id"], "tone": "fun", "notes": too_long},
        headers=auth_headers(organizer_token),
    )
    assert response.status_code == 422
    assert calls == []


def test_ai_rate_limit_is_ten_requests_per_minute(
    client: TestClient, attendee_token: str, fake_llm
) -> None:
    calls = fake_llm()
    headers = auth_headers(attendee_token)

    for _ in range(10):
        response = client.post(
            "/api/v1/ai/recommendations",
            json={"preferences": "anything"},
            headers=headers,
        )
        assert response.status_code == 200, response.text

    blocked = client.post(
        "/api/v1/ai/recommendations",
        json={"preferences": "anything"},
        headers=headers,
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert int(blocked.headers["Retry-After"]) >= 1
    assert calls == []


@pytest.mark.parametrize("code", ["llm_unavailable", "llm_timeout"])
def test_llm_errors_return_clean_502(
    client: TestClient,
    organizer_token: str,
    attendee_token: str,
    concert_category: dict,
    fake_llm,
    code: str,
) -> None:
    _create_concert(client, organizer_token, concert_category["id"])
    calls = fake_llm(APIError(502, "The AI service is unavailable", code=code))

    response = client.post(
        "/api/v1/ai/recommendations",
        json={"preferences": "jazz"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == code
    assert len(calls) == 1


def test_empty_completion_is_reported(monkeypatch) -> None:
    class Completions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="   "))]
            )

    stub = SimpleNamespace(chat=SimpleNamespace(completions=Completions()))
    monkeypatch.setattr(llm_service, "_client", lambda: stub)

    with pytest.raises(APIError) as excinfo:
        llm_service._create_completion(system="system", user="user")
    assert excinfo.value.status_code == 502
    assert excinfo.value.code == "llm_empty_response"


def test_missing_llm_key_is_reported(monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_api_key", "")
    llm_service._client.cache_clear()

    with pytest.raises(APIError) as excinfo:
        llm_service._create_completion(system="system", user="user")
    assert excinfo.value.status_code == 503
    assert excinfo.value.code == "llm_not_configured"
