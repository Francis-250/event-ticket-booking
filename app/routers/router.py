from fastapi import APIRouter

from app.routers import (
    ai,
    auth,
    bookings,
    categories,
    events,
    payments,
    ticket_types,
    tickets,
    users,
)

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(categories.router, prefix="/categories", tags=["categories"])
api_router.include_router(events.router, prefix="/events", tags=["events"])
api_router.include_router(ticket_types.router, tags=["ticket-types"])
api_router.include_router(bookings.router, prefix="/bookings", tags=["bookings"])
api_router.include_router(payments.router, tags=["payments"])
api_router.include_router(tickets.router, prefix="/tickets", tags=["tickets"])
api_router.include_router(ai.router, prefix="/ai", tags=["ai"])
