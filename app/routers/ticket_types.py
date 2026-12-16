from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.deps import get_optional_user, require_organizer
from app.db.session import get_db
from app.models import TicketType, User
from app.schemas.ticket_type import TicketTypeCreate, TicketTypeRead, TicketTypeUpdate
from app.services import ticket_type_service

router = APIRouter()


@router.get("/events/{event_id}/ticket-types", response_model=list[TicketTypeRead])
def list_ticket_types(
    event_id: UUID,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> list[TicketType]:
    return ticket_type_service.list_ticket_types(db, event_id, current_user)


@router.post(
    "/events/{event_id}/ticket-types",
    response_model=TicketTypeRead,
    status_code=status.HTTP_201_CREATED,
)
def create_ticket_type(
    event_id: UUID,
    payload: TicketTypeCreate,
    db: Session = Depends(get_db),
    organizer: User = Depends(require_organizer),
) -> TicketType:
    return ticket_type_service.create_ticket_type(db, event_id, organizer, payload)


@router.patch("/ticket-types/{ticket_type_id}", response_model=TicketTypeRead)
def update_ticket_type(
    ticket_type_id: UUID,
    payload: TicketTypeUpdate,
    db: Session = Depends(get_db),
    organizer: User = Depends(require_organizer),
) -> TicketType:
    return ticket_type_service.update_ticket_type(db, ticket_type_id, organizer, payload)


@router.delete("/ticket-types/{ticket_type_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_ticket_type(
    ticket_type_id: UUID,
    db: Session = Depends(get_db),
    organizer: User = Depends(require_organizer),
) -> None:
    ticket_type_service.delete_ticket_type(db, ticket_type_id, organizer)


@router.patch("/events/{event_id}/ticket-types/{ticket_type_id}", response_model=TicketTypeRead)
def update_ticket_type_nested(
    event_id: UUID,
    ticket_type_id: UUID,
    payload: TicketTypeUpdate,
    db: Session = Depends(get_db),
    organizer: User = Depends(require_organizer),
) -> TicketType:
    return ticket_type_service.update_ticket_type(
        db, ticket_type_id, organizer, payload, event_id=event_id
    )


@router.delete(
    "/events/{event_id}/ticket-types/{ticket_type_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_ticket_type_nested(
    event_id: UUID,
    ticket_type_id: UUID,
    db: Session = Depends(get_db),
    organizer: User = Depends(require_organizer),
) -> None:
    ticket_type_service.delete_ticket_type(db, ticket_type_id, organizer, event_id=event_id)
