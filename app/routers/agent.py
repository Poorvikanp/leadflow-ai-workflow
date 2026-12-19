
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import (
    AuditLog,
    Classification,
    Correction,
    Queue,
    Ticket,
    User,
)
from app.security import check_csrf, require_user
from app.services import audit_service
from app.templating import render

router = APIRouter()


# --------------------------------------------------
# ALLOWED VALUES
# --------------------------------------------------

ALLOWED_CATEGORIES = {
    "billing",
    "technical",
    "security",
    "account",
    "other",
}

ALLOWED_URGENCIES = {
    "low",
    "normal",
    "high",
    "urgent",
}

ALLOWED_STATUS_TRANSITIONS = {
    "new": {"open"},
    "open": {"pending", "resolved"},
    "pending": {"open", "resolved"},
    "resolved": {"open", "closed"},
    "closed": {"open"},
}


# --------------------------------------------------
# QUEUE DASHBOARD
# --------------------------------------------------

@router.get("/queues", response_class=HTMLResponse)
def queues(
    request: Request,
    queue: int | None = None,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_user),
):
    counts = dict(
        db.execute(
            select(Ticket.queue_id, func.count())
            .where(Ticket.status != "closed")
            .group_by(Ticket.queue_id)
        ).all()
    )

    all_queues = db.scalars(
        select(Queue).order_by(Queue.id)
    ).all()

    current = next(
        (q for q in all_queues if q.id == queue),
        all_queues[0] if all_queues else None,
    )

    tickets = []

    if current:
        tickets = db.scalars(
            select(Ticket)
            .options(selectinload(Ticket.queue))
            .where(Ticket.queue_id == current.id)
            .order_by(Ticket.created_at.desc())
            .limit(200)
        ).all()

    # Fetch the latest classification for each displayed ticket.
    classification_by_ticket = {}

    if tickets:
        classifications = db.scalars(
            select(Classification)
            .where(
                Classification.ticket_id.in_(
                    [ticket.id for ticket in tickets]
                )
            )
            .order_by(
                Classification.created_at.desc(),
                Classification.id.desc(),
            )
        ).all()

        for item in classifications:
            classification_by_ticket.setdefault(
                item.ticket_id,
                item,
            )

    # Require human review if either prediction is missing
    # or its confidence is below the 55% threshold.
    review_count = sum(
        1
        for ticket in tickets
        if (
            ticket.id not in classification_by_ticket
            or classification_by_ticket[ticket.id].cat_conf is None
            or classification_by_ticket[ticket.id].cat_conf < 0.55
            or classification_by_ticket[ticket.id].urg_conf is None
            or classification_by_ticket[ticket.id].urg_conf < 0.55
        )
    )

    return render(
        request,
        "queues.html",
        queues=all_queues,
        counts=counts,
        current=current,
        tickets=tickets,
        review_count=review_count,
        classification_by_ticket=classification_by_ticket,
    )


# --------------------------------------------------
# ROUTING ACCURACY REPORT
# --------------------------------------------------

@router.get("/reports/accuracy", response_class=HTMLResponse)
def routing_accuracy_report(
    request: Request,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_user),
):
    # Latest original AI prediction per ticket.
    classifications = db.scalars(
        select(Classification).order_by(
            Classification.created_at.desc(),
            Classification.id.desc(),
        )
    ).all()

    original_predictions = {}

    for item in classifications:
        original_predictions.setdefault(item.ticket_id, item)

    # All corrections in chronological order.
    corrections = db.scalars(
        select(Correction).order_by(
            Correction.created_at.asc(),
            Correction.id.asc(),
        )
    ).all()

    by_ticket = {}

    for correction in corrections:
        by_ticket.setdefault(
            correction.ticket_id, []
        ).append(correction)

    reviewed_tickets = len(by_ticket)

    def calculate_metric(field):
        reviewed = 0
        matches = 0
        corrected = 0

        for ticket_id, ticket_corrections in by_ticket.items():

            field_changes = [
                item
                for item in ticket_corrections
                if item.field == field
            ]

            if not field_changes:
                continue

            if field in {"category", "urgency"}:
                prediction = original_predictions.get(ticket_id)

                if prediction is None:
                    continue

                original_value = getattr(prediction, field)

            else:
                # First queue correction stores the original queue.
                original_value = field_changes[0].old_value

            final_value = field_changes[-1].new_value

            reviewed += 1

            if original_value == final_value:
                matches += 1
            else:
                corrected += 1

        accuracy = (
            round(matches / reviewed * 100, 2)
            if reviewed
            else None
        )

        return {
            "reviewed": reviewed,
            "matches": matches,
            "corrected": corrected,
            "accuracy": accuracy,
        }

    category_metrics = calculate_metric("category")
    urgency_metrics = calculate_metric("urgency")
    queue_metrics = calculate_metric("queue")

    total_field_reviews = (
        category_metrics["reviewed"]
        + urgency_metrics["reviewed"]
        + queue_metrics["reviewed"]
    )

    total_matches = (
        category_metrics["matches"]
        + urgency_metrics["matches"]
        + queue_metrics["matches"]
    )

    overall_accuracy = (
        round(total_matches / total_field_reviews * 100, 2)
        if total_field_reviews
        else None
    )

    return render(
        request,
        "accuracy.html",
        reviewed_tickets=reviewed_tickets,
        category_metrics=category_metrics,
        urgency_metrics=urgency_metrics,
        queue_metrics=queue_metrics,
        total_field_reviews=total_field_reviews,
        overall_accuracy=overall_accuracy,
    )


# --------------------------------------------------
# TICKET DETAILS
# --------------------------------------------------

@router.get("/tickets/{ticket_id}", response_class=HTMLResponse)
def ticket_detail(
    request: Request,
    ticket_id: int,
    db: Session = Depends(get_db),
    _user: dict = Depends(require_user),
):
    ticket = db.scalar(
        select(Ticket)
        .options(
            selectinload(Ticket.queue),
            selectinload(Ticket.messages),
        )
        .where(Ticket.id == ticket_id)
    )

    if not ticket:
        raise HTTPException(404, "Ticket not found.")

    classification = db.scalar(
        select(Classification)
        .where(Classification.ticket_id == ticket.id)
        .order_by(
            Classification.created_at.desc(),
            Classification.id.desc(),
        )
    )

    routing_log = db.scalar(
        select(AuditLog)
        .where(
            AuditLog.ticket_id == ticket.id,
            AuditLog.action == "ticket_routed",
        )
        .order_by(AuditLog.created_at.desc())
    )

    corrections = db.execute(
        select(Correction, User.name)
        .join(User, User.id == Correction.agent_id)
        .where(Correction.ticket_id == ticket.id)
        .order_by(Correction.created_at.desc(), Correction.id.desc())
    ).all()

    status_history = db.execute(
        select(AuditLog, User.name)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(
            AuditLog.ticket_id == ticket.id,
            AuditLog.action == "ticket_status_changed",
        )
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
    ).all()

    all_queues = db.scalars(
        select(Queue).order_by(Queue.name)
    ).all()

    return render(
        request,
        "ticket.html",
        ticket=ticket,
        classification=classification,
        routing_log=routing_log,
        corrections=corrections,
        status_history=status_history,
        all_queues=all_queues,
    )


# --------------------------------------------------
# TICKET STATUS MANAGEMENT
# --------------------------------------------------

@router.post("/tickets/{ticket_id}/status")
def update_ticket_status(
    request: Request,
    ticket_id: int,
    csrf: str = Form(""),
    status: str = Form(...),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_user),
):
    check_csrf(request, csrf)

    ticket = db.get(Ticket, ticket_id)

    if not ticket:
        raise HTTPException(404, "Ticket not found.")

    if status not in ALLOWED_STATUS_TRANSITIONS:
        raise HTTPException(422, "Invalid ticket status.")

    old_status = ticket.status

    if status == old_status:
        raise HTTPException(
            422,
            "Ticket already has this status.",
        )

    allowed_next = ALLOWED_STATUS_TRANSITIONS.get(
        old_status, set()
    )

    if status not in allowed_next:
        raise HTTPException(
            422,
            f"Cannot change ticket status from "
            f"{old_status} to {status}.",
        )

    try:
        ticket.status = status

        audit_service.log(
            db,
            "ticket_status_changed",
            ticket_id=ticket.id,
            user_id=current_user["id"],
            detail=f"Status changed: {old_status} -> {status}",
        )

        db.commit()

    except Exception:
        db.rollback()
        raise

    return RedirectResponse(
        url=f"/tickets/{ticket_id}",
        status_code=303,
    )


# --------------------------------------------------
# AGENT CORRECTIONS
# --------------------------------------------------

@router.post("/tickets/{ticket_id}/correct")
def correct_ticket(
    request: Request,
    ticket_id: int,
    csrf: str = Form(""),
    category: str = Form(...),
    urgency: str = Form(...),
    queue_id: int = Form(...),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_user),
):
    check_csrf(request, csrf)

    if category not in ALLOWED_CATEGORIES:
        raise HTTPException(
            422,
            "Invalid ticket category.",
        )

    if urgency not in ALLOWED_URGENCIES:
        raise HTTPException(
            422,
            "Invalid ticket urgency.",
        )

    ticket = db.get(Ticket, ticket_id)

    if not ticket:
        raise HTTPException(404, "Ticket not found.")

    queue = db.get(Queue, queue_id)

    if not queue:
        raise HTTPException(
            422,
            "Selected queue does not exist.",
        )

    changes = []

    try:
        # Category correction.
        if ticket.category != category:
            changes.append(
                ("category", ticket.category, category)
            )
            ticket.category = category

        # Urgency correction.
        if ticket.urgency != urgency:
            changes.append(
                ("urgency", ticket.urgency, urgency)
            )
            ticket.urgency = urgency

        # Queue correction.
        old_queue = (
            db.get(Queue, ticket.queue_id)
            if ticket.queue_id
            else None
        )

        if ticket.queue_id != queue.id:
            changes.append(
                (
                    "queue",
                    old_queue.name if old_queue else None,
                    queue.name,
                )
            )
            ticket.queue_id = queue.id

        # Save individual corrections.
        for field, old_value, new_value in changes:
            db.add(
                Correction(
                    ticket_id=ticket.id,
                    field=field,
                    old_value=old_value,
                    new_value=new_value,
                    agent_id=current_user["id"],
                )
            )

        # Record correction audit log.
        if changes:
            details = "; ".join(
                f"{field}: {old or 'None'} -> {new}"
                for field, old, new in changes
            )

            audit_service.log(
                db,
                "ticket_corrected",
                ticket_id=ticket.id,
                user_id=current_user["id"],
                detail=details,
            )

        db.commit()

    except Exception:
        db.rollback()
        raise

    return RedirectResponse(
        url=f"/tickets/{ticket_id}",
        status_code=303,
    )
