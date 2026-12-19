import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Message, Queue, Ticket
from app.services import audit_service

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class TicketInputError(ValueError):
    """User-facing validation problem with a submitted ticket."""


def validate_ticket_input(name: str, email: str, subject: str, body: str) -> dict:
    name, email, subject, body = (v.strip() for v in (name, email, subject, body))
    if not 1 <= len(name) <= 100:
        raise TicketInputError("Please enter your name (up to 100 characters).")
    if len(email) > 200 or not EMAIL_RE.match(email):
        raise TicketInputError("Please enter a valid email address.")
    if not 3 <= len(subject) <= 150:
        raise TicketInputError("The subject must be between 3 and 150 characters.")
    if not 10 <= len(body) <= 5000:
        raise TicketInputError("Please describe the problem in 10 to 5000 characters.")
    return {"name": name, "email": email.lower(), "subject": subject, "body": body}


def create_ticket(db: Session, *, name: str, email: str, subject: str, body: str,
                  source: str = "web") -> Ticket:
    data = validate_ticket_input(name, email, subject, body)
    # Classification and routing arrive on Day 2; until then every ticket waits in Triage.
    triage = db.scalar(select(Queue).where(Queue.name == "Triage"))
    ticket = Ticket(
        ticket_no=uuid.uuid4().hex,  # placeholder, replaced once the id is known
        subject=data["subject"], customer_name=data["name"],
        customer_email=data["email"], source=source,
        queue_id=triage.id if triage else None,
    )
    db.add(ticket)
    db.flush()
    ticket.ticket_no = f"CH-{ticket.id:05d}"
    db.add(Message(ticket_id=ticket.id, kind="customer", body=data["body"]))
    audit_service.log(db, "ticket_created", ticket_id=ticket.id, detail=f"source={source}")
    db.commit()
    return ticket
