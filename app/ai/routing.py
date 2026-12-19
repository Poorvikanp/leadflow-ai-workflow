
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Queue, RoutingRule


# Strong English, Hindi and Bangla indicators of actual security incidents.
# General awareness questions are intentionally excluded.
SECURITY_PATTERNS = [
    # English: ransomware, data breach and compromised files
    re.compile(
        r"\b(ransomware|files? (?:are|have been) encrypted|"
        r"data breach|data exfiltration)\b",
        re.IGNORECASE,
    ),

    # English: account compromise
    re.compile(
        r"\b(account (?:was |has been )?hacked|"
        r"account (?:was |has been )?compromised|"
        r"unauthori[sz]ed access|"
        r"someone accessed my account without permission)\b",
        re.IGNORECASE,
    ),

    # English: financial fraud
    re.compile(
        r"\b(unauthori[sz]ed transaction|"
        r"fraudulent transaction|"
        r"money stolen from my account|"
        r"unknown transaction (?:on|from) my account)\b",
        re.IGNORECASE,
    ),

    # Hindi: account hacked or accessed without permission
    re.compile(
        r"(मेरा अकाउंट हैक हो गया|"
        r"मेरा खाता हैक हो गया|"
        r"अकाउंट हैक कर लिया|"
        r"बिना अनुमति (?:के )?(?:मेरे )?अकाउंट में प्रवेश|"
        r"मेरे अकाउंट का गलत इस्तेमाल)",
    ),

    # Hindi: unauthorized financial activity
    re.compile(
        r"(मेरे पैसे बिना अनुमति के निकाल लिए|"
        r"मेरे खाते से पैसे निकाल लिए गए|"
        r"मेरे अकाउंट से पैसे कट गए|"
        r"अनधिकृत लेनदेन|"
        r"मेरे खाते में धोखाधड़ी वाला लेनदेन)",
    ),

    # Hindi: ransomware / encrypted files
    re.compile(
        r"(मेरी फाइलें एन्क्रिप्ट कर दी गईं|"
        r"मेरी फाइलें लॉक कर दी गईं|"
        r"रैनसमवेयर हमला)",
    ),

    # Bangla: account compromise
    re.compile(
        r"(আমার অ্যাকাউন্ট হ্যাক হয়েছে|"
        r"আমার অ্যাকাউন্ট হ্যাক হয়েছে|"
        r"আমার একাউন্ট হ্যাক হয়েছে|"
        r"আমার অ্যাকাউন্টে অনুমতি ছাড়া প্রবেশ|"
        r"আমার অ্যাকাউন্টের নিয়ন্ত্রণ অন্য কেউ নিয়েছে)",
    ),

    # Bangla: unauthorized financial activity
    re.compile(
        r"(আমার অনুমতি ছাড়া টাকা কেটে নেওয়া হয়েছে|"
        r"আমার অনুমতি ছাড়া টাকা কেটে নেওয়া হয়েছে|"
        r"আমার অ্যাকাউন্ট থেকে টাকা চুরি হয়েছে|"
        r"আমার অ্যাকাউন্ট থেকে টাকা চুরি হয়েছে|"
        r"অননুমোদিত লেনদেন)",
    ),

    # Bangla: ransomware / encrypted files
    re.compile(
        r"(আমার ফাইলগুলো এনক্রিপ্ট করা হয়েছে|"
        r"আমার ফাইলগুলো লক করা হয়েছে|"
        r"র‍্যানসমওয়্যার আক্রমণ)",
    ),
]


# Basic negation handling. If an incident phrase occurs in a sentence
# that explicitly denies it, do not trigger the security override.
NEGATION_PATTERN = re.compile(
    # r"\b(not|never|no|isn't|wasn't|weren't|haven't|hasn't|"
    # r"didn't|doesn't|without)\b"
    r"\b(not|never|no|isn't|wasn't|weren't|haven't|hasn't|"
    r"didn't|doesn't)\b"
    r"|"
    r"(নয়|নয়|না|নেই|হয়নি|হয়নি|হয় নি|হয় নি)"
    r"|"
    r"(না|নয়|নয়|হয়নি|হয়নি)",
    re.IGNORECASE,
)


def _sentences(text: str) -> list[str]:
    """Split text into simple sentence-sized pieces."""
    return [
        part.strip()
        for part in re.split(r"[.!?।\n]+", text)
        if part.strip()
    ]


def detect_security_incident(subject: str, body: str) -> str | None:
    """Return a security reason when a strong incident indicator matches."""
    text = f"{subject or ''} {body or ''}"

    for sentence in _sentences(text):
        # Avoid triggering on explicitly denied incidents.
        if NEGATION_PATTERN.search(sentence):
            continue

        for pattern in SECURITY_PATTERNS:
            if pattern.search(sentence):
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

    queue = _get_queue_by_name(db, "Triage")

    return {
        "queue_id": queue.id,
        "queue_name": queue.name,
        "reason": "low_confidence_or_no_matching_rule",
        "method": "fallback",
    }
