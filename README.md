# Event Ticket Booking API

A production-style REST API for discovering events, booking tickets, paying
online and checking attendees in. Built with **FastAPI**, **SQLAlchemy 2.0**,
**PostgreSQL**, **Alembic**, **Pydantic v2**, JWT authentication and Argon2
password hashing.

## Features

- **Attendees** browse published events, book tickets, pay, view/cancel their
  bookings and download their ticket codes.
- **Organizers** create and manage their own events and ticket types, view
  per-event sales summaries and check in tickets.
- **Admins** manage all events, categories, users and roles.
- Public registration creates attendee accounts only. Admins promote users to
  organizer.
- Transactional seat reservation with row locking, 10-minute holds and
  idempotent expiry.
- Mock payment provider behind a `PaymentProvider` interface, ready for an MTN
  MoMo implementation. Payments use an `Idempotency-Key` header.
- **AI helpers**: concert recommendations from live inventory, event Q&A
  grounded in one event's data, and description drafts for organizers. The LLM
  only ranks or drafts; it never books, pays or writes to the database.
- Consistent error envelope, pagination and decimal-safe money handling.

## Assessment documentation

The written assessment deliverables are available in the `docs/` directory:

- [Task 1 — Problem Identification and Requirements Analysis](docs/TASK1_PROBLEM_AND_REQUIREMENTS.md)
  — problem statement, objectives, intended users, functional requirements and
  non-functional requirements.
- [Task 2 — Database Design and Implementation](docs/TASK2_DATABASE_DESIGN.md)
  — ERD, data dictionary, keys, constraints, indexes, transactions and database
  connection details.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- PostgreSQL 14+

## Setup

1. Create the database:

   ```bash
   createdb event_booking
   ```

2. Create your environment file and set at least `DATABASE_URL` and
   `SECRET_KEY` (add `LLM_API_KEY` to enable the AI endpoints):

   ```bash
   cp .env.example .env
   openssl rand -hex 32   # copy the output into SECRET_KEY
   ```

3. Install dependencies and apply migrations:

   ```bash
   uv sync
   uv run alembic upgrade head
   ```

4. Optional — load the deterministic development dataset (idempotent; refuses to
   run when `ENVIRONMENT` is `production`/`prod`):

   ```bash
   uv run python -m scripts.seed
   ```

   The seed creates 8 users (1 admin, 2 organizers, 5 attendees), 4 categories
   (Concert, Conference, Sports, Theatre), 12 Rwandan events (upcoming
   published concerts plus draft, cancelled, completed and free events), 22
   ticket types (including sold-out and last-seat inventory), 12 bookings in
   every status with payments and tickets, and recomputes `quantity_sold` from
   pending and confirmed bookings. Running it again updates rows in place
   without duplicating them. See [TESTING_FLOW.md](TESTING_FLOW.md) for a
   numbered Swagger testing flow and [TESTING.md](TESTING.md) for the full
   test workflow.

5. Run the API:

   ```bash
   uv run fastapi dev app/main.py
   ```

   Interactive docs: <http://127.0.0.1:8000/docs>  
   Health check: `curl http://127.0.0.1:8000/health`

### Seed accounts (development only)

| Role | Email | Password |
| --- | --- | --- |
| Admin | `admin@example.com` | `Admin123!` |
| Organizer | `organizer@example.com` | `Organizer123!` |
| Organizer | `organizer2@example.com` | `Organizer123!` |
| Attendee | `attendee1@example.com` | `Attendee123!` |
| Attendee | `attendee2@example.com` | `Attendee123!` |
| Attendee | `attendee3@example.com` | `Attendee123!` |
| Attendee | `attendee4@example.com` | `Attendee123!` |
| Attendee | `attendee5@example.com` | `Attendee123!` |

The seed is deterministic and matches existing rows by natural keys (email,
category name, event slug, ticket-type name, booking reference, idempotency
key, ticket code); it never resets passwords of existing accounts. The script
refuses to run when `ENVIRONMENT` is `production` or `prod`.

## Roles and access

There are three authenticated roles:

- **Attendee** — browses public events, books/pays/cancels their own bookings,
  views their own tickets, and uses the attendee AI endpoints.
- **Organizer** — everything an attendee can do, plus creates and manages
  their own events and ticket types, views sales for their own events, checks
  in tickets for their own events, and drafts descriptions for their own events.
- **Admin** — manages users and roles, categories and all events; can view any
  booking, payment or ticket and read all event sales.

Public endpoints (no login): `GET /`, `GET /health`, `POST /auth/register`,
`POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`,
`GET /categories`, `GET /events`, and `GET /events/{identifier}` /
`GET /events/{event_id}/ticket-types` for published events. Draft events and
their ticket types are visible only to the owning organizer or an admin when
authenticated. See [TESTING.md](TESTING.md#endpoint-access-and-roles) for the
full operation-by-operation access table.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `ENVIRONMENT` | `development` | Set to `production` to block the dev seed |
| `APP_NAME` | Event Ticket Booking | Application title |
| `API_V1_PREFIX` | `/api/v1` | API prefix |
| `CORS_ORIGINS` | empty | Comma-separated allowed origins |
| `DATABASE_URL` | local Postgres URL | SQLAlchemy sync PostgreSQL URL |
| `SECRET_KEY` | **required** | JWT signing secret |
| `ALGORITHM` | `HS256` | JWT algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Access token lifetime |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | Refresh token lifetime |
| `BOOKING_HOLD_MINUTES` | `10` | Pending booking hold |
| `PAYMENT_PROVIDER` | `mock` | Provider key |
| `LLM_API_KEY` | empty | Groq API key; AI endpoints return `503` when unset |
| `LLM_BASE_URL` | `https://api.groq.com/openai/v1` | OpenAI-compatible endpoint |
| `LLM_MODEL` | `openai/gpt-oss-20b` | Chat completion model |
| `LLM_MAX_TOKENS` | `1500` | Completion token budget |
| `LLM_SYSTEM_PROMPT` | `You are a helpful assistant.` | Prefix for every system message |
| `LLM_MAX_QUESTION_LENGTH` | `4000` | Maximum free-text input length |
| `LLM_REASONING_EFFORT` | `low` | Reasoning effort sent to the provider |
| `LLM_TIMEOUT_SECONDS` | `30` | Per-request timeout |
| `LLM_MAX_RETRIES` | `1` | SDK-level retries |
| `AI_RATE_LIMIT_REQUESTS` | `10` | AI requests per user |
| `AI_RATE_LIMIT_WINDOW_SECONDS` | `60` | AI rate-limit window |

Secrets are read from the environment (or `.env`) and `.env` is gitignored.
`.env.example` only contains a placeholder key.

## Tests

Tests run against PostgreSQL. They use `<database>_test` derived from
`DATABASE_URL` (for example `event_booking_test`), and create that database
automatically if your Postgres user has permission.

```bash
uv run pytest
```

Set `TEST_DATABASE_URL` to use an explicit test database. The suite covers
authentication and role guards, the `/health` endpoint (including `503` when
the database is unavailable), event and ticket-type rules, booking expiry,
concurrent booking of the last ticket, duplicate payments, expired payments,
refunds, event cancellation, ticket listing, permissions and double check-in.
`tests/test_seed.py` verifies the seed dataset, idempotency and production
refusal.

End-to-end HTTP tests run against a separate throwaway database (derived from
`DATABASE_URL` with an `_e2e` suffix, or `E2E_DATABASE_URL`), migrate and
seed it, start the API and exercise every operation in `/openapi.json` with
`httpx`:

```bash
uv run python -m scripts.e2e_test
```

The AI success calls hit the configured LLM once per endpoint; failure cases
use a local OpenAI-compatible stub. See [TESTING.md](TESTING.md) for the
endpoint-by-endpoint results and curl examples.

AI tests call a mocked LLM: candidate filtering and the 30-candidate cap,
database-sourced output, unknown event IDs, no candidates, invalid JSON and
retry, role permissions, free-text limits, rate limiting and provider failures.

## API overview

All endpoints are under `/api/v1`. Send access tokens as
`Authorization: Bearer <token>`.

### Health

| Method | Path | Access |
| --- | --- | --- |
| GET | `/` | Public welcome message |
| GET | `/health` | Public; returns `{"status":"ok","database":"ok"}` or `503 service_unavailable` if the database is unreachable |

### Authentication and users

| Method | Path | Access |
| --- | --- | --- |
| POST | `/auth/register` | Public (attendee only) |
| POST | `/auth/login` | Public |
| POST | `/auth/refresh` | Refresh token |
| POST | `/auth/logout` | Refresh token |
| GET | `/auth/me` | Authenticated |
| GET | `/users` | Admin |
| GET | `/users/{id}` | Admin |
| PATCH | `/users/{id}/role` | Admin |
| PATCH | `/users/{id}/active` | Admin |

### Catalog and events

| Method | Path | Access |
| --- | --- | --- |
| GET | `/categories` | Public |
| POST / PATCH / DELETE | `/categories` | Admin |
| GET | `/events` | Public |
| GET | `/events/mine` | Organizer / admin |
| GET | `/events/{slug}` | Public (drafts: owner/admin; UUID also accepted) |
| POST | `/events` | Organizer / admin |
| PATCH | `/events/{id}` | Owner / admin |
| POST | `/events/{id}/publish` | Owner / admin |
| POST | `/events/{id}/cancel` | Owner / admin |
| GET | `/events/{id}/sales` | Owner / admin |
| GET | `/events/{id}/ticket-types` | Public (drafts: owner/admin) |
| POST | `/events/{id}/ticket-types` | Owner / admin |
| PATCH / DELETE | `/ticket-types/{id}` | Owner / admin |

`GET /events` supports `page`, `page_size`, `search`, `city`, `category`
(slug), `category_id`, `date_from` and `date_to`. A ticket type cannot be
deleted once it has sold or reserved tickets.

### Bookings, payments and tickets

| Method | Path | Access |
| --- | --- | --- |
| POST | `/bookings` | Authenticated |
| GET | `/bookings` | Own (admin can view any by id) |
| GET | `/bookings/{id}` | Owner / admin |
| POST | `/bookings/{id}/cancel` | Owner / admin |
| POST | `/bookings/{id}/pay` | Booking owner, requires `Idempotency-Key` |
| GET | `/payments/{id}` | Owner / admin |
| GET | `/tickets` | Own tickets |
| GET | `/tickets/{id}` | Owner / admin |
| POST | `/tickets/check-in` | Event organizer / admin |

Example booking:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/bookings \
  -H "Authorization: Bearer <access_token>" \
  -H 'Content-Type: application/json' \
  -d '{"event_id":"<uuid>","items":[{"ticket_type_id":"<uuid>","quantity":2}]}'
```

Example payment (same key returns the same payment, never a second charge):

```bash
curl -X POST http://127.0.0.1:8000/api/v1/bookings/<booking_id>/pay \
  -H "Authorization: Bearer <access_token>" \
  -H "Idempotency-Key: 8f6c2f0a-..."
```

## AI features

The AI endpoints require a `LLM_API_KEY`. They use the OpenAI SDK pointed at
`LLM_BASE_URL` (Groq by default) and call `chat.completions.create` with the
configured model, token budget and reasoning effort. Requests time out after
`LLM_TIMEOUT_SECONDS` and use limited SDK retries.

| Method | Path | Access |
| --- | --- | --- |
| POST | `/ai/recommendations` | Attendee |
| POST | `/ai/events/{event_id}/ask` | Attendee (published events) |
| POST | `/ai/event-description` | Event owner organizer / admin |

Recommendations:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/ai/recommendations \
  -H "Authorization: Bearer <attendee_token>" \
  -H 'Content-Type: application/json' \
  -d '{"preferences":"live jazz, good seats","city":"Kigali","max_price":"20000.00","limit":5}'
```

Event Q&A:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/ai/events/<event_id>/ask \
  -H "Authorization: Bearer <attendee_token>" \
  -H 'Content-Type: application/json' \
  -d '{"question":"When does it start and are tickets still available?"}'
```

Description draft (never saved — update the event separately):

```bash
curl -X POST http://127.0.0.1:8000/api/v1/ai/event-description \
  -H "Authorization: Bearer <organizer_token>" \
  -H 'Content-Type: application/json' \
  -d '{"event_id":"<event_uuid>","tone":"exciting","notes":"Mention the local lineup"}'
```

How the AI layer behaves:

- Recommendations filter first in PostgreSQL: `concert` category, published,
  upcoming, on sale and in stock, plus `city`, `max_price`, `date_from` and
  `date_to`. At most 30 candidates go to the model. The attendee's confirmed
  bookings are included as a taste signal (titles and categories only).
- With no candidates, the endpoint returns an empty list and never calls the LLM.
- The model returns only event IDs and reasons. Unknown IDs are dropped, and
  titles, prices, dates and availability always come from the database.
- Event Q&A uses one published event's description, venue, dates and ticket
  data. If the data does not contain the answer, the response says so with
  `"answered": false`.
- Description drafts return a suggested title and description and do not modify
  the event.
- Replies are requested as JSON and validated with Pydantic; an invalid reply is
  retried once, then rejected with `502`.
- User text, event descriptions and notes are treated as untrusted data, not
  instructions. Emails, phone numbers and other personal data are never sent to
  the model.
- Free-text inputs longer than `LLM_MAX_QUESTION_LENGTH` return `422`.
- Each user gets `AI_RATE_LIMIT_REQUESTS` requests per
  `AI_RATE_LIMIT_WINDOW_SECONDS` (default 10 per minute). Extra requests get
  `429` with a `Retry-After` header.
- Provider errors, timeouts and empty replies return `502`
  (`llm_unavailable`, `llm_timeout`, `llm_empty_response`); a missing key
  returns `503` (`llm_not_configured`).

## Booking and payment rules

- `quantity_sold` counts both reserved (pending) and paid tickets.
- Booking creation runs in one transaction: the event is share-locked, ticket
  types are locked with `SELECT ... FOR UPDATE` in ID order, the sales window,
  availability and `max_per_booking` are checked, then quantities are reserved.
- Pending bookings hold seats for `BOOKING_HOLD_MINUTES`. Expiry is processed
  transactionally and releases each booking's seats exactly once.
- Free bookings (total `0.00`) are confirmed immediately.
- Tickets exist only for confirmed bookings.
- Expired or cancelled bookings can never be paid or confirmed.
- Cancellation is allowed until the event starts. It releases seats, cancels
  tickets and refunds successful payments.
- Cancelling an event cancels its bookings, cancels tickets and refunds paid
  bookings atomically.
- Check-in is allowed once per ticket, only for that event's organizer or an
  admin. Ticket codes are random 32-character hex strings.
- Money is stored as `NUMERIC(12,2)` and serialised as decimal strings.

## Error format

```json
{
  "error": {
    "code": "insufficient_tickets",
    "message": "Not enough Regular tickets available",
    "details": {"ticket_type_id": "...", "requested": 4, "available": 2}
  }
}
```

Validation failures return `422` with a `validation_error` code and a list of
field errors. Authorization, not-found and conflict failures use `401`,
`403`, `404` and `409`.

## Project layout

```text
app/
├── core/       # Settings, security, dependencies, error handling
├── db/         # SQLAlchemy base, engine, session dependency
├── models/     # SQLAlchemy ORM models
├── routers/    # Thin HTTP endpoint modules
├── schemas/    # Pydantic request/response models
├── services/   # Business logic, payment provider and LLM services
├── utils/      # JWT and slug helpers
└── main.py     # FastAPI application entry point
migrations/     # Alembic environment and migrations
docs/           # Assessment documentation (Task 1 and Task 2)
scripts/        # Development seed script
tests/          # Pytest suite
```

## Migrations and code quality

```bash
# After changing models
uv run alembic revision --autogenerate -m "describe change"
uv run alembic upgrade head
uv run alembic downgrade -1

# Formatting and linting
uv run ruff format .
uv run ruff check .
```
