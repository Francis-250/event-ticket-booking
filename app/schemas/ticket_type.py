from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator


def _ensure_timezone(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        raise ValueError("datetime must include a timezone")
    return value


def _clean_name(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("name must not be blank")
    return cleaned


class TicketTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    currency: str = Field(default="RWF", min_length=3, max_length=3)
    quantity_total: int = Field(ge=0)
    max_per_booking: int = Field(default=10, ge=1)
    sales_start_at: datetime
    sales_end_at: datetime

    model_config = ConfigDict(extra="forbid")

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        return _clean_name(value)

    @field_validator("sales_start_at", "sales_end_at")
    @classmethod
    def validate_timezone(cls, value: datetime) -> datetime:
        return _ensure_timezone(value)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def validate_sales_window(self) -> "TicketTypeCreate":
        if self.sales_end_at <= self.sales_start_at:
            raise ValueError("sales_end_at must be after sales_start_at")
        return self


class TicketTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    quantity_total: int | None = Field(default=None, ge=0)
    max_per_booking: int | None = Field(default=None, ge=1)
    sales_start_at: datetime | None = None
    sales_end_at: datetime | None = None

    model_config = ConfigDict(extra="forbid")

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        return None if value is None else _clean_name(value)

    @field_validator("sales_start_at", "sales_end_at")
    @classmethod
    def validate_timezone(cls, value: datetime | None) -> datetime | None:
        return _ensure_timezone(value)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        return value.upper() if value else value

    @model_validator(mode="after")
    def reject_null_required_fields(self) -> "TicketTypeUpdate":
        for field in (
            "name",
            "price",
            "currency",
            "quantity_total",
            "max_per_booking",
            "sales_start_at",
            "sales_end_at",
        ):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class TicketTypeRead(BaseModel):
    id: UUID
    event_id: UUID
    name: str
    price: Decimal
    currency: str
    quantity_total: int
    quantity_sold: int
    max_per_booking: int
    sales_start_at: datetime
    sales_end_at: datetime
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @computed_field
    @property
    def available_quantity(self) -> int:
        return self.quantity_total - self.quantity_sold
