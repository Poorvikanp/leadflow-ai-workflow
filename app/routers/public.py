from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import SETTINGS
from app.database import get_db
from app.models import Ticket
from app.security import check_csrf
from app.services.ticket_service import TicketInputError, create_ticket
from app.templating import render

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)
FORM_LIMIT = SETTINGS.get("rate_limit", {}).get("public_form", "5/minute")


@router.get("/", response_class=HTMLResponse)
def ticket_form(request: Request):
    return render(request, "form.html", values={})


@router.post("/submit", response_class=HTMLResponse)
@limiter.limit(FORM_LIMIT)
def submit_ticket(request: Request, name: str = Form(""), email: str = Form(""),
                  subject: str = Form(""), message: str = Form(""),
                  csrf: str = Form(""), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    values = {"name": name, "email": email, "subject": subject, "message": message}
    try:
        ticket = create_ticket(db, name=name, email=email, subject=subject, body=message)
    except TicketInputError as exc:
        return render(request, "form.html", status_code=422, values=values, error=str(exc))
    return render(request, "submitted.html", ticket=ticket)


@router.get("/status", response_class=HTMLResponse)
def ticket_status(request: Request, ticket_no: str = "", email: str = "",
                  db: Session = Depends(get_db)):
    if not ticket_no and not email:
        return render(request, "status.html", searched=False)
    ticket = db.scalar(select(Ticket).where(
        Ticket.ticket_no == ticket_no.strip().upper(),
        Ticket.customer_email == email.strip().lower()))
    replies = [m for m in ticket.messages if m.kind == "agent_reply" and not m.is_draft] if ticket else []
    return render(request, "status.html", searched=True, ticket=ticket, replies=replies)
