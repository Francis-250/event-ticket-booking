# Event Ticket Booking API

A REST API for browsing events, booking tickets, paying online and checking in
attendees. Built with FastAPI, SQLAlchemy 2.0, PostgreSQL, Alembic and Pydantic v2.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- PostgreSQL 14+

## Setup

1. Create the database:

   ```bash
   createdb event_booking
   ```

2. Copy the environment template and adjust it:

   ```bash
   cp .env.example .env
   ```

   Set `DATABASE_URL` to your PostgreSQL connection string and replace
   `SECRET_KEY` with a long random value (for example `openssl rand -hex 32`).

3. Install dependencies and apply migrations:

   ```bash
   uv sync
   uv run alembic upgrade head
   ```

4. Run the development server:

   ```bash
   uv run fastapi dev app/main.py
   ```

   API docs: <http://127.0.0.1:8000/docs>

## Tests

Tests use a separate PostgreSQL database named `<DATABASE_URL database>_test`
(for example `event_booking_test`). It is created automatically if needed.

```bash
uv run pytest
```

## Authentication

Register creates **attendee** accounts only. Admins can promote users to
organizer with `PATCH /api/v1/users/{id}/role`.

```bash
# Register
curl -X POST http://127.0.0.1:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"full_name":"Alice","email":"alice@example.com","password":"password123"}'

# Login (returns an access token and a rotating refresh token)
curl -X POST http://127.0.0.1:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"alice@example.com","password":"password123"}'

# Current user
curl http://127.0.0.1:8000/api/v1/auth/me \
  -H "Authorization: Bearer <access_token>"
```

Access tokens are short-lived JWTs. Refresh tokens are opaque, stored hashed,
rotated on every use and revoked on logout or account deactivation. Send
`{"refresh_token": "..."}` to `/auth/refresh` and `/auth/logout`.

Errors always use the same shape:

```json
{"error": {"code": "conflict", "message": "Human readable message", "details": null}}
```

## Events and ticket types

- `GET /api/v1/categories` is public; create, update and delete require an admin.
- `GET /api/v1/events` lists published events with `page`, `page_size`,
  `search`, `city`, `category` (slug), `date_from` and `date_to` filters.
- `GET /api/v1/events/{slug}` returns an event with its ticket types.
- Organizers create drafts with `POST /api/v1/events`, publish with
  `POST /api/v1/events/{id}/publish` and cancel with
  `POST /api/v1/events/{id}/cancel`. `GET /api/v1/events/mine` lists their events.
- Ticket types live under `/api/v1/events/{id}/ticket-types` for list/create and
  `/api/v1/ticket-types/{id}` for update/delete. A ticket type that has sold or
  reserved tickets cannot be deleted.

Dates and timestamps must include a timezone. Prices are decimal strings in
responses (for example `"5000.00"`) and use currency `RWF` by default.

## Bookings

`POST /api/v1/bookings` locks the requested ticket types, checks the sales
window, availability and per-booking limit, then reserves the tickets.
Paid bookings start as `pending` and hold seats for `BOOKING_HOLD_MINUTES`
(10 by default). Expired holds are released automatically whenever bookings
are read or changed. Free bookings are confirmed immediately.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/bookings \
  -H "Authorization: Bearer <access_token>" \
  -H 'Content-Type: application/json' \
  -d '{"event_id":"<uuid>","items":[{"ticket_type_id":"<uuid>","quantity":2}]}'
```

- `GET /api/v1/bookings` lists your bookings, optionally filtered by `status`.
- `GET /api/v1/bookings/{id}` returns one of your bookings.
- `POST /api/v1/bookings/{id}/cancel` cancels before the event starts, releases
  the seats, cancels tickets and refunds a successful payment.

## Payments and tickets

Pay a pending booking with the `Idempotency-Key` header. The same key always
returns the same payment without charging twice; reusing it for another booking
returns `409`.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/bookings/<booking_id>/pay \
  -H "Authorization: Bearer <access_token>" \
  -H "Idempotency-Key: 8f6c2f0a-..."

curl http://127.0.0.1:8000/api/v1/payments/<payment_id> \
  -H "Authorization: Bearer <access_token>"
```

Payments go through the `PaymentProvider` interface. The bundled
`MockPaymentProvider` always succeeds; set `PAYMENT_PROVIDER=mock` (default).
An MTN MoMo provider can implement the same interface later.

When a payment succeeds, the booking is confirmed and one ticket is generated
per reserved seat. Only confirmed bookings have tickets.

- `GET /api/v1/tickets` lists your tickets (filter by `status` or `event_id`).
- `GET /api/v1/tickets/{id}` returns one of your tickets.
- `POST /api/v1/tickets/check-in` with `{"code":"..."}` checks a ticket in.
  Only the event's organizer or an admin may do this, and each ticket can be
  checked in once.

Cancelling a booking or an event releases seats, cancels tickets and marks a
successful payment as refunded through the provider.

## Project layout

```text
app/
├── core/       # Settings and security helpers
├── db/         # SQLAlchemy base, engine, session dependency
├── models/     # SQLAlchemy ORM models
├── routers/    # Thin HTTP endpoint modules
├── schemas/    # Pydantic request/response models
├── services/   # Business logic
├── utils/      # Shared helpers
└── main.py     # FastAPI application entry point
migrations/     # Alembic environment and migrations
tests/          # Pytest suite
```

## Migrations

After changing a model, generate and review a migration:

```bash
uv run alembic revision --autogenerate -m "describe change"
uv run alembic upgrade head
```

## Code quality

```bash
uv run ruff format .
uv run ruff check .
```
