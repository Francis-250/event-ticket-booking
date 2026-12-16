# FastAPI Starter

Reusable FastAPI starter with SQLAlchemy 2, Alembic, Pydantic Settings, OpenAI, and `uv`.

## After cloning

Follow these steps in order to set up a new project from this template:

1. Install [uv](https://docs.astral.sh/uv/) if it is not already installed.
2. From the project folder, create your local environment file:

   ```powershell
   Copy-Item .env.example .env
   ```

3. Edit `.env`. Set `DATABASE_URL` for your PostgreSQL user and database. Add `OPENAI_API_KEY` if you use the AI endpoint, and set a private `SECRET_KEY` for JWTs. Configure SMTP values if the app will send email.
4. Create the PostgreSQL database named in `DATABASE_URL` and make sure the server is running.
5. Install project dependencies and create the virtual environment:

   ```powershell
   uv sync
   ```

6. Apply the existing Alembic migrations to that database:

   ```powershell
   uv run alembic upgrade head
   ```

7. Start the development server:

   ```powershell
   uv run fastapi dev app/main.py
   ```

8. Open `http://127.0.0.1:8000/docs` to explore the API.

After changing a database model, follow the migration steps below to update the database. Format code with `uv run ruff format .`.

## Project layout

```text
app/
├── core/       # Settings and application configuration
├── db/         # SQLAlchemy base, engine, and session dependency
├── models/     # SQLAlchemy ORM models
├── routers/    # HTTP endpoint modules and API router
├── schemas/    # Pydantic request and response models
├── services/   # Application logic, including password and email helpers
├── utils/      # Shared helpers, including JWT utilities
└── main.py     # FastAPI application entry point
migrations/     # Alembic environment and versioned migrations
```

## Formatting and linting

Ruff is included as a development dependency. `uv sync` installs it with the other project dependencies.

Format Python files:

```powershell
uv run ruff format .
```

Check formatting without changing files:

```powershell
uv run ruff format --check .
```

Run lint checks:

```powershell
uv run ruff check .
```

## After changing the database models: migrate and apply

Use this workflow every time you add a table or change a SQLAlchemy model. Alembic compares your models with its migration history and creates a migration script; `upgrade head` then applies that script to the database selected by `DATABASE_URL` in `.env`. PostgreSQL must be running and the target database must already exist.

1. Make your schema change in a model under `app/models/`. For a new model, import it from `app/models/__init__.py` so Alembic can find it.

2. Generate a migration. Use a short description of the change:

   ```powershell
   uv run alembic revision --autogenerate -m "add customer table"
   ```

3. Open the newly created file in `migrations/versions/` and review its `upgrade()` and `downgrade()` operations. Autogeneration is a draft; edit the migration if it does not fully represent the intended change.
4. Apply the migration to your configured database:

   ```powershell
   uv run alembic upgrade head
   ```

That last command is the step that pushes the schema change into the database. It also records the applied migration in the database's `alembic_version` table. Check the current database revision with:

```powershell
uv run alembic current
```

To see migration history, run `uv run alembic history`. To undo the most recent migration, run `uv run alembic downgrade -1` (only when that migration has a safe downgrade). To apply migrations to another database, change `DATABASE_URL` before running `uv run alembic upgrade head`.

## Included routes and helpers

- `GET /` returns a welcome response.
- `POST /api/v1/items`, `GET /api/v1/items`, and `GET /api/v1/items/{item_id}` are example database endpoints.
- `POST /api/v1/ai/generate` calls the OpenAI Responses API and requires `OPENAI_API_KEY`.
- `app.services.passwords` provides bcrypt password hashing and verification.
- `app.utils.jwt` creates and verifies JWT access tokens.
- `app.services.email.send_email(to_email, subject, body)` sends plain-text SMTP email. With `SMTP_TLS=True`, it starts TLS before authenticating, which is the usual Gmail setup on port 587. Gmail accounts should use an app password.
- `app.utils.ai.generate_text(prompt)` sends a prompt to the configured Groq model; `app.utils.ai.chat_completion(messages)` sends chat history. Both read the `LLM_*` settings from `.env`.

Settings load from environment variables and `.env`. This starter uses PostgreSQL with the Psycopg 2 binary driver. Never commit `.env`; use `.env.example` as the shareable template. Add runtime packages with `uv add <package>` and development tools with `uv add --dev <package>`.
