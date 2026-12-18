# Testing and endpoint testing data

This document contains the development dataset, the role/access rules, sample
testing data for every endpoint, a complete ordered curl walkthrough, the
automated test commands and the bugs found while testing.

For a Swagger-style numbered testing flow (register, login, **Authorize**, and
step-by-step requests), see [TESTING_FLOW.md](TESTING_FLOW.md).

The API base URL is written as `BASE_URL` below. Use either:

```bash
BASE_URL=http://127.0.0.1:8000
# or the deployed API:
# BASE_URL=https://event-ticket-booking-zggj.onrender.com
```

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

These credentials are for development only. Never use them in production.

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

### Useful seeded records

| Record | Value used in tests |
| --- | --- |
| Category | `Concert` (slug `concert`) |
| Published concert | `nyamirambo-jazz-evening` — “Nyamirambo Jazz Evening”, Kigali |
| Seeded concert ticket types | `Regular` (8000.00 RWF, 120 total, 4 sold) and `Front Row` (20000.00 RWF, 30 total, 0 sold) |
| Draft event | `kigali-arts-expo` |
| Completed event | `muhanga-cultural-night` |
| Cancelled event | `lake-kivu-festival` |

## Access model

There are three authenticated roles:

- **Public** — no login required.
- **Attendee** — any authenticated attendee; owns their bookings and tickets.
- **Organizer** — manages their own events, ticket types, sales and check-ins.
- **Admin** — manages users, roles, categories and all events; can read any
  booking, payment, ticket or sales summary.

Ownership rules matter:

- Organizers can only manage their own events and ticket types.
- Attendees can only read and manage their own bookings and tickets.
- A ticket can be checked in only by the organizer who owns its event or an
  admin.
- Attendee AI endpoints reject organizers and admins with `403 forbidden`.
- Event description drafting is allowed only for the owning organizer or an
  admin.

## Endpoint testing data (all 41 operations)

Every operation exposed by `/openapi.json` is listed below with the role that
should access it, sample test data and the expected result.

### Placeholders

The sample data uses values returned by earlier calls:

| Placeholder | Comes from |
| --- | --- |
| `<ADMIN_TOKEN>` | Login as `admin@example.com` |
| `<ORG_TOKEN>` | Login as `organizer@example.com` |
| `<ATT_TOKEN>` | Login as `attendee1@example.com` |
| `<NEW_USER_ID>` | `POST /api/v1/auth/register` response `id` |
| `<CAT_ID>` | `GET /api/v1/categories` — the `Concert` category `id` |
| `<CAT_NEW>` | `POST /api/v1/categories` response `id` |
| `<EVENT_ID>` | `POST /api/v1/events` response `id` |
| `<JAZZ_ID>` | `GET /api/v1/events/nyamirambo-jazz-evening` response `id` |
| `<TT_ID>` | `POST /api/v1/events/{event_id}/ticket-types` response `id` |
| `<TMPA>`, `<TMPB>` | Temporary ticket-type `id`s created for delete tests |
| `<BOOKING_ID>` | `POST /api/v1/bookings` response `id` |
| `<BOOKING2>` | Second booking created for the cancel test |
| `<PAYMENT_ID>` | `POST /api/v1/bookings/{booking_id}/pay` response `id` |
| `<TICKET_ID>` | First item in `GET /api/v1/tickets` response `items[].id` |
| `<TICKET_CODE>` | First item in `GET /api/v1/tickets` response `items[].code` |
| `<IDEMPOTENCY_KEY>` | Any unique value, e.g. `walkthrough-pay-2026-01-01` |

Use future timestamps with a timezone for event and ticket-type data. The
walkthrough below generates them automatically.

### Health

| Method | Path | Who can access | Sample testing data | Expected result |
| --- | --- | --- | --- | --- |
| GET | `/` | Public | No parameters | `200` welcome message |
| GET | `/health` | Public | No parameters | `200` `{"status":"ok","database":"ok"}`; `503 service_unavailable` if PostgreSQL is unreachable |

### Authentication

| Method | Path | Who can access | Sample testing data | Expected result |
| --- | --- | --- | --- | --- |
| POST | `/api/v1/auth/register` | Public | `{"full_name":"Walkthrough User","email":"walkthrough-<timestamp>@example.com","phone":"+250788000111","password":"Password123!"}` | `201`; role is always `attendee`; copy `id` |
| POST | `/api/v1/auth/login` | Public | `{"email":"walkthrough-<timestamp>@example.com","password":"Password123!"}` or a seeded account | `200`; access token and refresh token |
| POST | `/api/v1/auth/refresh` | Public with a valid refresh token | `{"refresh_token":"<REFRESH>"}` | `200`; new access/refresh pair; old refresh token is invalid |
| POST | `/api/v1/auth/logout` | Public with a refresh token | `{"refresh_token":"<REFRESH>"}` | `204`; refresh token revoked |
| GET | `/api/v1/auth/me` | Any authenticated user | Header `Authorization: Bearer <ACCESS>` | `200`; current user profile |

### Users — admin only

| Method | Path | Who can access | Sample testing data | Expected result |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/users` | Admin | `?page=1&page_size=100` | `200`; paginated users |
| GET | `/api/v1/users/{user_id}` | Admin | `user_id=<NEW_USER_ID>` | `200`; one user |
| PATCH | `/api/v1/users/{user_id}/role` | Admin | `{"role":"organizer"}` | `200`; role becomes `organizer`; admin cannot change own role |
| PATCH | `/api/v1/users/{user_id}/active` | Admin | `{"is_active":false}` then `{"is_active":true}` | `200`; account deactivated then reactivated; admin cannot deactivate self |

### Categories

| Method | Path | Who can access | Sample testing data | Expected result |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/categories` | Public | No parameters | `200`; list of categories; copy the `Concert` `id` as `<CAT_ID>` |
| POST | `/api/v1/categories` | Admin | `{"name":"Walkthrough Category <timestamp>"}` | `201`; copy `id` as `<CAT_NEW>`; duplicate name returns `409` |
| PATCH | `/api/v1/categories/{category_id}` | Admin | `{"name":"Walkthrough Category Updated <timestamp>"}` | `200`; updated name/slug |
| DELETE | `/api/v1/categories/{category_id}` | Admin | `category_id=<CAT_NEW>` | `204`; deleting a category in use returns `409` |

### Events

| Method | Path | Who can access | Sample testing data | Expected result |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/events` | Public | `?city=Kigali&category=concert&search=Walkthrough&page=1&page_size=10` | `200`; paginated published events |
| GET | `/api/v1/events/mine` | Organizer or admin | Header `Authorization: Bearer <ORG_TOKEN>`; optional `?status=draft&page_size=100` | `200`; organizer’s own events (admin sees all) |
| GET | `/api/v1/events/{identifier}` | Public for published; owner/admin for drafts | `identifier=nyamirambo-jazz-evening` or `identifier=<EVENT_ID>` | `200` event detail; copy `JAZZ_ID`; draft without owner token returns `404` |
| POST | `/api/v1/events` | Organizer or admin | Body below | `201`; status `draft`; copy `id` as `<EVENT_ID>` |
| PATCH | `/api/v1/events/{event_id}` | Owning organizer or admin | `{"venue":"Kigali Convention Centre, Auditorium"}` | `200`; updated venue; other organizer gets `403` |
| POST | `/api/v1/events/{event_id}/publish` | Owning organizer or admin | `event_id=<EVENT_ID>` | `200`; status `published`; publishing twice returns `409` |
| POST | `/api/v1/events/{event_id}/cancel` | Owning organizer or admin | `event_id=<EVENT_ID>` | `200`; status `cancelled`; bookings/tickets cancelled and paid payments refunded |
| GET | `/api/v1/events/{event_id}/sales` | Owning organizer or admin | `event_id=<EVENT_ID>` | `200`; tickets sold, gross revenue and net revenue |

**Sample event body** (`POST /api/v1/events`):

```json
{
  "category_id": "<CAT_ID>",
  "title": "Walkthrough Live Concert",
  "description": "An evening of live Rwandan music and dance for the walkthrough.",
  "venue": "Kigali Convention Centre",
  "city": "Kigali",
  "starts_at": "2027-06-15T18:00:00+00:00",
  "ends_at": "2027-06-15T22:00:00+00:00"
}
```

### Ticket types

| Method | Path | Who can access | Sample testing data | Expected result |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/events/{event_id}/ticket-types` | Public for published events; owner/admin for drafts | `event_id=<EVENT_ID>` | `200`; list with `available_quantity` |
| POST | `/api/v1/events/{event_id}/ticket-types` | Owning organizer or admin | Body below | `201`; copy `id` as `<TT_ID>` |
| PATCH | `/api/v1/ticket-types/{ticket_type_id}` | Owning organizer or admin | `{"price":"5500.00"}` | `200`; updated price |
| DELETE | `/api/v1/ticket-types/{ticket_type_id}` | Owning organizer or admin | `ticket_type_id=<TMPB>` | `204`; ticket types with sold/reserved tickets return `409` |
| PATCH | `/api/v1/events/{event_id}/ticket-types/{ticket_type_id}` | Owning organizer or admin | `{"quantity_total":60}` | `200`; updated quantity; ticket type must belong to the event |
| DELETE | `/api/v1/events/{event_id}/ticket-types/{ticket_type_id}` | Owning organizer or admin | `event_id=<EVENT_ID>`, `ticket_type_id=<TMPA>` | `204`; nested delete succeeds |

**Sample ticket-type body** (`POST /api/v1/events/{event_id}/ticket-types`):

```json
{
  "name": "Standard",
  "price": "5000.00",
  "currency": "RWF",
  "quantity_total": 50,
  "max_per_booking": 4,
  "sales_start_at": "2026-12-01T00:00:00+00:00",
  "sales_end_at": "2027-06-14T00:00:00+00:00"
}
```

For the temporary delete tests, use the same shape with `"name":"Temp A"` or
`"name":"Temp B"`, `"price":"1000.00"`, `"quantity_total":5` and
`"max_per_booking":2`.

### Bookings

| Method | Path | Who can access | Sample testing data | Expected result |
| --- | --- | --- | --- | --- |
| POST | `/api/v1/bookings` | Any authenticated user, normally attendee | Body below | `201`; status `pending`; copy `id` as `<BOOKING_ID>`; over-capacity/closed sales return `409`/`422` |
| GET | `/api/v1/bookings` | Any authenticated user; own bookings only | `?status=pending&page=1&page_size=20` | `200`; own bookings only |
| GET | `/api/v1/bookings/{booking_id}` | Booking owner or admin | `booking_id=<BOOKING_ID>` | `200`; booking with items and event; another attendee gets `403` |
| POST | `/api/v1/bookings/{booking_id}/cancel` | Booking owner or admin | `booking_id=<BOOKING2>` | `200`; status `cancelled`; seats released |
| POST | `/api/v1/bookings/{booking_id}/pay` | Booking owner | Header `Idempotency-Key: <IDEMPOTENCY_KEY>` | `200`; payment `succeeded`; copy `PAYMENT_ID`; same key returns same payment |

**Sample booking body** (`POST /api/v1/bookings`):

```json
{
  "event_id": "<EVENT_ID>",
  "items": [
    {
      "ticket_type_id": "<TT_ID>",
      "quantity": 2
    }
  ]
}
```

### Payments

| Method | Path | Who can access | Sample testing data | Expected result |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/payments/{payment_id}` | Booking owner or admin | `payment_id=<PAYMENT_ID>` | `200`; payment status/amount; another attendee gets `403` |

### Tickets

| Method | Path | Who can access | Sample testing data | Expected result |
| --- | --- | --- | --- | --- |
| GET | `/api/v1/tickets` | Any authenticated user; own tickets only | `?event_id=<EVENT_ID>&status=valid&page=1&page_size=20` | `200`; own tickets; copy first ticket `id` and `code` |
| GET | `/api/v1/tickets/{ticket_id}` | Ticket owner or admin | `ticket_id=<TICKET_ID>` | `200`; ticket detail |
| POST | `/api/v1/tickets/check-in` | Event’s owning organizer or admin | `{"code":"<TICKET_CODE>"}` | `200`; status `used`; second attempt returns `409`; attendee gets `403 forbidden` |

### AI

| Method | Path | Who can access | Sample testing data | Expected result |
| --- | --- | --- | --- | --- |
| POST | `/api/v1/ai/recommendations` | Attendee only | Body below | `200`; ranked recommendations and `candidates_considered`; `503` if no LLM key; organizers/admins get `403` |
| POST | `/api/v1/ai/events/{event_id}/ask` | Attendee only | `event_id=<JAZZ_ID>`, `{"question":"When and where does this event take place, and what do tickets cost?"}` | `200`; `answer` and `answered`; draft events return `404` |
| POST | `/api/v1/ai/event-description` | Owning organizer or admin | `{"event_id":"<EVENT_ID>","tone":"warm and energetic","notes":"Mention the live band and local food"}` | `200`; suggested `title` and `description`; draft is not saved |

**Sample recommendation body:**

```json
{
  "preferences": "I like live jazz and gospel concerts",
  "city": "Kigali",
  "max_price": "20000.00",
  "limit": 3
}
```

## Complete ordered curl walkthrough

This sequence exercises all 41 operations. It uses `jq` to copy IDs and tokens
from responses. Run it from a shell after the seed and a running API.

```bash
BASE_URL=${BASE_URL:-http://127.0.0.1:8000}
LAST=/tmp/event-booking-last.json
STAMP=$(date +%s)
EMAIL="walkthrough-${STAMP}@example.com"
IDEMPOTENCY_KEY="walkthrough-pay-${STAMP}"

req() {
  local status
  status=$(curl -sS --max-time 90 -o "$LAST" -w "%{http_code}" "$@")
  echo "HTTP $status"
  jq . "$LAST" 2>/dev/null || cat "$LAST"
}

j() { jq -r "$1" "$LAST"; }

START=$(date -u -d '+30 days' +%Y-%m-%dT%H:%M:%SZ)
END=$(date -u -d '+30 days +4 hours' +%Y-%m-%dT%H:%M:%SZ)
SALES_START=$(date -u -d '-1 day' +%Y-%m-%dT%H:%M:%SZ)
SALES_END=$(date -u -d '+29 days' +%Y-%m-%dT%H:%M:%SZ)
```

### 1. Health

```bash
req "$BASE_URL/"
# 200 {"message":"Welcome to EVENT BOOKING"}

req "$BASE_URL/health"
# 200 {"status":"ok","database":"ok"}
```

### 2. Register, login, refresh, logout and profile

```bash
# Register a fresh attendee
req -X POST "$BASE_URL/api/v1/auth/register" \
  -H 'Content-Type: application/json' \
  -d "{\"full_name\":\"Walkthrough User\",\"email\":\"$EMAIL\",\"phone\":\"+250788000111\",\"password\":\"Password123!\"}"
NEW_USER_ID=$(j '.id')
# 201, role=attendee

# Login the new attendee
req -X POST "$BASE_URL/api/v1/auth/login" \
  -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"password\":\"Password123!\"}"
ACCESS=$(j '.access_token')
REFRESH=$(j '.refresh_token')
# 200

# Current profile
req "$BASE_URL/api/v1/auth/me" -H "Authorization: Bearer $ACCESS"
# 200

# Rotate the refresh token
req -X POST "$BASE_URL/api/v1/auth/refresh" \
  -H 'Content-Type: application/json' \
  -d "{\"refresh_token\":\"$REFRESH\"}"
ACCESS=$(j '.access_token')
REFRESH=$(j '.refresh_token')
# 200; the old refresh token is now invalid

# Log out and revoke the refresh token
req -X POST "$BASE_URL/api/v1/auth/logout" \
  -H 'Content-Type: application/json' \
  -d "{\"refresh_token\":\"$REFRESH\"}"
# 204
```

### 3. Login the seeded roles

```bash
for pair in \
  "admin@example.com:Admin123!:ADMIN" \
  "organizer@example.com:Organizer123!:ORG" \
  "attendee1@example.com:Attendee123!:ATT"; do
  IFS=: read -r email pass var <<< "$pair"
  req -X POST "$BASE_URL/api/v1/auth/login" \
    -H 'Content-Type: application/json' \
    -d "{\"email\":\"$email\",\"password\":\"$pass\"}"
  token=$(j '.access_token')
  eval "${var}_TOKEN=\"$token\""
done
```

### 4. Admin user management

```bash
req "$BASE_URL/api/v1/users?page=1&page_size=100" \
  -H "Authorization: Bearer $ADMIN_TOKEN"
# 200

req "$BASE_URL/api/v1/users/$NEW_USER_ID" \
  -H "Authorization: Bearer $ADMIN_TOKEN"
# 200

req -X PATCH "$BASE_URL/api/v1/users/$NEW_USER_ID/role" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"role":"organizer"}'
# 200, role=organizer

req -X PATCH "$BASE_URL/api/v1/users/$NEW_USER_ID/active" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"is_active":false}'
# 200, is_active=false

req -X PATCH "$BASE_URL/api/v1/users/$NEW_USER_ID/active" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"is_active":true}'
# 200, is_active=true
```

### 5. Categories

```bash
req "$BASE_URL/api/v1/categories"
CAT_ID=$(jq -r '.[] | select(.name=="Concert") | .id' "$LAST")
# 200; CAT_ID is the seeded Concert category

req -X POST "$BASE_URL/api/v1/categories" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"name\":\"Walkthrough Category $STAMP\"}"
CAT_NEW=$(j '.id')
# 201

req -X PATCH "$BASE_URL/api/v1/categories/$CAT_NEW" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"name\":\"Walkthrough Category Updated $STAMP\"}"
# 200

req -X DELETE "$BASE_URL/api/v1/categories/$CAT_NEW" \
  -H "Authorization: Bearer $ADMIN_TOKEN"
# 204
```

### 6. Events

```bash
req -X POST "$BASE_URL/api/v1/events" \
  -H "Authorization: Bearer $ORG_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"category_id\":\"$CAT_ID\",\"title\":\"Walkthrough Live Concert $STAMP\",\"description\":\"An evening of live Rwandan music and dance for the walkthrough.\",\"venue\":\"Kigali Convention Centre\",\"city\":\"Kigali\",\"starts_at\":\"$START\",\"ends_at\":\"$END\"}"
EVENT_ID=$(j '.id')
# 201, status=draft

req "$BASE_URL/api/v1/events/mine?page_size=100" \
  -H "Authorization: Bearer $ORG_TOKEN"
# 200

req -X PATCH "$BASE_URL/api/v1/events/$EVENT_ID" \
  -H "Authorization: Bearer $ORG_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"venue":"Kigali Convention Centre, Auditorium"}'
# 200

req -X POST "$BASE_URL/api/v1/events/$EVENT_ID/publish" \
  -H "Authorization: Bearer $ORG_TOKEN"
# 200, status=published

req "$BASE_URL/api/v1/events?city=Kigali&category=concert&search=Walkthrough&page=1&page_size=10"
# 200

req "$BASE_URL/api/v1/events/nyamirambo-jazz-evening"
JAZZ_ID=$(j '.id')
# 200
```

### 7. Ticket types

```bash
req -X POST "$BASE_URL/api/v1/events/$EVENT_ID/ticket-types" \
  -H "Authorization: Bearer $ORG_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"name\":\"Standard\",\"price\":\"5000.00\",\"currency\":\"RWF\",\"quantity_total\":50,\"max_per_booking\":4,\"sales_start_at\":\"$SALES_START\",\"sales_end_at\":\"$SALES_END\"}"
TT_ID=$(j '.id')
# 201

req "$BASE_URL/api/v1/events/$EVENT_ID/ticket-types"
# 200

req -X PATCH "$BASE_URL/api/v1/ticket-types/$TT_ID" \
  -H "Authorization: Bearer $ORG_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"price":"5500.00"}'
# 200

req -X PATCH "$BASE_URL/api/v1/events/$EVENT_ID/ticket-types/$TT_ID" \
  -H "Authorization: Bearer $ORG_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"quantity_total":60}'
# 200

# Temporary ticket type A, deleted through the nested route
req -X POST "$BASE_URL/api/v1/events/$EVENT_ID/ticket-types" \
  -H "Authorization: Bearer $ORG_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"name\":\"Temp A\",\"price\":\"1000.00\",\"currency\":\"RWF\",\"quantity_total\":5,\"max_per_booking\":2,\"sales_start_at\":\"$SALES_START\",\"sales_end_at\":\"$SALES_END\"}"
TMPA=$(j '.id')

req -X DELETE "$BASE_URL/api/v1/events/$EVENT_ID/ticket-types/$TMPA" \
  -H "Authorization: Bearer $ORG_TOKEN"
# 204

# Temporary ticket type B, deleted through the direct route
req -X POST "$BASE_URL/api/v1/events/$EVENT_ID/ticket-types" \
  -H "Authorization: Bearer $ORG_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"name\":\"Temp B\",\"price\":\"1000.00\",\"currency\":\"RWF\",\"quantity_total\":5,\"max_per_booking\":2,\"sales_start_at\":\"$SALES_START\",\"sales_end_at\":\"$SALES_END\"}"
TMPB=$(j '.id')

req -X DELETE "$BASE_URL/api/v1/ticket-types/$TMPB" \
  -H "Authorization: Bearer $ORG_TOKEN"
# 204
```

### 8. Booking, payment and tickets

```bash
# Book two tickets as an attendee
req -X POST "$BASE_URL/api/v1/bookings" \
  -H "Authorization: Bearer $ATT_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"event_id\":\"$EVENT_ID\",\"items\":[{\"ticket_type_id\":\"$TT_ID\",\"quantity\":2}]}"
BOOKING_ID=$(j '.id')
# 201, status=pending

req "$BASE_URL/api/v1/bookings?status=pending&page=1&page_size=20" \
  -H "Authorization: Bearer $ATT_TOKEN"
# 200

req "$BASE_URL/api/v1/bookings/$BOOKING_ID" \
  -H "Authorization: Bearer $ATT_TOKEN"
# 200

# Pay with an idempotency key; repeating the same key returns the same payment
req -X POST "$BASE_URL/api/v1/bookings/$BOOKING_ID/pay" \
  -H "Authorization: Bearer $ATT_TOKEN" \
  -H "Idempotency-Key: $IDEMPOTENCY_KEY"
PAYMENT_ID=$(j '.id')
# 200, status=succeeded

req "$BASE_URL/api/v1/payments/$PAYMENT_ID" \
  -H "Authorization: Bearer $ATT_TOKEN"
# 200

req "$BASE_URL/api/v1/tickets?event_id=$EVENT_ID&status=valid&page=1&page_size=20" \
  -H "Authorization: Bearer $ATT_TOKEN"
TICKET_ID=$(j '.items[0].id')
TICKET_CODE=$(j '.items[0].code')
# 200

req "$BASE_URL/api/v1/tickets/$TICKET_ID" \
  -H "Authorization: Bearer $ATT_TOKEN"
# 200

# Only the event owner or an admin can check in the ticket
req -X POST "$BASE_URL/api/v1/tickets/check-in" \
  -H "Authorization: Bearer $ORG_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"code\":\"$TICKET_CODE\"}"
# 200, status=used

# Book one more ticket, then cancel the unpaid hold
req -X POST "$BASE_URL/api/v1/bookings" \
  -H "Authorization: Bearer $ATT_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"event_id\":\"$EVENT_ID\",\"items\":[{\"ticket_type_id\":\"$TT_ID\",\"quantity\":1}]}"
BOOKING2=$(j '.id')
# 201, status=pending

req -X POST "$BASE_URL/api/v1/bookings/$BOOKING2/cancel" \
  -H "Authorization: Bearer $ATT_TOKEN"
# 200, status=cancelled
```

### 9. Sales summary

```bash
req "$BASE_URL/api/v1/events/$EVENT_ID/sales" \
  -H "Authorization: Bearer $ORG_TOKEN"
# 200; tickets_sold, gross_revenue, net_revenue
```

### 10. AI endpoints

```bash
req -X POST "$BASE_URL/api/v1/ai/recommendations" \
  -H "Authorization: Bearer $ATT_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"preferences":"I like live jazz and gospel concerts","city":"Kigali","max_price":"20000.00","limit":3}'
# 200; recommendations and candidates_considered
# 503 if LLM_API_KEY is not configured

req -X POST "$BASE_URL/api/v1/ai/events/$JAZZ_ID/ask" \
  -H "Authorization: Bearer $ATT_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"question":"When and where does this event take place, and what do tickets cost?"}'
# 200; answer and answered

req -X POST "$BASE_URL/api/v1/ai/event-description" \
  -H "Authorization: Bearer $ORG_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"event_id\":\"$EVENT_ID\",\"tone\":\"warm and energetic\",\"notes\":\"Mention the live band and local food\"}"
# 200; suggested title and description; nothing is saved automatically
```

### 11. Cancel the event

```bash
req -X POST "$BASE_URL/api/v1/events/$EVENT_ID/cancel" \
  -H "Authorization: Bearer $ORG_TOKEN"
# 200, status=cancelled; bookings/tickets cancelled and paid payments refunded
```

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

## Authorization and failure checks

Use these with any protected endpoint to confirm access control:

| Test | How | Expected |
| --- | --- | --- |
| Missing token | Omit `Authorization` on a protected route | `401 unauthorized` |
| Malformed token | `Authorization: Bearer not-a-token` | `401 unauthorized` |
| Wrong role | Attendee token on admin/organizer route | `403 forbidden` |
| Wrong owner | Organizer token on another organizer’s event | `403 not_event_owner` |
| Unknown resource | Random UUID in `{id}` | `404 not_found` |
| Duplicate/conflicting state | Publish twice, check in twice, duplicate category, pay cancelled booking | `409 conflict` |
| Invalid input | Missing required field, blank string, invalid date range | `422 validation_error` |
| AI rate limit | More than 10 AI requests in a minute for one user | `429` with `Retry-After` |
| Database unavailable | Stop PostgreSQL and call `/health` | `503 service_unavailable` |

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
