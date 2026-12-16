from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import verify_password
from app.models import RefreshToken, User
from tests.conftest import auth_headers, login_user, register_user


def test_register_creates_attendee(client: TestClient, db: Session) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Alice Doe",
            "email": "Alice@Example.COM",
            "password": "supersecret",
            "phone": "0788000000",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["email"] == "alice@example.com"
    assert body["role"] == "attendee"
    assert body["is_active"] is True
    assert "password_hash" not in body
    assert "password" not in body

    user = db.scalar(select(User).where(User.email == "alice@example.com"))
    assert user is not None
    assert user.password_hash != "supersecret"
    assert user.password_hash.startswith("$argon2")
    assert verify_password("supersecret", user.password_hash)


def test_register_duplicate_email_returns_409(client: TestClient) -> None:
    register_user(client)
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Other", "email": "USER@example.com", "password": "password123"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "email_taken"


def test_register_cannot_set_role(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Sneaky",
            "email": "sneaky@example.com",
            "password": "password123",
            "role": "admin",
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_validation_error_format(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": "A", "email": "not-an-email", "password": "short"},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert isinstance(body["error"]["details"], list)
    assert {detail["field"] for detail in body["error"]["details"]} >= {"email", "password"}


def test_login_wrong_password_returns_401(client: TestClient) -> None:
    register_user(client)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "user@example.com", "password": "wrong-password"},
    )
    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "invalid_credentials"
    assert body["error"]["message"] == "Invalid email or password"


def test_login_and_me(client: TestClient) -> None:
    register_user(client, email="me@example.com")
    tokens = login_user(client, email="me@example.com")
    assert tokens["token_type"] == "bearer"
    assert tokens["access_token"]
    assert tokens["refresh_token"]
    assert tokens["expires_in"] > 0

    response = client.get("/api/v1/auth/me", headers=auth_headers(tokens["access_token"]))
    assert response.status_code == 200, response.text
    assert response.json()["email"] == "me@example.com"
    assert "password_hash" not in response.json()


def test_me_requires_token(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_rejects_invalid_token(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me", headers=auth_headers("not-a-jwt"))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"


def test_refresh_rotation_and_reuse(client: TestClient) -> None:
    register_user(client)
    tokens = login_user(client)
    refresh_token = tokens["refresh_token"]

    first = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert first.status_code == 200, first.text
    rotated = first.json()
    assert rotated["refresh_token"] != refresh_token

    reuse = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "invalid_refresh_token"

    me = client.get("/api/v1/auth/me", headers=auth_headers(rotated["access_token"]))
    assert me.status_code == 200
    assert me.json()["email"] == "user@example.com"


def test_logout_revokes_refresh_token(client: TestClient) -> None:
    register_user(client)
    tokens = login_user(client)

    logout = client.post("/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert logout.status_code == 204

    refresh = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refresh.status_code == 401


def test_refresh_tokens_are_hashed(client: TestClient, db: Session) -> None:
    register_user(client)
    tokens = login_user(client)
    record = db.scalar(select(RefreshToken))
    assert record is not None
    assert record.token_hash != tokens["refresh_token"]
    assert len(record.token_hash) == 64


def test_attendee_cannot_use_admin_endpoints(
    client: TestClient, attendee: dict, attendee_token: str
) -> None:
    response = client.get("/api/v1/users", headers=auth_headers(attendee_token))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"

    response = client.patch(
        f"/api/v1/users/{attendee['id']}/role",
        json={"role": "organizer"},
        headers=auth_headers(attendee_token),
    )
    assert response.status_code == 403


def test_admin_promotes_attendee_to_organizer(
    client: TestClient, attendee: dict, attendee_token: str, admin_token: str
) -> None:
    response = client.patch(
        f"/api/v1/users/{attendee['id']}/role",
        json={"role": "organizer"},
        headers=auth_headers(admin_token),
    )
    assert response.status_code == 200, response.text
    assert response.json()["role"] == "organizer"

    me = client.get("/api/v1/auth/me", headers=auth_headers(attendee_token))
    assert me.status_code == 200
    assert me.json()["role"] == "organizer"


def test_admin_lists_users_without_hashes(
    client: TestClient, attendee: dict, admin_token: str
) -> None:
    response = client.get("/api/v1/users", headers=auth_headers(admin_token))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 2
    assert body["pages"] == 1
    for user in body["items"]:
        assert "password_hash" not in user
        assert "password" not in user


def test_admin_cannot_demote_self(client: TestClient, admin: User, admin_token: str) -> None:
    response = client.patch(
        f"/api/v1/users/{admin.id}/role",
        json={"role": "attendee"},
        headers=auth_headers(admin_token),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "cannot_change_own_role"


def test_admin_deactivates_user_and_revokes_sessions(
    client: TestClient, attendee: dict, attendee_token: str, admin_token: str
) -> None:
    response = client.patch(
        f"/api/v1/users/{attendee['id']}/active",
        json={"is_active": False},
        headers=auth_headers(admin_token),
    )
    assert response.status_code == 200
    assert response.json()["is_active"] is False

    me = client.get("/api/v1/auth/me", headers=auth_headers(attendee_token))
    assert me.status_code == 403
    assert me.json()["error"]["code"] == "inactive_user"

    login = client.post(
        "/api/v1/auth/login", json={"email": attendee["email"], "password": "password123"}
    )
    assert login.status_code == 403


def test_admin_cannot_deactivate_self(client: TestClient, admin: User, admin_token: str) -> None:
    response = client.patch(
        f"/api/v1/users/{admin.id}/active",
        json={"is_active": False},
        headers=auth_headers(admin_token),
    )
    assert response.status_code == 409


def test_admin_get_unknown_user_returns_404(client: TestClient, admin_token: str) -> None:
    response = client.get(f"/api/v1/users/{uuid4()}", headers=auth_headers(admin_token))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "user_not_found"


def test_inactive_user_cannot_login(client: TestClient, user_factory) -> None:
    user_factory(email="inactive@example.com", is_active=False)
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "inactive@example.com", "password": "password123"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "inactive_user"


def test_register_trims_phone_and_name(client: TestClient) -> None:
    register_user(client, full_name="  Bob  ", phone="  0788  ")
    response = client.post(
        "/api/v1/auth/login", json={"email": "user@example.com", "password": "password123"}
    )
    me = client.get("/api/v1/auth/me", headers=auth_headers(response.json()["access_token"])).json()
    assert me["full_name"] == "Bob"
    assert me["phone"] == "0788"
