"""End-to-end HTTP tests for the Event Ticket Booking API.

The script is self-contained:

1. creates a throwaway PostgreSQL database (``<database>_e2e`` by default),
2. applies migrations and seeds the development dataset,
3. starts the API against that database,
4. starts a stub OpenAI-compatible server (and an API instance without a key)
   for deterministic LLM failure cases,
5. exercises every operation in ``/openapi.json`` with httpx, including the
   main success and failure paths,
6. prints a Markdown result table and writes a report,
7. shuts everything down and drops the throwaway database.

Run it with::

    uv run python -m scripts.e2e_test

Requires a running PostgreSQL and a ``DATABASE_URL`` in the environment or
``.env``. The real AI calls use ``LLM_API_KEY``; the key is never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import settings

ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = Path(os.getenv("E2E_LOG_DIR", "/tmp/opencode"))
DEFAULT_REPORT = Path(os.getenv("E2E_REPORT", "/tmp/opencode/e2e-report.md"))

_BASE_URL = make_url(settings.database_url)
E2E_DATABASE_URL = os.getenv(
    "E2E_DATABASE_URL",
    _BASE_URL.set(database=f"{_BASE_URL.database}_e2e").render_as_string(hide_password=False),
)

SEED_ACCOUNTS = {
    "admin": ("admin@example.com", "Admin123!"),
    "organizer": ("organizer@example.com", "Organizer123!"),
    "organizer2": ("organizer2@example.com", "Organizer123!"),
    "attendee1": ("attendee1@example.com", "Attendee123!"),
    "attendee2": ("attendee2@example.com", "Attendee123!"),
    "attendee3": ("attendee3@example.com", "Attendee123!"),
    "attendee4": ("attendee4@example.com", "Attendee123!"),
    "attendee5": ("attendee5@example.com", "Attendee123!"),
}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


API_PORT = free_port()
MOCK_API_PORT = free_port()
NO_KEY_API_PORT = free_port()
STUB_PORT = free_port()

API = f"http://127.0.0.1:{API_PORT}"
MOCK_API = f"http://127.0.0.1:{MOCK_API_PORT}"
NO_KEY_API = f"http://127.0.0.1:{NO_KEY_API_PORT}"


def recreate_database(url: str) -> None:
    parsed = make_url(url)
    admin_url = parsed.set(database="postgres")
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    name = parsed.database
    assert name is not None
    quoted = name.replace('"', '""')
    try:
        with engine.connect() as connection:
            connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :name AND pid <> pg_backend_pid()"
                ),
                {"name": name},
            )
            connection.execute(text(f'DROP DATABASE IF EXISTS "{quoted}" WITH (FORCE)'))
            connection.execute(text(f'CREATE DATABASE "{quoted}"'))
    finally:
        engine.dispose()


def drop_database(url: str) -> None:
    parsed = make_url(url)
    admin_url = parsed.set(database="postgres")
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    name = parsed.database
    assert name is not None
    quoted = name.replace('"', '""')
    try:
        with engine.connect() as connection:
            connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :name AND pid <> pg_backend_pid()"
                ),
                {"name": name},
            )
            connection.execute(text(f'DROP DATABASE IF EXISTS "{quoted}" WITH (FORCE)'))
    finally:
        engine.dispose()


def run_checked(command: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"{' '.join(command)} failed with exit code {result.returncode}\n"
            f"{result.stdout}\n{result.stderr}"
        )
    return result


def wait_for_api(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if process.poll() is not None:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
            raise RuntimeError(f"API process exited early:\n{tail}")
        try:
            response = httpx.get(f"{url}/", timeout=1.0)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
    raise RuntimeError(f"API did not start in time:\n{tail}")


def start_api(port: int, extra_env: dict[str, str]) -> tuple[subprocess.Popen[bytes], Any]:
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": E2E_DATABASE_URL,
            "ENVIRONMENT": "development",
            **extra_env,
        }
    )
    log_path = LOG_DIR / f"e2e-api-{port}.log"
    log_file = log_path.open("wb")
    process = subprocess.Popen(
        [
            "uv",
            "run",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=ROOT,
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    wait_for_api(f"http://127.0.0.1:{port}", process, log_path)
    return process, log_file


def stop_process(process: subprocess.Popen[bytes], log_file: Any) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    log_file.close()


def _completion(content: str) -> dict[str, Any]:
    return {
        "id": "chatcmpl-stub",
        "object": "chat.completion",
        "created": 0,
        "model": "stub-model",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


class StubLLMHandler(BaseHTTPRequestHandler):
    """OpenAI-compatible stub driven by markers inside the request body."""

    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:  # noqa: N802
        if self.path.rstrip("/") != "/v1/chat/completions":
            self._send(404, {"error": {"message": "not found"}})
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8", "replace")
        if "MOCK_ERROR" in raw:
            self._send(
                500,
                {"error": {"message": "stub provider failure", "type": "server_error"}},
            )
            return
        if "MOCK_INVALID" in raw:
            content = "This is definitely not the JSON you asked for."
        elif "MOCK_EMPTY" in raw:
            content = ""
        elif "candidates" in raw:
            content = json.dumps(
                {"recommendations": [{"event_id": str(uuid.uuid4()), "reason": "Stub pick"}]}
            )
        elif '"question"' in raw:
            content = json.dumps({"answer": "Stubbed answer.", "answered": True})
        else:
            content = json.dumps({"title": "Stubbed title", "description": "Stubbed copy."})
        self._send(200, _completion(content))

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        return


def start_stub() -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", STUB_PORT), StubLLMHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@dataclass
class Case:
    method: str
    path: str
    role: str
    case: str
    expected: int
    actual: int | None
    ok: bool
    detail: str = ""


class CheckFailed(RuntimeError):
    pass


def safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def safe_list(response: httpx.Response) -> list[dict[str, Any]]:
    try:
        payload = response.json()
    except ValueError:
        return []
    return payload if isinstance(payload, list) else []


class Runner:
    def __init__(self, base_url: str) -> None:
        self.client = httpx.Client(base_url=base_url, timeout=120.0)
        self.cases: list[Case] = []
        self.tested: set[tuple[str, str]] = set()

    def call(
        self,
        method: str,
        path: str,
        *,
        role: str,
        case: str,
        url: str | None = None,
        token: str | None = None,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        expected: int = 200,
        error_code: str | None = None,
        record: bool = True,
    ) -> httpx.Response:
        request_headers = dict(headers or {})
        if token is not None:
            request_headers["Authorization"] = f"Bearer {token}"
        response = self.client.request(
            method,
            url or path,
            params=params,
            json=json_body,
            headers=request_headers,
        )
        method_upper = method.upper()
        self.tested.add((method_upper, path))

        actual = response.status_code
        ok = actual == expected
        detail = ""
        if ok and error_code is not None:
            actual_code = (safe_json(response).get("error") or {}).get("code")
            detail = f"error code: {actual_code}"
            ok = actual_code == error_code

        if record:
            self.cases.append(Case(method_upper, path, role, case, expected, actual, ok, detail))

        if not ok:
            snippet = response.text[:600].replace("\n", " ")
            print(f"\nFAIL {method_upper} {url or path} [{role}] {case}")
            print(f"  request url: {response.request.url}")
            print(f"  expected {expected} ({error_code or 'any code'}), got {actual}: {snippet}")
            raise CheckFailed(f"{method_upper} {path}: {case}")

        return response

    def require(self, condition: bool, message: str) -> None:
        if not condition:
            if self.cases:
                self.cases[-1].ok = False
                self.cases[-1].detail = message
            raise CheckFailed(message)

    def add_external_case(
        self,
        *,
        method: str,
        path: str,
        role: str,
        case: str,
        expected: int,
        actual: int | None,
        ok: bool,
        detail: str = "",
    ) -> None:
        self.tested.add((method.upper(), path))
        self.cases.append(Case(method.upper(), path, role, case, expected, actual, ok, detail))
        if not ok:
            raise CheckFailed(f"{method.upper()} {path}: {case} ({detail})")

    def close(self) -> None:
        self.client.close()


class Suite:
    def __init__(self) -> None:
        self.r = Runner(API)
        self.tokens: dict[str, dict[str, Any]] = {}
        self.real_ai: dict[str, Any] = {}
        self.ids: dict[str, str] = {}
        self.db_engine = create_engine(E2E_DATABASE_URL)

    # ------------------------------------------------------------------ helpers
    def token(self, name: str) -> str:
        return self.tokens[name]["access_token"]

    def raw_register(
        self, email: str, *, full_name: str = "E2E User", password: str = "Password123!"
    ) -> dict[str, Any]:
        response = self.r.client.post(
            "/api/v1/auth/register",
            json={"full_name": full_name, "email": email, "password": password},
        )
        if response.status_code != 201:
            raise RuntimeError(
                f"could not register {email}: {response.status_code} {response.text}"
            )
        return safe_json(response)

    def raw_login(self, email: str, password: str) -> dict[str, Any]:
        response = self.r.client.post(
            "/api/v1/auth/login", json={"email": email, "password": password}
        )
        if response.status_code != 200:
            raise RuntimeError(f"could not log in {email}: {response.status_code} {response.text}")
        return safe_json(response)

    def _login_seed_accounts(self) -> None:
        for name, (email, password) in SEED_ACCOUNTS.items():
            self.tokens[name] = self.raw_login(email, password)

    def _seed_reference_data(self) -> None:
        categories = safe_list(
            self.r.call("GET", "/api/v1/categories", role="public", case="list categories")
        )
        self.ids["concert_category"] = next(
            category["id"] for category in categories if category["name"] == "Concert"
        )

        events = safe_json(
            self.r.call(
                "GET",
                "/api/v1/events",
                role="public",
                case="list published events",
                params={"page_size": 100},
            )
        )["items"]
        by_slug = {event["slug"]: event for event in events}
        self.ids["jazz_event"] = by_slug["nyamirambo-jazz-evening"]["id"]
        self.ids["jazz_event_slug"] = by_slug["nyamirambo-jazz-evening"]["slug"]

        draft = safe_json(
            self.r.call(
                "GET",
                "/api/v1/events/{identifier}",
                role="admin",
                case="read a draft event by slug",
                url="/api/v1/events/kigali-arts-expo",
                token=self.token("admin"),
            )
        )
        self.ids["draft_event"] = draft["id"]

        completed = safe_json(
            self.r.call(
                "GET",
                "/api/v1/events/{identifier}",
                role="admin",
                case="read a completed event by slug",
                url="/api/v1/events/muhanga-cultural-night",
                token=self.token("admin"),
            )
        )
        self.ids["completed_event"] = completed["id"]

        jazz_ticket_types = safe_list(
            self.r.call(
                "GET",
                "/api/v1/events/{event_id}/ticket-types",
                role="public",
                case="list ticket types for a seeded concert",
                url=f"/api/v1/events/{self.ids['jazz_event']}/ticket-types",
            )
        )
        self.ids["jazz_ticket_type"] = jazz_ticket_types[0]["id"]

        mine = safe_json(
            self.r.call(
                "GET",
                "/api/v1/bookings",
                role="attendee",
                case="list seeded bookings",
                token=self.token("attendee3"),
                params={"page_size": 100},
            )
        )["items"]
        completed_booking = next(
            booking for booking in mine if booking["event_id"] == self.ids["completed_event"]
        )
        self.ids["completed_booking"] = completed_booking["id"]

    # --------------------------------------------------------------------- auth
    def _auth_endpoints(self) -> None:
        self.r.call("GET", "/", role="public", case="welcome message")
        self.r.call("GET", "/health", role="public", case="health check with database")

        payload = {
            "full_name": "E2E Auth User",
            "email": "e2e-user@example.com",
            "phone": "+250 788 000 111",
            "password": "Password123!",
        }
        user = safe_json(
            self.r.call(
                "POST",
                "/api/v1/auth/register",
                role="public",
                case="register a new attendee",
                json_body=payload,
                expected=201,
            )
        )
        self.ids["user"] = user["id"]
        self.r.require(user["role"] == "attendee", "public registration must create an attendee")
        self.r.require("password" not in user and "password_hash" not in user, "hash leaked")

        self.r.call(
            "POST",
            "/api/v1/auth/register",
            role="public",
            case="duplicate email",
            json_body=payload,
            expected=409,
            error_code="email_taken",
        )
        self.r.call(
            "POST",
            "/api/v1/auth/register",
            role="public",
            case="invalid email and short password",
            json_body={"full_name": "Bad", "email": "not-an-email", "password": "short"},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/auth/register",
            role="public",
            case="cannot self-assign a role",
            json_body={**payload, "email": "e2e-role-escalation@example.com", "role": "admin"},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/auth/register",
            role="public",
            case="blank full name",
            json_body={**payload, "email": "e2e-blank-name@example.com", "full_name": "   "},
            expected=422,
            error_code="validation_error",
        )

        pair = safe_json(
            self.r.call(
                "POST",
                "/api/v1/auth/login",
                role="public",
                case="valid credentials",
                json_body={"email": payload["email"], "password": payload["password"]},
            )
        )
        self.r.call(
            "POST",
            "/api/v1/auth/login",
            role="public",
            case="wrong password",
            json_body={"email": payload["email"], "password": "WrongPassword123!"},
            expected=401,
            error_code="invalid_credentials",
        )
        self.r.call(
            "POST",
            "/api/v1/auth/login",
            role="public",
            case="unknown email",
            json_body={"email": "nobody@example.com", "password": "Password123!"},
            expected=401,
            error_code="invalid_credentials",
        )

        me = safe_json(
            self.r.call(
                "GET",
                "/api/v1/auth/me",
                role="attendee",
                case="read current user",
                token=pair["access_token"],
            )
        )
        self.r.require(me["email"] == payload["email"], "me returned the wrong user")
        self.r.call(
            "GET",
            "/api/v1/auth/me",
            role="public",
            case="missing access token",
            expected=401,
            error_code="unauthorized",
        )
        self.r.call(
            "GET",
            "/api/v1/auth/me",
            role="public",
            case="malformed access token",
            token="not-a-real-token",
            expected=401,
            error_code="invalid_token",
        )

        rotated = safe_json(
            self.r.call(
                "POST",
                "/api/v1/auth/refresh",
                role="public",
                case="rotate refresh token",
                json_body={"refresh_token": pair["refresh_token"]},
            )
        )
        self.r.require(
            rotated["refresh_token"] != pair["refresh_token"], "refresh token was not rotated"
        )
        self.r.call(
            "POST",
            "/api/v1/auth/refresh",
            role="public",
            case="reuse a rotated refresh token",
            json_body={"refresh_token": pair["refresh_token"]},
            expected=401,
            error_code="invalid_refresh_token",
        )
        self.r.call(
            "POST",
            "/api/v1/auth/logout",
            role="public",
            case="logout revokes the refresh token",
            json_body={"refresh_token": rotated["refresh_token"]},
            expected=204,
        )
        self.r.call(
            "POST",
            "/api/v1/auth/refresh",
            role="public",
            case="refresh token reuse after logout",
            json_body={"refresh_token": rotated["refresh_token"]},
            expected=401,
            error_code="invalid_refresh_token",
        )
        self.r.call(
            "POST",
            "/api/v1/auth/logout",
            role="public",
            case="logout without a token",
            json_body={},
            expected=422,
            error_code="validation_error",
        )

    # -------------------------------------------------------------------- users
    def _user_endpoints(self) -> None:
        admin_token = self.token("admin")
        admin_me = safe_json(
            self.r.call(
                "GET",
                "/api/v1/auth/me",
                role="admin",
                case="admin identity",
                token=admin_token,
            )
        )
        self.ids["admin"] = admin_me["id"]

        self.r.call(
            "GET",
            "/api/v1/users",
            role="admin",
            case="list users",
            token=admin_token,
            params={"page_size": 100},
        )
        self.r.call(
            "GET",
            "/api/v1/users",
            role="attendee",
            case="attendee cannot list users",
            token=self.token("attendee1"),
            expected=403,
            error_code="forbidden",
        )
        self.r.call(
            "GET",
            "/api/v1/users",
            role="public",
            case="missing token",
            expected=401,
            error_code="unauthorized",
        )

        self.r.call(
            "GET",
            "/api/v1/users/{user_id}",
            role="admin",
            case="get one user",
            url=f"/api/v1/users/{self.ids['user']}",
            token=admin_token,
        )
        self.r.call(
            "GET",
            "/api/v1/users/{user_id}",
            role="admin",
            case="unknown user",
            url=f"/api/v1/users/{uuid.uuid4()}",
            token=admin_token,
            expected=404,
            error_code="user_not_found",
        )
        self.r.call(
            "GET",
            "/api/v1/users/{user_id}",
            role="attendee",
            case="attendee cannot read another user",
            url=f"/api/v1/users/{self.ids['user']}",
            token=self.token("attendee1"),
            expected=403,
            error_code="forbidden",
        )

        promoted = self.raw_register("e2e-promote@example.com", full_name="Promote Me")
        promoted_pair = self.raw_login("e2e-promote@example.com", "Password123!")
        self.r.call(
            "PATCH",
            "/api/v1/users/{user_id}/role",
            role="admin",
            case="promote an attendee to organizer",
            url=f"/api/v1/users/{promoted['id']}/role",
            token=admin_token,
            json_body={"role": "organizer"},
        )
        self.r.call(
            "GET",
            "/api/v1/events/mine",
            role="organizer",
            case="promoted user can manage events",
            token=promoted_pair["access_token"],
        )
        self.r.call(
            "PATCH",
            "/api/v1/users/{user_id}/role",
            role="admin",
            case="demote an organizer back to attendee",
            url=f"/api/v1/users/{promoted['id']}/role",
            token=admin_token,
            json_body={"role": "attendee"},
        )
        self.r.call(
            "PATCH",
            "/api/v1/users/{user_id}/role",
            role="admin",
            case="admin cannot demote self",
            url=f"/api/v1/users/{self.ids['admin']}/role",
            token=admin_token,
            json_body={"role": "attendee"},
            expected=409,
            error_code="cannot_change_own_role",
        )
        self.r.call(
            "PATCH",
            "/api/v1/users/{user_id}/role",
            role="admin",
            case="invalid role",
            url=f"/api/v1/users/{promoted['id']}/role",
            token=admin_token,
            json_body={"role": "superuser"},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "PATCH",
            "/api/v1/users/{user_id}/role",
            role="admin",
            case="unknown user",
            url=f"/api/v1/users/{uuid.uuid4()}/role",
            token=admin_token,
            json_body={"role": "organizer"},
            expected=404,
            error_code="user_not_found",
        )
        self.r.call(
            "PATCH",
            "/api/v1/users/{user_id}/role",
            role="attendee",
            case="attendee cannot change roles",
            url=f"/api/v1/users/{promoted['id']}/role",
            token=self.token("attendee1"),
            json_body={"role": "organizer"},
            expected=403,
            error_code="forbidden",
        )

        inactive = self.raw_register("e2e-inactive@example.com", full_name="Inactive User")
        inactive_pair = self.raw_login("e2e-inactive@example.com", "Password123!")
        self.r.call(
            "PATCH",
            "/api/v1/users/{user_id}/active",
            role="admin",
            case="deactivate a user",
            url=f"/api/v1/users/{inactive['id']}/active",
            token=admin_token,
            json_body={"is_active": False},
        )
        self.r.call(
            "POST",
            "/api/v1/auth/login",
            role="public",
            case="deactivated user cannot log in",
            json_body={"email": "e2e-inactive@example.com", "password": "Password123!"},
            expected=403,
            error_code="inactive_user",
        )
        self.r.call(
            "GET",
            "/api/v1/auth/me",
            role="public",
            case="deactivated user's access token is rejected",
            token=inactive_pair["access_token"],
            expected=403,
            error_code="inactive_user",
        )
        self.r.call(
            "PATCH",
            "/api/v1/users/{user_id}/active",
            role="admin",
            case="reactivate a user",
            url=f"/api/v1/users/{inactive['id']}/active",
            token=admin_token,
            json_body={"is_active": True},
        )
        self.r.call(
            "POST",
            "/api/v1/auth/login",
            role="public",
            case="reactivated user can log in",
            json_body={"email": "e2e-inactive@example.com", "password": "Password123!"},
        )
        self.r.call(
            "PATCH",
            "/api/v1/users/{user_id}/active",
            role="admin",
            case="admin cannot deactivate self",
            url=f"/api/v1/users/{self.ids['admin']}/active",
            token=admin_token,
            json_body={"is_active": False},
            expected=409,
            error_code="cannot_deactivate_self",
        )
        self.r.call(
            "PATCH",
            "/api/v1/users/{user_id}/active",
            role="admin",
            case="unknown user",
            url=f"/api/v1/users/{uuid.uuid4()}/active",
            token=admin_token,
            json_body={"is_active": False},
            expected=404,
            error_code="user_not_found",
        )
        self.r.call(
            "PATCH",
            "/api/v1/users/{user_id}/active",
            role="attendee",
            case="attendee cannot deactivate users",
            url=f"/api/v1/users/{promoted['id']}/active",
            token=self.token("attendee1"),
            json_body={"is_active": False},
            expected=403,
            error_code="forbidden",
        )

    @staticmethod
    def _iso(value: datetime) -> str:
        return value.isoformat()

    def _event_payload(
        self,
        title: str,
        *,
        city: str = "Kigali",
        starts_in_days: int = 20,
        description: str = "An end-to-end test event with live music and food.",
        category_id: str | None = None,
        starts_at: datetime | None = None,
        ends_at: datetime | None = None,
    ) -> dict[str, Any]:
        start = starts_at or (datetime.now(UTC) + timedelta(days=starts_in_days))
        end = ends_at or (start + timedelta(hours=3))
        return {
            "category_id": category_id or self.ids["concert_category"],
            "title": title,
            "description": description,
            "venue": "E2E Convention Centre",
            "city": city,
            "starts_at": self._iso(start),
            "ends_at": self._iso(end),
        }

    # --------------------------------------------------------------- categories
    def _category_endpoints(self) -> None:
        admin_token = self.token("admin")

        created = safe_json(
            self.r.call(
                "POST",
                "/api/v1/categories",
                role="admin",
                case="create a category",
                token=admin_token,
                json_body={"name": "E2E Category"},
                expected=201,
            )
        )
        category_id = created["id"]

        self.r.call(
            "POST",
            "/api/v1/categories",
            role="admin",
            case="duplicate name",
            token=admin_token,
            json_body={"name": "e2e category"},
            expected=409,
            error_code="category_exists",
        )
        self.r.call(
            "POST",
            "/api/v1/categories",
            role="admin",
            case="blank name",
            token=admin_token,
            json_body={"name": "   "},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/categories",
            role="attendee",
            case="attendee cannot create categories",
            token=self.token("attendee1"),
            json_body={"name": "Not Allowed"},
            expected=403,
            error_code="forbidden",
        )
        self.r.call(
            "POST",
            "/api/v1/categories",
            role="public",
            case="missing token",
            json_body={"name": "Not Allowed"},
            expected=401,
            error_code="unauthorized",
        )

        self.r.call(
            "PATCH",
            "/api/v1/categories/{category_id}",
            role="admin",
            case="rename a category",
            url=f"/api/v1/categories/{category_id}",
            token=admin_token,
            json_body={"name": "E2E Category Renamed"},
        )
        self.r.call(
            "PATCH",
            "/api/v1/categories/{category_id}",
            role="admin",
            case="rename to an existing name",
            url=f"/api/v1/categories/{category_id}",
            token=admin_token,
            json_body={"name": "Concert"},
            expected=409,
            error_code="category_exists",
        )
        self.r.call(
            "PATCH",
            "/api/v1/categories/{category_id}",
            role="admin",
            case="unknown category",
            url=f"/api/v1/categories/{uuid.uuid4()}",
            token=admin_token,
            json_body={"name": "Ghost"},
            expected=404,
            error_code="category_not_found",
        )
        self.r.call(
            "PATCH",
            "/api/v1/categories/{category_id}",
            role="admin",
            case="blank name",
            url=f"/api/v1/categories/{category_id}",
            token=admin_token,
            json_body={"name": "   "},
            expected=422,
            error_code="validation_error",
        )

        self.r.call(
            "DELETE",
            "/api/v1/categories/{category_id}",
            role="admin",
            case="delete an unused category",
            url=f"/api/v1/categories/{category_id}",
            token=admin_token,
            expected=204,
        )
        self.r.call(
            "DELETE",
            "/api/v1/categories/{category_id}",
            role="admin",
            case="delete an unknown category",
            url=f"/api/v1/categories/{uuid.uuid4()}",
            token=admin_token,
            expected=404,
            error_code="category_not_found",
        )
        self.r.call(
            "DELETE",
            "/api/v1/categories/{category_id}",
            role="admin",
            case="category still used by events",
            url=f"/api/v1/categories/{self.ids['concert_category']}",
            token=admin_token,
            expected=409,
            error_code="category_in_use",
        )
        self.r.call(
            "DELETE",
            "/api/v1/categories/{category_id}",
            role="attendee",
            case="attendee cannot delete categories",
            url=f"/api/v1/categories/{self.ids['concert_category']}",
            token=self.token("attendee1"),
            expected=403,
            error_code="forbidden",
        )

    # ------------------------------------------------------------------- events
    def _event_endpoints(self) -> None:
        organizer_token = self.token("organizer2")
        now = datetime.now(UTC)

        created = safe_json(
            self.r.call(
                "POST",
                "/api/v1/events",
                role="organizer",
                case="create a draft event",
                token=organizer_token,
                json_body=self._event_payload("E2E Gala Night"),
                expected=201,
            )
        )
        self.r.require(created["status"] == "draft", "new events must start as drafts")
        self.ids["e2e_event"] = created["id"]
        self.ids["e2e_event_slug"] = created["slug"]

        draft = safe_json(
            self.r.call(
                "POST",
                "/api/v1/events",
                role="organizer",
                case="create a draft event for visibility tests",
                token=organizer_token,
                json_body=self._event_payload("E2E Draft Showcase", starts_in_days=40),
                expected=201,
            )
        )
        self.ids["e2e_draft_event"] = draft["id"]

        other = safe_json(
            self.r.call(
                "POST",
                "/api/v1/events",
                role="organizer",
                case="create a second draft event",
                token=organizer_token,
                json_body=self._event_payload("E2E Other Stage", starts_in_days=50),
                expected=201,
            )
        )
        self.ids["e2e_other_event"] = other["id"]

        started = safe_json(
            self.r.call(
                "POST",
                "/api/v1/events",
                role="organizer",
                case="create an event that already started",
                token=organizer_token,
                json_body=self._event_payload(
                    "E2E Started Showcase",
                    starts_at=now - timedelta(hours=2),
                    ends_at=now - timedelta(hours=1),
                ),
                expected=201,
            )
        )
        self.ids["e2e_started_event"] = started["id"]

        self.r.call(
            "POST",
            "/api/v1/events",
            role="organizer",
            case="unknown category",
            token=organizer_token,
            json_body=self._event_payload("Ghost Event", category_id=str(uuid.uuid4())),
            expected=404,
            error_code="category_not_found",
        )
        self.r.call(
            "POST",
            "/api/v1/events",
            role="attendee",
            case="attendee cannot create events",
            token=self.token("attendee1"),
            json_body=self._event_payload("Not Allowed"),
            expected=403,
            error_code="forbidden",
        )
        self.r.call(
            "POST",
            "/api/v1/events",
            role="organizer",
            case="ends_at before starts_at",
            token=organizer_token,
            json_body=self._event_payload(
                "Bad Range",
                starts_at=now + timedelta(days=10),
                ends_at=now + timedelta(days=9),
            ),
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/events",
            role="organizer",
            case="blank title",
            token=organizer_token,
            json_body=self._event_payload("   "),
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/events",
            role="public",
            case="missing token",
            json_body=self._event_payload("Not Allowed"),
            expected=401,
            error_code="unauthorized",
        )

        self.r.call(
            "GET",
            "/api/v1/events/{identifier}",
            role="public",
            case="draft event is hidden from the public",
            url=f"/api/v1/events/{self.ids['e2e_draft_event']}",
            expected=404,
            error_code="event_not_found",
        )
        self.r.call(
            "GET",
            "/api/v1/events/{identifier}",
            role="organizer",
            case="owner can read a draft by id",
            url=f"/api/v1/events/{self.ids['e2e_draft_event']}",
            token=organizer_token,
        )
        self.r.call(
            "GET",
            "/api/v1/events/{identifier}",
            role="organizer",
            case="owner can read a draft by slug",
            url=f"/api/v1/events/{draft['slug']}",
            token=organizer_token,
        )
        self.r.call(
            "GET",
            "/api/v1/events/{identifier}",
            role="public",
            case="unknown event slug",
            url="/api/v1/events/no-such-event",
            expected=404,
            error_code="event_not_found",
        )

        updated = safe_json(
            self.r.call(
                "PATCH",
                "/api/v1/events/{event_id}",
                role="organizer",
                case="update an owned draft",
                url=f"/api/v1/events/{self.ids['e2e_event']}",
                token=organizer_token,
                json_body={"title": "E2E Gala Night Updated", "city": "Kigali"},
            )
        )
        self.ids["e2e_event_slug"] = updated["slug"]
        self.r.call(
            "PATCH",
            "/api/v1/events/{event_id}",
            role="organizer",
            case="another organizer cannot update it",
            url=f"/api/v1/events/{self.ids['e2e_event']}",
            token=self.token("organizer"),
            json_body={"city": "Huye"},
            expected=403,
            error_code="not_event_owner",
        )
        self.r.call(
            "PATCH",
            "/api/v1/events/{event_id}",
            role="organizer",
            case="unknown event",
            url=f"/api/v1/events/{uuid.uuid4()}",
            token=organizer_token,
            json_body={"city": "Huye"},
            expected=404,
            error_code="event_not_found",
        )
        self.r.call(
            "PATCH",
            "/api/v1/events/{event_id}",
            role="organizer",
            case="blank title",
            url=f"/api/v1/events/{self.ids['e2e_event']}",
            token=organizer_token,
            json_body={"title": "   "},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "PATCH",
            "/api/v1/events/{event_id}",
            role="organizer",
            case="starts_at after ends_at",
            url=f"/api/v1/events/{self.ids['e2e_event']}",
            token=organizer_token,
            json_body={"starts_at": self._iso(now + timedelta(days=60))},
            expected=422,
            error_code="invalid_time_range",
        )
        self.r.call(
            "PATCH",
            "/api/v1/events/{event_id}",
            role="organizer",
            case="completed events are read-only",
            url=f"/api/v1/events/{self.ids['completed_event']}",
            token=organizer_token,
            json_body={"city": "Huye"},
            expected=409,
            error_code="event_not_editable",
        )

        self.r.call(
            "GET",
            "/api/v1/events",
            role="public",
            case="filter by city",
            params={"city": "Kigali"},
        )
        self.r.call(
            "GET",
            "/api/v1/events",
            role="public",
            case="filter by category slug",
            params={"category": "concert"},
        )
        self.r.call(
            "GET",
            "/api/v1/events",
            role="public",
            case="filter by category id",
            params={"category_id": self.ids["concert_category"]},
        )
        self.r.call(
            "GET",
            "/api/v1/events",
            role="public",
            case="filter by date range",
            params={
                "date_from": self._iso(now + timedelta(days=1)),
                "date_to": self._iso(now + timedelta(days=90)),
            },
        )
        self.r.call(
            "GET",
            "/api/v1/events",
            role="public",
            case="invalid page number",
            params={"page": 0},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "GET",
            "/api/v1/events",
            role="public",
            case="page size above the maximum",
            params={"page_size": 101},
            expected=422,
            error_code="validation_error",
        )

        self.r.call(
            "GET",
            "/api/v1/events/mine",
            role="organizer",
            case="list own events",
            token=organizer_token,
            params={"page_size": 100},
        )
        self.r.call(
            "GET",
            "/api/v1/events/mine",
            role="attendee",
            case="attendee cannot list organizer events",
            token=self.token("attendee1"),
            expected=403,
            error_code="forbidden",
        )

        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/publish",
            role="organizer",
            case="publish a draft",
            url=f"/api/v1/events/{self.ids['e2e_event']}/publish",
            token=organizer_token,
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/publish",
            role="organizer",
            case="publish twice",
            url=f"/api/v1/events/{self.ids['e2e_event']}/publish",
            token=organizer_token,
            expected=409,
            error_code="event_already_published",
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/publish",
            role="organizer",
            case="another organizer cannot publish",
            url=f"/api/v1/events/{self.ids['e2e_event']}/publish",
            token=self.token("organizer"),
            expected=403,
            error_code="not_event_owner",
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/publish",
            role="organizer",
            case="unknown event",
            url=f"/api/v1/events/{uuid.uuid4()}/publish",
            token=organizer_token,
            expected=404,
            error_code="event_not_found",
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/publish",
            role="organizer",
            case="completed events cannot be published",
            url=f"/api/v1/events/{self.ids['completed_event']}/publish",
            token=organizer_token,
            expected=409,
            error_code="event_not_publishable",
        )
        self.r.call(
            "GET",
            "/api/v1/events/{identifier}",
            role="public",
            case="published event is visible by slug",
            url=f"/api/v1/events/{self.ids['e2e_event_slug']}",
        )

        listing = safe_json(
            self.r.call(
                "GET",
                "/api/v1/events",
                role="public",
                case="search by text",
                params={"search": "E2E Gala"},
            )
        )
        self.r.require(
            any("E2E Gala" in event["title"] for event in listing["items"]),
            "search did not find the published event",
        )
        self.r.call(
            "GET",
            "/api/v1/events",
            role="public",
            case="search with no matches",
            params={"search": "nothing-matches-this"},
        )

    # ------------------------------------------------------------- ticket types
    def _ticket_type_endpoints(self) -> None:
        organizer_token = self.token("organizer2")
        now = datetime.now(UTC)
        event_id = self.ids["e2e_event"]

        def payload(
            name: str,
            price: str = "5000.00",
            quantity_total: int = 20,
            max_per_booking: int = 2,
            start: datetime | None = None,
            end: datetime | None = None,
        ) -> dict[str, Any]:
            start_at = start or (now - timedelta(days=1))
            end_at = end or (now + timedelta(days=30))
            return {
                "name": name,
                "price": price,
                "currency": "RWF",
                "quantity_total": quantity_total,
                "max_per_booking": max_per_booking,
                "sales_start_at": self._iso(start_at),
                "sales_end_at": self._iso(end_at),
            }

        general = safe_json(
            self.r.call(
                "POST",
                "/api/v1/events/{event_id}/ticket-types",
                role="organizer",
                case="create a regular ticket type",
                url=f"/api/v1/events/{event_id}/ticket-types",
                token=organizer_token,
                json_body=payload("General"),
                expected=201,
            )
        )
        self.ids["general_ticket_type"] = general["id"]

        last_seat = safe_json(
            self.r.call(
                "POST",
                "/api/v1/events/{event_id}/ticket-types",
                role="organizer",
                case="create the last available seat",
                url=f"/api/v1/events/{event_id}/ticket-types",
                token=organizer_token,
                json_body=payload(
                    "Last Seat", price="9000.00", quantity_total=1, max_per_booking=1
                ),
                expected=201,
            )
        )
        self.ids["last_seat_ticket_type"] = last_seat["id"]

        closed = safe_json(
            self.r.call(
                "POST",
                "/api/v1/events/{event_id}/ticket-types",
                role="organizer",
                case="create a ticket type with closed sales",
                url=f"/api/v1/events/{event_id}/ticket-types",
                token=organizer_token,
                json_body=payload(
                    "Closed Sales",
                    start=now - timedelta(days=10),
                    end=now - timedelta(days=9),
                ),
                expected=201,
            )
        )
        self.ids["closed_ticket_type"] = closed["id"]

        delete_flat = safe_json(
            self.r.call(
                "POST",
                "/api/v1/events/{event_id}/ticket-types",
                role="organizer",
                case="create a ticket type to delete",
                url=f"/api/v1/events/{event_id}/ticket-types",
                token=organizer_token,
                json_body=payload("Delete Flat", price="1000.00", quantity_total=5),
                expected=201,
            )
        )
        delete_nested = safe_json(
            self.r.call(
                "POST",
                "/api/v1/events/{event_id}/ticket-types",
                role="organizer",
                case="create another ticket type to delete",
                url=f"/api/v1/events/{event_id}/ticket-types",
                token=organizer_token,
                json_body=payload("Delete Nested", price="1000.00", quantity_total=5),
                expected=201,
            )
        )

        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/ticket-types",
            role="organizer",
            case="duplicate ticket type name",
            url=f"/api/v1/events/{event_id}/ticket-types",
            token=organizer_token,
            json_body=payload("general"),
            expected=409,
            error_code="ticket_type_exists",
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/ticket-types",
            role="organizer",
            case="blank ticket type name",
            url=f"/api/v1/events/{event_id}/ticket-types",
            token=organizer_token,
            json_body=payload("   "),
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/ticket-types",
            role="organizer",
            case="sales window ends before it starts",
            url=f"/api/v1/events/{event_id}/ticket-types",
            token=organizer_token,
            json_body=payload(
                "Bad Window",
                start=now + timedelta(days=2),
                end=now + timedelta(days=1),
            ),
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/ticket-types",
            role="organizer",
            case="another organizer cannot add ticket types",
            url=f"/api/v1/events/{event_id}/ticket-types",
            token=self.token("organizer"),
            json_body=payload("Not Allowed"),
            expected=403,
            error_code="not_event_owner",
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/ticket-types",
            role="organizer",
            case="unknown event",
            url=f"/api/v1/events/{uuid.uuid4()}/ticket-types",
            token=organizer_token,
            json_body=payload("Orphan"),
            expected=404,
            error_code="event_not_found",
        )

        listed = safe_list(
            self.r.call(
                "GET",
                "/api/v1/events/{event_id}/ticket-types",
                role="public",
                case="list ticket types",
                url=f"/api/v1/events/{event_id}/ticket-types",
            )
        )
        self.r.require(len(listed) >= 5, "expected all created ticket types to be listed")

        self.r.call(
            "GET",
            "/api/v1/events/{event_id}/ticket-types",
            role="public",
            case="draft ticket types are hidden from the public",
            url=f"/api/v1/events/{self.ids['e2e_draft_event']}/ticket-types",
            expected=404,
            error_code="event_not_found",
        )
        self.r.call(
            "GET",
            "/api/v1/events/{event_id}/ticket-types",
            role="organizer",
            case="owner can list draft ticket types",
            url=f"/api/v1/events/{self.ids['e2e_draft_event']}/ticket-types",
            token=organizer_token,
        )

        self.r.call(
            "PATCH",
            "/api/v1/ticket-types/{ticket_type_id}",
            role="organizer",
            case="rename a ticket type directly",
            url=f"/api/v1/ticket-types/{delete_flat['id']}",
            token=organizer_token,
            json_body={"name": "Delete Flat Renamed"},
        )
        self.r.call(
            "PATCH",
            "/api/v1/events/{event_id}/ticket-types/{ticket_type_id}",
            role="organizer",
            case="update a nested ticket type",
            url=f"/api/v1/events/{event_id}/ticket-types/{general['id']}",
            token=organizer_token,
            json_body={"name": "General Admission", "price": "5500.00"},
        )
        self.r.call(
            "PATCH",
            "/api/v1/events/{event_id}/ticket-types/{ticket_type_id}",
            role="organizer",
            case="ticket type does not belong to the event",
            url=f"/api/v1/events/{self.ids['e2e_other_event']}/ticket-types/{general['id']}",
            token=organizer_token,
            json_body={"price": "6000.00"},
            expected=404,
            error_code="ticket_type_not_found",
        )
        self.r.call(
            "PATCH",
            "/api/v1/events/{event_id}/ticket-types/{ticket_type_id}",
            role="organizer",
            case="invalid sales window on update",
            url=f"/api/v1/events/{event_id}/ticket-types/{general['id']}",
            token=organizer_token,
            json_body={"sales_end_at": self._iso(now - timedelta(days=2))},
            expected=422,
            error_code="invalid_sales_window",
        )
        self.r.call(
            "PATCH",
            "/api/v1/ticket-types/{ticket_type_id}",
            role="organizer",
            case="unknown ticket type",
            url=f"/api/v1/ticket-types/{uuid.uuid4()}",
            token=organizer_token,
            json_body={"price": "6000.00"},
            expected=404,
            error_code="ticket_type_not_found",
        )
        self.r.call(
            "DELETE",
            "/api/v1/events/{event_id}/ticket-types/{ticket_type_id}",
            role="organizer",
            case="delete a nested ticket type",
            url=f"/api/v1/events/{event_id}/ticket-types/{delete_nested['id']}",
            token=organizer_token,
            expected=204,
        )
        self.r.call(
            "DELETE",
            "/api/v1/ticket-types/{ticket_type_id}",
            role="organizer",
            case="delete a ticket type directly",
            url=f"/api/v1/ticket-types/{delete_flat['id']}",
            token=organizer_token,
            expected=204,
        )
        self.r.call(
            "DELETE",
            "/api/v1/ticket-types/{ticket_type_id}",
            role="organizer",
            case="delete an unknown ticket type",
            url=f"/api/v1/ticket-types/{uuid.uuid4()}",
            token=organizer_token,
            expected=404,
            error_code="ticket_type_not_found",
        )

        for key in ("draft", "other", "started"):
            event_key = "e2e_draft_event" if key == "draft" else f"e2e_{key}_event"
            created_ticket_type = safe_json(
                self.r.call(
                    "POST",
                    "/api/v1/events/{event_id}/ticket-types",
                    role="organizer",
                    case=f"create a ticket type for the {key} event",
                    url=f"/api/v1/events/{self.ids[event_key]}/ticket-types",
                    token=organizer_token,
                    json_body=payload(f"{key.title()} Entry", price="3000.00", quantity_total=10),
                    expected=201,
                )
            )
            self.ids[f"{key}_ticket_type"] = created_ticket_type["id"]

        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/publish",
            role="organizer",
            case="publish the already-started event",
            url=f"/api/v1/events/{self.ids['e2e_started_event']}/publish",
            token=organizer_token,
        )

    # ------------------------------------------------- bookings and payments
    def _booking_payment_ticket_endpoints(self) -> None:
        attendee1 = self.token("attendee1")
        attendee2 = self.token("attendee2")
        attendee3 = self.token("attendee3")
        attendee4 = self.token("attendee4")
        attendee5 = self.token("attendee5")
        organizer = self.token("organizer")
        organizer_token = self.token("organizer2")
        admin_token = self.token("admin")
        event_id = self.ids["e2e_event"]
        general_id = self.ids["general_ticket_type"]
        last_seat_id = self.ids["last_seat_ticket_type"]

        def booking_body(ticket_type_id: str, quantity: int = 1) -> dict[str, Any]:
            return {
                "event_id": event_id,
                "items": [{"ticket_type_id": ticket_type_id, "quantity": quantity}],
            }

        def pay(
            *,
            token: str,
            booking_id: str,
            key: str | None,
            case: str,
            expected: int = 200,
            error_code: str | None = None,
            role: str = "attendee",
        ) -> httpx.Response:
            headers = {} if key is None else {"Idempotency-Key": key}
            return self.r.call(
                "POST",
                "/api/v1/bookings/{booking_id}/pay",
                url=f"/api/v1/bookings/{booking_id}/pay",
                role=role,
                case=case,
                token=token,
                headers=headers,
                expected=expected,
                error_code=error_code,
            )

        booking = safe_json(
            self.r.call(
                "POST",
                "/api/v1/bookings",
                role="attendee",
                case="book two tickets",
                token=attendee1,
                json_body=booking_body(general_id, 2),
                expected=201,
            )
        )
        booking_id = booking["id"]
        self.r.require(booking["status"] == "pending", "paid bookings must start pending")
        self.r.require(booking["expires_at"] is not None, "a hold must have an expiry")
        self.r.require(booking["total_amount"] == "11000.00", "booking total is incorrect")

        self.r.call(
            "GET",
            "/api/v1/bookings",
            role="attendee",
            case="list own bookings",
            token=attendee1,
            params={"page_size": 100},
        )
        self.r.call(
            "GET",
            "/api/v1/bookings",
            role="attendee",
            case="filter by status",
            token=attendee1,
            params={"status": "pending"},
        )
        self.r.call(
            "GET",
            "/api/v1/bookings/{booking_id}",
            role="attendee",
            case="get own booking",
            url=f"/api/v1/bookings/{booking_id}",
            token=attendee1,
        )
        self.r.call(
            "GET",
            "/api/v1/bookings/{booking_id}",
            role="admin",
            case="admin can read any booking",
            url=f"/api/v1/bookings/{booking_id}",
            token=admin_token,
        )
        self.r.call(
            "GET",
            "/api/v1/bookings/{booking_id}",
            role="attendee",
            case="another attendee cannot read it",
            url=f"/api/v1/bookings/{booking_id}",
            token=attendee2,
            expected=404,
            error_code="booking_not_found",
        )
        self.r.call(
            "GET",
            "/api/v1/bookings/{booking_id}",
            role="attendee",
            case="unknown booking",
            url=f"/api/v1/bookings/{uuid.uuid4()}",
            token=attendee1,
            expected=404,
            error_code="booking_not_found",
        )
        self.r.call(
            "GET",
            "/api/v1/bookings/{booking_id}",
            role="public",
            case="missing token",
            url=f"/api/v1/bookings/{booking_id}",
            expected=401,
            error_code="unauthorized",
        )

        pay(
            token=attendee1,
            booking_id=booking_id,
            key=None,
            case="missing Idempotency-Key",
            expected=422,
            error_code="validation_error",
        )
        payment = safe_json(
            pay(token=attendee1, booking_id=booking_id, key="e2e-pay-key-1", case="pay a booking")
        )
        payment_id = payment["id"]
        self.r.require(payment["status"] == "succeeded", "payment did not succeed")
        repeat = safe_json(
            pay(
                token=attendee1,
                booking_id=booking_id,
                key="e2e-pay-key-1",
                case="same key returns the same payment",
            )
        )
        self.r.require(repeat["id"] == payment_id, "duplicate key created a second payment")

        second = safe_json(
            self.r.call(
                "POST",
                "/api/v1/bookings",
                role="attendee",
                case="book a second hold",
                token=attendee1,
                json_body=booking_body(general_id, 1),
                expected=201,
            )
        )
        second_id = second["id"]
        pay(
            token=attendee1,
            booking_id=second_id,
            key="e2e-pay-key-1",
            case="reuse a key for another booking",
            expected=409,
            error_code="idempotency_key_reused",
        )
        pay(
            token=attendee1,
            booking_id=second_id,
            key="",
            case="blank Idempotency-Key",
            expected=422,
            error_code="validation_error",
        )
        pay(
            token=attendee1,
            booking_id=second_id,
            key="k" * 129,
            case="Idempotency-Key over 128 characters",
            expected=422,
            error_code="validation_error",
        )
        pay(
            token=attendee2,
            booking_id=second_id,
            key="e2e-pay-key-3",
            case="another attendee cannot pay it",
            expected=404,
            error_code="booking_not_found",
        )
        pay(
            token=attendee1,
            booking_id=booking_id,
            key="e2e-pay-key-4",
            case="already confirmed",
            expected=409,
            error_code="booking_already_confirmed",
        )

        self.r.call(
            "GET",
            "/api/v1/payments/{payment_id}",
            role="attendee",
            case="get own payment",
            url=f"/api/v1/payments/{payment_id}",
            token=attendee1,
        )
        self.r.call(
            "GET",
            "/api/v1/payments/{payment_id}",
            role="admin",
            case="admin can read any payment",
            url=f"/api/v1/payments/{payment_id}",
            token=admin_token,
        )
        self.r.call(
            "GET",
            "/api/v1/payments/{payment_id}",
            role="attendee",
            case="another attendee cannot read it",
            url=f"/api/v1/payments/{payment_id}",
            token=attendee2,
            expected=404,
            error_code="payment_not_found",
        )
        self.r.call(
            "GET",
            "/api/v1/payments/{payment_id}",
            role="attendee",
            case="unknown payment",
            url=f"/api/v1/payments/{uuid.uuid4()}",
            token=attendee1,
            expected=404,
            error_code="payment_not_found",
        )
        self.r.call(
            "GET",
            "/api/v1/payments/{payment_id}",
            role="public",
            case="missing token",
            url=f"/api/v1/payments/{payment_id}",
            expected=401,
            error_code="unauthorized",
        )

        tickets = safe_json(
            self.r.call(
                "GET",
                "/api/v1/tickets",
                role="attendee",
                case="list own tickets",
                token=attendee1,
                params={"page_size": 100},
            )
        )
        ticket = tickets["items"][0]
        ticket_id = ticket["id"]
        self.r.call(
            "GET",
            "/api/v1/tickets",
            role="attendee",
            case="filter tickets by event",
            token=attendee1,
            params={"event_id": event_id},
        )
        self.r.call(
            "GET",
            "/api/v1/tickets",
            role="attendee",
            case="filter tickets by status",
            token=attendee1,
            params={"status": "valid", "event_id": event_id},
        )
        self.r.call(
            "GET",
            "/api/v1/tickets/{ticket_id}",
            role="attendee",
            case="get own ticket",
            url=f"/api/v1/tickets/{ticket_id}",
            token=attendee1,
        )
        self.r.call(
            "GET",
            "/api/v1/tickets/{ticket_id}",
            role="attendee",
            case="another attendee cannot read it",
            url=f"/api/v1/tickets/{ticket_id}",
            token=attendee2,
            expected=404,
            error_code="ticket_not_found",
        )
        self.r.call(
            "GET",
            "/api/v1/tickets/{ticket_id}",
            role="attendee",
            case="unknown ticket",
            url=f"/api/v1/tickets/{uuid.uuid4()}",
            token=attendee1,
            expected=404,
            error_code="ticket_not_found",
        )
        self.r.call(
            "GET",
            "/api/v1/tickets/{ticket_id}",
            role="public",
            case="missing token",
            url=f"/api/v1/tickets/{ticket_id}",
            expected=401,
            error_code="unauthorized",
        )

        self.r.call(
            "POST",
            "/api/v1/tickets/check-in",
            role="organizer",
            case="another event's organizer cannot check in",
            token=organizer,
            json_body={"code": ticket["code"]},
            expected=403,
            error_code="not_event_owner",
        )
        self.r.call(
            "POST",
            "/api/v1/tickets/check-in",
            role="attendee",
            case="attendee cannot check in",
            token=attendee1,
            json_body={"code": ticket["code"]},
            expected=403,
            error_code="forbidden",
        )
        self.r.call(
            "POST",
            "/api/v1/tickets/check-in",
            role="organizer",
            case="unknown ticket code",
            token=organizer_token,
            json_body={"code": "does-not-exist"},
            expected=404,
            error_code="ticket_not_found",
        )
        self.r.call(
            "POST",
            "/api/v1/tickets/check-in",
            role="organizer",
            case="code too short",
            token=organizer_token,
            json_body={"code": "short"},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/tickets/check-in",
            role="organizer",
            case="event organizer checks in a ticket",
            token=organizer_token,
            json_body={"code": ticket["code"]},
        )
        self.r.call(
            "POST",
            "/api/v1/tickets/check-in",
            role="admin",
            case="double check-in",
            token=admin_token,
            json_body={"code": ticket["code"]},
            expected=409,
            error_code="ticket_already_used",
        )

        self.r.call(
            "POST",
            "/api/v1/bookings/{booking_id}/cancel",
            role="attendee",
            case="cancel an unpaid hold",
            url=f"/api/v1/bookings/{second_id}/cancel",
            token=attendee1,
        )
        self.r.call(
            "POST",
            "/api/v1/bookings/{booking_id}/cancel",
            role="attendee",
            case="cancel twice",
            url=f"/api/v1/bookings/{second_id}/cancel",
            token=attendee1,
            expected=409,
            error_code="booking_already_cancelled",
        )
        pay(
            token=attendee1,
            booking_id=second_id,
            key="e2e-pay-key-5",
            case="cannot pay a cancelled booking",
            expected=409,
            error_code="booking_cancelled",
        )

        refund_booking = safe_json(
            self.r.call(
                "POST",
                "/api/v1/bookings",
                role="attendee",
                case="book a ticket to refund",
                token=attendee3,
                json_body=booking_body(general_id, 1),
                expected=201,
            )
        )
        refund_id = refund_booking["id"]
        refund_payment = safe_json(
            pay(
                token=attendee3,
                booking_id=refund_id,
                key="e2e-pay-key-6",
                case="pay the refundable booking",
            )
        )
        self.r.call(
            "POST",
            "/api/v1/bookings/{booking_id}/cancel",
            role="attendee",
            case="cancel a paid booking",
            url=f"/api/v1/bookings/{refund_id}/cancel",
            token=attendee3,
        )
        refunded = safe_json(
            self.r.call(
                "GET",
                "/api/v1/payments/{payment_id}",
                role="attendee",
                case="payment is refunded",
                url=f"/api/v1/payments/{refund_payment['id']}",
                token=attendee3,
            )
        )
        self.r.require(refunded["status"] == "refunded", "payment was not refunded")

        cancelled_tickets = safe_json(
            self.r.call(
                "GET",
                "/api/v1/tickets",
                role="attendee",
                case="tickets are cancelled with the booking",
                token=attendee3,
                params={"event_id": event_id, "status": "cancelled", "page_size": 100},
            )
        )
        self.r.require(
            bool(cancelled_tickets["items"]), "cancelled booking still has valid tickets"
        )
        self.r.call(
            "POST",
            "/api/v1/tickets/check-in",
            role="organizer",
            case="cancelled tickets cannot be checked in",
            token=organizer_token,
            json_body={"code": cancelled_tickets["items"][0]["code"]},
            expected=409,
            error_code="ticket_cancelled",
        )

        expired_booking = safe_json(
            self.r.call(
                "POST",
                "/api/v1/bookings",
                role="attendee",
                case="book a ticket that will expire",
                token=attendee4,
                json_body=booking_body(general_id, 1),
                expected=201,
            )
        )
        expired_id = expired_booking["id"]
        with self.db_engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE bookings SET expires_at = now() - interval '5 minutes' "
                    "WHERE id = CAST(:id AS uuid)"
                ),
                {"id": expired_id},
            )
        pay(
            token=attendee4,
            booking_id=expired_id,
            key="e2e-pay-key-7",
            case="cannot pay an expired booking",
            expected=409,
            error_code="booking_expired",
        )
        expired = safe_json(
            self.r.call(
                "GET",
                "/api/v1/bookings/{booking_id}",
                role="attendee",
                case="expired booking is marked expired",
                url=f"/api/v1/bookings/{expired_id}",
                token=attendee4,
            )
        )
        self.r.require(expired["status"] == "expired", "stale booking was not expired")
        self.r.call(
            "POST",
            "/api/v1/bookings/{booking_id}/cancel",
            role="attendee",
            case="cannot cancel an expired booking",
            url=f"/api/v1/bookings/{expired_id}/cancel",
            token=attendee4,
            expected=409,
            error_code="booking_expired",
        )

        self.r.call(
            "POST",
            "/api/v1/bookings",
            role="attendee",
            case="exceeds max per booking",
            token=attendee4,
            json_body=booking_body(general_id, 3),
            expected=409,
            error_code="max_per_booking_exceeded",
        )
        self.r.call(
            "POST",
            "/api/v1/bookings",
            role="attendee",
            case="sales window is closed",
            token=attendee4,
            json_body=booking_body(self.ids["closed_ticket_type"], 1),
            expected=409,
            error_code="sales_window_closed",
        )

        barrier = threading.Barrier(2)

        def attempt(token: str) -> httpx.Response:
            with httpx.Client(base_url=API, timeout=30.0) as client:
                barrier.wait(timeout=10)
                return client.post(
                    "/api/v1/bookings",
                    headers={"Authorization": f"Bearer {token}"},
                    json=booking_body(last_seat_id, 1),
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(attempt, token) for token in (attendee4, attendee5)]
            race = [future.result() for future in futures]
        race_statuses = sorted(response.status_code for response in race)
        self.r.add_external_case(
            method="POST",
            path="/api/v1/bookings",
            role="attendee",
            case="two concurrent bookings for the last ticket",
            expected=201,
            actual=race_statuses[0],
            ok=race_statuses == [201, 409],
            detail=f"statuses: {race_statuses}",
        )

        remaining = safe_list(
            self.r.call(
                "GET",
                "/api/v1/events/{event_id}/ticket-types",
                role="public",
                case="last seat is now reserved",
                url=f"/api/v1/events/{event_id}/ticket-types",
            )
        )
        last_seat = next(item for item in remaining if item["id"] == last_seat_id)
        self.r.require(
            last_seat["available_quantity"] == 0,
            "the last seat was not reserved exactly once",
        )
        self.r.call(
            "POST",
            "/api/v1/bookings",
            role="attendee",
            case="insufficient tickets",
            token=attendee1,
            json_body=booking_body(last_seat_id, 1),
            expected=409,
            error_code="insufficient_tickets",
        )

        self.r.call(
            "POST",
            "/api/v1/bookings",
            role="attendee",
            case="unknown event",
            token=attendee1,
            json_body={
                "event_id": str(uuid.uuid4()),
                "items": [{"ticket_type_id": general_id, "quantity": 1}],
            },
            expected=404,
            error_code="event_not_found",
        )
        self.r.call(
            "POST",
            "/api/v1/bookings",
            role="attendee",
            case="unknown ticket type",
            token=attendee1,
            json_body=booking_body(str(uuid.uuid4()), 1),
            expected=404,
            error_code="ticket_type_not_found",
        )
        self.r.call(
            "POST",
            "/api/v1/bookings",
            role="attendee",
            case="ticket type from another event",
            token=attendee1,
            json_body=booking_body(self.ids["jazz_ticket_type"], 1),
            expected=422,
            error_code="invalid_ticket_type",
        )
        self.r.call(
            "POST",
            "/api/v1/bookings",
            role="attendee",
            case="duplicate ticket types in one booking",
            token=attendee1,
            json_body={
                "event_id": event_id,
                "items": [
                    {"ticket_type_id": general_id, "quantity": 1},
                    {"ticket_type_id": general_id, "quantity": 1},
                ],
            },
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/bookings",
            role="attendee",
            case="zero quantity",
            token=attendee1,
            json_body=booking_body(general_id, 0),
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/bookings",
            role="attendee",
            case="draft event is not bookable",
            token=attendee1,
            json_body={
                "event_id": self.ids["e2e_draft_event"],
                "items": [{"ticket_type_id": self.ids["draft_ticket_type"], "quantity": 1}],
            },
            expected=409,
            error_code="event_not_bookable",
        )
        self.r.call(
            "POST",
            "/api/v1/bookings",
            role="attendee",
            case="event has already started",
            token=attendee1,
            json_body={
                "event_id": self.ids["e2e_started_event"],
                "items": [{"ticket_type_id": self.ids["started_ticket_type"], "quantity": 1}],
            },
            expected=409,
            error_code="event_started",
        )
        self.r.call(
            "POST",
            "/api/v1/bookings/{booking_id}/cancel",
            role="attendee",
            case="cancellation closes when the event starts",
            url=f"/api/v1/bookings/{self.ids['completed_booking']}/cancel",
            token=attendee3,
            expected=409,
            error_code="cancellation_closed",
        )

        self.r.call(
            "PATCH",
            "/api/v1/ticket-types/{ticket_type_id}",
            role="organizer",
            case="quantity_total cannot drop below sold",
            url=f"/api/v1/ticket-types/{general_id}",
            token=organizer_token,
            json_body={"quantity_total": 1},
            expected=409,
            error_code="quantity_below_sold",
        )
        self.r.call(
            "DELETE",
            "/api/v1/ticket-types/{ticket_type_id}",
            role="organizer",
            case="cannot delete a ticket type with sales",
            url=f"/api/v1/ticket-types/{general_id}",
            token=organizer_token,
            expected=409,
            error_code="ticket_type_in_use",
        )

    # ------------------------------------------------------ sales and cancelling
    def _sales_and_cancellation_endpoints(self) -> None:
        organizer_token = self.token("organizer2")
        attendee2 = self.token("attendee2")
        now = datetime.now(UTC)
        event_id = self.ids["e2e_event"]

        sales = safe_json(
            self.r.call(
                "GET",
                "/api/v1/events/{event_id}/sales",
                role="organizer",
                case="event sales summary",
                url=f"/api/v1/events/{event_id}/sales",
                token=organizer_token,
            )
        )
        self.r.require(sales["event_id"] == event_id, "sales summary returned another event")
        self.r.call(
            "GET",
            "/api/v1/events/{event_id}/sales",
            role="admin",
            case="admin can read sales",
            url=f"/api/v1/events/{event_id}/sales",
            token=self.token("admin"),
        )
        self.r.call(
            "GET",
            "/api/v1/events/{event_id}/sales",
            role="organizer",
            case="another organizer cannot read sales",
            url=f"/api/v1/events/{event_id}/sales",
            token=self.token("organizer"),
            expected=403,
            error_code="not_event_owner",
        )
        self.r.call(
            "GET",
            "/api/v1/events/{event_id}/sales",
            role="attendee",
            case="attendee cannot read sales",
            url=f"/api/v1/events/{event_id}/sales",
            token=self.token("attendee1"),
            expected=403,
            error_code="forbidden",
        )
        self.r.call(
            "GET",
            "/api/v1/events/{event_id}/sales",
            role="organizer",
            case="unknown event",
            url=f"/api/v1/events/{uuid.uuid4()}/sales",
            token=organizer_token,
            expected=404,
            error_code="event_not_found",
        )
        self.r.call(
            "GET",
            "/api/v1/events/{event_id}/sales",
            role="public",
            case="missing token",
            url=f"/api/v1/events/{event_id}/sales",
            expected=401,
            error_code="unauthorized",
        )

        cancel_event = safe_json(
            self.r.call(
                "POST",
                "/api/v1/events",
                role="organizer",
                case="create an event for cancellation",
                token=organizer_token,
                json_body=self._event_payload("E2E Cancellation Concert", starts_in_days=12),
                expected=201,
            )
        )
        cancel_event_id = cancel_event["id"]
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/publish",
            role="organizer",
            case="publish the cancellation event",
            url=f"/api/v1/events/{cancel_event_id}/publish",
            token=organizer_token,
        )
        cancel_ticket = safe_json(
            self.r.call(
                "POST",
                "/api/v1/events/{event_id}/ticket-types",
                role="organizer",
                case="add a ticket type to the cancellation event",
                url=f"/api/v1/events/{cancel_event_id}/ticket-types",
                token=organizer_token,
                json_body={
                    "name": "Entry",
                    "price": "2000.00",
                    "currency": "RWF",
                    "quantity_total": 5,
                    "max_per_booking": 2,
                    "sales_start_at": self._iso(now - timedelta(days=1)),
                    "sales_end_at": self._iso(now + timedelta(days=20)),
                },
                expected=201,
            )
        )
        paid_booking = safe_json(
            self.r.call(
                "POST",
                "/api/v1/bookings",
                role="attendee",
                case="book a ticket on the cancellation event",
                token=attendee2,
                json_body={
                    "event_id": cancel_event_id,
                    "items": [{"ticket_type_id": cancel_ticket["id"], "quantity": 1}],
                },
                expected=201,
            )
        )
        paid_booking_id = paid_booking["id"]
        paid_payment = safe_json(
            self.r.call(
                "POST",
                "/api/v1/bookings/{booking_id}/pay",
                role="attendee",
                case="pay the cancellation event ticket",
                url=f"/api/v1/bookings/{paid_booking_id}/pay",
                token=attendee2,
                headers={"Idempotency-Key": "e2e-pay-key-8"},
            )
        )

        cancelled = safe_json(
            self.r.call(
                "POST",
                "/api/v1/events/{event_id}/cancel",
                role="organizer",
                case="cancel an event",
                url=f"/api/v1/events/{cancel_event_id}/cancel",
                token=organizer_token,
            )
        )
        self.r.require(cancelled["status"] == "cancelled", "event was not cancelled")
        paid_after = safe_json(
            self.r.call(
                "GET",
                "/api/v1/bookings/{booking_id}",
                role="attendee",
                case="event cancellation cancels bookings",
                url=f"/api/v1/bookings/{paid_booking_id}",
                token=attendee2,
            )
        )
        self.r.require(
            paid_after["status"] == "cancelled", "booking was not cancelled with the event"
        )
        refunded = safe_json(
            self.r.call(
                "GET",
                "/api/v1/payments/{payment_id}",
                role="attendee",
                case="event cancellation refunds payments",
                url=f"/api/v1/payments/{paid_payment['id']}",
                token=attendee2,
            )
        )
        self.r.require(refunded["status"] == "refunded", "payment was not refunded")
        cancelled_tickets = safe_json(
            self.r.call(
                "GET",
                "/api/v1/tickets",
                role="attendee",
                case="event cancellation cancels tickets",
                token=attendee2,
                params={"event_id": cancel_event_id},
            )
        )
        self.r.require(
            bool(cancelled_tickets["items"])
            and all(item["status"] == "cancelled" for item in cancelled_tickets["items"]),
            "tickets were not cancelled",
        )
        sales_after = safe_json(
            self.r.call(
                "GET",
                "/api/v1/events/{event_id}/sales",
                role="organizer",
                case="refund is visible in sales",
                url=f"/api/v1/events/{cancel_event_id}/sales",
                token=organizer_token,
            )
        )
        self.r.require(
            Decimal(sales_after["refunded_revenue"]) == Decimal("2000.00"),
            "refunded revenue is wrong",
        )

        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/cancel",
            role="organizer",
            case="cancel twice",
            url=f"/api/v1/events/{cancel_event_id}/cancel",
            token=organizer_token,
            expected=409,
            error_code="event_already_cancelled",
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/cancel",
            role="attendee",
            case="attendee cannot cancel events",
            url=f"/api/v1/events/{event_id}/cancel",
            token=self.token("attendee1"),
            expected=403,
            error_code="forbidden",
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/cancel",
            role="organizer",
            case="unknown event",
            url=f"/api/v1/events/{uuid.uuid4()}/cancel",
            token=organizer_token,
            expected=404,
            error_code="event_not_found",
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/cancel",
            role="organizer",
            case="completed events cannot be cancelled",
            url=f"/api/v1/events/{self.ids['completed_event']}/cancel",
            token=organizer_token,
            expected=409,
            error_code="event_completed",
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/cancel",
            role="organizer",
            case="another organizer cannot cancel",
            url=f"/api/v1/events/{event_id}/cancel",
            token=self.token("organizer"),
            expected=403,
            error_code="not_event_owner",
        )
        self.r.call(
            "POST",
            "/api/v1/events/{event_id}/publish",
            role="organizer",
            case="cancelled events cannot be published",
            url=f"/api/v1/events/{cancel_event_id}/publish",
            token=organizer_token,
            expected=409,
            error_code="event_not_publishable",
        )
        self.r.call(
            "PATCH",
            "/api/v1/events/{event_id}",
            role="organizer",
            case="cancelled events are read-only",
            url=f"/api/v1/events/{cancel_event_id}",
            token=organizer_token,
            json_body={"city": "Huye"},
            expected=409,
            error_code="event_not_editable",
        )

    # ----------------------------------------------------------------------- AI
    def _call_on(self, base_url: str, method: str, path: str, **kwargs: Any) -> httpx.Response:
        original = self.r.client
        with httpx.Client(base_url=base_url, timeout=120.0) as client:
            self.r.client = client
            try:
                return self.r.call(method, path, **kwargs)
            finally:
                self.r.client = original

    def _ai_endpoints(self) -> None:
        attendee1 = self.token("attendee1")
        attendee2 = self.token("attendee2")
        attendee3 = self.token("attendee3")
        organizer_token = self.token("organizer2")
        long_text = "x" * (settings.llm_max_question_length + 1)

        real_recommendations = safe_json(
            self.r.call(
                "POST",
                "/api/v1/ai/recommendations",
                role="attendee",
                case="real LLM: recommend concerts",
                token=attendee1,
                json_body={
                    "preferences": "I enjoy live jazz and gospel concerts in Kigali.",
                    "city": "Kigali",
                    "limit": 3,
                },
            )
        )
        self.r.require(
            real_recommendations["candidates_considered"] >= 1,
            "recommendations found no candidate concerts",
        )
        self.real_ai["recommendations"] = real_recommendations

        real_answer = safe_json(
            self.r.call(
                "POST",
                "/api/v1/ai/events/{event_id}/ask",
                role="attendee",
                case="real LLM: answer an event question",
                url=f"/api/v1/ai/events/{self.ids['jazz_event']}/ask",
                token=attendee2,
                json_body={
                    "question": (
                        "When and where does this event take place, and what do tickets cost?"
                    )
                },
            )
        )
        self.r.require(bool(real_answer["answer"]), "the LLM returned an empty answer")
        self.real_ai["ask"] = real_answer

        amahoro = safe_json(
            self.r.call(
                "GET",
                "/api/v1/events/{identifier}",
                role="public",
                case="read another seeded event",
                url="/api/v1/events/amahoro-derby",
            )
        )
        real_description = safe_json(
            self.r.call(
                "POST",
                "/api/v1/ai/event-description",
                role="organizer",
                case="real LLM: draft an event description",
                token=organizer_token,
                json_body={
                    "event_id": amahoro["id"],
                    "tone": "warm and energetic",
                    "notes": "Mention the stadium atmosphere.",
                },
            )
        )
        self.r.require(
            bool(real_description["title"]) and bool(real_description["description"]),
            "the LLM returned an empty draft",
        )
        self.real_ai["description"] = real_description

        self.r.call(
            "POST",
            "/api/v1/ai/recommendations",
            role="public",
            case="missing token",
            json_body={"preferences": "jazz"},
            expected=401,
            error_code="unauthorized",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/events/{event_id}/ask",
            role="public",
            case="missing token",
            url=f"/api/v1/ai/events/{self.ids['jazz_event']}/ask",
            json_body={"question": "When?"},
            expected=401,
            error_code="unauthorized",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/event-description",
            role="public",
            case="missing token",
            json_body={"event_id": amahoro["id"], "tone": "formal"},
            expected=401,
            error_code="unauthorized",
        )

        self.r.call(
            "POST",
            "/api/v1/ai/recommendations",
            role="organizer",
            case="organizers cannot ask for recommendations",
            token=self.token("organizer"),
            json_body={"preferences": "jazz"},
            expected=403,
            error_code="forbidden",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/events/{event_id}/ask",
            role="organizer",
            case="organizers cannot use attendee question mode",
            url=f"/api/v1/ai/events/{self.ids['jazz_event']}/ask",
            token=self.token("organizer"),
            json_body={"question": "When?"},
            expected=403,
            error_code="forbidden",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/event-description",
            role="attendee",
            case="attendees cannot draft descriptions",
            token=attendee1,
            json_body={"event_id": amahoro["id"], "tone": "formal"},
            expected=403,
            error_code="forbidden",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/event-description",
            role="organizer",
            case="only the owning organizer can draft",
            token=organizer_token,
            json_body={"event_id": self.ids["jazz_event"], "tone": "formal"},
            expected=403,
            error_code="not_event_owner",
        )

        self.r.call(
            "POST",
            "/api/v1/ai/events/{event_id}/ask",
            role="attendee",
            case="unknown event",
            url=f"/api/v1/ai/events/{uuid.uuid4()}/ask",
            token=attendee1,
            json_body={"question": "When?"},
            expected=404,
            error_code="event_not_found",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/events/{event_id}/ask",
            role="attendee",
            case="draft event is not answerable",
            url=f"/api/v1/ai/events/{self.ids['draft_event']}/ask",
            token=attendee1,
            json_body={"question": "When?"},
            expected=404,
            error_code="event_not_found",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/event-description",
            role="organizer",
            case="unknown event",
            token=organizer_token,
            json_body={"event_id": str(uuid.uuid4()), "tone": "formal"},
            expected=404,
            error_code="event_not_found",
        )

        self.r.call(
            "POST",
            "/api/v1/ai/recommendations",
            role="attendee",
            case="blank preferences",
            token=attendee1,
            json_body={"preferences": "   "},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/recommendations",
            role="attendee",
            case="limit below 1",
            token=attendee1,
            json_body={"preferences": "jazz", "limit": 0},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/recommendations",
            role="attendee",
            case="limit above 10",
            token=attendee1,
            json_body={"preferences": "jazz", "limit": 11},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/recommendations",
            role="attendee",
            case="date range is reversed",
            token=attendee1,
            json_body={
                "preferences": "jazz",
                "date_from": (datetime.now(UTC) + timedelta(days=10)).isoformat(),
                "date_to": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
            },
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/recommendations",
            role="attendee",
            case="preferences exceed the length limit",
            token=attendee1,
            json_body={"preferences": long_text},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/events/{event_id}/ask",
            role="attendee",
            case="blank question",
            url=f"/api/v1/ai/events/{self.ids['jazz_event']}/ask",
            token=attendee1,
            json_body={"question": "   "},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/events/{event_id}/ask",
            role="attendee",
            case="question exceeds the length limit",
            url=f"/api/v1/ai/events/{self.ids['jazz_event']}/ask",
            token=attendee1,
            json_body={"question": long_text},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/event-description",
            role="organizer",
            case="blank tone",
            token=organizer_token,
            json_body={"event_id": amahoro["id"], "tone": "   "},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/event-description",
            role="organizer",
            case="tone exceeds 120 characters",
            token=organizer_token,
            json_body={"event_id": amahoro["id"], "tone": "x" * 121},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/event-description",
            role="organizer",
            case="notes exceed the length limit",
            token=organizer_token,
            json_body={"event_id": amahoro["id"], "tone": "formal", "notes": long_text},
            expected=422,
            error_code="validation_error",
        )
        self.r.call(
            "POST",
            "/api/v1/ai/event-description",
            role="organizer",
            case="malformed event id",
            token=organizer_token,
            json_body={"event_id": "not-a-uuid", "tone": "formal"},
            expected=422,
            error_code="validation_error",
        )

        ratelimit_user = self.raw_register("e2e-ratelimit@example.com", full_name="Rate Limit User")
        assert ratelimit_user["id"]
        ratelimit_token = self.raw_login("e2e-ratelimit@example.com", "Password123!")[
            "access_token"
        ]
        for _ in range(9):
            self.r.call(
                "POST",
                "/api/v1/ai/recommendations",
                role="attendee",
                case="rate-limit probe",
                token=ratelimit_token,
                json_body={"preferences": "nothing here", "city": "Atlantis"},
                record=False,
            )
        self.r.call(
            "POST",
            "/api/v1/ai/recommendations",
            role="attendee",
            case="tenth request inside the window is allowed",
            token=ratelimit_token,
            json_body={"preferences": "nothing here", "city": "Atlantis"},
        )
        throttled = self.r.call(
            "POST",
            "/api/v1/ai/recommendations",
            role="attendee",
            case="eleventh request in a minute is throttled",
            token=ratelimit_token,
            json_body={"preferences": "nothing here", "city": "Atlantis"},
            expected=429,
            error_code="rate_limited",
        )
        self.r.require(
            throttled.headers.get("retry-after") is not None,
            "429 response is missing Retry-After",
        )

        self._call_on(
            MOCK_API,
            "POST",
            "/api/v1/ai/recommendations",
            role="attendee",
            case="invalid JSON from the model",
            token=attendee1,
            json_body={"preferences": "MOCK_INVALID jazz"},
            expected=502,
            error_code="llm_invalid_response",
        )
        self._call_on(
            MOCK_API,
            "POST",
            "/api/v1/ai/events/{event_id}/ask",
            role="attendee",
            case="provider failure",
            url=f"/api/v1/ai/events/{self.ids['jazz_event']}/ask",
            token=attendee2,
            json_body={"question": "MOCK_ERROR when does it start?"},
            expected=502,
            error_code="llm_unavailable",
        )
        self._call_on(
            MOCK_API,
            "POST",
            "/api/v1/ai/event-description",
            role="organizer",
            case="empty model reply",
            token=organizer_token,
            json_body={"event_id": amahoro["id"], "tone": "formal", "notes": "MOCK_EMPTY"},
            expected=502,
            error_code="llm_empty_response",
        )
        unknown = safe_json(
            self._call_on(
                MOCK_API,
                "POST",
                "/api/v1/ai/recommendations",
                role="attendee",
                case="unknown event ids are dropped",
                token=attendee3,
                json_body={"preferences": "MOCK_UNKNOWN_ID jazz"},
            )
        )
        self.r.require(
            unknown["recommendations"] == [] and unknown["candidates_considered"] >= 1,
            "unknown ids were not dropped",
        )

        self._call_on(
            NO_KEY_API,
            "POST",
            "/api/v1/ai/recommendations",
            role="attendee",
            case="missing API key",
            token=self.token("attendee4"),
            json_body={"preferences": "jazz"},
            expected=503,
            error_code="llm_not_configured",
        )

    # ------------------------------------------------------------------- runner
    def _verify_openapi_coverage(self) -> None:
        schema = safe_json(self.r.client.get("/openapi.json"))
        operations = {
            (method.upper(), path)
            for path, methods in schema["paths"].items()
            for method in methods
            if method.lower() in {"get", "post", "patch", "delete", "put"}
        }
        missing = sorted(operations - self.r.tested)
        extra = sorted(self.r.tested - operations)
        self.coverage = {
            "operations": len(operations),
            "covered": len(operations & self.r.tested),
            "missing": missing,
            "extra": extra,
        }
        if missing:
            raise CheckFailed(f"untested operations: {missing}")
        if extra:
            raise CheckFailed(f"tested operations absent from OpenAPI: {extra}")

    def run(self) -> None:
        self._login_seed_accounts()
        self._seed_reference_data()
        self._auth_endpoints()
        self._user_endpoints()
        self._category_endpoints()
        self._event_endpoints()
        self._ticket_type_endpoints()
        self._booking_payment_ticket_endpoints()
        self._sales_and_cancellation_endpoints()
        self._ai_endpoints()
        self._verify_openapi_coverage()


def render_table(cases: list[Case]) -> str:
    grouped: dict[tuple[str, str], list[Case]] = {}
    order: list[tuple[str, str]] = []
    for case in cases:
        key = (case.method, case.path)
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(case)

    lines = [
        "| Method | Path | Roles | Cases tested | Result |",
        "| --- | --- | --- | --- | --- |",
    ]
    for key in order:
        items = grouped[key]
        roles = ", ".join(sorted({item.role for item in items}))
        labels = list(dict.fromkeys(item.case for item in items))
        passed = all(item.ok for item in items)
        result = "PASS" if passed else "FAIL"
        lines.append(f"| {key[0]} | `{key[1]}` | {roles} | {'<br>'.join(labels)} | {result} |")
    return "\n".join(lines)


def render_report(
    cases: list[Case],
    coverage: dict[str, Any] | None,
    real_ai: dict[str, Any],
    error: str | None,
) -> str:
    passed = sum(1 for case in cases if case.ok)
    failed = [case for case in cases if not case.ok]
    lines = [
        "# End-to-end test report",
        "",
        f"Generated: {datetime.now(UTC).isoformat()}",
        "",
        f"- Checks: **{len(cases)}**, passed: **{passed}**, failed: **{len(failed)}**",
    ]
    if coverage is not None:
        lines.append(
            f"- OpenAPI operations covered: **{coverage['covered']}/{coverage['operations']}**"
        )
    lines.append("")
    lines.append(render_table(cases))
    if real_ai:
        lines.extend(["", "## Live AI responses", ""])
        for key, payload in real_ai.items():
            lines.extend([f"### {key}", "", "```json", json.dumps(payload, indent=2), "```", ""])
    if error:
        lines.extend(["", "## Failure", "", "```", error, "```"])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the end-to-end HTTP test suite.")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--keep-db", action="store_true", help="Keep the throwaway database.")
    args = parser.parse_args()

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    api = mock_api = no_key_api = stub = None
    api_log = mock_log = no_key_log = None
    suite: Suite | None = None
    error: str | None = None
    status = 0

    print(f"E2E database: {make_url(E2E_DATABASE_URL).render_as_string(hide_password=True)}")
    recreate_database(E2E_DATABASE_URL)

    env = os.environ.copy()
    env.update({"DATABASE_URL": E2E_DATABASE_URL, "ENVIRONMENT": "development"})
    print("Applying migrations...")
    run_checked(["uv", "run", "alembic", "upgrade", "head"], env)
    print("Seeding development data...")
    run_checked(["uv", "run", "python", "-m", "scripts.seed"], env)

    try:
        stub = start_stub()
        print(f"Starting API servers on ports {API_PORT}, {MOCK_API_PORT}, {NO_KEY_API_PORT}...")
        api, api_log = start_api(API_PORT, {})
        mock_api, mock_log = start_api(
            MOCK_API_PORT,
            {
                "LLM_API_KEY": "stub-key",
                "LLM_BASE_URL": f"http://127.0.0.1:{STUB_PORT}/v1",
                "LLM_MAX_RETRIES": "0",
                "LLM_TIMEOUT_SECONDS": "5",
            },
        )
        no_key_api, no_key_log = start_api(
            NO_KEY_API_PORT,
            {
                "LLM_API_KEY": "",
                "LLM_BASE_URL": f"http://127.0.0.1:{STUB_PORT}/v1",
                "LLM_MAX_RETRIES": "0",
            },
        )

        suite = Suite()
        try:
            suite.run()
        except CheckFailed as exc:
            error = f"CheckFailed: {exc}"
            status = 1
        except Exception as exc:  # noqa: BLE001
            import traceback

            error = traceback.format_exc()
            print(f"\nUnexpected failure: {exc}")
            status = 1
        finally:
            suite.r.close()
    finally:
        for process, log_file in (
            (no_key_api, no_key_log),
            (mock_api, mock_log),
            (api, api_log),
        ):
            if process is not None and log_file is not None:
                stop_process(process, log_file)
        if stub is not None:
            stub.shutdown()
        if not args.keep_db:
            drop_database(E2E_DATABASE_URL)

    cases = suite.r.cases if suite is not None else []
    coverage = getattr(suite, "coverage", None) if suite is not None else None
    real_ai = suite.real_ai if suite is not None else {}
    report = render_report(cases, coverage, real_ai, error)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(report, encoding="utf-8")

    print("\n" + render_table(cases))
    if coverage is not None:
        print(f"\nOpenAPI coverage: {coverage['covered']}/{coverage['operations']} operations")
    if error:
        print(f"\nFAILED: {error}")
    else:
        print(f"\nAll {len(cases)} checks passed. Report: {args.report}")
    return status


if __name__ == "__main__":
    sys.exit(main())
