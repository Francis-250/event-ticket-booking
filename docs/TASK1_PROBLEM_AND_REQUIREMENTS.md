# Task 1 — Problem Identification and Requirements Analysis

**Project:** Event Ticket Booking API  
**Module:** ITLAD701 — API Development  
**Institution:** Rwanda Polytechnic — Kigali College  
**Solution type:** RESTful backend API with a relational database

---

## 1.1 Problem identification

### Problem context

Rwanda has a growing events industry: concerts, conferences, sports fixtures,
theatre performances, workshops and community events, especially in Kigali and
other urban centres. Many organisers still sell and manage tickets using cash at
the gate, WhatsApp reservations, spreadsheets, printed lists or paper tickets.
These methods work for very small events, but they break down as soon as several
people buy at the same time or an event needs reliable attendance records.

The main problems are:

1. **Fragmented event discovery.** Attendees have no single trusted place to
   find upcoming events, compare prices, check remaining tickets or confirm
   whether an event is still valid.
2. **Manual and error-prone sales.** Cash collection and spreadsheet records
   make it difficult to reconcile bookings, payments and ticket numbers,
   especially when more than one person sells tickets.
3. **Overselling and double booking.** Without transactional seat reservation,
   two buyers can claim the same last ticket. Manual systems cannot reliably
   enforce capacity, sales windows or per-booking limits.
4. **Fake, duplicated or lost tickets.** Paper tickets and screenshot-based
   confirmations are easy to copy. Organisers need a unique, verifiable ticket
   code that can be checked in only once.
5. **Slow and unreliable entry control.** Manual attendance lists make gate
   check-in slow, create queues and provide no real-time record of who entered.
6. **Weak payment tracking.** Organisers cannot easily tell which bookings are
   pending, paid, cancelled, expired or refunded, and repeated payment attempts
   can create duplicate charges.
7. **Poor sales visibility.** Organisers lack real-time figures for tickets
   sold, gross revenue, refunds and net revenue, which makes planning and
   reconciliation difficult.
8. **Security and privacy risks.** Shared spreadsheets, exposed credentials and
   unrestricted access to attendee or payment data create serious security and
   data-protection problems.
9. **Inefficient event lifecycle management.** Draft events, published events,
   cancelled events and completed events need different visibility and booking
   rules. Manual systems rarely enforce these distinctions.

### Proposed solution

The proposed solution is the **Event Ticket Booking API**, a secure RESTful
backend that acts as the single source of truth for event ticketing. It allows
organisers to publish events and ticket types, attendees to book and pay for
tickets, and organisers to validate tickets at the entrance. It also gives
administrators control over users, roles and categories, and provides sales
reporting and optional AI-assisted event discovery.

The API is designed to be consumed by a web frontend, a mobile application or
another client. It is not tied to a single user interface.

### Problem statement

> Event organisers in Rwanda need a reliable, secure and auditable way to sell
> tickets, prevent overselling and validate attendees, while attendees need a
> simple way to discover events, reserve seats and receive trustworthy tickets.
> Existing manual processes cannot provide these guarantees. A transactional
> RESTful booking API with role-based access control, payment tracking, unique
> ticket codes and real-time sales data is therefore required.

---

## 1.2 Objectives

### General objective

To design, develop, secure, test and deploy a RESTful event ticket booking API
that solves the problems of event discovery, seat reservation, payment tracking,
ticket validation and event management for the Rwandan events sector.

### Specific objectives

1. Design and implement a normalised relational database for users, categories,
   events, ticket types, bookings, booking items, payments, tickets and refresh
   tokens.
2. Implement secure authentication using hashed passwords, short-lived access
   tokens and rotating refresh tokens.
3. Implement role-based authorisation for **attendee**, **organiser** and
   **admin** users, including ownership checks on events, bookings and tickets.
4. Provide CRUD operations and lifecycle management for categories, events and
   ticket types, including draft, published, cancelled and completed states.
5. Implement transactional ticket booking that prevents overselling, enforces
   sales windows and per-booking limits, and releases seats when a booking
   expires or is cancelled.
6. Implement idempotent payment processing so that retrying the same payment
   request does not create a duplicate charge.
7. Generate unique ticket codes and support one-time check-in by the event's
   organiser or an administrator.
8. Provide event search, filtering, pagination, sales summaries and optional
   AI-assisted recommendations, event questions and description drafting.
9. Apply input validation, consistent error responses, secure configuration and
   protection against common API vulnerabilities.
10. Document all endpoints with OpenAPI/Swagger, test the complete API, and
    deploy it with a production PostgreSQL database.

---

## 1.3 Intended users and stakeholders

| User / stakeholder | Description | Main needs | Main permissions |
| --- | --- | --- | --- |
| **Public visitor** | A person who has not logged in | Browse published events, view event details and ticket types | Read-only access to public endpoints |
| **Attendee** | A registered customer who books tickets | Discover events, book seats, pay, view tickets, cancel eligible bookings | Manage own bookings and tickets; use attendee AI endpoints |
| **Organiser** | An event creator or promoter | Create events and ticket types, publish or cancel events, view sales, check in attendees | Manage own events; everything an attendee can do |
| **Administrator** | Platform operator | Manage users and roles, categories, all events and platform data | Full administrative access, including all events, bookings, payments and tickets |
| **Payment provider** | External or mock payment service | Authorise and record payments | System integration only; not an API user role |
| **AI/LLM provider** | Optional external service used by the AI features | Rank candidate events or draft text from supplied event data | System integration only; never receives passwords or payment data |

### Role summary

- **Attendee:** public browsing, own bookings, own tickets, attendee AI tools.
- **Organiser:** attendee capabilities plus own-event and ticket-type management,
  sales reporting, check-in and description drafting.
- **Admin:** user/role management, category management, access to all events,
  bookings, payments, tickets and sales reports.

---

## 1.4 Functional requirements

### 1.4.1 Authentication and account management

| ID | Requirement | Implemented through |
| --- | --- | --- |
| FR-01 | A visitor can register an attendee account with full name, email, optional phone and password. | `POST /api/v1/auth/register` |
| FR-02 | A registered user can log in and receive an access token and a refresh token. | `POST /api/v1/auth/login` |
| FR-03 | A refresh token can be rotated to obtain a new token pair; the old refresh token becomes invalid. | `POST /api/v1/auth/refresh` |
| FR-04 | A user can log out and revoke a refresh token. | `POST /api/v1/auth/logout` |
| FR-05 | An authenticated user can view their own profile. | `GET /api/v1/auth/me` |
| FR-06 | An administrator can list users, view a user, change a user's role and activate/deactivate an account. | `GET /api/v1/users`, `GET /api/v1/users/{user_id}`, `PATCH /api/v1/users/{user_id}/role`, `PATCH /api/v1/users/{user_id}/active` |

### 1.4.2 Categories and event catalogue

| ID | Requirement | Implemented through |
| --- | --- | --- |
| FR-07 | Anyone can list event categories. | `GET /api/v1/categories` |
| FR-08 | An administrator can create, rename and delete categories. | `POST /api/v1/categories`, `PATCH /api/v1/categories/{category_id}`, `DELETE /api/v1/categories/{category_id}` |
| FR-09 | An organiser can create an event in `draft` status with a category, title, description, venue, city and start/end time. | `POST /api/v1/events` |
| FR-10 | An organiser can update, publish or cancel their own event; an administrator can do the same for any event. | `PATCH /api/v1/events/{event_id}`, `POST /api/v1/events/{event_id}/publish`, `POST /api/v1/events/{event_id}/cancel` |
| FR-11 | Organisers can list their own events; administrators can list all events. | `GET /api/v1/events/mine` |
| FR-12 | Anyone can search and filter published events by text, city, category, date range and pagination. | `GET /api/v1/events` |
| FR-13 | Anyone can view a published event by slug or UUID; drafts are restricted to the owning organiser or an administrator. | `GET /api/v1/events/{identifier}` |
| FR-14 | An organiser or administrator can view a per-event sales summary. | `GET /api/v1/events/{event_id}/sales` |

### 1.4.3 Ticket types and availability

| ID | Requirement | Implemented through |
| --- | --- | --- |
| FR-15 | An organiser can create ticket types with a name, price, currency, total quantity, maximum per booking and sales window. | `POST /api/v1/events/{event_id}/ticket-types` |
| FR-16 | Ticket types can be listed publicly for published events; draft ticket types are visible only to the owner or an administrator. | `GET /api/v1/events/{event_id}/ticket-types` |
| FR-17 | An organiser can update a ticket type through either the direct or nested route. | `PATCH /api/v1/ticket-types/{ticket_type_id}`, `PATCH /api/v1/events/{event_id}/ticket-types/{ticket_type_id}` |
| FR-18 | An organiser can delete a ticket type only when it has no sold or reserved tickets. | `DELETE /api/v1/ticket-types/{ticket_type_id}`, `DELETE /api/v1/events/{event_id}/ticket-types/{ticket_type_id}` |

### 1.4.4 Booking, payment and cancellation

| ID | Requirement | Implemented through |
| --- | --- | --- |
| FR-19 | An authenticated attendee can create a booking containing one or more ticket-type quantities. | `POST /api/v1/bookings` |
| FR-20 | Booking creation must atomically reserve seats, enforce availability, sales windows and the per-booking limit, and calculate the total amount. | Booking service transaction with row locking |
| FR-21 | A paid booking starts as `pending` and holds seats for a configurable period (default 10 minutes). Free bookings are confirmed immediately. | `POST /api/v1/bookings` |
| FR-22 | An attendee can list their bookings and view a booking they own; an administrator can view any booking. | `GET /api/v1/bookings`, `GET /api/v1/bookings/{booking_id}` |
| FR-23 | An attendee can pay a pending booking using an `Idempotency-Key`; repeating the same key returns the same payment instead of charging twice. | `POST /api/v1/bookings/{booking_id}/pay` |
| FR-24 | An attendee or administrator can retrieve a payment they are allowed to view. | `GET /api/v1/payments/{payment_id}` |
| FR-25 | An attendee can cancel an eligible booking; seats are released, tickets are cancelled and successful payments are refunded. | `POST /api/v1/bookings/{booking_id}/cancel` |
| FR-26 | Expired pending bookings must release their seats exactly once and cannot be paid afterwards. | Transactional booking-expiry processing |

### 1.4.5 Tickets and check-in

| ID | Requirement | Implemented through |
| --- | --- | --- |
| FR-27 | Tickets are issued only after a booking is confirmed. | Booking confirmation flow |
| FR-28 | Each ticket has a unique, unguessable code and a status of `valid`, `used` or `cancelled`. | Ticket generation service |
| FR-29 | An attendee can list their own tickets and view a ticket they own. | `GET /api/v1/tickets`, `GET /api/v1/tickets/{ticket_id}` |
| FR-30 | The event's owning organiser or an administrator can check in a ticket exactly once. | `POST /api/v1/tickets/check-in` |
| FR-31 | Attendees and organisers of other events must not be able to check in a ticket. | Role and ownership checks |

### 1.4.6 AI-assisted features

| ID | Requirement | Implemented through |
| --- | --- | --- |
| FR-32 | An attendee can request event recommendations based on preferences, city, maximum price and date range. | `POST /api/v1/ai/recommendations` |
| FR-33 | An attendee can ask a question about one published event; the answer must be grounded in that event's database record. | `POST /api/v1/ai/events/{event_id}/ask` |
| FR-34 | An owning organiser or administrator can request a draft event description without saving it automatically. | `POST /api/v1/ai/event-description` |
| FR-35 | AI features must validate inputs, limit request rates and fail gracefully when the LLM is unavailable. | AI service, rate limiter and error handlers |

### 1.4.7 Platform and operational requirements

| ID | Requirement | Implemented through |
| --- | --- | --- |
| FR-36 | The API must expose a welcome endpoint and a health endpoint that verifies database connectivity. | `GET /`, `GET /health` |
| FR-37 | All API operations must be documented interactively. | OpenAPI schema and Swagger UI at `/docs` |
| FR-38 | Errors must use a consistent machine-readable envelope with appropriate HTTP status codes. | Global exception handlers |
| FR-39 | List endpoints must support pagination and useful filters. | Shared pagination schemas and query parameters |
| FR-40 | The API must be deployable with environment-based configuration and database migrations. | `.env`, Alembic, Neon PostgreSQL, Render |

---

## 1.5 Non-functional requirements

| ID | Category | Requirement | How it is addressed |
| --- | --- | --- | --- |
| NFR-01 | Security | Passwords must never be stored in plain text. | Argon2 password hashing through `pwdlib` |
| NFR-02 | Security | API access must require valid authentication where appropriate. | JWT bearer access tokens; rotating refresh tokens |
| NFR-03 | Security | Users must only perform actions allowed by their role and ownership. | Role guards plus event, booking, payment and ticket ownership checks |
| NFR-04 | Security | Sensitive configuration must not be committed to source control. | `.env` is gitignored; production values are Render environment variables |
| NFR-05 | Security | Common injection attacks must be prevented. | SQLAlchemy parameterised queries; Pydantic input validation |
| NFR-06 | Integrity | Bookings must not oversell tickets or double-charge. | ACID transactions, `SELECT ... FOR UPDATE`, unique idempotency keys |
| NFR-07 | Integrity | Database relationships and valid ranges must be enforced. | Primary keys, foreign keys, unique and check constraints |
| NFR-08 | Reliability | Booking expiry and cancellation must release seats exactly once. | Transactional state transitions and status checks |
| NFR-09 | Performance | Common queries must be efficient. | Indexes on event status/date, city/category, bookings and tickets |
| NFR-10 | Correctness | Money must be handled without floating-point rounding errors. | PostgreSQL `NUMERIC(12,2)` and decimal serialisation |
| NFR-11 | Usability | API responses must be predictable and easy for clients to consume. | Consistent schemas, pagination, stable error codes |
| NFR-12 | Maintainability | The codebase must be organised and easy to extend. | Layered structure: routers, schemas, services, models, core |
| NFR-13 | Testability | Core business rules must be verified automatically. | Pytest suite and end-to-end HTTP test harness |
| NFR-14 | Documentation | Every endpoint must be discoverable and testable. | Swagger/OpenAPI, README, testing guide and assessment docs |
| NFR-15 | Deployability | The system must run in a production environment. | Render web service, Neon PostgreSQL, Alembic migrations, `/health` |
| NFR-16 | AI safety | AI output must not invent inventory or modify data. | Database-grounded candidates, validated structured output, no write actions |
| NFR-17 | Availability | AI failures must not break booking or event features. | Timeouts, bounded retries, `502`/`503` responses and rate limiting |

---

## 1.6 Scope, assumptions and constraints

### In scope

- RESTful backend API for authentication, users, categories, events, ticket
  types, bookings, payments, tickets, check-in, sales and AI helpers.
- PostgreSQL relational database with migrations.
- Role-based access control for attendees, organisers and administrators.
- Transactional booking, seat holds, payment idempotency, refunds and expiry.
- OpenAPI documentation and automated tests.
- Deployment on Render with a Neon PostgreSQL database.

### Out of scope

- A web or mobile frontend (the API is frontend-agnostic).
- Real card, mobile-money or bank integrations. A mock payment provider is used
  behind an interface so a real provider such as MTN MoMo can be added later.
- Email, SMS or push notification delivery.
- Physical ticket printing, QR-code image generation and hardware scanners.
- Accounting, tax and advanced financial reporting.

### Assumptions

- Users have an internet connection and a client that can call a REST API.
- The default currency is Rwandan francs (`RWF`), although the schema stores a
  currency code for future expansion.
- New registrations create attendee accounts only; an administrator promotes
  trusted users to organiser.
- The AI features are optional and require a configured LLM API key.
- The development seed dataset is for demonstration only and must not be used
  as production account data.

---

## 1.7 Requirements traceability summary

| Assessment area | Evidence in the solution |
| --- | --- |
| Real-world problem | Event ticketing fragmentation, overselling, fake tickets and manual reconciliation in Rwanda |
| Objectives | General and specific objectives in section 1.2 |
| Functional requirements | FR-01 to FR-40, each mapped to endpoints or services |
| Intended users | Public visitor, attendee, organiser, administrator and system integrations |
| Security | JWT, Argon2, role/ownership checks, environment variables |
| Database | Nine related PostgreSQL tables, constraints, indexes and transactions |
| Documentation | OpenAPI/Swagger, README, testing guide and Task 1/Task 2 documents |
| Deployment | Render web service with Neon PostgreSQL and automatic migrations |