from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import EventStatus, TicketStatus


class TicketEvent(BaseModel):
    id: UUID
    title: str
    slug: str
    venue: str
    city: str
    starts_at: datetime
    ends_at: datetime
    status: EventStatus

    model_config = ConfigDict(from_attributes=True)


class TicketRead(BaseModel):
    id: UUID
    code: str
    status: TicketStatus
    checked_in_at: datetime | None
    ticket_type_name: str
    event: TicketEvent
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TicketCheckIn(BaseModel):
    code: str = Field(min_length=8, max_length=64)

    model_config = ConfigDict(extra="forbid")
