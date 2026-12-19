
import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Classification, Message, Queue, Ticket
from app.services import audit_service
from app.ai.language import detect_language
from app.ai.classification import classify_ticket
from app.ai.routing import route_ticket

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

MODEL_VERSION = "baseline-v1"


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

    return {
        "name": name,
        "email": email.lower(),
        "subject": subject,
        "body": body,
    }


def create_ticket(
    db: Session,
    *,
    name: str,
    email: str,
    subject: str,
    body: str,
    source: str = "web",
) -> Ticket:
    data = validate_ticket_input(name, email, subject, body)

    # Start with safe fallback values. A model failure must not lose a ticket.
    language_result = {
        "language": "unknown",
        "script": "unknown",
        "confidence": 0.0,
        "method": "fallback",
    }

    classification_result = {
        "category": "unknown",
        "category_confidence": 0.0,
        "urgency": "unknown",
        "urgency_confidence": 0.0,
        "method": "fallback",
    }

    try:
        language_result = detect_language(
            data["subject"],
            data["body"],
        )
    except Exception:
        # Keep the ticket and send it to human review if detection fails.
        pass

    try:
        classification_result = classify_ticket(
            data["subject"],
            data["body"],
        )
    except Exception:
        # Keep the ticket and send it to human review if classification fails.
        pass

    category = classification_result["category"]
    urgency = classification_result["urgency"]
    category_confidence = classification_result["category_confidence"]
    urgency_confidence = classification_result["urgency_confidence"]

    # Routing applies security overrides before normal category rules.
    routing = route_ticket(
        db,
        subject=data["subject"],
        body=data["body"],
        category=category,
        category_confidence=category_confidence,
    )

    ticket = Ticket(
        ticket_no=uuid.uuid4().hex,
        subject=data["subject"],
        customer_name=data["name"],
        customer_email=data["email"],
        source=source,
        language=language_result["language"],
        script=language_result["script"],
        category=category,
        urgency=urgency,
        confidence=category_confidence,
        queue_id=routing["queue_id"],
    )

    try:
        db.add(ticket)
        db.flush()

        ticket.ticket_no = f"CH-{ticket.id:05d}"

        db.add(
            Message(
                ticket_id=ticket.id,
                kind="customer",
                body=data["body"],
            )
        )

        db.add(
            Classification(
                ticket_id=ticket.id,
                model_version=MODEL_VERSION,
                method=(
                    "model"
                    if classification_result["method"] == "model"
                    else "rule"
                ),
                language=language_result["language"],
                script=language_result["script"],
                category=category,
                urgency=urgency,
                lang_conf=language_result["confidence"],
                cat_conf=category_confidence,
                urg_conf=urgency_confidence,
            )
        )

        audit_service.log(
            db,
            "ticket_created",
            ticket_id=ticket.id,
            detail=f"source={source}",
        )

        audit_service.log(
            db,
            "ticket_routed",
            ticket_id=ticket.id,
            detail=(
                f"queue={routing['queue_name']}; "
                f"reason={routing['reason']}; "
                f"category={category}; "
                f"category_confidence={category_confidence:.4f}"
            ),
        )

        db.commit()
        db.refresh(ticket)

        return ticket

    except Exception:
        db.rollback()
        raise
