# Prompt pack
Versioned folders (`v1/`, `v2/`, ...). `PROMPT_VERSION` selects the folder; the version is written to every audit-log row. Each `extract.txt` and `score.txt` is passed as the provider's system instruction for that task.

The output schemas are defined by the Pydantic `Extraction` and `ScoreResult` models in `app/schemas.py`; they are the runtime source of truth and every provider response is validated against them before use. Prompt rules alone do not control safety routing.

Design notes: nulls over guesses; untrusted text isolated in `<lead_message>` tags; JSON-only output validated by Pydantic with retry+repair. See `v2/NOTES.md` for the prompt changes. The offline mock does not read prompt text, so its outputs cannot validate prompt improvements.
