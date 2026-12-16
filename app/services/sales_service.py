from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Booking, BookingItem, Payment, Ticket, User
from app.models.enums import BookingStatus, PaymentStatus, TicketStatus
from app.schemas.sales import EventSalesSummary, TicketTypeSales
from app.services import booking_service
from app.services.event_service import ensure_can_manage, get_event_or_404


def _money(value) -> Decimal:
    return Decimal(value or 0).quantize(Decimal("0.01"))


def event_sales_summary(db: Session, event_id: UUID, user: User) -> EventSalesSummary:
    booking_service.expire_stale_bookings(db)
    event = get_event_or_404(db, event_id)
    ensure_can_manage(event, user)

    booking_counts = dict(
        db.execute(
            select(Booking.status, func.count())
            .where(Booking.event_id == event.id)
            .group_by(Booking.status)
        ).all()
    )

    confirmed_rows = db.execute(
        select(
            BookingItem.ticket_type_id,
            func.coalesce(func.sum(BookingItem.quantity), 0),
            func.coalesce(func.sum(BookingItem.quantity * BookingItem.unit_price), 0),
        )
        .join(Booking, BookingItem.booking_id == Booking.id)
        .where(
            Booking.event_id == event.id,
            Booking.status == BookingStatus.CONFIRMED,
        )
        .group_by(BookingItem.ticket_type_id)
    ).all()
    confirmed = {
        row[0]: {"quantity": int(row[1]), "revenue": _money(row[2])} for row in confirmed_rows
    }

    checked_in_rows = db.execute(
        select(BookingItem.ticket_type_id, func.count(Ticket.id))
        .join(Ticket, Ticket.booking_item_id == BookingItem.id)
        .join(Booking, BookingItem.booking_id == Booking.id)
        .where(Booking.event_id == event.id, Ticket.status == TicketStatus.USED)
        .group_by(BookingItem.ticket_type_id)
    ).all()
    checked_in = {row[0]: int(row[1]) for row in checked_in_rows}

    gross_revenue = _money(
        db.scalar(
            select(func.coalesce(func.sum(Booking.total_amount), 0)).where(
                Booking.event_id == event.id,
                Booking.status == BookingStatus.CONFIRMED,
            )
        )
    )
    refunded_revenue = _money(
        db.scalar(
            select(func.coalesce(func.sum(Payment.amount), 0))
            .select_from(Payment)
            .join(Booking, Payment.booking_id == Booking.id)
            .where(
                Booking.event_id == event.id,
                Payment.status == PaymentStatus.REFUNDED,
            )
        )
    )

    ticket_types = sorted(event.ticket_types, key=lambda item: (item.price, item.name))
    ticket_type_sales = []
    for ticket_type in ticket_types:
        matched = confirmed.get(ticket_type.id, {"quantity": 0, "revenue": Decimal("0.00")})
        ticket_type_sales.append(
            TicketTypeSales(
                ticket_type_id=ticket_type.id,
                name=ticket_type.name,
                price=ticket_type.price,
                currency=ticket_type.currency,
                quantity_total=ticket_type.quantity_total,
                quantity_reserved=ticket_type.quantity_sold,
                quantity_confirmed=matched["quantity"],
                revenue=matched["revenue"],
                checked_in=checked_in.get(ticket_type.id, 0),
            )
        )

    return EventSalesSummary(
        event_id=event.id,
        title=event.title,
        status=event.status,
        starts_at=event.starts_at,
        currency=ticket_types[0].currency if ticket_types else "RWF",
        total_bookings=sum(booking_counts.values()),
        confirmed_bookings=booking_counts.get(BookingStatus.CONFIRMED, 0),
        pending_bookings=booking_counts.get(BookingStatus.PENDING, 0),
        cancelled_bookings=booking_counts.get(BookingStatus.CANCELLED, 0),
        expired_bookings=booking_counts.get(BookingStatus.EXPIRED, 0),
        tickets_reserved=sum(item.quantity_sold for item in ticket_types),
        tickets_confirmed=sum(item["quantity"] for item in confirmed.values()),
        checked_in=sum(checked_in.values()),
        gross_revenue=gross_revenue,
        refunded_revenue=refunded_revenue,
        ticket_types=ticket_type_sales,
    )
