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
