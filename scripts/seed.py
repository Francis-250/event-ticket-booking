"""Seed development data: an admin, an organizer and sample events.

Run after migrations:

    uv run python -m scripts.seed

The script is idempotent: existing seeded users, categories and events are kept
and missing ticket types are added. Seed accounts are for local development only.
"""

import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import Category, Event, TicketType, User
from app.models.enums import EventStatus, UserRole
from app.utils.slug import slugify, unique_slug

SAMPLE_TICKET_TYPES = {
    "Kigali Jazz Night": [
        ("Regular", Decimal("15000.00"), 200, 4),
        ("VIP", Decimal("40000.00"), 40, 2),
    ],
    "Huye Tech Summit": [
        ("Standard", Decimal("10000.00"), 300, 5),
        ("Student", Decimal("5000.00"), 100, 2),
    ],
    "Kigali Arts Expo": [
        ("Day Pass", Decimal("7500.00"), 150, 4),
    ],
    "Amahoro Derby": [
        ("Regular", Decimal("8000.00"), 500, 6),
        ("VIP", Decimal("25000.00"), 100, 2),
    ],
    "Intore Live in Concert": [
        ("Regular", Decimal("12000.00"), 400, 4),
        ("VIP", Decimal("35000.00"), 80, 2),
    ],
    "Rwanda Gospel Choir Concert": [
        ("Regular", Decimal("10000.00"), 300, 4),
        ("Premium", Decimal("25000.00"), 60, 2),
    ],
    "Akagera Sounds Festival": [
        ("Day Pass", Decimal("15000.00"), 500, 4),
        ("Weekend Pass", Decimal("35000.00"), 150, 2),
    ],
    "Nyamirambo Jazz Evening": [
        ("Regular", Decimal("8000.00"), 120, 4),
        ("Front Row", Decimal("20000.00"), 30, 2),
    ],
}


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
    *,
    organizer: User,
    category: Category,
    title: str,
    description: str,
    venue: str,
    city: str,
    starts_at: datetime,
    status: EventStatus,
) -> Event:
    slug = slugify(title)
    event = db.scalar(select(Event).where(Event.slug == slug))
    if event is None:
        event = Event(
            organizer_id=organizer.id,
            category_id=category.id,
            title=title,
            slug=unique_slug(db, Event, title),
            description=description,
            venue=venue,
            city=city,
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=4),
            status=status,
        )
        db.add(event)
        db.flush()
    return event


def _seed_ticket_types(db: Session, event: Event, now: datetime) -> None:
    sales_start = now - timedelta(days=30)
    sales_end = event.starts_at
    for name, price, quantity_total, max_per_booking in SAMPLE_TICKET_TYPES.get(event.title, []):
        existing = db.scalar(
            select(TicketType.id).where(TicketType.event_id == event.id, TicketType.name == name)
        )
        if existing is not None:
            continue
        db.add(
            TicketType(
                event_id=event.id,
                name=name,
                price=price,
                currency="RWF",
                quantity_total=quantity_total,
                max_per_booking=max_per_booking,
                sales_start_at=sales_start,
                sales_end_at=sales_end,
            )
        )


def seed(db: Session) -> dict[str, int]:
    now = datetime.now(UTC)
    admin = _seed_user(
        db,
        email=os.getenv("SEED_ADMIN_EMAIL", "admin@example.com"),
        password=os.getenv("SEED_ADMIN_PASSWORD", "Admin123!"),
        full_name="Platform Admin",
        role=UserRole.ADMIN,
    )
    organizer = _seed_user(
        db,
        email=os.getenv("SEED_ORGANIZER_EMAIL", "organizer@example.com"),
        password=os.getenv("SEED_ORGANIZER_PASSWORD", "Organizer123!"),
        full_name="Sample Organizer",
        role=UserRole.ORGANIZER,
    )
    _seed_user(
        db,
        email=os.getenv("SEED_ATTENDEE_EMAIL", "attendee@example.com"),
        password=os.getenv("SEED_ATTENDEE_PASSWORD", "Attendee123!"),
        full_name="Sample Attendee",
        role=UserRole.ATTENDEE,
    )

    music = _seed_category(db, "Music")
    technology = _seed_category(db, "Technology")
    sports = _seed_category(db, "Sports")
    arts = _seed_category(db, "Arts")
    concerts = _seed_category(db, "Concerts")

    events = [
        _seed_event(
            db,
            organizer=organizer,
            category=music,
            title="Kigali Jazz Night",
            description="An open-air evening of jazz from East African artists.",
            venue="Kigali Convention Centre",
            city="Kigali",
            starts_at=now + timedelta(days=14),
            status=EventStatus.PUBLISHED,
        ),
        _seed_event(
            db,
            organizer=organizer,
            category=technology,
            title="Huye Tech Summit",
            description="Talks, workshops and demos from the local tech community.",
            venue="University of Rwanda Auditorium",
            city="Huye",
            starts_at=now + timedelta(days=30),
            status=EventStatus.PUBLISHED,
        ),
        _seed_event(
            db,
            organizer=organizer,
            category=sports,
            title="Amahoro Derby",
            description="The city's biggest football rivalry returns to Amahoro.",
            venue="Amahoro Stadium",
            city="Kigali",
            starts_at=now + timedelta(days=21),
            status=EventStatus.PUBLISHED,
        ),
        _seed_event(
            db,
            organizer=organizer,
            category=arts,
            title="Kigali Arts Expo",
            description="A draft showcase of painting, sculpture and design.",
            venue="Kigali Cultural Village",
            city="Kigali",
            starts_at=now + timedelta(days=45),
            status=EventStatus.DRAFT,
        ),
        _seed_event(
            db,
            organizer=organizer,
            category=concerts,
            title="Intore Live in Concert",
            description=(
                "Traditional Intore drummers and dancers share the stage with "
                "contemporary Rwandan musicians for one night at BK Arena."
            ),
            venue="BK Arena",
            city="Kigali",
            starts_at=now + timedelta(days=18),
            status=EventStatus.PUBLISHED,
        ),
        _seed_event(
            db,
            organizer=organizer,
            category=concerts,
            title="Rwanda Gospel Choir Concert",
            description=(
                "An evening of gospel music with the Rwanda Gospel Choir and "
                "guest soloists from across the region."
            ),
            venue="Kigali Convention Centre",
            city="Kigali",
            starts_at=now + timedelta(days=26),
            status=EventStatus.PUBLISHED,
        ),
        _seed_event(
            db,
            organizer=organizer,
            category=concerts,
            title="Akagera Sounds Festival",
            description=(
                "Two days of live music by the lake, featuring afrobeat, "
                "amapiano and acoustic sets from East African artists."
            ),
            venue="Akagera Lakeside Grounds",
            city="Musanze",
            starts_at=now + timedelta(days=35),
            status=EventStatus.PUBLISHED,
        ),
        _seed_event(
            db,
            organizer=organizer,
            category=concerts,
            title="Nyamirambo Jazz Evening",
            description=(
                "An intimate jazz evening in Nyamirambo with a quartet, "
                "spoken word and a late-night jam session."
            ),
            venue="Nyamirambo Cultural Space",
            city="Kigali",
            starts_at=now + timedelta(days=9),
            status=EventStatus.PUBLISHED,
        ),
    ]
    for event in events:
        _seed_ticket_types(db, event, now)

    db.commit()

    return {
        "users": db.scalar(select(func.count()).select_from(User)) or 0,
        "categories": db.scalar(select(func.count()).select_from(Category)) or 0,
        "events": db.scalar(select(func.count()).select_from(Event)) or 0,
        "ticket_types": db.scalar(select(func.count()).select_from(TicketType)) or 0,
        "admin_id": str(admin.id),
    }


def main() -> None:
    with SessionLocal() as db:
        summary = seed(db)
    print("Seed complete:")
    for key in ("users", "categories", "events", "ticket_types"):
        print(f"  {key}: {summary[key]}")
    print("  admin: admin@example.com / Admin123! (development only)")
    print("  organizer: organizer@example.com / Organizer123! (development only)")
    print("  attendee: attendee@example.com / Attendee123! (development only)")


if __name__ == "__main__":
    main()
