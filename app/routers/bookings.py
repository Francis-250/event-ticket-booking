from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.db.session import get_db
from app.models import Booking, User
from app.models.enums import BookingStatus
from app.schemas.booking import BookingCreate, BookingRead
from app.schemas.common import Page, paginate
from app.services import booking_service

router = APIRouter()


@router.post("", response_model=BookingRead, status_code=status.HTTP_201_CREATED)
def create_booking(
    payload: BookingCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Booking:
    return booking_service.create_booking(db, current_user, payload)


@router.get("", response_model=Page[BookingRead])
def list_my_bookings(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status_filter: Annotated[BookingStatus | None, Query(alias="status")] = None,
) -> Page[BookingRead]:
    bookings, total = booking_service.list_user_bookings(
        db, current_user, page=page, page_size=page_size, status=status_filter
    )
    return paginate(
        [BookingRead.model_validate(booking) for booking in bookings], total, page, page_size
    )


@router.get("/{booking_id}", response_model=BookingRead)
def get_booking(
    booking_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Booking:
    return booking_service.get_booking_for_user(db, booking_id, current_user)


@router.post("/{booking_id}/cancel", response_model=BookingRead)
def cancel_booking(
    booking_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Booking:
    return booking_service.cancel_booking(db, booking_id, current_user)
