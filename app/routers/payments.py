from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.db.session import get_db
from app.models import Payment, User
from app.schemas.payment import PaymentRead
from app.services import payment_service

router = APIRouter()


@router.post("/bookings/{booking_id}/pay", response_model=PaymentRead)
def pay_booking(
    booking_id: UUID,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Payment:
    return payment_service.pay_booking(db, booking_id, current_user, idempotency_key)


@router.get("/payments/{payment_id}", response_model=PaymentRead)
def get_payment(
    payment_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Payment:
    return payment_service.get_payment_for_user(db, payment_id, current_user)
