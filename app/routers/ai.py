from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import rate_limit_ai, require_attendee, require_organizer
from app.db.session import get_db
from app.models import User
from app.schemas.ai import (
    EventAnswerResponse,
    EventDescriptionRequest,
    EventDescriptionResponse,
    EventQuestionRequest,
    RecommendationRequest,
    RecommendationResponse,
)
from app.services import ai_service

router = APIRouter()


@router.post("/recommendations", response_model=RecommendationResponse)
def recommend_events(
    payload: RecommendationRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_attendee),
    user: User = Depends(rate_limit_ai),
) -> RecommendationResponse:
    return ai_service.recommend_concerts(db, user, payload)


@router.post("/events/{event_id}/ask", response_model=EventAnswerResponse)
def ask_event(
    event_id: UUID,
    payload: EventQuestionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_attendee),
    _: User = Depends(rate_limit_ai),
) -> EventAnswerResponse:
    return ai_service.answer_event_question(db, event_id, user, payload.question)


@router.post("/event-description", response_model=EventDescriptionResponse)
def write_event_description(
    payload: EventDescriptionRequest,
    db: Session = Depends(get_db),
    organizer: User = Depends(require_organizer),
    _: User = Depends(rate_limit_ai),
) -> EventDescriptionResponse:
    return ai_service.draft_event_description(db, organizer, payload)
