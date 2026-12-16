from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.errors import APIError
from app.models import Booking, Payment, User
from app.models.enums import BookingStatus, PaymentStatus, UserRole
from app.services import booking_service
from app.services.payment_providers import get_payment_provider


def get_payment_or_404(db: Session, payment_id: UUID) -> Payment:
    payment = db.scalar(
        select(Payment).where(Payment.id == payment_id).options(joinedload(Payment.booking))
    )
    if payment is None:
        raise APIError(404, "Payment not found", code="payment_not_found")
    return payment


def get_payment_for_user(db: Session, payment_id: UUID, user: User) -> Payment:
    payment = get_payment_or_404(db, payment_id)
    if payment.booking.user_id != user.id and user.role != UserRole.ADMIN:
        raise APIError(404, "Payment not found", code="payment_not_found")
    return payment


def _existing_payment(db: Session, idempotency_key: str, booking_id: UUID) -> Payment | None:
    payment = db.scalar(
        select(Payment)
        .where(Payment.idempotency_key == idempotency_key)
        .options(joinedload(Payment.booking))
    )
    if payment is None:
        return None
    if payment.booking_id != booking_id:
        raise APIError(
            409,
            "This idempotency key was already used for another booking",
            code="idempotency_key_reused",
        )
    return payment


def pay_booking(db: Session, booking_id: UUID, user: User, idempotency_key: str) -> Payment:
    key = idempotency_key.strip()
    if not key:
        raise APIError(422, "Idempotency-Key must not be empty", code="validation_error")

    booking_service.expire_stale_bookings(db)
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise APIError(404, "Booking not found", code="booking_not_found")
    if booking.user_id != user.id:
        raise APIError(404, "Booking not found", code="booking_not_found")

    booking = db.scalar(select(Booking).where(Booking.id == booking_id).with_for_update())
    if booking is None:
        raise APIError(404, "Booking not found", code="booking_not_found")

    existing = _existing_payment(db, key, booking.id)
    if existing is not None:
        return existing

    if booking.status == BookingStatus.CANCELLED:
        raise APIError(409, "Booking is cancelled", code="booking_cancelled")
    if booking.status == BookingStatus.EXPIRED:
        raise APIError(409, "Booking has expired", code="booking_expired")
    if booking.status == BookingStatus.CONFIRMED:
        raise APIError(409, "Booking is already confirmed", code="booking_already_confirmed")

    now = datetime.now(UTC)
    if booking.expires_at is None or booking.expires_at <= now:
        booking_service.expire_locked_booking(db, booking)
        db.commit()
        raise APIError(409, "Booking has expired", code="booking_expired")

    provider = get_payment_provider()
    payment = Payment(
        booking_id=booking.id,
        provider=provider.name,
        idempotency_key=key,
        amount=booking.total_amount,
        currency=booking.currency,
        status=PaymentStatus.PENDING,
    )
    db.add(payment)
    db.flush()

    result = provider.charge(
        amount=booking.total_amount,
        currency=booking.currency,
        booking_reference=booking.reference,
        idempotency_key=key,
    )
    if not result.succeeded:
        payment.status = PaymentStatus.FAILED
        db.commit()
        raise APIError(402, "Payment failed", code="payment_failed")

    payment.status = PaymentStatus.SUCCEEDED
    payment.provider_reference = result.reference
    payment.paid_at = now
    booking.status = BookingStatus.CONFIRMED
    booking.expires_at = None
    booking_service.generate_tickets_for_booking(db, booking)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        existing = db.scalar(select(Payment).where(Payment.idempotency_key == key))
        if existing is not None and existing.booking_id == booking_id:
            return existing
        raise APIError(
            409,
            "This idempotency key was already used for another booking",
            code="idempotency_key_reused",
        ) from exc

    return get_payment_or_404(db, payment.id)
