from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import BookingStatus
from app.schemas.event import EventSummary


class BookingItemCreate(BaseModel):
    ticket_type_id: UUID
    quantity: int = Field(gt=0, le=100)

    model_config = ConfigDict(extra="forbid")


class BookingCreate(BaseModel):
    event_id: UUID
    items: list[BookingItemCreate] = Field(min_length=1, max_length=20)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def unique_ticket_types(self) -> "BookingCreate":
        ticket_type_ids = [item.ticket_type_id for item in self.items]
        if len(ticket_type_ids) != len(set(ticket_type_ids)):
            raise ValueError("ticket types must be unique within a booking")
        return self


class BookingItemRead(BaseModel):
    id: UUID
    ticket_type_id: UUID
    ticket_type_name: str
    quantity: int
    unit_price: Decimal
    subtotal: Decimal

    model_config = ConfigDict(from_attributes=True)


class BookingRead(BaseModel):
    id: UUID
    reference: str
    user_id: UUID
    event_id: UUID
    status: BookingStatus
    total_amount: Decimal
    currency: str
    expires_at: datetime | None
    created_at: datetime
    updated_at: datetime
    event: EventSummary
    items: list[BookingItemRead]

    model_config = ConfigDict(from_attributes=True)
