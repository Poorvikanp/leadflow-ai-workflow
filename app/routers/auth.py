from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.security import check_csrf, verify_password
from app.services import audit_service
from app.templating import render

router = APIRouter()


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return render(request, "login.html")


@router.post("/login", response_class=HTMLResponse)
def login(request: Request, email: str = Form(""), password: str = Form(""),
          csrf: str = Form(""), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    user = db.scalar(select(User).where(User.email == email.strip().lower(), User.active))
    if not user or not verify_password(user.password_hash, password):
        audit_service.log(db, "login_failed", detail=email.strip().lower()[:100])
        db.commit()
        return render(request, "login.html", status_code=401, error="Wrong email or password.")
    request.session.clear()  # fresh session on login
    request.session["user"] = {"id": user.id, "name": user.name, "role": user.role}
    audit_service.log(db, "login", user_id=user.id)
    db.commit()
    return RedirectResponse("/queues", status_code=303)


@router.post("/logout")
def logout(request: Request, csrf: str = Form("")):
    check_csrf(request, csrf)
    request.session.clear()
    return RedirectResponse("/", status_code=303)
