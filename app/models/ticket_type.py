from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.booking_item import BookingItem
    from app.models.event import Event


class TicketType(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ticket_types"
    __table_args__ = (
        UniqueConstraint("event_id", "name", name="uq_ticket_types_event_id_name"),
        CheckConstraint("price >= 0", name="price_non_negative"),
        CheckConstraint(
            "quantity_sold >= 0 AND quantity_sold <= quantity_total",
            name="quantity_sold_bounds",
        ),
        CheckConstraint("quantity_total >= 0", name="quantity_total_non_negative"),
        CheckConstraint("max_per_booking > 0", name="max_per_booking_positive"),
    )

    event_id: Mapped[UUID] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="RWF", server_default=text("'RWF'"), nullable=False
    )
    quantity_total: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_sold: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    max_per_booking: Mapped[int] = mapped_column(
        Integer, default=10, server_default=text("10"), nullable=False
    )
    sales_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sales_end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    event: Mapped[Event] = relationship(back_populates="ticket_types")
    booking_items: Mapped[list[BookingItem]] = relationship(back_populates="ticket_type")
