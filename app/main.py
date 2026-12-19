import hmac
from fastapi import FastAPI, Header, HTTPException

from .config import Settings
from .db import Database
from .llm import build_llm
from .normalize import normalize_instagram, normalize_website
from .pipeline import process_lead


def create_app(settings: Settings | None = None, llm=None, sender=None) -> FastAPI:
    cfg = settings or Settings.from_env()
    db = Database(cfg.db_path)
    llm = llm or build_llm(cfg)
    app = FastAPI(title="LeadFlow", version="0.1")

    def _handle(normalizer, payload: dict, supplied_secret):
        if cfg.webhook_secret and not hmac.compare_digest(supplied_secret or "", cfg.webhook_secret):
            raise HTTPException(401, "invalid webhook secret")
        try:
            lead = normalizer(payload)
        except ValueError as e:
            raise HTTPException(422, str(e))
        return process_lead(db, llm, lead, cfg, sender)

    @app.post("/webhook/instagram")
    def instagram(payload: dict, x_webhook_secret: str | None = Header(default=None)):
        return _handle(normalize_instagram, payload, x_webhook_secret)

    @app.post("/webhook/website")
    def website(payload: dict, x_webhook_secret: str | None = Header(default=None)):
        return _handle(normalize_website, payload, x_webhook_secret)

    @app.get("/leads")
    def leads():
        return db.list_leads()

    @app.get("/leads/{lid}")
    def lead(lid: str):
        row = db.get_lead(lid)
        if not row:
            raise HTTPException(404, "not found")
        return {**row, "activity": db.activity(lid), "messages": db.messages(lid), "audit": db.audit_rows(lid)}

    @app.get("/errors")
    def errors():
        return db.errors()

    @app.get("/health")
    def health():
        if not db.health_check():
            raise HTTPException(503, "database unavailable")
        return {"ok": True, "provider": cfg.llm_provider, "prompt_version": cfg.prompt_version}

    return app


app = create_app() if __name__ != "__main__" else None
