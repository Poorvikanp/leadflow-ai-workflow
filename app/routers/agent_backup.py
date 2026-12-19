
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import AuditLog, Classification, Queue, Ticket
from app.security import require_user
from app.templating import render

router = APIRouter()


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

    all_queues = db.scalars(select(Queue).order_by(Queue.id)).all()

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

    review_count = sum(
        1 for t in tickets
        if t.confidence is None or t.confidence < 0.55
    )

    return render(
        request,
        "queues.html",
        queues=all_queues,
        counts=counts,
        current=current,
        tickets=tickets,
        review_count=review_count,
    )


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
        .order_by(Classification.created_at.desc())
    )

    routing_log = db.scalar(
        select(AuditLog)
        .where(
            AuditLog.ticket_id == ticket.id,
            AuditLog.action == "ticket_routed",
        )
        .order_by(AuditLog.created_at.desc())
    )

    return render(
        request,
        "ticket.html",
        ticket=ticket,
        classification=classification,
        routing_log=routing_log,
    )
