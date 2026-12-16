from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from app.models.enums import EventStatus


class TicketTypeSales(BaseModel):
    ticket_type_id: UUID
    name: str
    price: Decimal
    currency: str
    quantity_total: int
    quantity_reserved: int
    quantity_confirmed: int
    revenue: Decimal
    checked_in: int


class EventSalesSummary(BaseModel):
    event_id: UUID
    title: str
    status: EventStatus
    starts_at: datetime
    currency: str
    total_bookings: int
    confirmed_bookings: int
    pending_bookings: int
    cancelled_bookings: int
    expired_bookings: int
    tickets_reserved: int
    tickets_confirmed: int
    checked_in: int
    gross_revenue: Decimal
    refunded_revenue: Decimal
    ticket_types: list[TicketTypeSales]
