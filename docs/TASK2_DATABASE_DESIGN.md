# Task 2 — Database Design and Implementation

**Project:** Event Ticket Booking API  
**DBMS:** PostgreSQL 14+ (Neon PostgreSQL in production)  
**ORM / driver:** SQLAlchemy 2.0 + psycopg 3  
**Migration tool:** Alembic

---

## 2.1 DBMS selection and justification

PostgreSQL was selected because the event ticketing domain needs strong
consistency and reliable concurrent seat reservation. The database must enforce
relationships between users, events, ticket types, bookings, payments and
tickets, and it must never allow two buyers to reserve the same last seat.

PostgreSQL provides:

- **ACID transactions** for booking, payment, cancellation and refund flows.
- **Foreign keys and check constraints** for referential and domain integrity.
- **Row-level locking** through `SELECT ... FOR UPDATE` for safe seat
  reservation under concurrent requests.
- **`NUMERIC(12,2)`** for exact money values instead of floating point.
- **UUID primary keys** for non-guessable identifiers.
- **Rich indexes** for event search, booking expiry and ticket lookup.
- **Mature migration support** through Alembic.

The application uses SQLAlchemy 2.0 as the ORM and psycopg 3 as the PostgreSQL
driver. In production the database is hosted on Neon PostgreSQL and the API is
deployed on Render. Neon requires TLS, so the production connection string uses
`sslmode=require` and `channel_binding=require`.

---

## 2.2 Entity Relationship Diagram (ERD)

> **Legend:** `PK` = primary key, `FK` = foreign key, `UK` = unique key.  
> `||--o{` means one record to zero or many records; `||--|{` means one record to
> one or many records.

```mermaid
erDiagram
    USERS {
        uuid id PK
        varchar full_name
        varchar email UK
        varchar phone
        varchar password_hash
        varchar role
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }

    REFRESH_TOKENS {
        uuid id PK
        uuid user_id FK
        varchar token_hash UK
        timestamptz expires_at
        timestamptz revoked_at
        timestamptz created_at
        timestamptz updated_at
    }

    CATEGORIES {
        uuid id PK
        varchar name UK
        varchar slug UK
        timestamptz created_at
        timestamptz updated_at
    }

    EVENTS {
        uuid id PK
        uuid organizer_id FK
        uuid category_id FK
        varchar title
        varchar slug UK
        text description
        varchar venue
        varchar city
        timestamptz starts_at
        timestamptz ends_at
        varchar banner_url
        varchar status
        timestamptz created_at
        timestamptz updated_at
    }

    TICKET_TYPES {
        uuid id PK
        uuid event_id FK
        varchar name
        numeric price
        varchar currency
        int quantity_total
        int quantity_sold
        int max_per_booking
        timestamptz sales_start_at
        timestamptz sales_end_at
        timestamptz created_at
        timestamptz updated_at
    }

    BOOKINGS {
        uuid id PK
        varchar reference UK
        uuid user_id FK
        uuid event_id FK
        varchar status
        numeric total_amount
        varchar currency
        timestamptz expires_at
        timestamptz created_at
        timestamptz updated_at
    }

    BOOKING_ITEMS {
        uuid id PK
        uuid booking_id FK
        uuid ticket_type_id FK
        int quantity
        numeric unit_price
        timestamptz created_at
        timestamptz updated_at
    }

    PAYMENTS {
        uuid id PK
        uuid booking_id FK
        varchar provider
        varchar provider_reference UK
        varchar idempotency_key UK
        numeric amount
        varchar currency
        varchar status
        timestamptz paid_at
        timestamptz created_at
        timestamptz updated_at
    }

    TICKETS {
        uuid id PK
        uuid booking_item_id FK
        varchar code UK
        varchar status
        timestamptz checked_in_at
        timestamptz created_at
        timestamptz updated_at
    }

    USERS ||--o{ REFRESH_TOKENS : owns
    USERS ||--o{ EVENTS : organizes
    USERS ||--o{ BOOKINGS : makes
    CATEGORIES ||--o{ EVENTS : classifies
    EVENTS ||--o{ TICKET_TYPES : offers
    EVENTS ||--o{ BOOKINGS : receives
    TICKET_TYPES ||--o{ BOOKING_ITEMS : selected_in
    BOOKINGS ||--|{ BOOKING_ITEMS : contains
    BOOKING_ITEMS ||--o{ TICKETS : generates
    BOOKINGS ||--o{ PAYMENTS : paid_by
```

### Relationship summary

| Parent entity | Child entity | Cardinality | Meaning |
| --- | --- | --- | --- |
| `users` | `refresh_tokens` | 1 : 0..* | A user can have many refresh tokens; each token belongs to one user. |
| `users` | `events` | 1 : 0..* | An organiser can create many events; each event has one organiser. |
| `users` | `bookings` | 1 : 0..* | An attendee can make many bookings; each booking belongs to one user. |
| `categories` | `events` | 1 : 0..* | A category can classify many events; each event has one category. |
| `events` | `ticket_types` | 1 : 0..* | An event can offer many ticket types; each ticket type belongs to one event. |
| `events` | `bookings` | 1 : 0..* | An event can receive many bookings; each booking is for one event. |
| `ticket_types` | `booking_items` | 1 : 0..* | A ticket type can appear in many booking items; each item refers to one ticket type. |
| `bookings` | `booking_items` | 1 : 1..* | A booking contains at least one item; each item belongs to one booking. |
| `booking_items` | `tickets` | 1 : 0..* | A booking item generates one ticket per reserved seat. |
| `bookings` | `payments` | 1 : 0..* | A booking can have payment attempts; each payment belongs to one booking. |

---

## 2.3 Data dictionary

All tables use a UUID primary key named `id`. All tables also include
`created_at` and `updated_at` as `TIMESTAMPTZ NOT NULL DEFAULT now()`; these two
audit columns are shown in each table below for completeness.

### 2.3.1 `users`

Stores every platform account and its role.

| Column | Type | Constraints / notes |
| --- | --- | --- |
| `id` | `UUID` | Primary key; generated by the application using UUID v4 |
| `full_name` | `VARCHAR(200)` | Not null |
| `email` | `VARCHAR(320)` | Not null; unique index; used as login identifier |
| `phone` | `VARCHAR(30)` | Nullable |
| `password_hash` | `VARCHAR(255)` | Not null; Argon2 hash, never plain text |
| `role` | `VARCHAR(20)` | Not null; default `attendee`; values: `attendee`, `organizer`, `admin` |
| `is_active` | `BOOLEAN` | Not null; default `true`; deactivated accounts cannot authenticate |
| `created_at` | `TIMESTAMPTZ` | Not null; default `now()` |
| `updated_at` | `TIMESTAMPTZ` | Not null; default `now()`; updated on change |

### 2.3.2 `refresh_tokens`

Stores hashed refresh tokens so that sessions can be rotated and revoked.

| Column | Type | Constraints / notes |
| --- | --- | --- |
| `id` | `UUID` | Primary key |
| `user_id` | `UUID` | Not null; FK → `users.id`; `ON DELETE CASCADE`; indexed |
| `token_hash` | `VARCHAR(64)` | Not null; unique; the raw token is never stored |
| `expires_at` | `TIMESTAMPTZ` | Not null |
| `revoked_at` | `TIMESTAMPTZ` | Nullable; set when the token is rotated or logged out |
| `created_at` | `TIMESTAMPTZ` | Not null; default `now()` |
| `updated_at` | `TIMESTAMPTZ` | Not null; default `now()` |

### 2.3.3 `categories`

Stores event categories such as Concert, Conference, Sports and Theatre.

| Column | Type | Constraints / notes |
| --- | --- | --- |
| `id` | `UUID` | Primary key |
| `name` | `VARCHAR(120)` | Not null; unique |
| `slug` | `VARCHAR(140)` | Not null; unique; URL-friendly identifier |
| `created_at` | `TIMESTAMPTZ` | Not null; default `now()` |
| `updated_at` | `TIMESTAMPTZ` | Not null; default `now()` |

### 2.3.4 `events`

Stores event details, ownership, category and lifecycle status.

| Column | Type | Constraints / notes |
| --- | --- | --- |
| `id` | `UUID` | Primary key |
| `organizer_id` | `UUID` | Not null; FK → `users.id`; `ON DELETE RESTRICT`; indexed |
| `category_id` | `UUID` | Not null; FK → `categories.id`; `ON DELETE RESTRICT`; indexed |
| `title` | `VARCHAR(250)` | Not null |
| `slug` | `VARCHAR(270)` | Not null; unique; generated from the title |
| `description` | `TEXT` | Not null |
| `venue` | `VARCHAR(250)` | Not null |
| `city` | `VARCHAR(120)` | Not null |
| `starts_at` | `TIMESTAMPTZ` | Not null |
| `ends_at` | `TIMESTAMPTZ` | Not null; must be after `starts_at` |
| `banner_url` | `VARCHAR(500)` | Nullable |
| `status` | `VARCHAR(20)` | Not null; default `draft`; values: `draft`, `published`, `cancelled`, `completed` |
| `created_at` | `TIMESTAMPTZ` | Not null; default `now()` |
| `updated_at` | `TIMESTAMPTZ` | Not null; default `now()` |

Indexes: `ix_events_category_id`, `ix_events_organizer_id` and the composite
`ix_events_status_starts_at` for public event listing.

### 2.3.5 `ticket_types`

Stores the ticket categories and inventory for each event.

| Column | Type | Constraints / notes |
| --- | --- | --- |
| `id` | `UUID` | Primary key |
| `event_id` | `UUID` | Not null; FK → `events.id`; `ON DELETE CASCADE`; indexed |
| `name` | `VARCHAR(120)` | Not null; unique together with `event_id` |
| `price` | `NUMERIC(12,2)` | Not null; must be ≥ 0 |
| `currency` | `VARCHAR(3)` | Not null; default `RWF` |
| `quantity_total` | `INTEGER` | Not null; must be ≥ 0 |
| `quantity_sold` | `INTEGER` | Not null; default 0; must be between 0 and `quantity_total` |
| `max_per_booking` | `INTEGER` | Not null; default 10; must be > 0 |
| `sales_start_at` | `TIMESTAMPTZ` | Not null |
| `sales_end_at` | `TIMESTAMPTZ` | Not null |
| `created_at` | `TIMESTAMPTZ` | Not null; default `now()` |
| `updated_at` | `TIMESTAMPTZ` | Not null; default `now()` |

### 2.3.6 `bookings`

Stores a booking header, its owner, event, total and lifecycle state.

| Column | Type | Constraints / notes |
| --- | --- | --- |
| `id` | `UUID` | Primary key |
| `reference` | `VARCHAR(20)` | Not null; unique; human-readable booking reference |
| `user_id` | `UUID` | Not null; FK → `users.id`; `ON DELETE RESTRICT`; indexed |
| `event_id` | `UUID` | Not null; FK → `events.id`; `ON DELETE RESTRICT`; indexed |
| `status` | `VARCHAR(20)` | Not null; default `pending`; values: `pending`, `confirmed`, `cancelled`, `expired` |
| `total_amount` | `NUMERIC(12,2)` | Not null; must be ≥ 0 |
| `currency` | `VARCHAR(3)` | Not null; default `RWF` |
| `expires_at` | `TIMESTAMPTZ` | Nullable; hold expiry for pending paid bookings |
| `created_at` | `TIMESTAMPTZ` | Not null; default `now()` |
| `updated_at` | `TIMESTAMPTZ` | Not null; default `now()` |

Indexes: `ix_bookings_user_id`, `ix_bookings_event_id` and
`ix_bookings_status_expires_at` (used by expiry processing).

### 2.3.7 `booking_items`

Stores each ticket-type line inside a booking and the price captured at booking
time. This resolves the many-to-many relationship between bookings and ticket
types.

| Column | Type | Constraints / notes |
| --- | --- | --- |
| `id` | `UUID` | Primary key |
| `booking_id` | `UUID` | Not null; FK → `bookings.id`; `ON DELETE CASCADE` |
| `ticket_type_id` | `UUID` | Not null; FK → `ticket_types.id`; `ON DELETE RESTRICT`; indexed |
| `quantity` | `INTEGER` | Not null; must be > 0 |
| `unit_price` | `NUMERIC(12,2)` | Not null; must be ≥ 0; historical price snapshot |
| `created_at` | `TIMESTAMPTZ` | Not null; default `now()` |
| `updated_at` | `TIMESTAMPTZ` | Not null; default `now()` |

Unique constraint: `(booking_id, ticket_type_id)` prevents duplicate lines for
the same ticket type in one booking.

### 2.3.8 `payments`

Stores payment attempts and the idempotency key used to prevent duplicate
charges.

| Column | Type | Constraints / notes |
| --- | --- | --- |
| `id` | `UUID` | Primary key |
| `booking_id` | `UUID` | Not null; FK → `bookings.id`; `ON DELETE CASCADE`; indexed |
| `provider` | `VARCHAR(50)` | Not null; e.g. `mock` |
| `provider_reference` | `VARCHAR(255)` | Nullable; unique; reference returned by the provider |
| `idempotency_key` | `VARCHAR(128)` | Not null; unique; supplied by the client |
| `amount` | `NUMERIC(12,2)` | Not null; must be ≥ 0 |
| `currency` | `VARCHAR(3)` | Not null; default `RWF` |
| `status` | `VARCHAR(20)` | Not null; default `pending`; values: `pending`, `succeeded`, `failed`, `refunded` |
| `paid_at` | `TIMESTAMPTZ` | Nullable |
| `created_at` | `TIMESTAMPTZ` | Not null; default `now()` |
| `updated_at` | `TIMESTAMPTZ` | Not null; default `now()` |

### 2.3.9 `tickets`

Stores one record per issued seat/ticket, including the unique check-in code.

| Column | Type | Constraints / notes |
| --- | --- | --- |
| `id` | `UUID` | Primary key |
| `booking_item_id` | `UUID` | Not null; FK → `booking_items.id`; `ON DELETE CASCADE`; indexed |
| `code` | `VARCHAR(64)` | Not null; unique; random 32-character hexadecimal code |
| `status` | `VARCHAR(20)` | Not null; default `valid`; values: `valid`, `used`, `cancelled` |
| `checked_in_at` | `TIMESTAMPTZ` | Nullable; set once on successful check-in |
| `created_at` | `TIMESTAMPTZ` | Not null; default `now()` |
| `updated_at` | `TIMESTAMPTZ` | Not null; default `now()` |

---

## 2.4 Keys, constraints and referential integrity

### 2.4.1 Primary keys

Every table has a UUID primary key named `id`:

`users`, `refresh_tokens`, `categories`, `events`, `ticket_types`, `bookings`,
`booking_items`, `payments` and `tickets`.

UUIDs are generated by the application using UUID v4. They prevent clients from
enumerating records by sequential numbers and make identifiers difficult to
guess.

### 2.4.2 Foreign keys and delete behaviour

| Child column | References | On delete | Reason |
| --- | --- | --- | --- |
| `refresh_tokens.user_id` | `users.id` | `CASCADE` | Tokens have no meaning without their user. |
| `events.organizer_id` | `users.id` | `RESTRICT` | Do not delete a user who owns events. |
| `events.category_id` | `categories.id` | `RESTRICT` | Do not delete a category still used by events. |
| `ticket_types.event_id` | `events.id` | `CASCADE` | Ticket types belong to an event. |
| `bookings.user_id` | `users.id` | `RESTRICT` | Preserve booking history and financial records. |
| `bookings.event_id` | `events.id` | `RESTRICT` | Preserve bookings for audit and refunds. |
| `booking_items.booking_id` | `bookings.id` | `CASCADE` | Items are dependent lines of a booking. |
| `booking_items.ticket_type_id` | `ticket_types.id` | `RESTRICT` | A ticket type with booking history must not disappear. |
| `payments.booking_id` | `bookings.id` | `CASCADE` | Payments belong to a booking. |
| `tickets.booking_item_id` | `booking_items.id` | `CASCADE` | Tickets are generated from a booking item. |

### 2.4.3 Unique constraints

| Table | Unique key | Purpose |
| --- | --- | --- |
| `users` | `email` | One account per email address |
| `categories` | `name` | No duplicate category names |
| `categories` | `slug` | Stable URL-friendly category identifier |
| `events` | `slug` | Stable public event URL |
| `ticket_types` | `(event_id, name)` | One ticket type name per event |
| `bookings` | `reference` | Unique booking reference |
| `booking_items` | `(booking_id, ticket_type_id)` | One line per ticket type per booking |
| `payments` | `provider_reference` | Prevent duplicate provider references |
| `payments` | `idempotency_key` | Prevent duplicate charges on retry |
| `tickets` | `code` | Every ticket code is unique |
| `refresh_tokens` | `token_hash` | A stored token hash is unique |

### 2.4.4 Check constraints

| Table | Constraint | Rule |
| --- | --- | --- |
| `events` | `ck_events_time_range` | `ends_at > starts_at` |
| `ticket_types` | `ck_ticket_types_price_non_negative` | `price >= 0` |
| `ticket_types` | `ck_ticket_types_quantity_total_non_negative` | `quantity_total >= 0` |
| `ticket_types` | `ck_ticket_types_quantity_sold_bounds` | `quantity_sold >= 0 AND quantity_sold <= quantity_total` |
| `ticket_types` | `ck_ticket_types_max_per_booking_positive` | `max_per_booking > 0` |
| `bookings` | `ck_bookings_total_amount_non_negative` | `total_amount >= 0` |
| `booking_items` | `ck_booking_items_quantity_positive` | `quantity > 0` |
| `booking_items` | `ck_booking_items_unit_price_non_negative` | `unit_price >= 0` |
| `payments` | `ck_payments_amount_non_negative` | `amount >= 0` |

The `role`, `status` and other enumeration-like columns are stored as
`VARCHAR(20)` and validated by Pydantic and the service layer. This keeps the
schema portable while still rejecting invalid values at the API boundary.

### 2.4.5 Indexes

| Index | Table | Columns | Purpose |
| --- | --- | --- | --- |
| `ix_users_email` | `users` | `email` (unique) | Fast login lookup and unique email enforcement |
| `ix_events_category_id` | `events` | `category_id` | Filter events by category |
| `ix_events_organizer_id` | `events` | `organizer_id` | List an organiser's events |
| `ix_events_status_starts_at` | `events` | `status`, `starts_at` | Public listing of upcoming published events |
| `ix_ticket_types_event_id` | `ticket_types` | `event_id` | Load ticket types for an event |
| `ix_bookings_user_id` | `bookings` | `user_id` | List a user's bookings |
| `ix_bookings_event_id` | `bookings` | `event_id` | Event sales and booking queries |
| `ix_bookings_status_expires_at` | `bookings` | `status`, `expires_at` | Find pending bookings that need expiry |
| `ix_booking_items_ticket_type_id` | `booking_items` | `ticket_type_id` | Availability and ticket-type lookups |
| `ix_payments_booking_id` | `payments` | `booking_id` | Retrieve payments for a booking |
| `ix_tickets_booking_item_id` | `tickets` | `booking_item_id` | Load tickets generated by an item |
| `ix_refresh_tokens_user_id` | `refresh_tokens` | `user_id` | Revoke or list a user's tokens |

---

## 2.5 Transactional integrity and business rules

The database constraints are reinforced by service-layer transactions:

1. **Seat reservation.** Booking creation locks the event and the relevant
   ticket-type rows with `SELECT ... FOR UPDATE`, checks the sales window,
   available quantity and per-booking limit, then increments `quantity_sold` in
   the same transaction.
2. **No overselling.** The `quantity_sold <= quantity_total` check constraint
   backs up the application-level availability check.
3. **Seat holds.** A pending paid booking keeps its seats reserved until
   `expires_at`. Expiry runs transactionally and releases seats exactly once.
4. **Payment idempotency.** The unique `payments.idempotency_key` ensures a
   retried payment request cannot create a second charge.
5. **Ticket issuance.** Tickets are created only after a booking becomes
   `confirmed`; each ticket belongs to a booking item and has a unique code.
6. **Cancellation and refunds.** Cancelling a booking or event updates related
   bookings, tickets and payments in one transaction.
7. **Check-in.** A ticket can move from `valid` to `used` only once, and only
   the event's owning organiser or an administrator may perform the check-in.

---

## 2.6 Implementation and database connection

### Source files

| Concern | Location |
| --- | --- |
| SQLAlchemy base, naming conventions and UUID/timestamp mixins | `app/db/base.py` |
| Engine and session dependency | `app/db/session.py` |
| ORM models | `app/models/*.py` |
| Initial schema migration | `migrations/versions/` (revision `0001_initial_schema`) |
| Alembic configuration | `alembic.ini`, `migrations/env.py` |
| Configuration | `app/core/config.py`, `.env`, Render environment variables |

### Connection configuration

The database URL is supplied through the `DATABASE_URL` environment variable and
read by Pydantic settings. Credentials are never hard-coded or committed:

```env
DATABASE_URL=postgresql://<user>:<password>@<host>:5432/<database>?sslmode=require
```

The production Neon URL additionally uses `channel_binding=require`. The
gitignored `.env` file is used locally; Render injects the production values as
environment variables. The application connects through SQLAlchemy with the
psycopg 3 driver.

### Applying the schema

```bash
# Local development
uv run alembic upgrade head

# Verify the current migration
uv run alembic current
```

In production, the Render start command applies migrations before starting the
API:

```bash
.venv/bin/alembic upgrade head && .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Alembic uses the same `DATABASE_URL` as the application, so the deployed schema
stays in sync with the models.

### Implemented tables

The implemented schema contains **nine related tables**:

`users`, `refresh_tokens`, `categories`, `events`, `ticket_types`, `bookings`,
`booking_items`, `payments` and `tickets`.

This exceeds the assessment requirement of at least three logically related
tables and demonstrates one-to-many and many-to-many relationships through the
`booking_items` junction table.

---

## 2.7 Normalisation and design decisions

- **Third normal form:** each table stores one entity type, columns are atomic,
  and repeating groups are removed. For example, a booking does not store ticket
  type names or prices directly; `booking_items` stores the selected ticket
  types and the price snapshot.
- **Many-to-many resolution:** `booking_items` resolves the many-to-many
  relationship between `bookings` and `ticket_types`, while preserving the
  quantity and unit price for each line.
- **Individual tickets:** one `tickets` row is created per seat, enabling unique
  check-in codes and one-time validation.
- **Payment separation:** payments are stored separately from bookings so
  retries, provider references, refunds and audit history can be tracked.
- **Controlled denormalisation:** `ticket_types.quantity_sold` is maintained for
  fast availability checks. It is protected by a check constraint and updated
  inside booking transactions.
- **Historical prices:** `booking_items.unit_price` stores the price at booking
  time so later ticket-type price changes do not alter existing bookings.
- **UUID identifiers:** public identifiers are non-sequential and difficult to
  enumerate.
- **Slugs and codes:** event/category slugs provide readable URLs, while ticket
  codes provide secure check-in values.

---

## 2.8 Assessment checklist

| Task 2 requirement | Evidence |
| --- | --- |
| Design an ERD | Mermaid ERD in section 2.2 with cardinalities and relationship table |
| Select an RDBMS | PostgreSQL 14+, with justification in section 2.1 |
| Implement at least three related tables | Nine tables implemented: users, refresh tokens, categories, events, ticket types, bookings, booking items, payments and tickets |
| Apply primary keys | UUID primary key on every table |
| Apply foreign keys | Ten foreign-key relationships with explicit `ON DELETE` behaviour |
| Apply integrity constraints | Unique, check and not-null constraints documented in section 2.4 |
| Connect backend to database | SQLAlchemy 2.0 + psycopg 3, configured through `DATABASE_URL` |
| Manage schema changes | Alembic migration `0001_initial_schema` |
| Support production deployment | Neon PostgreSQL with TLS, Render environment variables and migration-on-start |