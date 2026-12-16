"""Seed a deterministic development dataset.

Run after migrations:

    uv run python -m scripts.seed

The seed is idempotent: users are matched by email, categories by name, events
by slug, ticket types by event and name, bookings by reference, payments by
idempotency key and tickets by code. Re-running it updates the dataset in place
and never duplicates rows.

The script refuses to run when ENVIRONMENT is production.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import Booking, BookingItem, Category, Event, Payment, Ticket, TicketType, User
from app.models.enums import BookingStatus, EventStatus, PaymentStatus, TicketStatus, UserRole
from app.utils.slug import slugify, unique_slug

PRODUCTION_ENVIRONMENTS = {"production", "prod"}

DEV_ACCOUNTS: tuple[tuple[str, str, str, UserRole], ...] = (
    ("admin@example.com", "Admin123!", "Platform Admin", UserRole.ADMIN),
    ("organizer@example.com", "Organizer123!", "Aline Uwase", UserRole.ORGANIZER),
    ("organizer2@example.com", "Organizer123!", "Eric Habimana", UserRole.ORGANIZER),
    ("attendee1@example.com", "Attendee123!", "Diane Mukamana", UserRole.ATTENDEE),
    ("attendee2@example.com", "Attendee123!", "Patrick Niyonzima", UserRole.ATTENDEE),
    ("attendee3@example.com", "Attendee123!", "Claudine Uwimana", UserRole.ATTENDEE),
    ("attendee4@example.com", "Attendee123!", "Samuel Nshuti", UserRole.ATTENDEE),
    ("attendee5@example.com", "Attendee123!", "Grace Ingabire", UserRole.ATTENDEE),
)

CATEGORY_NAMES = ("Concert", "Conference", "Sports", "Theatre")


class SeedNotAllowedError(RuntimeError):
    """Raised when the seed is pointed at a production environment."""


@dataclass(frozen=True)
class TicketTypeSpec:
    name: str
    price: Decimal
    quantity_total: int
    max_per_booking: int = 4


@dataclass(frozen=True)
class EventSpec:
    title: str
    category: str
    organizer_email: str
    description: str
    venue: str
    city: str
    starts_in_days: int
    status: EventStatus
    ticket_types: tuple[TicketTypeSpec, ...]
    duration_hours: int = 4


@dataclass(frozen=True)
class BookingSpec:
    reference: str
    attendee_email: str
    event_title: str
    ticket_type: str
    quantity: int
    status: BookingStatus
    payment_status: PaymentStatus | None = None
    used_tickets: int = 0


EVENTS: tuple[EventSpec, ...] = (
    EventSpec(
        title="Nyamirambo Jazz Evening",
        category="Concert",
        organizer_email="organizer@example.com",
        description=(
            "An intimate jazz evening in Nyamirambo with a live quartet, "
            "spoken word and a late-night jam session."
        ),
        venue="Nyamirambo Cultural Space",
        city="Kigali",
        starts_in_days=9,
        status=EventStatus.PUBLISHED,
        ticket_types=(
            TicketTypeSpec("Regular", Decimal("8000.00"), 120),
            TicketTypeSpec("Front Row", Decimal("20000.00"), 30, 2),
        ),
    ),
    EventSpec(
        title="Intore Live in Concert",
        category="Concert",
        organizer_email="organizer@example.com",
        description=(
            "Traditional Intore drummers and dancers share the stage with "
            "contemporary Rwandan musicians for one night at BK Arena."
        ),
        venue="BK Arena",
        city="Kigali",
        starts_in_days=18,
        status=EventStatus.PUBLISHED,
        ticket_types=(
            TicketTypeSpec("Regular", Decimal("12000.00"), 400),
            TicketTypeSpec("VIP", Decimal("35000.00"), 80, 2),
        ),
    ),
    EventSpec(
        title="Rwanda Gospel Choir Concert",
        category="Concert",
        organizer_email="organizer@example.com",
        description=(
            "An evening of gospel music with the Rwanda Gospel Choir and "
            "guest soloists from across the region."
        ),
        venue="Kigali Convention Centre",
        city="Kigali",
        starts_in_days=26,
        status=EventStatus.PUBLISHED,
        ticket_types=(
            TicketTypeSpec("Regular", Decimal("10000.00"), 300),
            TicketTypeSpec("Premium", Decimal("25000.00"), 60, 2),
        ),
    ),
    EventSpec(
        title="Akagera Sounds Festival",
        category="Concert",
        organizer_email="organizer@example.com",
        description=(
            "Two days of live music by the lake, featuring afrobeat, amapiano "
            "and acoustic sets from East African artists."
        ),
        venue="Akagera Lakeside Grounds",
        city="Musanze",
        starts_in_days=35,
        status=EventStatus.PUBLISHED,
        ticket_types=(
            TicketTypeSpec("Day Pass", Decimal("15000.00"), 500),
            TicketTypeSpec("Weekend Pass", Decimal("35000.00"), 150, 2),
        ),
        duration_hours=8,
    ),
    EventSpec(
        title="Rubavu Beach Concert",
        category="Concert",
        organizer_email="organizer@example.com",
        description=(
            "A sunset concert on the shores of Lake Kivu with beach games, "
            "food stalls and live afro-fusion performances."
        ),
        venue="Rubavu Beach",
        city="Rubavu",
        starts_in_days=47,
        status=EventStatus.PUBLISHED,
        ticket_types=(
            TicketTypeSpec("Regular", Decimal("9000.00"), 200),
            # Seeded so that this VIP allocation is completely sold out.
            TicketTypeSpec("VIP", Decimal("28000.00"), 40, 40),
        ),
    ),
    EventSpec(
        title="Community Free Concert",
        category="Concert",
        organizer_email="organizer@example.com",
        description=(
            "A free community concert in Huye with local choirs, dancers and "
            "a youth orchestra. Everyone is welcome."
        ),
        venue="Huye Community Grounds",
        city="Huye",
        starts_in_days=12,
        status=EventStatus.PUBLISHED,
        ticket_types=(
            TicketTypeSpec("Free Entry", Decimal("0.00"), 300),
            TicketTypeSpec("Free VIP", Decimal("0.00"), 50, 2),
        ),
    ),
    EventSpec(
        title="Kigali Tech Conference",
        category="Conference",
        organizer_email="organizer@example.com",
        description=(
            "Talks, workshops and demos from Rwanda's technology community, "
            "covering AI, fintech and cloud engineering."
        ),
        venue="Kigali Convention Centre",
        city="Kigali",
        starts_in_days=21,
        status=EventStatus.PUBLISHED,
        ticket_types=(
            TicketTypeSpec("Standard", Decimal("25000.00"), 250, 3),
            TicketTypeSpec("Student", Decimal("12000.00"), 100, 3),
        ),
        duration_hours=9,
    ),
    EventSpec(
        title="Amahoro Derby",
        category="Sports",
        organizer_email="organizer2@example.com",
        description=(
            "The city's biggest football rivalry returns to Amahoro Stadium "
            "for a decisive league fixture."
        ),
        venue="Amahoro Stadium",
        city="Kigali",
        starts_in_days=30,
        status=EventStatus.PUBLISHED,
        ticket_types=(
            TicketTypeSpec("Regular", Decimal("8000.00"), 500, 6),
            TicketTypeSpec("VIP", Decimal("25000.00"), 100, 2),
        ),
    ),
    EventSpec(
        title="Kigali Theatre Night",
        category="Theatre",
        organizer_email="organizer2@example.com",
        description=(
            "A double bill of contemporary Rwandan theatre exploring family, "
            "migration and belonging."
        ),
        venue="Kigali Cultural Village",
        city="Kigali",
        starts_in_days=15,
        status=EventStatus.PUBLISHED,
        ticket_types=(
            TicketTypeSpec("Standard", Decimal("10000.00"), 180),
            # Seeded so that exactly one Front Row seat remains.
            TicketTypeSpec("Front Row", Decimal("22000.00"), 40, 40),
        ),
    ),
    EventSpec(
        title="Kigali Arts Expo",
        category="Theatre",
        organizer_email="organizer2@example.com",
        description=(
            "A draft showcase of painting, sculpture and design, still being "
            "curated before publication."
        ),
        venue="Kigali Cultural Village",
        city="Kigali",
        starts_in_days=60,
        status=EventStatus.DRAFT,
        ticket_types=(TicketTypeSpec("Day Pass", Decimal("7500.00"), 150),),
        duration_hours=6,
    ),
    EventSpec(
        title="Lake Kivu Festival",
        category="Concert",
        organizer_email="organizer2@example.com",
        description=(
            "A lakeside festival in Karongi that was cancelled after severe weather warnings."
        ),
        venue="Karongi Lakeside",
        city="Karongi",
        starts_in_days=22,
        status=EventStatus.CANCELLED,
        ticket_types=(TicketTypeSpec("Day Pass", Decimal("12000.00"), 300),),
        duration_hours=8,
    ),
    EventSpec(
        title="Muhanga Cultural Night",
        category="Theatre",
        organizer_email="organizer2@example.com",
        description=(
            "An evening of dance, poetry and theatre from Muhanga's cultural collectives."
        ),
        venue="Muhanga Community Hall",
        city="Muhanga",
        starts_in_days=-20,
        status=EventStatus.COMPLETED,
        ticket_types=(
            TicketTypeSpec("Standard", Decimal("7000.00"), 150),
            TicketTypeSpec("Front Row", Decimal("18000.00"), 30, 2),
        ),
    ),
)

BOOKINGS: tuple[BookingSpec, ...] = (
    BookingSpec(
        "SEED-BK-01",
        "attendee2@example.com",
        "Nyamirambo Jazz Evening",
        "Regular",
        2,
        BookingStatus.PENDING,
        PaymentStatus.PENDING,
    ),
    BookingSpec(
        "SEED-BK-02",
        "attendee1@example.com",
        "Nyamirambo Jazz Evening",
        "Regular",
        2,
        BookingStatus.CONFIRMED,
        PaymentStatus.SUCCEEDED,
        used_tickets=1,
    ),
    BookingSpec(
        "SEED-BK-03",
        "attendee3@example.com",
        "Rwanda Gospel Choir Concert",
        "Regular",
        2,
        BookingStatus.CANCELLED,
        PaymentStatus.REFUNDED,
    ),
    BookingSpec(
        "SEED-BK-04",
        "attendee4@example.com",
        "Kigali Tech Conference",
        "Standard",
        1,
        BookingStatus.EXPIRED,
    ),
    BookingSpec(
        "SEED-BK-05",
        "attendee5@example.com",
        "Community Free Concert",
        "Free Entry",
        2,
        BookingStatus.CONFIRMED,
    ),
    BookingSpec(
        "SEED-BK-06",
        "attendee2@example.com",
        "Kigali Theatre Night",
        "Standard",
        1,
        BookingStatus.CONFIRMED,
        PaymentStatus.SUCCEEDED,
        used_tickets=1,
    ),
    BookingSpec(
        "SEED-BK-07",
        "attendee5@example.com",
        "Rubavu Beach Concert",
        "VIP",
        40,
        BookingStatus.CONFIRMED,
        PaymentStatus.SUCCEEDED,
    ),
    BookingSpec(
        "SEED-BK-08",
        "attendee4@example.com",
        "Kigali Theatre Night",
        "Front Row",
        39,
        BookingStatus.CONFIRMED,
        PaymentStatus.SUCCEEDED,
    ),
    BookingSpec(
        "SEED-BK-09",
        "attendee1@example.com",
        "Amahoro Derby",
        "Regular",
        2,
        BookingStatus.PENDING,
        PaymentStatus.FAILED,
    ),
    BookingSpec(
        "SEED-BK-10",
        "attendee3@example.com",
        "Muhanga Cultural Night",
        "Standard",
        2,
        BookingStatus.CONFIRMED,
        PaymentStatus.SUCCEEDED,
        used_tickets=2,
    ),
    BookingSpec(
        "SEED-BK-11",
        "attendee1@example.com",
        "Intore Live in Concert",
        "Regular",
        2,
        BookingStatus.CONFIRMED,
        PaymentStatus.SUCCEEDED,
        used_tickets=1,
    ),
    BookingSpec(
        "SEED-BK-12",
        "attendee2@example.com",
        "Lake Kivu Festival",
        "Day Pass",
        1,
        BookingStatus.CANCELLED,
        PaymentStatus.REFUNDED,
    ),
)


def ensure_seed_allowed() -> None:
    if settings.environment.strip().lower() in PRODUCTION_ENVIRONMENTS:
        raise SeedNotAllowedError(
            "Refusing to seed a production environment. "
            "Set ENVIRONMENT=development to seed local data."
        )


def _seed_user(
    db: Session,
    *,
    email: str,
    password: str,
    full_name: str,
    role: UserRole,
) -> User:
    normalized_email = email.lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None:
        user = User(
            full_name=full_name,
            email=normalized_email,
            password_hash=hash_password(password),
            role=role,
            is_active=True,
        )
        db.add(user)
        db.flush()
    else:
        user.full_name = full_name
        user.role = role
        user.is_active = True
    return user


def _seed_category(db: Session, name: str) -> Category:
    category = db.scalar(select(Category).where(Category.name == name))
    if category is None:
        category = Category(name=name, slug=unique_slug(db, Category, name))
        db.add(category)
        db.flush()
    return category


def _seed_event(
    db: Session,
    spec: EventSpec,
    *,
    category: Category,
    organizer: User,
    now: datetime,
) -> Event:
    slug = slugify(spec.title)
    starts_at = (now + timedelta(days=spec.starts_in_days)).replace(
        hour=18, minute=0, second=0, microsecond=0
    )
    event = db.scalar(select(Event).where(Event.slug == slug))
    if event is None:
        event = Event(
            organizer_id=organizer.id,
            category_id=category.id,
            title=spec.title,
            slug=slug,
            description=spec.description,
            venue=spec.venue,
            city=spec.city,
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=spec.duration_hours),
            status=spec.status,
        )
        db.add(event)
        db.flush()
    else:
        event.organizer_id = organizer.id
        event.category_id = category.id
        event.title = spec.title
        event.description = spec.description
        event.venue = spec.venue
        event.city = spec.city
        event.starts_at = starts_at
        event.ends_at = starts_at + timedelta(hours=spec.duration_hours)
        event.status = spec.status
    return event


def _seed_ticket_types(db: Session, event: Event, spec: EventSpec, now: datetime) -> None:
    sales_start = now - timedelta(days=30)
    for ticket_spec in spec.ticket_types:
        ticket_type = db.scalar(
            select(TicketType).where(
                TicketType.event_id == event.id,
                func.lower(TicketType.name) == ticket_spec.name.lower(),
            )
        )
        if ticket_type is None:
            ticket_type = TicketType(
                event_id=event.id,
                name=ticket_spec.name,
                price=ticket_spec.price,
                currency="RWF",
                quantity_total=ticket_spec.quantity_total,
                max_per_booking=ticket_spec.max_per_booking,
                sales_start_at=sales_start,
                sales_end_at=event.starts_at,
            )
            db.add(ticket_type)
            db.flush()
        else:
            ticket_type.name = ticket_spec.name
            ticket_type.price = ticket_spec.price
            ticket_type.currency = "RWF"
            ticket_type.quantity_total = ticket_spec.quantity_total
            ticket_type.max_per_booking = ticket_spec.max_per_booking
            ticket_type.sales_start_at = sales_start
            ticket_type.sales_end_at = event.starts_at


def _seed_payment(
    db: Session,
    booking: Booking,
    spec: BookingSpec,
    now: datetime,
) -> None:
    key = f"seed-pay-{spec.reference.lower()}"
    payment = db.scalar(select(Payment).where(Payment.idempotency_key == key))
    if spec.payment_status is None:
        if payment is not None:
            db.delete(payment)
        return

    paid_at = (
        now - timedelta(hours=2)
        if spec.payment_status in (PaymentStatus.SUCCEEDED, PaymentStatus.REFUNDED)
        else None
    )
    if payment is None:
        payment = Payment(
            booking_id=booking.id,
            provider="mock",
            provider_reference=f"seed-charge-{spec.reference.lower()}",
            idempotency_key=key,
            amount=booking.total_amount,
            currency=booking.currency,
            status=spec.payment_status,
            paid_at=paid_at,
        )
        db.add(payment)
    else:
        payment.booking_id = booking.id
        payment.amount = booking.total_amount
        payment.currency = booking.currency
        payment.status = spec.payment_status
        payment.paid_at = paid_at


def _seed_tickets(
    db: Session,
    booking: Booking,
    item: BookingItem,
    spec: BookingSpec,
    now: datetime,
) -> None:
    if spec.status in (BookingStatus.CONFIRMED, BookingStatus.CANCELLED):
        quantity = spec.quantity
    else:
        quantity = 0

    codes = [f"seed-{spec.reference.lower()}-{index:02d}" for index in range(1, quantity + 1)]
    existing = {
        ticket.code: ticket
        for ticket in db.scalars(select(Ticket).where(Ticket.booking_item_id == item.id)).all()
    }

    for index, code in enumerate(codes, start=1):
        ticket = existing.pop(code, None)
        if ticket is None:
            ticket = Ticket(booking_item_id=item.id, code=code)
            db.add(ticket)
        if spec.status == BookingStatus.CANCELLED:
            ticket.status = TicketStatus.CANCELLED
            ticket.checked_in_at = None
        elif index <= spec.used_tickets:
            ticket.status = TicketStatus.USED
            ticket.checked_in_at = now - timedelta(hours=1)
        else:
            ticket.status = TicketStatus.VALID
            ticket.checked_in_at = None

    for extra in existing.values():
        db.delete(extra)


def _seed_booking(
    db: Session,
    spec: BookingSpec,
    *,
    users: dict[str, User],
    events: dict[str, Event],
    now: datetime,
) -> Booking:
    event = events[spec.event_title]
    user = users[spec.attendee_email]
    ticket_type = db.scalar(
        select(TicketType).where(
            TicketType.event_id == event.id,
            func.lower(TicketType.name) == spec.ticket_type.lower(),
        )
    )
    if ticket_type is None:
        raise RuntimeError(
            f"Seed ticket type {spec.ticket_type!r} is missing for {spec.event_title!r}"
        )

    total = ticket_type.price * spec.quantity
    if spec.status == BookingStatus.EXPIRED:
        expires_at = now - timedelta(days=1)
    elif spec.status == BookingStatus.PENDING:
        expires_at = now + timedelta(days=1)
    else:
        expires_at = None

    booking = db.scalar(select(Booking).where(Booking.reference == spec.reference))
    if booking is None:
        booking = Booking(
            reference=spec.reference,
            user_id=user.id,
            event_id=event.id,
            status=spec.status,
            total_amount=total,
            currency=ticket_type.currency,
            expires_at=expires_at,
        )
        db.add(booking)
        db.flush()
    else:
        booking.user_id = user.id
        booking.event_id = event.id
        booking.status = spec.status
        booking.total_amount = total
        booking.currency = ticket_type.currency
        booking.expires_at = expires_at

    item = db.scalar(select(BookingItem).where(BookingItem.booking_id == booking.id))
    if item is None:
        item = BookingItem(
            booking_id=booking.id,
            ticket_type_id=ticket_type.id,
            quantity=spec.quantity,
            unit_price=ticket_type.price,
        )
        db.add(item)
        db.flush()
    else:
        item.ticket_type_id = ticket_type.id
        item.quantity = spec.quantity
        item.unit_price = ticket_type.price
        db.flush()

    _seed_payment(db, booking, spec, now)
    _seed_tickets(db, booking, item, spec, now)
    return booking


def _recompute_quantity_sold(db: Session) -> None:
    rows = db.execute(
        select(
            BookingItem.ticket_type_id,
            func.coalesce(func.sum(BookingItem.quantity), 0),
        )
        .join(Booking, BookingItem.booking_id == Booking.id)
        .where(
            Booking.status.in_([BookingStatus.PENDING, BookingStatus.CONFIRMED]),
        )
        .group_by(BookingItem.ticket_type_id)
    ).all()
    sold = {ticket_type_id: int(quantity) for ticket_type_id, quantity in rows}

    for ticket_type in db.scalars(select(TicketType)).all():
        target = sold.get(ticket_type.id, 0)
        if target > ticket_type.quantity_total:
            raise RuntimeError(
                f"Seeded bookings need {target} tickets for {ticket_type.name!r}, "
                f"but quantity_total is {ticket_type.quantity_total}. "
                "Use a fresh development database or raise quantity_total."
            )
        ticket_type.quantity_sold = target


def _count(db: Session, model: type) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def seed(db: Session) -> dict[str, int]:
    """Create or refresh the development dataset. The caller owns the session."""
    ensure_seed_allowed()
    now = datetime.now(UTC)

    users = {
        email: _seed_user(db, email=email, password=password, full_name=full_name, role=role)
        for email, password, full_name, role in DEV_ACCOUNTS
    }
    categories = {name: _seed_category(db, name) for name in CATEGORY_NAMES}

    events: dict[str, Event] = {}
    for spec in EVENTS:
        event = _seed_event(
            db,
            spec,
            category=categories[spec.category],
            organizer=users[spec.organizer_email],
            now=now,
        )
        _seed_ticket_types(db, event, spec, now)
        events[spec.title] = event

    for spec in BOOKINGS:
        _seed_booking(db, spec, users=users, events=events, now=now)

    _recompute_quantity_sold(db)
    db.commit()

    return {
        "users": _count(db, User),
        "categories": _count(db, Category),
        "events": _count(db, Event),
        "ticket_types": _count(db, TicketType),
        "bookings": _count(db, Booking),
        "payments": _count(db, Payment),
        "tickets": _count(db, Ticket),
        "admins": db.scalar(
            select(func.count()).select_from(User).where(User.role == UserRole.ADMIN)
        )
        or 0,
        "organizers": db.scalar(
            select(func.count()).select_from(User).where(User.role == UserRole.ORGANIZER)
        )
        or 0,
        "attendees": db.scalar(
            select(func.count()).select_from(User).where(User.role == UserRole.ATTENDEE)
        )
        or 0,
    }


def main() -> None:
    try:
        with SessionLocal() as db:
            summary = seed(db)
    except SeedNotAllowedError as exc:
        raise SystemExit(str(exc)) from exc

    print("Seed complete (development only):")
    for key in (
        "users",
        "categories",
        "events",
        "ticket_types",
        "bookings",
        "payments",
        "tickets",
    ):
        print(f"  {key}: {summary[key]}")
    print("\nDevelopment logins:")
    for email, password, _full_name, role in DEV_ACCOUNTS:
        print(f"  {role.value:9} {email:24} {password}")


if __name__ == "__main__":
    main()
