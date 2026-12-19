"""SQLite repository (swap for Supabase/Postgres by re-implementing this class)."""
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
  id TEXT PRIMARY KEY, source TEXT, sources TEXT, name TEXT, email TEXT, phone TEXT,
  handle TEXT, company TEXT, location TEXT, extracted TEXT, label TEXT, reason TEXT,
  confidence REAL, signals TEXT, status TEXT NOT NULL, owner TEXT, handover_reason TEXT,
  created_at TEXT, updated_at TEXT, merged_into TEXT);
CREATE INDEX IF NOT EXISTS ix_leads_email ON leads(email);
CREATE INDEX IF NOT EXISTS ix_leads_phone ON leads(phone);
CREATE INDEX IF NOT EXISTS ix_leads_handle ON leads(handle);
CREATE TABLE IF NOT EXISTS activity (
  id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id TEXT, ts TEXT, kind TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id TEXT, ts TEXT, step TEXT, input TEXT,
  output TEXT, decision TEXT, action TEXT, model TEXT, prompt_version TEXT);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id TEXT, ts TEXT, channel TEXT,
  template TEXT, body TEXT, delivery TEXT);
CREATE TABLE IF NOT EXISTS idempotency (key TEXT PRIMARY KEY, lead_id TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS webhook_events (
  event_key TEXT PRIMARY KEY, lead_id TEXT NOT NULL, source TEXT NOT NULL,
  external_id TEXT, received_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS error_queue (
  id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id TEXT, ts TEXT, stage TEXT,
  error TEXT, payload TEXT, resolved INTEGER DEFAULT 0);
"""
JSON_COLS = {"sources", "extracted", "signals"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str):
        self.path = path
        with self.conn() as c:
            c.executescript(SCHEMA)
            columns = {r["name"] for r in c.execute("PRAGMA table_info(leads)")}
            if "merged_into" not in columns:
                c.execute("ALTER TABLE leads ADD COLUMN merged_into TEXT")
            c.execute("DELETE FROM idempotency WHERE lead_id IS NULL")

    @contextmanager
    def conn(self, immediate=False):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA busy_timeout=30000")
            if immediate:
                c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    # ---- idempotency -------------------------------------------------
    def claim_idempotency(self, key: str) -> bool:
        try:
            with self.conn(immediate=True) as c:
                c.execute("INSERT INTO idempotency(key, ts) VALUES (?,?)", (key, now()))
            return True
        except sqlite3.IntegrityError:
            return False

    def set_idempotency_lead(self, key: str, lead_id: str):
        with self.conn() as c:
            c.execute("UPDATE idempotency SET lead_id=? WHERE key=?", (self._canonical_id(c, lead_id), key))

    def idempotency_lead(self, key: str):
        with self.conn() as c:
            r = c.execute("SELECT lead_id FROM idempotency WHERE key=?", (key,)).fetchone()
            return self._canonical_id(c, r["lead_id"]) if r and r["lead_id"] else None

    def release_idempotency(self, key: str):
        with self.conn() as c:
            c.execute("DELETE FROM idempotency WHERE key=?", (key,))

    # ---- leads -------------------------------------------------------
    @staticmethod
    def _identity_text(value):
        return re.sub(r"[^a-z0-9]", "", (value or "").casefold())

    def _canonical_id(self, c, lid):
        seen = set()
        while lid and lid not in seen:
            seen.add(lid)
            row = c.execute("SELECT merged_into FROM leads WHERE id=?", (lid,)).fetchone()
            if not row or not row["merged_into"]:
                return lid
            lid = row["merged_into"]
        return lid

    def _find_identity_matches(self, c, email, phone, handle, name, company):
        for col, value in (("email", email), ("phone", phone)):
            if value:
                rows = c.execute(
                    f"SELECT id FROM leads WHERE {col}=? AND merged_into IS NULL ORDER BY created_at, id",
                    (value,),
                ).fetchall()
                if rows:
                    return [r["id"] for r in rows], col
        if handle and name:
            rows = c.execute(
                "SELECT id, name, company FROM leads WHERE handle=? AND merged_into IS NULL "
                "ORDER BY created_at, id", (handle,),
            ).fetchall()
            matches = [
                r["id"] for r in rows
                if self._identity_text(name) == self._identity_text(r["name"])
                and (not company or not r["company"]
                     or self._identity_text(company) == self._identity_text(r["company"]))
            ]
            if matches:
                return matches, "handle"
        return [], None

    def find_duplicate(self, email=None, phone=None, handle=None, name=None, company=None):
        """Match exact normalized contact keys; handle matching needs a name as corroboration."""
        with self.conn() as c:
            matches, _ = self._find_identity_matches(c, email, phone, handle, name, company)
            return matches[0] if matches else None

    def _merge_records(self, c, canonical_id, duplicate_id):
        canonical = c.execute("SELECT * FROM leads WHERE id=?", (canonical_id,)).fetchone()
        duplicate = c.execute("SELECT * FROM leads WHERE id=?", (duplicate_id,)).fetchone()
        if not canonical or not duplicate or canonical_id == duplicate_id:
            return
        current = dict(canonical)
        old = dict(duplicate)
        patch = {}
        for key in ("name", "email", "phone", "handle", "company", "location", "reason", "owner", "handover_reason"):
            if not current.get(key) and old.get(key):
                patch[key] = old[key]
        sources = list(dict.fromkeys((json.loads(current.get("sources") or "[]"))
                                     + (json.loads(old.get("sources") or "[]"))))
        patch["sources"] = json.dumps(sources)
        current_extracted = json.loads(current.get("extracted") or "{}")
        old_extracted = json.loads(old.get("extracted") or "{}")
        for key, value in old_extracted.items():
            if key == "decision_maker" and (current_extracted.get(key) is True or value is True):
                current_extracted[key] = True
            elif not current_extracted.get(key) and value:
                current_extracted[key] = value
        if current_extracted:
            patch["extracted"] = json.dumps(current_extracted)
        signals = list(dict.fromkeys((json.loads(current.get("signals") or "[]"))
                                     + (json.loads(old.get("signals") or "[]"))))
        patch["signals"] = json.dumps(signals)
        if current.get("label") != "Hot" and old.get("label") == "Hot":
            patch.update(label="Hot", confidence=old.get("confidence"), reason=old.get("reason"))
        elif current.get("confidence") is None and old.get("confidence") is not None:
            patch["confidence"] = old["confidence"]
        precedence = {
            "New": 0, "Qualifying": 1, "Scored": 2, "Follow-up Sent": 3,
            "Handed Over": 4, "Closed": 5, "Opted-out": 6,
        }
        status = max((current.get("status"), old.get("status")),
                     key=lambda value: precedence.get(value, -1))
        if status != current.get("status"):
            patch["status"] = status
        if patch:
            patch["updated_at"] = now()
            c.execute(
                "UPDATE leads SET " + ", ".join(f"{key}=?" for key in patch) + " WHERE id=?",
                (*patch.values(), canonical_id),
            )
        for table in ("activity", "audit_log", "messages", "error_queue", "idempotency", "webhook_events"):
            c.execute(f"UPDATE {table} SET lead_id=? WHERE lead_id=?", (canonical_id, duplicate_id))
        c.execute("UPDATE leads SET merged_into=? WHERE id=?", (canonical_id, duplicate_id))

    def upsert_identity(self, lead, event_key):
        """Claim an event, resolve identity, and retain its payload atomically."""
        with self.conn(immediate=True) as c:
            existing = c.execute("SELECT lead_id FROM idempotency WHERE key=?", (event_key,)).fetchone()
            if existing:
                return None
            c.execute("INSERT INTO idempotency(key,ts) VALUES (?,?)", (event_key, now()))
            matches, match_type = self._find_identity_matches(
                c, lead.email, lead.phone, lead.handle, lead.name, lead.company)
            if matches:
                lid = matches[0]
                for duplicate_id in matches[1:]:
                    self._merge_records(c, lid, duplicate_id)
                row = c.execute("SELECT * FROM leads WHERE id=?", (lid,)).fetchone()
                current = dict(row)
                patch = {
                    key: value for key, value in {
                        "name": lead.name, "email": lead.email, "phone": lead.phone,
                        "handle": lead.handle, "company": lead.company,
                    }.items() if value and not current.get(key)
                }
                sources = list(dict.fromkeys(json.loads(current.get("sources") or "[]") + [lead.source.value]))
                patch["sources"] = json.dumps(sources)
                patch["updated_at"] = now()
                c.execute("UPDATE leads SET " + ", ".join(f"{k}=?" for k in patch) + " WHERE id=?",
                          (*patch.values(), lid))
                c.execute("INSERT INTO activity(lead_id,ts,kind,detail) VALUES (?,?,?,?)",
                          (lid, now(), "merged", f"identity matched by {match_type}; activity via {lead.source.value}"))
                merged = True
            else:
                lid = "L-" + uuid.uuid4().hex[:10]
                timestamp = now()
                sources = json.dumps([lead.source.value])
                c.execute(
                    "INSERT INTO leads(id,source,sources,name,email,phone,handle,company,status,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (lid, lead.source.value, sources, lead.name, lead.email, lead.phone, lead.handle,
                     lead.company, "New", timestamp, timestamp),
                )
                c.execute("INSERT INTO activity(lead_id,ts,kind,detail) VALUES (?,?,?,?)",
                          (lid, timestamp, "captured", f"new lead via {lead.source.value}"))
                merged = False
            c.execute("UPDATE idempotency SET lead_id=? WHERE key=?", (lid, event_key))
            c.execute(
                "INSERT INTO webhook_events(event_key,lead_id,source,external_id,received_at,payload) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(event_key) DO UPDATE SET lead_id=excluded.lead_id",
                (event_key, lid, lead.source.value, lead.external_id, lead.received_at.isoformat(),
                 lead.model_dump_json()),
            )
            return lid, merged

    def create_lead(self, **f) -> str:
        lid = "L-" + uuid.uuid4().hex[:10]
        row = {"id": lid, "status": "New", "created_at": now(), "updated_at": now(), **f}
        self._write("INSERT", row)
        return lid

    def update_lead(self, lid: str, **f):
        f["updated_at"] = now()
        sets = ", ".join(f"{k}=?" for k in f)
        vals = [json.dumps(v) if k in JSON_COLS else v for k, v in f.items()]
        with self.conn() as c:
            lid = self._canonical_id(c, lid)
            c.execute(f"UPDATE leads SET {sets} WHERE id=?", (*vals, lid))

    def _write(self, _op, row):
        cols = ",".join(row)
        qs = ",".join("?" * len(row))
        vals = [json.dumps(v) if k in JSON_COLS else v for k, v in row.items()]
        with self.conn() as c:
            c.execute(f"INSERT INTO leads({cols}) VALUES ({qs})", vals)

    def get_lead(self, lid: str):
        with self.conn() as c:
            lid = self._canonical_id(c, lid)
            r = c.execute("SELECT * FROM leads WHERE id=?", (lid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        for k in JSON_COLS:
            d[k] = json.loads(d[k]) if d.get(k) else None
        return d

    def list_leads(self):
        with self.conn() as c:
            ids = [r["id"] for r in c.execute(
                "SELECT id FROM leads WHERE merged_into IS NULL ORDER BY created_at")]
        return [self.get_lead(i) for i in ids]

    # ---- history / audit / messages / errors --------------------------
    def add_activity(self, lid, kind, detail=""):
        with self.conn() as c:
            lid = self._canonical_id(c, lid)
            c.execute("INSERT INTO activity(lead_id,ts,kind,detail) VALUES (?,?,?,?)", (lid, now(), kind, detail))

    def activity(self, lid):
        with self.conn() as c:
            lid = self._canonical_id(c, lid)
            return [dict(r) for r in c.execute("SELECT ts,kind,detail FROM activity WHERE lead_id=? ORDER BY id", (lid,))]

    def audit(self, lid, step, input="", output="", decision="", action="", model="", prompt_version=""):
        with self.conn() as c:
            lid = self._canonical_id(c, lid)
            c.execute(
                "INSERT INTO audit_log(lead_id,ts,step,input,output,decision,action,model,prompt_version) VALUES (?,?,?,?,?,?,?,?,?)",
                (lid, now(), step, input, output, decision, action, model, prompt_version))

    def audit_rows(self, lid):
        with self.conn() as c:
            lid = self._canonical_id(c, lid)
            return [dict(r) for r in c.execute("SELECT * FROM audit_log WHERE lead_id=? ORDER BY id", (lid,))]

    def add_message(self, lid, channel, template, body, delivery="sent"):
        with self.conn() as c:
            lid = self._canonical_id(c, lid)
            c.execute("INSERT INTO messages(lead_id,ts,channel,template,body,delivery) VALUES (?,?,?,?,?,?)",
                      (lid, now(), channel, template, body, delivery))

    def reserve_message(self, lid, channel, template, body, max_messages):
        """Claim a message slot before delivery so concurrent events cannot double-send."""
        with self.conn(immediate=True) as c:
            lid = self._canonical_id(c, lid)
            status = c.execute("SELECT status FROM leads WHERE id=?", (lid,)).fetchone()
            if not status or status["status"] == "Opted-out":
                return None
            rows = c.execute(
                "SELECT template FROM messages WHERE lead_id=? ORDER BY id", (lid,)
            ).fetchall()
            if len(rows) >= max_messages or any(r["template"] == template for r in rows):
                return None
            cur = c.execute(
                "INSERT INTO messages(lead_id,ts,channel,template,body,delivery) VALUES (?,?,?,?,?,?)",
                (lid, now(), channel, template, body, "pending"),
            )
            return cur.lastrowid

    def finish_message(self, message_id, delivered):
        with self.conn() as c:
            c.execute("UPDATE messages SET delivery=? WHERE id=?",
                      ("sent" if delivered else "failed", message_id))

    def begin_message_send(self, message_id):
        """Atomically verify consent and claim delivery immediately before sending."""
        with self.conn(immediate=True) as c:
            row = c.execute(
                "SELECT m.lead_id, m.delivery FROM messages m WHERE m.id=?", (message_id,)
            ).fetchone()
            if not row or row["delivery"] != "pending":
                return False
            lid = self._canonical_id(c, row["lead_id"])
            status = c.execute("SELECT status FROM leads WHERE id=?", (lid,)).fetchone()
            if not status or status["status"] == "Opted-out":
                c.execute("UPDATE messages SET delivery='cancelled' WHERE id=?", (message_id,))
                return False
            c.execute("UPDATE messages SET delivery='sending' WHERE id=?", (message_id,))
            return True

    def cancel_pending_messages(self, lid):
        with self.conn(immediate=True) as c:
            lid = self._canonical_id(c, lid)
            c.execute("UPDATE messages SET delivery='cancelled' WHERE lead_id=? AND delivery='pending'", (lid,))

    def messages(self, lid):
        with self.conn() as c:
            lid = self._canonical_id(c, lid)
            return [dict(r) for r in c.execute("SELECT * FROM messages WHERE lead_id=? ORDER BY id", (lid,))]

    def push_error(self, lid, stage, error, payload=""):
        with self.conn() as c:
            lid = self._canonical_id(c, lid) if lid else None
            c.execute("INSERT INTO error_queue(lead_id,ts,stage,error,payload) VALUES (?,?,?,?,?)",
                      (lid, now(), stage, error, payload))

    def errors(self):
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM error_queue ORDER BY id")]

    def health_check(self):
        with self.conn() as c:
            return c.execute("SELECT 1").fetchone()[0] == 1
