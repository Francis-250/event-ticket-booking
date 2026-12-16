from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.db.session import get_db
from app.models import Ticket, User
from app.models.enums import TicketStatus
from app.schemas.common import Page, paginate
from app.schemas.ticket import TicketCheckIn, TicketRead
from app.services import ticket_service

router = APIRouter()


@router.get("", response_model=Page[TicketRead])
def list_my_tickets(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status_filter: Annotated[TicketStatus | None, Query(alias="status")] = None,
    event_id: UUID | None = None,
) -> Page[TicketRead]:
    tickets, total = ticket_service.list_user_tickets(
        db,
        current_user,
        page=page,
        page_size=page_size,
        status=status_filter,
        event_id=event_id,
    )
    return paginate(
        [TicketRead.model_validate(ticket) for ticket in tickets], total, page, page_size
    )


@router.post("/check-in", response_model=TicketRead)
def check_in(
    payload: TicketCheckIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Ticket:
    return ticket_service.check_in_ticket(db, payload.code, current_user)


@router.get("/{ticket_id}", response_model=TicketRead)
def get_ticket(
    ticket_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Ticket:
    return ticket_service.get_ticket_or_404(db, ticket_id, current_user)
