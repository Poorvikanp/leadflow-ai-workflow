
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Queue, RoutingRule


# These patterns identify strong indicators of an actual security incident.
# General security questions and awareness messages are intentionally excluded.
SECURITY_PATTERNS = [
    re.compile(
        r"\b(ransomware|files? (?:are|have been) encrypted|"
        r"data breach|data exfiltration)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(account (?:was |has been )?hacked|"
        r"account (?:was |has been )?compromised|"
        r"unauthori[sz]ed access|"
        r"someone accessed my account without permission)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(unauthori[sz]ed transaction|"
        r"fraudulent transaction|"
        r"money stolen from my account|"
        r"unknown transaction (?:on|from) my account)\b",
        re.IGNORECASE,
    ),
]


def detect_security_incident(subject: str, body: str) -> str | None:
    """Return a security reason when a strong incident indicator matches."""
    text = f"{subject or ''} {body or ''}"

    for pattern in SECURITY_PATTERNS:
        if pattern.search(text):
            return "security_keyword_override"

    return None


def _get_queue_by_name(db: Session, name: str) -> Queue:
    queue = db.scalar(select(Queue).where(Queue.name == name))

    if queue is None:
        raise RuntimeError(f"Required queue is missing: {name}")

    return queue


def route_ticket(
    db: Session,
    *,
    subject: str,
    body: str,
    category: str,
    category_confidence: float,
) -> dict:
    """
    Select a queue using security overrides and database routing rules.

    This function only returns a decision; it does not modify a ticket.
    """
    # Security overrides take precedence over ML predictions.
    security_reason = detect_security_incident(subject, body)

    if security_reason:
        queue = _get_queue_by_name(db, "Security")

        return {
            "queue_id": queue.id,
            "queue_name": queue.name,
            "reason": security_reason,
            "method": "rule",
        }

    # Validate confidence rather than silently accepting invalid values.
    if not 0.0 <= category_confidence <= 1.0:
        raise ValueError("category_confidence must be between 0 and 1")

    rules = db.scalars(
        select(RoutingRule)
        .where(RoutingRule.enabled.is_(True))
        .order_by(RoutingRule.priority.asc())
    ).all()

    for rule in rules:
        if rule.category and rule.category != category:
            continue

        if category_confidence < rule.min_confidence:
            continue

        queue = db.get(Queue, rule.queue_id)

        if queue is None:
            raise RuntimeError(
                f"Routing rule {rule.id} references a missing queue"
            )

        return {
            "queue_id": queue.id,
            "queue_name": queue.name,
            "reason": f"category_rule:{category}",
            "method": "rule",
        }

    # No matching rule or insufficient confidence: human review.
    queue = _get_queue_by_name(db, "Triage")

    return {
        "queue_id": queue.id,
        "queue_name": queue.name,
        "reason": "low_confidence_or_no_matching_rule",
        "method": "fallback",
    }
