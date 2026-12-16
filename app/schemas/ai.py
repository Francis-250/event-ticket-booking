from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.config import settings
from app.schemas.category import CategoryRead

MAX_TEXT_LENGTH = settings.llm_max_question_length
MAX_TONE_LENGTH = 120


def _clean_text(value: str, *, label: str = "text") -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{label} must not be blank")
    if len(cleaned) > MAX_TEXT_LENGTH:
        raise ValueError(f"{label} must be at most {MAX_TEXT_LENGTH} characters")
    return cleaned


def _ensure_timezone(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        raise ValueError("datetime must include a timezone")
    return value


class RecommendationRequest(BaseModel):
    preferences: str = Field(min_length=1)
    city: str | None = Field(default=None, max_length=120)
    max_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    date_from: datetime | None = None
    date_to: datetime | None = None
    limit: int = Field(default=5, ge=1, le=10)

    model_config = ConfigDict(extra="forbid")

    @field_validator("preferences")
    @classmethod
    def validate_preferences(cls, value: str) -> str:
        return _clean_text(value, label="preferences")

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("date_from", "date_to")
    @classmethod
    def validate_timezone(cls, value: datetime | None) -> datetime | None:
        return _ensure_timezone(value)

    @model_validator(mode="after")
    def validate_date_range(self) -> "RecommendationRequest":
        if self.date_from and self.date_to and self.date_to < self.date_from:
            raise ValueError("date_to must be on or after date_from")
        return self


class RecommendedEvent(BaseModel):
    id: UUID
    title: str
    slug: str
    venue: str
    city: str
    starts_at: datetime
    ends_at: datetime
    category: CategoryRead
    min_price: Decimal
    currency: str
    available_tickets: int


class RecommendationItem(BaseModel):
    event: RecommendedEvent
    reason: str


class RecommendationResponse(BaseModel):
    recommendations: list[RecommendationItem]
    candidates_considered: int


class EventQuestionRequest(BaseModel):
    question: str = Field(min_length=1)

    model_config = ConfigDict(extra="forbid")

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        return _clean_text(value, label="question")


class EventAnswerResponse(BaseModel):
    event_id: UUID
    answer: str
    answered: bool


class EventDescriptionRequest(BaseModel):
    event_id: UUID
    tone: str = Field(min_length=1)
    notes: str | None = None

    model_config = ConfigDict(extra="forbid")

    @field_validator("tone")
    @classmethod
    def validate_tone(cls, value: str) -> str:
        cleaned = _clean_text(value, label="tone")
        if len(cleaned) > MAX_TONE_LENGTH:
            raise ValueError(f"tone must be at most {MAX_TONE_LENGTH} characters")
        return cleaned

    @field_validator("notes")
    @classmethod
    def validate_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > MAX_TEXT_LENGTH:
            raise ValueError(f"notes must be at most {MAX_TEXT_LENGTH} characters")
        return cleaned


class EventDescriptionResponse(BaseModel):
    title: str
    description: str
