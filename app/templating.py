from datetime import datetime

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.config import ROOT, SETTINGS
from app.security import csrf_token

templates = Jinja2Templates(directory=str(ROOT / "app" / "templates"))
templates.env.filters["dt"] = lambda v: v.strftime("%d %b %Y, %H:%M") if isinstance(v, datetime) else "—"


def render(request: Request, name: str, status_code: int = 200, **context):
    context.update(
        csrf_token=csrf_token(request),
        user=request.session.get("user"),
        app_name=SETTINGS.get("app", {}).get("name", "Helpdesk"),
    )
    return templates.TemplateResponse(request, name, context, status_code=status_code)
