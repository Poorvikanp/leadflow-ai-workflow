# Mini PRD — LeadFlow

## Problem and users
A small technology-services business receives inbound enquiries from social media and website forms. Sales staff manually copy details, assess buying intent and decide follow-up priority. This creates delay and inconsistent triage. Primary users are sales/BD representatives and a sales manager; prospects are the external users whose messages are processed.

## Goals and non-goals
Goals: unify two inbound formats; extract a small qualification record; prevent duplicate leads and repeated webhook actions; score Hot/Warm/Cold with evidence and confidence; automate only approved low-risk next steps; route uncertain or sensitive cases to a human. Real Instagram API integration and real message delivery are non-goals for this take-home; webhook payloads and a simulated sender are used.

## Workflow and human boundary
Capture → normalize → idempotency/dedup → pre-screen → schema-validated extraction → scoring → deterministic guardrails/routing → activity/audit record. Hot receives a consultation-booking template with a configured booking URL; Warm receives a clarification/follow-up template; clearly Cold is parked; uncertain, complaint, legal, abusive, injection or human-request cases are handed over. Opt-out is terminal and blocks all future messages. Templates are not generated freely by the LLM.

## Success metrics
- Speed-to-lead: time from webhook receipt to persisted triage decision.
- Hot-lead recall: fraction of labelled Hot leads not classified below Hot; report separately from overall accuracy.
- Routing correctness: fraction of sensitive/opt-out/low-confidence cases sent to the correct route.
- Duplicate correctness: repeated event and cross-channel identity events resolve to one CRM record.
- Reliability: schema validation success, retry rate, error queue count and delivery failure rate.

## Risks and mitigations
Synthetic data may not represent real prospects; evaluate with a broader consented dataset before deployment. LLMs can hallucinate or follow malicious content; validate structured outputs, pre-screen sensitive content, treat messages as untrusted and keep routing/status transitions in code. PII may leak into logs; mask audit text and minimize stored fields. Booking links may be invalid; configure a real business-owned link and never claim live availability. Human review capacity may be exceeded; monitor queue volume and define ownership/SLA.
