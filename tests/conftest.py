import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import User
from app.models.enums import UserRole


def _test_database_url() -> str:
    override = os.getenv("TEST_DATABASE_URL")
    if override:
        return override
    url = make_url(settings.database_url)
    return url.set(database=f"{url.database}_test").render_as_string(hide_password=False)


TEST_DATABASE_URL = _test_database_url()


@pytest.fixture(scope="session")
def engine() -> Generator[Engine, None, None]:
    url = make_url(TEST_DATABASE_URL)
    admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as connection:
        exists = connection.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
        )
        if not exists:
            connection.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin_engine.dispose()

    test_engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    Base.metadata.drop_all(test_engine)
    Base.metadata.create_all(test_engine)
    yield test_engine
    test_engine.dispose()


@pytest.fixture(autouse=True)
def clean_database(engine: Engine) -> None:
    table_names = ", ".join(Base.metadata.tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {table_names} RESTART IDENTITY CASCADE"))


@pytest.fixture
def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def db(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def user_factory(db: Session):
    def create_user(
        *,
        email: str,
        password: str = "password123",
        full_name: str = "Test User",
        role: UserRole = UserRole.ATTENDEE,
        is_active: bool = True,
    ) -> User:
        user = User(
            full_name=full_name,
            email=email.lower(),
            password_hash=hash_password(password),
            role=role,
            is_active=is_active,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    return create_user


def register_user(
    client: TestClient,
    *,
    email: str = "user@example.com",
    password: str = "password123",
    full_name: str = "Test User",
    phone: str | None = None,
) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": full_name, "email": email, "password": password, "phone": phone},
    )
    assert response.status_code == 201, response.text
    return response.json()


def login_user(
    client: TestClient, *, email: str = "user@example.com", password: str = "password123"
) -> dict:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def attendee(client: TestClient) -> dict:
    return register_user(client)


@pytest.fixture
def attendee_token(client: TestClient, attendee: dict) -> str:
    return login_user(client, email=attendee["email"])["access_token"]


@pytest.fixture
def organizer(user_factory) -> User:
    return user_factory(email="organizer@example.com", role=UserRole.ORGANIZER)


@pytest.fixture
def organizer_token(client: TestClient, organizer: User) -> str:
    return login_user(client, email=organizer.email)["access_token"]


@pytest.fixture
def admin(user_factory) -> User:
    return user_factory(email="admin@example.com", role=UserRole.ADMIN)


@pytest.fixture
def admin_token(client: TestClient, admin: User) -> str:
    return login_user(client, email=admin.email)["access_token"]


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
