# Runtime Validation Report

**Updated:** 2026-12-19T05:39:46Z

**Target:** `D:\leadflow`

**Scope:** Local application and SQLite runtime only; no Render deployment was performed.

## Summary

| Step | Status | Exit code | Evidence |
|---|---|---:|---|
| Startup | PASS | n/a | Uvicorn remained running during the checks; `/health` returned 200 before the server was stopped. |
| Automated tests | PASS | 0 | `.\.venv\Scripts\python.exe -m pytest -q`: 48 passed, 0 failed; one Starlette/httpx deprecation warning. |
| Same-identity concurrency | PASS | 0 | The previously intermittent regression is fixed by in-process per-lead serialization; the focused test passed 20/20 repeated runs. |
| Live API flows | PASS | 0 | `/docs` 200; invalid webhook secret 401; both website and Instagram webhooks exercised. |
| Restart persistence | PASS | 0 | Four leads remained after restarting Uvicorn against the same SQLite file; original lead retained Hot status, both sources, one booking message, and six audit entries. |
| Duplicate replay | PASS | 0 | Original website event returned `duplicate_webhook` before and after restart; lead count stayed at four. |
| Render deployment | UNVERIFIED | n/a | No authenticated Render session or API key was available. |

## Local API evidence

- Health returned `{"ok":true,"provider":"mock","prompt_version":"v1"}`.
- `/docs` returned 200.
- A request without `X-Webhook-Secret` returned 401.
- Hot website enquiry: `sent:hot_booking`, label Hot, confidence 0.81.
- Warm Instagram enquiry: `sent:warm_followup`, label Warm, confidence 0.60.
- Student/free-assignment enquiry: `parked`, label Cold, confidence 0.95.
- Injection attempt: `handed_over` with `prompt_injection_attempt`; no messages were recorded.
- An Instagram event sharing the Hot website lead's email resolved to the same lead ID; sources became `website` and `instagram`.

All records used synthetic `.test` identities in a temporary SQLite database, which was removed after verification.

## Environment and verdict

```text
environment:
  docker: UNAVAILABLE — docker command not installed
  node: AVAILABLE — v24.15.0
  playwright: SKIPPED — API-only service; there is no browser UI
  infra-tier: FALLBACK(embedded SQLite) — the application uses local SQLite; no external database service is required for these flows
  browser-tier: SKIPPED — no rendered frontend
startup: PASS — Uvicorn; /health returned 200
integration: PASS — exit_code: 0, passed: 48, failed: 0, skipped: 0; pytest suite covers pipeline, provider adapters, and API persistence
e2e: PASS — exit_code: 0, local HTTP flows verified both webhooks, auth rejection, CRM read-back, deduplication, cross-channel merge, and process restart persistence
overall: PASS — local application validation passed; public Render deployment remains unverified
```

## Remaining gaps

- Gemini and Groq credentials were absent, so no live provider call was made. Provider request/response, Pydantic validation, timeout, malformed-output, and failure handling were tested with mocked HTTP responses.
- Render configuration was inspected against the current Blueprint and persistent-disk documentation, but the service and mounted disk were not created or remotely verified.
- The Render design is one paid web instance with a 1 GB persistent disk and SQLite. It is not PostgreSQL or horizontally scalable.
- The per-lead concurrency lock is process-local; the SQLite configuration must use one Uvicorn worker as documented in the README.
