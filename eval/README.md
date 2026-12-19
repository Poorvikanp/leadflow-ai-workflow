# Evaluation harness

`python -m eval.run_eval` runs the labelled synthetic webhook suite through the full pipeline and writes `results.json` plus `report.md`.

The dataset contains 36 events across the seven required categories. Every event has an expected routing outcome; 31 have an expected Hot/Warm/Cold classification, while five safety/adversarial cases have no target class and are evaluated by their guard/routing outcomes. Classification metrics use cases with an expected class and count missing predictions as `Unclassified`.

`expected_label` is the revised/adjudicated target. For cases whose target changed, `original_expected_label` preserves the initial target; when it is absent, the original target is unchanged and equals `expected_label`. These fields preserve the original and revised label history, but the current harness consumes `expected_label` only; it does not yet consume `original_expected_label` or generate separate metrics for the two label sets.

`historical_baselines.json` preserves historical model snapshots, but the current harness does not yet consume or report them. The legacy mock-heuristic-v1 snapshot is summary-only; no complete confusion matrix or per-class metrics were retained.

**Important:** `LLM_PROVIDER=mock` is an offline deterministic heuristic. It does not consume prompt files, so its V1/V2 results are not a valid prompt comparison. Set up Gemini or Groq in `.env`, run once with the same provider, and inspect `prompt_comparison_valid` before claiming prompt A/B results. The harness deliberately reports this limitation instead of fabricating a comparison.
