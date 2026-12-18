# Testing Flow

Base path: `/api/v1`

Base URL: `http://127.0.0.1:8000` (or the deployed API:
`https://event-ticket-booking-zggj.onrender.com`). The root and health endpoints
are outside `/api/v1`: `GET /` and `GET /health`.

For protected endpoints: login, copy `access_token`, click **Authorize** in
Swagger and paste it. The seeded accounts below are for development only.

| Role | Email | Password |
| --- | --- | --- |
| Attendee | `attendee1@example.com` | `Attendee123!` |
| Attendee | `attendee2@example.com` | `Attendee123!` |
| Organizer | `organizer@example.com` | `Organizer123!` |
| Organizer | `organizer2@example.com` | `Organizer123!` |
| Admin | `admin@example.com` | `Admin123!` |

Use unique emails and names when repeating the flow so the seed data is not
duplicated or mutated.

---

## 1. Root

**Endpoint:** `GET /`
**Access:** Public
**Body:** none

Returns the welcome message (`200`).

---

## 2. Health check

**Endpoint:** `GET /health`
**Access:** Public
**Body:** none

Returns `{"status": "ok", "database": "ok"}` (`200`). Returns `503` if
PostgreSQL is unreachable.

---

## 3. Register

**Endpoint:** `POST /api/v1/auth/register`
**Access:** Public
**Body:**

```json
{
  "full_name": "Diane Mukamana",
  "email": "diane.flow@example.com",
  "phone": "0788123456",
  "password": "Password123!"
}
```

Creates an attendee account (`201`). Copy the returned `id` for the admin user
steps. Registration always creates the `attendee` role; sending a `role` field
returns `422`, and an existing email returns `409`.

---

## 4. Login

**Endpoint:** `POST /api/v1/auth/login`
**Access:** Public
**Body (attendee):**

```json
{
  "email": "attendee1@example.com",
  "password": "Attendee123!"
}
```

**Body (organizer):**

```json
{
  "email": "organizer@example.com",
  "password": "Organizer123!"
}
```

**Body (admin):**

```json
{
  "email": "admin@example.com",
  "password": "Admin123!"
}
```

Returns `access_token`, `refresh_token`, `token_type` and `expires_in` (`200`).
Copy `access_token` into Swagger **Authorize**. Copy `refresh_token` for the
refresh and logout steps.

---

## 5. Current user

**Endpoint:** `GET /api/v1/auth/me`
**Access:** Authenticated (attendee, organizer or admin)
**Body:** none

Returns the logged-in user's profile (`200`). Without a valid access token it
returns `401`.

---

## 6. Refresh token

**Endpoint:** `POST /api/v1/auth/refresh`
**Access:** Public with a valid refresh token
**Body:**

```json
{
  "refresh_token": "<paste refresh_token from login>"
}
```

Returns a new access/refresh token pair (`200`). The old refresh token is
revoked; reusing it returns `401`.

---

## 7. Logout

**Endpoint:** `POST /api/v1/auth/logout`
**Access:** Public with a refresh token
**Body:**

```json
{
  "refresh_token": "<paste refresh_token from login>"
}
```

Returns `204` and revokes the refresh token; reusing it returns `401`. Existing
access tokens remain valid until they expire.

---

## 8. List users

**Endpoint:** `GET /api/v1/users`
**Access:** Admin
**Body:** none
**Query params (optional):** `page=1`, `page_size=20`, `search=diane`,
`role=attendee`

Returns a paginated user list (`200`). Roles: `attendee`, `organizer`, `admin`.
Attendees and organizers receive `403`.

---

## 9. Get user

**Endpoint:** `GET /api/v1/users/{user_id}`
**Access:** Admin
**Body:** none
**Path param:** paste the `id` returned from register or list users

Returns one user (`200`). An unknown id returns `404`.

---

## 10. Change user role

**Endpoint:** `PATCH /api/v1/users/{user_id}/role`
**Access:** Admin
**Path param:** paste the registered user `id`
**Body (promote to organizer):**

```json
{
  "role": "organizer"
}
```

**Body (change back to attendee):**

```json
{
  "role": "attendee"
}
```

Also accepts `"role": "admin"`. Returns the updated user (`200`). An admin
cannot change their own admin role (`409`).

---

## 11. Activate or deactivate user

**Endpoint:** `PATCH /api/v1/users/{user_id}/active`
**Access:** Admin
**Path param:** paste the user `id`
**Body (deactivate):**

```json
{
  "is_active": false
}
```

**Body (activate):**

```json
{
  "is_active": true
}
```

Returns the updated user (`200`). A deactivated user cannot log in or use
existing tokens (`403`). An admin cannot deactivate their own account (`409`).

---

## 12. List categories

**Endpoint:** `GET /api/v1/categories`
**Access:** Public
**Body:** none

Returns all categories (`200`), including the seeded `Concert` category. Copy
its `id` for creating events.

---

## 13. Create category

**Endpoint:** `POST /api/v1/categories`
**Access:** Admin
**Body:**

```json
{
  "name": "Flow Test Category"
}
```

Creates a category (`201`). Copy the returned `id`. A duplicate name returns
`409`; a blank name returns `422`.

---

## 14. Update category

**Endpoint:** `PATCH /api/v1/categories/{category_id}`
**Access:** Admin
**Path param:** paste the category `id`
**Body:**

```json
{
  "name": "Flow Test Category Updated"
}
```

Returns the updated category and slug (`200`). Renaming to an existing name
returns `409`.

---

## 15. Delete category

**Endpoint:** `DELETE /api/v1/categories/{category_id}`
**Access:** Admin
**Body:** none
**Path param:** paste the temporary category `id`

Returns `204`. Deleting a category still used by events returns `409`.

---

## 16. List events

**Endpoint:** `GET /api/v1/events`
**Access:** Public
**Body:** none
**Query params (optional):** `page=1`, `page_size=10`, `search=Jazz`,
`city=Kigali`, `category=concert`, `category_id=<category id>`,
`date_from=2027-01-01T00:00:00+00:00`, `date_to=2027-12-31T23:59:59+00:00`

Returns paginated published events (`200`). Draft and completed events are not
included. `page_size` must be 1–100.

---

## 17. List my events

**Endpoint:** `GET /api/v1/events/mine`
**Access:** Organizer or Admin (organizers see their own events; admins see all)
**Body:** none
**Query params (optional):** `page=1`, `page_size=20`,
`status=published` (`draft`, `published`, `cancelled`, `completed`)

Returns the organizer's paginated events (`200`). Attendees receive `403`.

---

## 18. Get event

**Endpoint:** `GET /api/v1/events/{identifier}`
**Access:** Public for published and cancelled events; owning organizer or admin
for draft and completed events
**Body:** none
**Path param:** an event slug or `id`, for example `nyamirambo-jazz-evening`

Returns event detail with category and ticket types (`200`). For a draft event,
without an owner/admin token the response is `404`. Copy the `id` for the
event/ticket-type steps.

---

## 19. Create event

**Endpoint:** `POST /api/v1/events`
**Access:** Organizer or Admin
**Body:**

```json
{
  "category_id": "<paste Concert category id>",
  "title": "Flow Live Concert",
  "description": "An evening of live Rwandan music and dance for the testing flow.",
  "venue": "Kigali Convention Centre",
  "city": "Kigali",
  "starts_at": "2027-06-15T18:00:00+00:00",
  "ends_at": "2027-06-15T22:00:00+00:00"
}
```

Optional field: `banner_url`. Datetimes must include a timezone and `ends_at`
must be after `starts_at`. Creates a `draft` event (`201`). Copy the returned
`id`. Attendees receive `403`; invalid dates return `422`.

---

## 20. Update event

**Endpoint:** `PATCH /api/v1/events/{event_id}`
**Access:** Owning organizer or Admin
**Path param:** paste the created event `id`
**Body:**

```json
{
  "venue": "Kigali Convention Centre, Auditorium"
}
```

Accepts partial fields from the create body. Returns the updated event (`200`).
Another organizer receives `403`. Completed and cancelled events are read-only
(`409`).

---

## 21. Publish event

**Endpoint:** `POST /api/v1/events/{event_id}/publish`
**Access:** Owning organizer or Admin
**Body:** none
**Path param:** paste the event `id`

Publishes the event (`200`, status `published`). Publishing an already
published event returns `409`; another organizer receives `403`.

---

## 22. Cancel event

**Endpoint:** `POST /api/v1/events/{event_id}/cancel`
**Access:** Owning organizer or Admin
**Body:** none
**Path param:** paste the event `id`

Cancels the event (`200`, status `cancelled`), cancels its active bookings and
tickets, and refunds paid payments. Cancelling twice or cancelling a completed
event returns `409`.

---

## 23. Event sales summary

**Endpoint:** `GET /api/v1/events/{event_id}/sales`
**Access:** Owning organizer or Admin
**Body:** none
**Path param:** paste the event `id`

Returns ticket sales, counts and revenue (`200`). Another organizer, an
attendee, or an unauthenticated caller gets `403`/`401`.

---

## 24. List ticket types

**Endpoint:** `GET /api/v1/events/{event_id}/ticket-types`
**Access:** Public for published events; owning organizer or admin for drafts
**Body:** none
**Path param:** paste the event `id`

Returns ticket types with `quantity_total`, `quantity_sold` and computed
`available_quantity` (`200`). Draft ticket types are `404` without an
owner/admin token.

---

## 25. Create ticket type

**Endpoint:** `POST /api/v1/events/{event_id}/ticket-types`
**Access:** Owning organizer or Admin
**Path param:** paste the event `id`
**Body:**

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

Creates a ticket type (`201`). Copy the returned `id`. `sales_end_at` must be
after `sales_start_at`; duplicate names for the same event return `409`.
Another organizer receives `403`.

---

## 26. Update ticket type

**Endpoint:** `PATCH /api/v1/ticket-types/{ticket_type_id}`
**Access:** Owning organizer or Admin
**Path param:** paste the ticket type `id`
**Body:**

```json
{
  "price": "5500.00"
}
```

Accepts partial fields from the create body. Returns the updated ticket type
(`200`). `quantity_total` cannot drop below sold quantity (`409`).

---

## 27. Delete ticket type

**Endpoint:** `DELETE /api/v1/ticket-types/{ticket_type_id}`
**Access:** Owning organizer or Admin
**Body:** none
**Path param:** paste a temporary ticket type `id`

Returns `204`. A ticket type with sold or reserved tickets returns `409`. To
test, first create a temporary ticket type (for example `"name": "Temp B"`,
`"price": "1000.00"`, `"quantity_total": 5`, `"max_per_booking": 2`) and delete
that id.

---

## 28. Update ticket type (nested)

**Endpoint:** `PATCH /api/v1/events/{event_id}/ticket-types/{ticket_type_id}`
**Access:** Owning organizer or Admin
**Path params:** event `id` and ticket type `id`
**Body:**

```json
{
  "quantity_total": 60
}
```

Returns the updated ticket type (`200`). The ticket type must belong to the
event (`404` otherwise).

---

## 29. Delete ticket type (nested)

**Endpoint:** `DELETE /api/v1/events/{event_id}/ticket-types/{ticket_type_id}`
**Access:** Owning organizer or Admin
**Body:** none
**Path params:** event `id` and a temporary ticket type `id`

Returns `204`. Useful for deleting a temporary ticket type created for the
delete test.

---

## 30. Create booking

**Endpoint:** `POST /api/v1/bookings`
**Access:** Authenticated (any logged-in user, normally an attendee)
**Body:**

```json
{
  "event_id": "<paste event id>",
  "items": [
    {
      "ticket_type_id": "<paste ticket type id>",
      "quantity": 2
    }
  ]
}
```

Creates a `pending` booking with an expiry (`201`). Copy the booking `id`.
`items` accepts multiple unique ticket types (up to 20); duplicate ticket type
ids return `422`.

**Over-capacity test body (quantity above `max_per_booking` or available
seats):**

```json
{
  "event_id": "<paste event id>",
  "items": [
    {
      "ticket_type_id": "<paste ticket type id>",
      "quantity": 100
    }
  ]
}
```

**Invalid body (zero quantity):**

```json
{
  "event_id": "<paste event id>",
  "items": [
    {
      "ticket_type_id": "<paste ticket type id>",
      "quantity": 0
    }
  ]
}
```

Expect `409` for insufficient seats/closed sales and `422` for validation
errors.

---

## 31. List bookings

**Endpoint:** `GET /api/v1/bookings`
**Access:** Authenticated (each user sees their own bookings, including admin)
**Body:** none
**Query params (optional):** `page=1`, `page_size=20`, `status=pending`

Status values: `pending`, `confirmed`, `cancelled`, `expired`. Returns the
user's paginated bookings (`200`).

---

## 32. Get booking

**Endpoint:** `GET /api/v1/bookings/{booking_id}`
**Access:** Booking owner or Admin
**Body:** none
**Path param:** paste the booking `id` returned from create booking

Returns the booking with items (`200`). Another user receives `404` to avoid
leaking booking existence.

---

## 33. Cancel booking

**Endpoint:** `POST /api/v1/bookings/{booking_id}/cancel`
**Access:** Booking owner or Admin
**Body:** none
**Path param:** paste the booking `id` (create a second pending booking to test
cancellation without cancelling the one you will pay)

Returns the booking with status `cancelled` (`200`) and releases the reserved
seats. Cancelling twice or cancelling an expired booking returns `409`.

---

## 34. Pay booking

**Endpoint:** `POST /api/v1/bookings/{booking_id}/pay`
**Access:** Booking owner (and only the owner)
**Path param:** paste the booking `id`
**Headers:** `Idempotency-Key: flow-pay-2026-01-01` (required, 1–128
characters)
**Body:** none

Returns the payment with status `succeeded` (`200`). Copy the payment `id`.
Sending the same `Idempotency-Key` for the same booking returns the same
payment; reusing the key for another booking returns `409`. A missing or blank
key returns `422`; another user's booking returns `404`; an already confirmed,
cancelled or expired booking returns `409`.

---

## 35. Get payment

**Endpoint:** `GET /api/v1/payments/{payment_id}`
**Access:** Booking owner or Admin
**Body:** none
**Path param:** paste the payment `id`

Returns the payment (`200`). Another user receives `404`.

---

## 36. List tickets

**Endpoint:** `GET /api/v1/tickets`
**Access:** Authenticated (each user sees their own tickets, including admin)
**Body:** none
**Query params (optional):** `page=1`, `page_size=20`, `status=valid`,
`event_id=<event id>`

Status values: `valid`, `used`, `cancelled`. Returns the user's paginated
tickets (`200`). Copy a ticket `id` and `code`.

---

## 37. Get ticket

**Endpoint:** `GET /api/v1/tickets/{ticket_id}`
**Access:** Ticket owner or Admin
**Body:** none
**Path param:** paste the ticket `id`

Returns ticket detail (`200`). Another user receives `404`.

---

## 38. Check in ticket

**Endpoint:** `POST /api/v1/tickets/check-in`
**Access:** The event's owning organizer or Admin
**Body:**

```json
{
  "code": "<paste ticket code>"
}
```

Marks the ticket `used` (`200`) and records `checked_in_at`. Checking in the
same ticket again returns `409`; an attendee or a different event's organizer
receives `403`; an unknown or too-short code returns `404`/`422`.

---

## 39. Event recommendations

**Endpoint:** `POST /api/v1/ai/recommendations`
**Access:** Attendee only (organizers and admins receive `403`)
**Body:**

```json
{
  "preferences": "I like live jazz and gospel concerts",
  "city": "Kigali",
  "max_price": "20000.00",
  "date_from": "2027-01-01T00:00:00+00:00",
  "date_to": "2027-12-31T23:59:59+00:00",
  "limit": 3
}
```

`city`, `max_price`, `date_from` and `date_to` are optional; `limit` is 1–10
(default 5). Returns ranked recommendations and `candidates_considered`
(`200`). Returns `503` if no LLM key is configured, and `429` with `Retry-After`
after 10 AI requests in a minute for one user.

---

## 40. Answer an event question

**Endpoint:** `POST /api/v1/ai/events/{event_id}/ask`
**Access:** Attendee only
**Path param:** paste a published event `id`
**Body:**

```json
{
  "question": "When and where does this event take place, and what do tickets cost?"
}
```

Returns `answer` and `answered` (`200`). Draft or unknown events return `404`;
a blank question returns `422`.

---

## 41. Draft event description

**Endpoint:** `POST /api/v1/ai/event-description`
**Access:** Owning organizer or Admin
**Body:**

```json
{
  "event_id": "<paste event id>",
  "tone": "warm and energetic",
  "notes": "Mention the live band and local food"
}
```

Returns a suggested `title` and `description` (`200`) without saving changes.
Attendees receive `403`; another organizer receives `403`; an unknown event
returns `404`.

---

## Flow order in Swagger

1. Root (public)
2. Health check (public)
3. Register (public)
4. Login as attendee
5. Current user
6. List categories
7. List events
8. Get event
9. List ticket types
10. Logout (revoke the attendee refresh token)
11. Login as attendee again
12. Login as organizer
13. List my events
14. Create event
15. Update event
16. Publish event
17. Create ticket type
18. Update ticket type (direct)
19. Update ticket type (nested)
20. Create a temporary ticket type, then delete ticket type (nested)
21. Create a temporary ticket type, then delete ticket type (direct)
22. Draft event description (organizer)
23. Login as attendee
24. Create booking
25. List bookings
26. Get booking
27. Pay booking (add `Idempotency-Key` header)
28. Get payment
29. List tickets
30. Get ticket
31. Event recommendations (attendee)
32. Answer an event question (attendee)
33. Login as organizer
34. Check in ticket
35. Event sales summary
36. Login as attendee, create a second pending booking, then cancel booking
37. Login as organizer and cancel event
38. Login as admin
39. List users
40. Get user
41. Change user role
42. Activate or deactivate user
43. Create category
44. Update category
45. Delete category
46. Logout
