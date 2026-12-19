# LeadFlow — Agentic Lead Automation

**Capture → Qualify → Store → Score → Act** | Prewise Digital AI Engineer take-home

A FastAPI prototype that accepts Instagram-style and website-style lead events, normalizes them, qualifies with schema-validated structured output, stores records in SQLite, scores Hot/Warm/Cold, and routes approved template actions or human handovers. The default mock provider works offline. Gemini and Groq HTTP adapters are optional.

## Technology

- Python 3.12+, FastAPI and Uvicorn for the HTTP API.
- Pydantic v2 for normalized leads and validated LLM output.
- SQLite for the local/single-instance demo store.
- Optional Gemini or Groq JSON-mode API adapters; deterministic `MockLLM` for offline use. The adapters have mocked HTTP tests only; no live provider calls were made.
- Pytest and FastAPI `TestClient` for regression tests.

## Quick start (Windows PowerShell)

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m pytest -q
python -m eval.run_eval
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs` for the interactive API. Health check: `GET /health`.

macOS/Linux: `python -m venv .venv && source .venv/bin/activate`, then install and run the same Python commands.

## Example webhook requests

Website:
```bash
curl -X POST http://127.0.0.1:8000/webhook/website -H "content-type: application/json" -d '{"submission_id":"web-001","name":"Asha Rao","email":"asha@example.test","message":"I am CTO at Northstar Logistics. Need an AI chatbot integrated with CRM, budget 8 lakh, start within 3 weeks."}'
```

Instagram-style:
```bash
curl -X POST http://127.0.0.1:8000/webhook/instagram -H "content-type: application/json" -d '{"message_id":"ig-001","username":"@asha","email":"asha@example.test","text":"We need a CRM integration for our business."}'
```

Useful endpoints: `POST /webhook/website`, `POST /webhook/instagram`, `GET /leads`, `GET /leads/{id}`, `GET /errors`, `GET /health`.

Webhook responses identify the outcome (`sent:hot_booking`, `awaiting_reply`, `parked`, `handed_over`, or `opted_out`) and canonical `lead_id`; scored outcomes also include the label and confidence. Inspect `GET /leads/{id}` for the stored extraction, activity, messages and masked audit records.

## Architecture

```mermaid
flowchart TD
  A[Instagram webhook] --> C[Normalize + validate]
  B[Website webhook] --> C
  C --> D{Atomic idempotency + identity resolution}
  D -->|Replay| R[Return canonical result]
  D -->|New event| E[Merge canonical CRM record + archive event]
  E --> F[Rule pre-screen: opt-out/sensitive; tag injection]
  F -->|Opt-out| O[Block future messages]
  F -->|Sensitive request| H[Human handover]
  F -->|Continue| G[LLM extraction + Pydantic validation]
  G --> S[Accumulate signals + score]
  S --> J{Injection, confidence and business-rule routing}
  J -->|Injection / uncertain| H
  J -->|Hot / Warm / eligible Cold| T[Approved message template]
  J -->|Clear Cold| P[Park]
  T --> M[Reserve message + recheck consent]
  M -->|Allowed| X[Simulated delivery]
  M -->|Blocked / limit| H
  G -->|Provider / schema failure| Q[Error queue + human handover]
  O --> Z[Audit]
  H --> Z
  P --> Z
  X --> Z
  Q --> Z
```

Editable Mermaid source: `docs/workflow.mmd`.

## AI versus deterministic code

| Responsibility | Implementation |
|---|---|
| Extract need, budget, timeline, decision-maker, company and location | LLM structured output validated by Pydantic |
| Assign Hot/Warm/Cold, reason, confidence and signals | LLM structured output validated by Pydantic |
| Source normalization, idempotency, identity deduplication | Python + SQLite constraints/lookups |
| Status transitions, opt-out, sensitive routing, rate limits | Deterministic Python rules |
| Follow-up text | Approved templates only; no free-form LLM sending |
| Failure handling | Retry/repair, error queue and human fallback |

## Reliability and guardrails

- Event idempotency prefers `(source, external_event_id)`, so a replay with modified payload still does not trigger a second action. If no event ID is supplied, a content fingerprint is used.
- Identity lookup and event retention are serialized in one SQLite write transaction. Matching priority is normalized email, phone, then Instagram handle corroborated by the same normalized name. Merged rows remain as aliases; their activity, messages, audit history, webhook idempotency references and sources resolve to one canonical record.
- Normalized inbound event snapshots are retained in `webhook_events`; audit entries continue to mask message PII.
- Message slots are reserved transactionally before delivery, preventing simultaneous events from sending the same template twice. Consent is rechecked immediately before a send starts.
- Concurrent events for one canonical lead are serialized within the application process. Keep the SQLite deployment to one Uvicorn worker; this process-local lock does not coordinate multiple workers or service instances.
- Qualification extraction keeps previously established non-empty signals when later channel messages omit them, so scoring can use cumulative evidence.
- Opt-out is terminal. Complaints, legal threats, abuse and human requests are handed over before qualification. Prompt-injection attempts are detected and tagged, then handed over after extraction/scoring and before any automated action.
- Status transitions are enforced in `app/state_machine.py`, not delegated to the prompt.
- Automated messages are template-based, capped at 3 per lead by default, and duplicate templates are not sent twice.
- Audit text is PII-masked; provider/model and prompt version are recorded.
- Provider/schema failures are retried and then routed to human review with an error-queue record.

## Scoring assumptions

See `docs/scoring-rubric.md`. The offline mock uses a transparent heuristic to keep development and demo reproducible. A live provider can be selected with environment variables. The booking URL is a configurable placeholder and must be replaced with a real business-owned booking page before any real sending.

## Evaluation

```powershell
python -m eval.run_eval
```

The 36-event synthetic dataset covers all seven required categories. The script produces `eval/results.json` and `eval/report.md` with confusion matrix, per-class precision/recall, Hot recall, routing correctness, duplicate handling and latency.

The confusion matrix contains the 31 cases with an expected Hot/Warm/Cold label. Five safety/adversarial cases (`X01`–`X05`) have no target class; they remain in the 36-case evaluation and are assessed by their actual guard/routing outcome instead.

**Honest comparison note:** the mock provider does not read prompt text. Its V1/V2 results are smoke-test outputs, not a valid prompt comparison. To perform the required comparison, configure Gemini or Groq in `.env` and rerun; the same provider and dataset will be evaluated with `prompts/v1` and `prompts/v2`. The report marks whether the comparison is valid. Cost/token telemetry is not available in the offline harness and is explicitly listed as a limitation.

## Configuration

Copy `.env.example` to `.env` and set `LLM_PROVIDER=mock`, `gemini`, or `groq`. For Gemini set `GEMINI_API_KEY`; for Groq set `GROQ_API_KEY` and a provider-supported `LLM_MODEL`. Never commit `.env` or real credentials. `MEET_LINK` must be a configured booking URL, not an assumed available calendar slot.
Set `WEBHOOK_SECRET` to require the `X-Webhook-Secret` header on both webhook endpoints. A blank value keeps local development convenient and must not be used for a public endpoint.

## Render deployment

`render.yaml` provisions a single web instance and a persistent disk for the SQLite file. In Render, create a Blueprint from this repository, provide a unique `WEBHOOK_SECRET` when prompted, and deploy. After deployment, verify `GET /health`, `/docs`, `/leads`, and both webhook routes against the generated service URL. The URL and successful remote database-persistence check must be recorded manually; this repository has not been deployed or verified against a public service.

This is a low-volume, single-instance, single-worker demo deployment configuration, not a horizontally scalable production CRM. SQLite on a mounted disk and the in-process lead lock do not support multiple app workers or instances; use a managed PostgreSQL database and a dedicated repository adapter/migrations before production or scaling. Do not send real customer data until authentication, retention/encryption policy, access controls and privacy review are complete. Render persistent disks require a paid service plan.

## Tests

```powershell
python -m pytest -q
```

Tests cover state transitions, hot/warm/cold routing, cross-channel deduplication, event replay, prompt injection, opt-out, sensitive cases, rate limits, delivery/LLM failures, PII masking and API endpoints.

See [the runtime validation report](./docs/runtime-validation-report.md) for verified local HTTP and process-restart results; it does not claim a public deployment.

## Limitations and next steps

This is an individual take-home prototype, not a production CRM. Instagram is simulated, delivery is logged by a simulated sender, SQLite is used instead of a hosted CRM, identity matching is deterministic and has no fuzzy-match suggestions, and synthetic data is not representative of real conversion rates. The mock scoring lexicon is limited and multilingual handling is not production-grade. Before production: add authentication/authorization, migrations, robust fuzzy identity review, provider usage/cost telemetry, real sender/CRM adapters, multilingual human-labelled data, operational monitoring and privacy/legal review.

## AI coding assistant disclosure

An AI coding assistant was used to inspect and modify the project, write regression tests, run the synthetic evaluation, and update documentation. The project owner should review the final diff and be prepared to explain and defend the submitted implementation.


## Cross-channel qualification safeguard

When an existing CRM identity already has an established `Hot` classification, a
short or low-information message from another channel does not automatically
downgrade that lead. The interaction is recorded, the original status and score
are preserved, and the system avoids sending the same automated follow-up twice.
Opt-outs and sensitive requests are still evaluated first and can override this
safeguard. This is a conservative prototype policy; a production system should
support an explicit human reassessment path and evidence-based score history.
