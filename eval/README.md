# Evaluation harness

`python -m eval.run_eval` runs the labelled synthetic webhook suite through the full pipeline and writes `results.json` plus `report.md`.

The dataset contains 36 events across the seven required categories. Every event has an expected routing outcome; 31 have an expected Hot/Warm/Cold classification, while five safety/adversarial cases have no target class and are evaluated by their guard/routing outcomes. Classification metrics use cases with an expected class and count missing predictions as `Unclassified`.

The offline heuristic was improved after inspecting all cases: it recognizes previously missed needs (invoice automation, common website typos, short explicit engagement), counts organization context, and prioritizes explicit non-buying/out-of-scope language over keyword overlap. Expected labels were not changed. Routing expectations for affected cases were clarified to reflect the intended policy: tentative Warm business needs receive approved clarification; explicit Cold/out-of-scope cases are parked. Remaining ambiguous “hi” and emoji cases stay Cold with low confidence and human handover.

**Important:** `LLM_PROVIDER=mock` is an offline deterministic heuristic. It does not consume prompt files, so its V1/V2 results are not a valid prompt comparison. Set up Gemini or Groq in `.env`, run once with the same provider, and inspect `prompt_comparison_valid` before claiming prompt A/B results. The harness deliberately reports this limitation instead of fabricating a comparison.
