from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Integer,
    Numeric,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.booking import Booking
    from app.models.ticket import Ticket
    from app.models.ticket_type import TicketType


class BookingItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "booking_items"
    __table_args__ = (
        UniqueConstraint(
            "booking_id", "ticket_type_id", name="uq_booking_items_booking_id_ticket_type_id"
        ),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
    )

    booking_id: Mapped[UUID] = mapped_column(
        ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False
    )
    ticket_type_id: Mapped[UUID] = mapped_column(
        ForeignKey("ticket_types.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    booking: Mapped[Booking] = relationship(back_populates="items")
    ticket_type: Mapped[TicketType] = relationship(back_populates="booking_items")
    tickets: Mapped[list[Ticket]] = relationship(back_populates="booking_item")

    @property
    def ticket_type_name(self) -> str:
        return self.ticket_type.name

    @property
    def subtotal(self) -> Decimal:
        return self.unit_price * self.quantity
