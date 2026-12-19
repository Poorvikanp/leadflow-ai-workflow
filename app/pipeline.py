"""Capture -> Qualify -> Store -> Score -> Act.
LLM does extraction + scoring only. Everything else (identity, status flow, idempotency,
rate limits, opt-out, routing, templates) is deterministic code."""
import json
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from . import guards
from .db import Database
from .llm import LLM, LLMError, structured_call
from .normalize import idempotency_key
from .schemas import Extraction, NormalizedLead, ScoreResult, Status as S
from .state_machine import AUTOMATION_LOCKED, assert_transition
from .templates import render

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
m = guards.mask_pii
_PROCESSING_LOCKS = {}
_PROCESSING_LOCKS_GUARD = Lock()


@contextmanager
def _lock_lead_processing(lead_id):
    with _PROCESSING_LOCKS_GUARD:
        entry = _PROCESSING_LOCKS.get(lead_id)
        if entry is None:
            lock, references = Lock(), 0
        else:
            lock, references = entry
        _PROCESSING_LOCKS[lead_id] = (lock, references + 1)
    try:
        with lock:
            yield
    finally:
        with _PROCESSING_LOCKS_GUARD:
            lock, references = _PROCESSING_LOCKS[lead_id]
            if references == 1:
                del _PROCESSING_LOCKS[lead_id]
            else:
                _PROCESSING_LOCKS[lead_id] = (lock, references - 1)


class SimulatedSender:
    """Logs instead of sending. Swap in Telegram/email by implementing send()."""
    def send(self, lead: dict, channel: str, body: str) -> bool:
        return True


def _prompt(cfg, name):
    return (PROMPTS / cfg.prompt_version / f"{name}.txt").read_text()


def _move(db, lid, new, why=""):
    cur = db.get_lead(lid)["status"]
    if S(cur) == S(new):
        return
    assert_transition(cur, new)
    db.update_lead(lid, status=S(new).value)
    db.add_activity(lid, "status", f"{cur} -> {S(new).value} {why}".strip())


def _upsert(db, lead: NormalizedLead, event_key):
    """Atomically resolve identity, create/update its canonical record, and retain the event."""
    return db.upsert_identity(lead, event_key)


def _handover(db, lid, reason, cfg, model=""):
    _move(db, lid, S.HANDED_OVER, f"({reason})")
    db.update_lead(lid, owner="human_queue", handover_reason=reason)
    db.add_activity(lid, "handover", reason)
    db.audit(lid, "act", decision="handover", action=f"handover:{reason}", model=model, prompt_version=cfg.prompt_version)
    return {"outcome": "handed_over", "lead_id": lid, "reason": reason}


def _send(db, lid, template, sender, cfg, model=""):
    """Reserve a rate-limit/idempotency slot before attempting delivery."""
    row = db.get_lead(lid)
    if row["status"] == S.OPTED_OUT.value:
        return False
    body = render(template, row.get("name"), cfg.meet_link)
    channel = "instagram_dm" if row["sources"] and row["sources"][-1] == "instagram" else "email"
    reservation = db.reserve_message(lid, channel, template, body, cfg.max_auto_messages)
    if reservation is None:
        db.add_activity(lid, "send_skipped", f"{template}: rate-limit or already sent")
        previous = [item for item in db.messages(lid) if item["template"] == template]
        if previous and previous[-1]["delivery"] in {"pending", "sent"}:
            return True
        return False
    if not db.begin_message_send(reservation):
        return db.get_lead(lid)["status"] == S.OPTED_OUT.value
    last_error = "delivery returned false"
    for attempt in range(2):
        try:
            if sender.send(row, channel, body):
                db.finish_message(reservation, True)
                db.add_activity(lid, "message", template)
                db.audit(lid, "act", output=m(body), action=f"sent:{template}", model=model, prompt_version=cfg.prompt_version)
                return True
        except Exception as e:
            last_error = type(e).__name__
    db.push_error(lid, "delivery", f"{template} failed", "")
    db.finish_message(reservation, False)
    db.add_activity(lid, "send_failed", f"{template}: {last_error}")
    return False


def process_lead(db: Database, llm: LLM, lead: NormalizedLead, cfg, sender=None) -> dict:
    sender = sender or SimulatedSender()
    key = idempotency_key(lead)
    identity = None
    try:
        identity = _upsert(db, lead, key)
        if identity is None:
            return {"outcome": "duplicate_webhook", "lead_id": db.idempotency_lead(key)}
        with _lock_lead_processing(identity[0]):
            return _run(db, llm, lead, key, sender, cfg, identity)
    except Exception as e:                                  # CRM/unknown failure: queue + allow replay
        db.release_idempotency(key)
        db.push_error(identity[0] if identity else None, "pipeline",
                      f"{type(e).__name__}: {e}", m(lead.message)[:200])
        return {"outcome": "error", "error": type(e).__name__}


def _run(db, llm, lead, key, sender, cfg, identity):
    lid, merged = identity
    pv, model = cfg.prompt_version, llm.model
    scr = guards.screen(lead.message)
    db.audit(lid, "capture", input=m(lead.message), decision=f"merged={merged}", model=model, prompt_version=pv)

    if scr.opt_out:                                         # honour opt-out before anything else
        _move(db, lid, S.OPTED_OUT)
        db.cancel_pending_messages(lid)
        db.add_activity(lid, "opt_out", "lead asked to stop")
        db.audit(lid, "guard", decision="opt_out", action="no_further_messages", model=model, prompt_version=pv)
        return {"outcome": "opted_out", "lead_id": lid}

    current = db.get_lead(lid)
    status = S(current["status"])
    if status in AUTOMATION_LOCKED:                         # a human owns it / finished
        db.add_activity(lid, "inbound_ignored_by_automation", f"status={status.value}")
        return {"outcome": "no_action_locked", "lead_id": lid, "status": status.value}

    if scr.sensitive:                                       # rule-based, not LLM-judged
        return _handover(db, lid, f"sensitive:{scr.sensitive}", cfg, model)

    # A short follow-up from another channel is not evidence that previously
    # established buying intent disappeared. Preserve an established Hot lead
    # and do not send the same automated action twice. A human can reassess it.
    if merged and current.get("label") == "Hot":
        db.add_activity(lid, "qualification_preserved",
                        f"existing Hot classification retained after {lead.source.value} interaction")
        db.audit(lid, "score", decision="preserved_existing_hot",
                 action="no_duplicate_followup", model=model, prompt_version=cfg.prompt_version)
        return {"outcome": "existing_hot_preserved", "lead_id": lid,
                "label": "Hot", "status": status.value}

    # ---- Qualify -------------------------------------------------
    _move(db, lid, S.QUALIFYING)
    form = {"company": lead.company} if lead.company else {}
    user = (f"source: {lead.source.value}\nform_fields: {json.dumps(form)}\n"
            f"<lead_message>\n{guards.sanitize_for_prompt(lead.message)}\n</lead_message>")
    try:
        ex = structured_call(llm, "extract", _prompt(cfg, "extract"), user, Extraction,
                             cfg.llm_retries, cfg.retry_backoff)
    except LLMError as e:
        db.push_error(lid, "extract", str(e))
        db.audit(lid, "extract", input=m(lead.message), decision="llm_failed", model=model, prompt_version=pv)
        return _handover(db, lid, "llm_failure_extract", cfg, model)
    current_row = db.get_lead(lid)
    current_extraction = current_row.get("extracted") or {}
    previous = Extraction.model_validate(current_extraction) if current_extraction else Extraction()
    combined = {}
    for field in ("need", "budget", "timeline", "decision_maker", "company", "location"):
        old_value, new_value = getattr(previous, field), getattr(ex, field)
        if field == "decision_maker" and (old_value is True or new_value is True):
            combined[field] = True
        else:
            combined[field] = new_value if new_value is not None else old_value
    ex = Extraction.model_validate(combined)
    db.update_lead(lid, extracted=ex.model_dump(),
                   company=ex.company or current_row["company"],
                   location=ex.location or current_row["location"])
    db.audit(lid, "extract", input=m(lead.message), output=m(ex.model_dump_json()), model=model, prompt_version=pv)

    # critical details missing? (need; or neither budget nor timeline). Questions are sent only
    # after scoring and guards, and never to Cold/sensitive/injection leads.
    missing = []
    if not ex.need: missing.append("clarify_need")
    if not ex.budget and not ex.timeline: missing.append("clarify_scope")

    # ---- Score ---------------------------------------------------
    suser = f"extraction: {ex.model_dump_json()}\n<lead_message>\n{guards.sanitize_for_prompt(lead.message)}\n</lead_message>"
    try:
        sc = structured_call(llm, "score", _prompt(cfg, "score"), suser, ScoreResult,
                             cfg.llm_retries, cfg.retry_backoff)
    except LLMError as e:
        db.push_error(lid, "score", str(e))
        return _handover(db, lid, "llm_failure_score", cfg, model)
    conf = max(0.0, sc.confidence - (0.1 if "clarify_need" in missing else 0.0))  # no reply assumed -> conservative
    signals = list(sc.signals) + (["injection_attempt"] if scr.injection else [])
    db.update_lead(lid, label=sc.label, reason=sc.reason, confidence=round(conf, 2), signals=signals)
    _move(db, lid, S.SCORED)
    db.audit(lid, "score", input=m(ex.model_dump_json()), output=m(sc.model_dump_json()), model=model, prompt_version=pv,
             decision=f"{sc.label}@{conf:.2f}")

    # ---- Act: deterministic routing ------------------------------
    if scr.injection:
        return _handover(db, lid, "prompt_injection_attempt", cfg, model)
    if conf < cfg.conf_review:
        return _handover(db, lid, "low_confidence", cfg, model)
    if sc.label == "Cold" and conf < cfg.cold_park_min:     # never silently downgrade a maybe-Hot lead
        return _handover(db, lid, "uncertain_cold_protect_hot_recall", cfg, model)

    asked = 0
    if sc.label != "Cold":                                  # max 2 clarifying questions, templated
        for t in missing[:2]:
            asked += int(_send(db, lid, t, sender, cfg, model))
    if db.get_lead(lid)["status"] == S.OPTED_OUT.value:
        return {"outcome": "opted_out", "lead_id": lid}
    if asked:                                               # a clarifying question went out; wait for reply
        _move(db, lid, S.FOLLOW_UP_SENT)
        return {"outcome": "awaiting_reply", "lead_id": lid, "label": sc.label, "confidence": round(conf, 2)}
    tmpl = {"Hot": "hot_booking", "Warm": "warm_followup", "Cold": "cold_nurture"}[sc.label]
    if sc.label == "Cold" and (conf >= 0.85):                # clearly cold: park, don't even nurture
        db.update_lead(lid, owner="parked")
        db.add_activity(lid, "parked", "clearly cold")
        return {"outcome": "parked", "lead_id": lid, "label": "Cold", "confidence": round(conf, 2)}
    sent = _send(db, lid, tmpl, sender, cfg, model)
    if db.get_lead(lid)["status"] == S.OPTED_OUT.value:
        return {"outcome": "opted_out", "lead_id": lid}
    if sent:
        _move(db, lid, S.FOLLOW_UP_SENT)
        return {"outcome": f"sent:{tmpl}", "lead_id": lid, "label": sc.label, "confidence": round(conf, 2)}
    return _handover(db, lid, "delivery_failure", cfg, model)
