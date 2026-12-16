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
- Consistent error envelope, pagination and decimal-safe money handling.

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
   `SECRET_KEY`:

   ```bash
   cp .env.example .env
   openssl rand -hex 32   # copy the output into SECRET_KEY
   ```

3. Install dependencies and apply migrations:

   ```bash
   uv sync
   uv run alembic upgrade head
   ```

4. Optional — load development users and sample events:

   ```bash
   uv run python -m scripts.seed
   ```

5. Run the API:

   ```bash
   uv run fastapi dev app/main.py
   ```

   Interactive docs: <http://127.0.0.1:8000/docs>

### Seed accounts (development only)

| Role | Email | Password |
| --- | --- | --- |
| Admin | `admin@example.com` | `Admin123!` |
| Organizer | `organizer@example.com` | `Organizer123!` |
| Attendee | `attendee@example.com` | `Attendee123!` |

Override the seed values with the `SEED_*` environment variables. The seed
script is idempotent and never resets passwords of existing accounts.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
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
| `SEED_*` | dev defaults | Seed account credentials |

Secrets are read from the environment (or `.env`) and `.env` is gitignored.

## Tests

Tests run against PostgreSQL. They use `<database>_test` derived from
`DATABASE_URL` (for example `event_booking_test`), and create that database
automatically if your Postgres user has permission.

```bash
uv run pytest
```

Set `TEST_DATABASE_URL` to use an explicit test database. The suite covers
authentication and role guards, event and ticket-type rules, booking expiry,
concurrent booking of the last ticket, duplicate payments, expired payments,
refunds, event cancellation, ticket listing, permissions and double check-in.

## API overview

All endpoints are under `/api/v1`. Send access tokens as
`Authorization: Bearer <token>`.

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
├── services/   # Business logic and payment provider interface
├── utils/      # JWT and slug helpers
└── main.py     # FastAPI application entry point
migrations/     # Alembic environment and migrations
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
