"""Step 1 - Capture: turn source-specific payloads into one NormalizedLead."""
import hashlib
import re
from .schemas import NormalizedLead, Source


def norm_email(v):
    v = (v or "").strip().lower()
    return v if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v) else None


def norm_phone(v):
    d = re.sub(r"\D", "", v or "")
    if len(d) >= 10:
        return d[-10:]          # compare on last 10 digits (handles +91 / 0 prefixes)
    return None


def norm_handle(v):
    v = (v or "").strip().lstrip("@").lower()
    return v or None


def normalize_website(p: dict) -> NormalizedLead:
    msg = (p.get("message") or "").strip()
    if not (msg or p.get("email") or p.get("phone")):
        raise ValueError("website payload needs a message or a contact")
    return NormalizedLead(
        source=Source.website, external_id=str(p.get("submission_id") or ""),
        name=(p.get("name") or None), email=norm_email(p.get("email")),
        phone=norm_phone(p.get("phone")), company=(p.get("company") or None), message=msg[:2000])


def normalize_instagram(p: dict) -> NormalizedLead:
    fields = p.get("fields") or {}          # lead-form style payloads
    text = (p.get("text") or p.get("comment") or fields.get("message") or "").strip()
    handle = norm_handle(p.get("username"))
    if not (text or handle):
        raise ValueError("instagram payload needs text or a username")
    ext = p.get("message_id") or p.get("comment_id") or p.get("lead_id") or ""
    return NormalizedLead(
        source=Source.instagram, external_id=str(ext), handle=handle,
        name=(p.get("full_name") or fields.get("full_name") or None),
        email=norm_email(p.get("email") or fields.get("email")),
        phone=norm_phone(p.get("phone") or fields.get("phone_number")), message=text[:2000])


def idempotency_key(l: NormalizedLead) -> str:
    """Prefer the provider's immutable event ID. A webhook replay with a changed
    payload must still be idempotent. Fall back to a stable content fingerprint
    only when the source did not supply an event ID.
    """
    if l.external_id.strip():
        raw = "|".join([l.source.value, "event", l.external_id.strip()])
    else:
        raw = "|".join([l.source.value, "content", l.email or "", l.phone or "",
                        l.handle or "", l.message.strip()])
    return hashlib.sha256(raw.encode()).hexdigest()
