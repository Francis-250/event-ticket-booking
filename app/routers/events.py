from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.deps import get_optional_user, require_organizer
from app.db.session import get_db
from app.models import Event, User
from app.models.enums import EventStatus
from app.schemas.common import Page, paginate
from app.schemas.event import EventCreate, EventDetail, EventSummary, EventUpdate
from app.schemas.sales import EventSalesSummary
from app.services import event_service, sales_service

router = APIRouter()


@router.get("", response_model=Page[EventSummary])
def list_events(
    db: Session = Depends(get_db),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    search: Annotated[str | None, Query(max_length=200)] = None,
    city: Annotated[str | None, Query(max_length=120)] = None,
    category: Annotated[str | None, Query(max_length=140)] = None,
    category_id: UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> Page[EventSummary]:
    events, total = event_service.list_public_events(
        db,
        page=page,
        page_size=page_size,
        search=search,
        city=city,
        category=category,
        category_id=category_id,
        date_from=date_from,
        date_to=date_to,
    )
    return paginate(
        [EventSummary.model_validate(event) for event in events], total, page, page_size
    )


@router.get("/mine", response_model=Page[EventSummary])
def list_my_events(
    db: Session = Depends(get_db),
    organizer: User = Depends(require_organizer),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status_filter: Annotated[EventStatus | None, Query(alias="status")] = None,
) -> Page[EventSummary]:
    events, total = event_service.list_events_for_user(
        db, organizer, page=page, page_size=page_size, status=status_filter
    )
    return paginate(
        [EventSummary.model_validate(event) for event in events], total, page, page_size
    )


@router.get("/{identifier}", response_model=EventDetail)
def get_event(
    identifier: str,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> Event:
    event = event_service.get_event_by_identifier(db, identifier)
    event_service.ensure_can_view(event, current_user)
    return event


@router.post("", response_model=EventDetail, status_code=status.HTTP_201_CREATED)
def create_event(
    payload: EventCreate,
    db: Session = Depends(get_db),
    organizer: User = Depends(require_organizer),
) -> Event:
    return event_service.create_event(db, organizer, payload)


@router.patch("/{event_id}", response_model=EventDetail)
def update_event(
    event_id: UUID,
    payload: EventUpdate,
    db: Session = Depends(get_db),
    organizer: User = Depends(require_organizer),
) -> Event:
    return event_service.update_event(db, event_id, organizer, payload)


@router.get("/{event_id}/sales", response_model=EventSalesSummary)
def get_event_sales(
    event_id: UUID,
    db: Session = Depends(get_db),
    organizer: User = Depends(require_organizer),
) -> EventSalesSummary:
    return sales_service.event_sales_summary(db, event_id, organizer)


@router.post("/{event_id}/publish", response_model=EventDetail)
def publish_event(
    event_id: UUID,
    db: Session = Depends(get_db),
    organizer: User = Depends(require_organizer),
) -> Event:
    return event_service.publish_event(db, event_id, organizer)


@router.post("/{event_id}/cancel", response_model=EventDetail)
def cancel_event(
    event_id: UUID,
    db: Session = Depends(get_db),
    organizer: User = Depends(require_organizer),
) -> Event:
    return event_service.cancel_event(db, event_id, organizer)
