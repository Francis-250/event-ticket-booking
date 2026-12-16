# Testing and development data

This document describes the development seed, the test suites, the
endpoint-by-endpoint end-to-end results and the bugs found while testing.

## Development seed

The seed is deterministic and idempotent. It refuses to run when
`ENVIRONMENT` is `production` or `prod`. Run migrations, then the seed:

```bash
uv run alembic upgrade head
uv run python -m scripts.seed
```

Running the command twice produces the same dataset and row counts (rows are
matched by natural key and updated in place, never duplicated):

| Table | Rows |
| --- | --- |
| users | 8 |
| categories | 4 |
| events | 12 |
| ticket_types | 22 |
| bookings | 12 |
| payments | 10 |
| tickets | 91 |

What the dataset contains:

- **Users**: 1 admin, 2 organizers, 5 attendees.
- **Categories**: Concert, Conference, Sports, Theatre.
- **Events**: 12 Rwandan events — mostly upcoming published concerts, plus
  draft, cancelled, completed and free events.
- **Ticket types**: 22, including one sold out and one with a single seat left.
- **Bookings**: 12 covering every status (pending, confirmed, cancelled,
  expired), with payments and tickets (some already checked in).
- `quantity_sold` is recomputed from pending and confirmed bookings on every
  run so it stays consistent.

### Development accounts

These credentials are for development only.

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

## Endpoint access and roles

There are three authenticated roles: **attendee**, **organizer** and **admin**.
The table below lists every operation, whether it requires login and who is
allowed to call it. Ownership checks are noted where they apply.

| Method | Path | Login required? | Who can access |
| --- | --- | --- | --- |
| GET | `/` | No | Public |
| GET | `/health` | No | Public (pings the database; returns `503 service_unavailable` if it is unreachable) |
| POST | `/api/v1/auth/register` | No | Public (always creates an `attendee`) |
| POST | `/api/v1/auth/login` | No | Public |
| POST | `/api/v1/auth/refresh` | No access token; valid refresh token in body | Public |
| POST | `/api/v1/auth/logout` | No access token; refresh token in body | Public |
| GET | `/api/v1/auth/me` | Yes | Any authenticated user |
| GET | `/api/v1/users` | Yes | Admin only |
| GET | `/api/v1/users/{user_id}` | Yes | Admin only |
| PATCH | `/api/v1/users/{user_id}/role` | Yes | Admin only (cannot change own role) |
| PATCH | `/api/v1/users/{user_id}/active` | Yes | Admin only (cannot deactivate self) |
| GET | `/api/v1/categories` | No | Public |
| POST | `/api/v1/categories` | Yes | Admin only |
| PATCH | `/api/v1/categories/{category_id}` | Yes | Admin only |
| DELETE | `/api/v1/categories/{category_id}` | Yes | Admin only |
| GET | `/api/v1/events` | No | Public (published events) |
| GET | `/api/v1/events/mine` | Yes | Organizer (own events) or admin (all events) |
| GET | `/api/v1/events/{identifier}` | Optional | Public for published events; draft events only for the owning organizer or admin |
| POST | `/api/v1/events` | Yes | Organizer or admin |
| PATCH | `/api/v1/events/{event_id}` | Yes | Owning organizer or admin |
| POST | `/api/v1/events/{event_id}/publish` | Yes | Owning organizer or admin |
| POST | `/api/v1/events/{event_id}/cancel` | Yes | Owning organizer or admin |
| GET | `/api/v1/events/{event_id}/sales` | Yes | Owning organizer or admin |
| GET | `/api/v1/events/{event_id}/ticket-types` | Optional | Public for published events; drafts only for the owning organizer or admin |
| POST | `/api/v1/events/{event_id}/ticket-types` | Yes | Owning organizer or admin |
| PATCH | `/api/v1/ticket-types/{ticket_type_id}` | Yes | Owning organizer or admin |
| DELETE | `/api/v1/ticket-types/{ticket_type_id}` | Yes | Owning organizer or admin |
| PATCH | `/api/v1/events/{event_id}/ticket-types/{ticket_type_id}` | Yes | Owning organizer or admin |
| DELETE | `/api/v1/events/{event_id}/ticket-types/{ticket_type_id}` | Yes | Owning organizer or admin |
| POST | `/api/v1/bookings` | Yes | Any authenticated user (normally an attendee) |
| GET | `/api/v1/bookings` | Yes | Any authenticated user (own bookings only) |
| GET | `/api/v1/bookings/{booking_id}` | Yes | Booking owner or admin |
| POST | `/api/v1/bookings/{booking_id}/cancel` | Yes | Booking owner or admin |
| POST | `/api/v1/bookings/{booking_id}/pay` | Yes + `Idempotency-Key` header | Booking owner |
| GET | `/api/v1/payments/{payment_id}` | Yes | Booking owner or admin |
| GET | `/api/v1/tickets` | Yes | Any authenticated user (own tickets only) |
| GET | `/api/v1/tickets/{ticket_id}` | Yes | Ticket owner or admin |
| POST | `/api/v1/tickets/check-in` | Yes | The ticket's event's owning organizer or admin (owners of other events get `403 not_event_owner`; attendees get `403 forbidden`) |
| POST | `/api/v1/ai/recommendations` | Yes | Attendee only (organizers/admins get `403 forbidden`) |
| POST | `/api/v1/ai/events/{event_id}/ask` | Yes | Attendee only |
| POST | `/api/v1/ai/event-description` | Yes | Owning organizer or admin |

## Test commands

### Unit and integration tests (pytest)

Tests run against a PostgreSQL database derived from `DATABASE_URL` with a
`_test` suffix (override with `TEST_DATABASE_URL`):

```bash
uv run pytest
uv run pytest -q tests/test_seed.py tests/test_bookings.py
```

### End-to-end HTTP tests

`scripts/e2e_test.py` creates a separate throwaway database
(`<database>_e2e`, or `E2E_DATABASE_URL`), applies migrations, seeds it,
starts the API plus a local OpenAI-compatible LLM stub and an API instance
without an LLM key, and exercises every operation in `/openapi.json` with
`httpx`. The real AI success path calls the configured provider once per AI
endpoint; failure paths use the stub. It writes a Markdown report to
`/tmp/opencode/e2e-report.md` (override with `--report`) and drops the
throwaway database unless `--keep-db` is passed:

```bash
uv run python -m scripts.e2e_test
```

### Lint and formatting

```bash
uv run ruff check .
uv run ruff format --check .
```

## Results

- `pytest`: **86 passed**
- `scripts/e2e_test.py`: **237 checks passed, 0 failed**, **41/41 OpenAPI
  operations covered**
- `ruff check` / `ruff format --check`: clean

### End-to-end endpoint results

| Method | Path | Roles | Cases tested | Result |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/categories` | public | list categories | PASS |
| GET | `/api/v1/events` | public | list published events<br>filter by city<br>filter by category slug<br>filter by category id<br>filter by date range<br>invalid page number<br>page size above the maximum<br>search by text<br>search with no matches | PASS |
| GET | `/api/v1/events/{identifier}` | admin, organizer, public | read a draft event by slug<br>read a completed event by slug<br>draft event is hidden from the public<br>owner can read a draft by id<br>owner can read a draft by slug<br>unknown event slug<br>published event is visible by slug<br>read another seeded event | PASS |
| GET | `/api/v1/events/{event_id}/ticket-types` | organizer, public | list ticket types for a seeded concert<br>list ticket types<br>draft ticket types are hidden from the public<br>owner can list draft ticket types<br>last seat is now reserved | PASS |
| GET | `/api/v1/bookings` | attendee | list seeded bookings<br>list own bookings<br>filter by status | PASS |
| GET | `/` | public | welcome message | PASS |
| GET | `/health` | public | health check with database | PASS |
| POST | `/api/v1/auth/register` | public | register a new attendee<br>duplicate email<br>invalid email and short password<br>cannot self-assign a role<br>blank full name | PASS |
| POST | `/api/v1/auth/login` | public | valid credentials<br>wrong password<br>unknown email<br>deactivated user cannot log in<br>reactivated user can log in | PASS |
| GET | `/api/v1/auth/me` | admin, attendee, public | read current user<br>missing access token<br>malformed access token<br>admin identity<br>deactivated user's access token is rejected | PASS |
| POST | `/api/v1/auth/refresh` | public | rotate refresh token<br>reuse a rotated refresh token<br>refresh token reuse after logout | PASS |
| POST | `/api/v1/auth/logout` | public | logout revokes the refresh token<br>logout without a token | PASS |
| GET | `/api/v1/users` | admin, attendee, public | list users<br>attendee cannot list users<br>missing token | PASS |
| GET | `/api/v1/users/{user_id}` | admin, attendee | get one user<br>unknown user<br>attendee cannot read another user | PASS |
| PATCH | `/api/v1/users/{user_id}/role` | admin, attendee | promote an attendee to organizer<br>demote an organizer back to attendee<br>admin cannot demote self<br>invalid role<br>unknown user<br>attendee cannot change roles | PASS |
| GET | `/api/v1/events/mine` | attendee, organizer | promoted user can manage events<br>list own events<br>attendee cannot list organizer events | PASS |
| PATCH | `/api/v1/users/{user_id}/active` | admin, attendee | deactivate a user<br>reactivate a user<br>admin cannot deactivate self<br>unknown user<br>attendee cannot deactivate users | PASS |
| POST | `/api/v1/categories` | admin, attendee, public | create a category<br>duplicate name<br>blank name<br>attendee cannot create categories<br>missing token | PASS |
| PATCH | `/api/v1/categories/{category_id}` | admin | rename a category<br>rename to an existing name<br>unknown category<br>blank name | PASS |
| DELETE | `/api/v1/categories/{category_id}` | admin, attendee | delete an unused category<br>delete an unknown category<br>category still used by events<br>attendee cannot delete categories | PASS |
| POST | `/api/v1/events` | attendee, organizer, public | create a draft event<br>create a draft event for visibility tests<br>create a second draft event<br>create an event that already started<br>unknown category<br>attendee cannot create events<br>ends_at before starts_at<br>blank title<br>missing token<br>create an event for cancellation | PASS |
| PATCH | `/api/v1/events/{event_id}` | organizer | update an owned draft<br>another organizer cannot update it<br>unknown event<br>blank title<br>starts_at after ends_at<br>completed events are read-only<br>cancelled events are read-only | PASS |
| POST | `/api/v1/events/{event_id}/publish` | organizer | publish a draft<br>publish twice<br>another organizer cannot publish<br>unknown event<br>completed events cannot be published<br>publish the already-started event<br>publish the cancellation event<br>cancelled events cannot be published | PASS |
| POST | `/api/v1/events/{event_id}/ticket-types` | organizer | create a regular ticket type<br>create the last available seat<br>create a ticket type with closed sales<br>create a ticket type to delete<br>create another ticket type to delete<br>duplicate ticket type name<br>blank ticket type name<br>sales window ends before it starts<br>another organizer cannot add ticket types<br>unknown event<br>create a ticket type for the draft event<br>create a ticket type for the other event<br>create a ticket type for the started event<br>add a ticket type to the cancellation event | PASS |
| PATCH | `/api/v1/ticket-types/{ticket_type_id}` | organizer | rename a ticket type directly<br>unknown ticket type<br>quantity_total cannot drop below sold | PASS |
| PATCH | `/api/v1/events/{event_id}/ticket-types/{ticket_type_id}` | organizer | update a nested ticket type<br>ticket type does not belong to the event<br>invalid sales window on update | PASS |
| DELETE | `/api/v1/events/{event_id}/ticket-types/{ticket_type_id}` | organizer | delete a nested ticket type | PASS |
| DELETE | `/api/v1/ticket-types/{ticket_type_id}` | organizer | delete a ticket type directly<br>delete an unknown ticket type<br>cannot delete a ticket type with sales | PASS |
| POST | `/api/v1/bookings` | attendee | book two tickets<br>book a second hold<br>book a ticket to refund<br>book a ticket that will expire<br>exceeds max per booking<br>sales window is closed<br>two concurrent bookings for the last ticket<br>insufficient tickets<br>unknown event<br>unknown ticket type<br>ticket type from another event<br>duplicate ticket types in one booking<br>zero quantity<br>draft event is not bookable<br>event has already started<br>book a ticket on the cancellation event | PASS |
| GET | `/api/v1/bookings/{booking_id}` | admin, attendee, public | get own booking<br>admin can read any booking<br>another attendee cannot read it<br>unknown booking<br>missing token<br>expired booking is marked expired<br>event cancellation cancels bookings | PASS |
| POST | `/api/v1/bookings/{booking_id}/pay` | attendee | missing Idempotency-Key<br>pay a booking<br>same key returns the same payment<br>reuse a key for another booking<br>blank Idempotency-Key<br>Idempotency-Key over 128 characters<br>another attendee cannot pay it<br>already confirmed<br>cannot pay a cancelled booking<br>pay the refundable booking<br>cannot pay an expired booking<br>pay the cancellation event ticket | PASS |
| GET | `/api/v1/payments/{payment_id}` | admin, attendee, public | get own payment<br>admin can read any payment<br>another attendee cannot read it<br>unknown payment<br>missing token<br>payment is refunded<br>event cancellation refunds payments | PASS |
| GET | `/api/v1/tickets` | attendee | list own tickets<br>filter tickets by event<br>filter tickets by status<br>tickets are cancelled with the booking<br>event cancellation cancels tickets | PASS |
| GET | `/api/v1/tickets/{ticket_id}` | attendee, public | get own ticket<br>another attendee cannot read it<br>unknown ticket<br>missing token | PASS |
| POST | `/api/v1/tickets/check-in` | admin, attendee, organizer | another event's organizer cannot check in<br>attendee cannot check in<br>unknown ticket code<br>code too short<br>event organizer checks in a ticket<br>double check-in<br>cancelled tickets cannot be checked in | PASS |
| POST | `/api/v1/bookings/{booking_id}/cancel` | attendee | cancel an unpaid hold<br>cancel twice<br>cancel a paid booking<br>cannot cancel an expired booking<br>cancellation closes when the event starts | PASS |
| GET | `/api/v1/events/{event_id}/sales` | admin, attendee, organizer, public | event sales summary<br>admin can read sales<br>another organizer cannot read sales<br>attendee cannot read sales<br>unknown event<br>missing token<br>refund is visible in sales | PASS |
| POST | `/api/v1/events/{event_id}/cancel` | attendee, organizer | cancel an event<br>cancel twice<br>attendee cannot cancel events<br>unknown event<br>completed events cannot be cancelled<br>another organizer cannot cancel | PASS |
| POST | `/api/v1/ai/recommendations` | attendee, organizer, public | real LLM: recommend concerts<br>missing token<br>organizers cannot ask for recommendations<br>blank preferences<br>limit below 1<br>limit above 10<br>date range is reversed<br>preferences exceed the length limit<br>tenth request inside the window is allowed<br>eleventh request in a minute is throttled<br>invalid JSON from the model<br>unknown event ids are dropped<br>missing API key | PASS |
| POST | `/api/v1/ai/events/{event_id}/ask` | attendee, organizer, public | real LLM: answer an event question<br>missing token<br>organizers cannot use attendee question mode<br>unknown event<br>draft event is not answerable<br>blank question<br>question exceeds the length limit<br>provider failure | PASS |
| POST | `/api/v1/ai/event-description` | attendee, organizer, public | real LLM: draft an event description<br>missing token<br>attendees cannot draft descriptions<br>only the owning organizer can draft<br>unknown event<br>blank tone<br>tone exceeds 120 characters<br>notes exceed the length limit<br>malformed event id<br>empty model reply | PASS |

Every endpoint was also exercised for its relevant failure modes: missing or
malformed auth (401), role and ownership violations (403), unknown resources
(404), state conflicts (409) and validation errors (422). Specific edge cases
included a duplicate `Idempotency-Key` (returns the same payment), reuse of
an idempotency key for another booking, double check-in, a cancelled ticket
check-in, expired booking payment, two concurrent bookings for the last
remaining seat (exactly one 201 and one 409), refresh-token replay after
rotation and refresh-token reuse after logout, and AI rate limiting (429 with
`Retry-After`).

## Bugs found and fixed

| Bug | Fix |
| --- | --- |
| Whitespace-only strings passed `min_length` validation for category names, event title/description/venue/city, ticket-type names and registration full name/phone. | Added strip-and-reject validators in `app/schemas/category.py`, `event.py`, `ticket_type.py` and `auth.py`; blank values now return `422 validation_error`. |
| AI concert recommendation hard-coded the category slug `concerts`, which did not match the seeded category slug `concert` (from name "Concert"), so recommendations could find no candidates. | Changed `CONCERT_CATEGORY_SLUG` to `concert` in `app/services/ai_service.py` and updated the AI tests. |
| An attendee calling `POST /api/v1/tickets/check-in` received `403 not_event_owner`, the same code as an organizer of a different event, instead of a role-permission error. | `check_in_ticket` now returns `403 forbidden` for attendees before the event-owner check; pytest assertions strengthened. |
| The previous seed created legacy rows and could not be rerun safely; `SEED_*` environment variables were documented but no longer part of the design, and the seed did not guard production. | Rewrote `scripts/seed.py` to be deterministic and idempotent with production refusal, recompute `quantity_sold`, added `ENVIRONMENT` to settings/`.env.example`, and added `tests/test_seed.py`. |

Test-harness issues fixed while building the E2E suite (not application bugs):
the search assertion now runs after the event is published, publish URLs
include the `/publish` suffix, and the blank-header case uses an empty
`Idempotency-Key` value because the HTTP client rejects whitespace-only
header values.

## curl examples

Register an attendee:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"full_name":"Test Attendee","email":"new-attendee@example.com","phone":"+250788000111","password":"Password123!"}'
```

Log in (use a seeded account or the one just registered):

```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"attendee1@example.com","password":"Attendee123!"}'
```

Book tickets and pay for the booking (replace the tokens and IDs with values
from your login, `GET /api/v1/events` and
`GET /api/v1/events/{event_id}/ticket-types` responses):

```bash
# 1. Book (returns the pending booking id)
curl -X POST http://127.0.0.1:8000/api/v1/bookings \
  -H "Authorization: Bearer <access_token>" \
  -H 'Content-Type: application/json' \
  -d '{"event_id":"<event_id>","items":[{"ticket_type_id":"<ticket_type_id>","quantity":1}]}'

# 2. Pay with an Idempotency-Key (repeating the same key returns the same payment)
curl -X POST http://127.0.0.1:8000/api/v1/bookings/<booking_id>/pay \
  -H "Authorization: Bearer <access_token>" \
  -H "Idempotency-Key: 8f6c2f0a-4a1d-4f6e-9a2b-6d3c1e7b8a90"
```
