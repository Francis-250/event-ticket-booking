from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import DateTime, Enum, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import TicketStatus, enum_values

if TYPE_CHECKING:
    from app.models.booking_item import BookingItem


class Ticket(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tickets"

    booking_item_id: Mapped[UUID] = mapped_column(
        ForeignKey("booking_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[TicketStatus] = mapped_column(
        Enum(TicketStatus, native_enum=False, length=20, values_callable=enum_values),
        default=TicketStatus.VALID,
        server_default=TicketStatus.VALID.value,
        nullable=False,
    )
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    booking_item: Mapped[BookingItem] = relationship(back_populates="tickets")

    @property
    def ticket_type_name(self) -> str:
        return self.booking_item.ticket_type.name

    @property
    def event(self):
        return self.booking_item.booking.event
