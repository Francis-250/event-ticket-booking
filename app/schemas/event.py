from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import EventStatus
from app.schemas.category import CategoryRead
from app.schemas.ticket_type import TicketTypeRead


def _ensure_timezone(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        raise ValueError("datetime must include a timezone")
    return value


def _clean_required(value: str, label: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{label} must not be blank")
    return cleaned


class EventCreate(BaseModel):
    category_id: UUID
    title: str = Field(min_length=2, max_length=250)
    description: str = Field(min_length=1, max_length=20_000)
    venue: str = Field(min_length=1, max_length=250)
    city: str = Field(min_length=1, max_length=120)
    starts_at: datetime
    ends_at: datetime
    banner_url: str | None = Field(default=None, max_length=500)

    model_config = ConfigDict(extra="forbid")

    @field_validator("title", "description", "venue", "city")
    @classmethod
    def clean_text(cls, value: str) -> str:
        return _clean_required(value, "text")

    @field_validator("starts_at", "ends_at")
    @classmethod
    def validate_timezone(cls, value: datetime) -> datetime:
        return _ensure_timezone(value)

    @model_validator(mode="after")
    def validate_time_range(self) -> "EventCreate":
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        return self


class EventUpdate(BaseModel):
    category_id: UUID | None = None
    title: str | None = Field(default=None, min_length=2, max_length=250)
    description: str | None = Field(default=None, min_length=1, max_length=20_000)
    venue: str | None = Field(default=None, min_length=1, max_length=250)
    city: str | None = Field(default=None, min_length=1, max_length=120)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    banner_url: str | None = Field(default=None, max_length=500)

    model_config = ConfigDict(extra="forbid")

    @field_validator("title", "description", "venue", "city")
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        return None if value is None else _clean_required(value, "text")

    @field_validator("starts_at", "ends_at")
    @classmethod
    def validate_timezone(cls, value: datetime | None) -> datetime | None:
        return _ensure_timezone(value)

    @model_validator(mode="after")
    def reject_null_required_fields(self) -> "EventUpdate":
        for field in (
            "category_id",
            "title",
            "description",
            "venue",
            "city",
            "starts_at",
            "ends_at",
        ):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class EventSummary(BaseModel):
    id: UUID
    organizer_id: UUID
    title: str
    slug: str
    venue: str
    city: str
    starts_at: datetime
    ends_at: datetime
    banner_url: str | None
    status: EventStatus
    category: CategoryRead
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class EventDetail(EventSummary):
    description: str
    ticket_types: list[TicketTypeRead]

    model_config = ConfigDict(from_attributes=True)
