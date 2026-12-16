from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.enums import PaymentStatus


class PaymentRead(BaseModel):
    id: UUID
    booking_id: UUID
    provider: str
    provider_reference: str | None
    amount: Decimal
    currency: str
    status: PaymentStatus
    paid_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
