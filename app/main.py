import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from starlette.middleware.sessions import SessionMiddleware

from app.config import ROOT, secret_key
from app.database import init_db
from app.routers import agent, auth, public
from app.security import LoginRequired
from app.templating import render

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Multilingual Helpdesk", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=secret_key(), same_site="lax",
                   max_age=8 * 3600, session_cookie="helpdesk_session")
app.mount("/static", StaticFiles(directory=str(ROOT / "app" / "static")), name="static")
app.state.limiter = public.limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.include_router(public.router)
app.include_router(auth.router)
app.include_router(agent.router)


@app.exception_handler(LoginRequired)
def login_required_handler(request: Request, _exc: LoginRequired):
    return RedirectResponse("/login", status_code=303)


@app.exception_handler(HTTPException)
def http_error_handler(request: Request, exc: HTTPException):
    return render(request, "error.html", status_code=exc.status_code, message=exc.detail)


@app.get("/health")
def health():
    return {"status": "ok"}
