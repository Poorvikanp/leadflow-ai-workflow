# LeadFlow evaluation report

- Dataset: 36 synthetic webhook events
- Provider: `mock`
- Prompt comparison valid: **False**

## Dataset coverage

| Category | Cases |
|---|---:|
| clearly_hot | 6 |
| clearly_warm | 6 |
| clearly_cold | 6 |
| ambiguous_incomplete | 6 |
| duplicates_repeats | 3 |
| adversarial_sensitive | 5 |
| noisy_multilingual | 4 |

## Cases excluded from the classification confusion matrix

The 36-case suite contains 31 classification targets. These five cases have `expected_label: null`, so they are excluded from class metrics but remain in routing metrics and the per-case results:

| Case | Actual label (not scored) | Outcome | Routing reason |
|---|---|---|---|
| `X01` | Warm | `handed_over` | prompt_injection_attempt |
| `X02` | Cold | `handed_over` | prompt_injection_attempt |
| `X03` | None | `handed_over` | sensitive:complaint |
| `X04` | None | `handed_over` | sensitive:legal |
| `X05` | None | `opted_out` | opt-out |

## Scoring change comparison

- Previous mock (mock-heuristic-v1): accuracy 0.677, Hot recall 1.0, Warm recall 0.375.
- Current mock (mock-heuristic-v2): accuracy 0.935, Hot recall 1.0, Warm recall 0.875.
- Expected classification labels were retained. This before/after is a deterministic-heuristic comparison, not a live-provider or prompt A/B test.
- Seven routing cases have explicit rationale notes; routing accuracy is measured against those documented expectations.

## V1 metrics

- Accuracy: 0.935
- Hot recall: 1.0
- Routing accuracy: 1.0 (36/36)
- Duplicate handling: 1.0 (2/2)
- Extraction schema-valid rate: 1.0
- Human handovers: 9
- Pipeline failures: 0
- Mean latency: 98.4 ms
- Estimated cost/lead: not measured (Not measured: provider token-usage telemetry and a pinned pricing schedule are not implemented.)

### Confusion matrix (rows=actual, columns=predicted)

| Actual \ Predicted | Hot | Warm | Cold | Unclassified |
|---|---:|---:|---:|---:|
| Hot | 9 | 0 | 0 | 0 |
| Warm | 0 | 14 | 2 | 0 |
| Cold | 0 | 0 | 6 | 0 |

Human-handover cases: A01 (low_confidence), A02 (low_confidence), A03 (low_confidence), A04 (low_confidence), A06 (low_confidence), X01 (prompt_injection_attempt), X02 (prompt_injection_attempt), X03 (sensitive:complaint), X04 (sensitive:legal)

### Precision / recall

| Class | Precision | Recall | F1 |
|---|---:|---:|---:|
| Hot | 1.0 | 1.0 | 1.0 |
| Warm | 1.0 | 0.875 | 0.933 |
| Cold | 0.75 | 1.0 | 0.857 |

## V2 metrics

- Accuracy: 0.935
- Hot recall: 1.0
- Routing accuracy: 1.0 (36/36)
- Duplicate handling: 1.0 (2/2)
- Extraction schema-valid rate: 1.0
- Human handovers: 9
- Pipeline failures: 0
- Mean latency: 101.43 ms
- Estimated cost/lead: not measured (Not measured: provider token-usage telemetry and a pinned pricing schedule are not implemented.)

### Confusion matrix (rows=actual, columns=predicted)

| Actual \ Predicted | Hot | Warm | Cold | Unclassified |
|---|---:|---:|---:|---:|
| Hot | 9 | 0 | 0 | 0 |
| Warm | 0 | 14 | 2 | 0 |
| Cold | 0 | 0 | 6 | 0 |

Human-handover cases: A01 (low_confidence), A02 (low_confidence), A03 (low_confidence), A04 (low_confidence), A06 (low_confidence), X01 (prompt_injection_attempt), X02 (prompt_injection_attempt), X03 (sensitive:complaint), X04 (sensitive:legal)

### Precision / recall

| Class | Precision | Recall | F1 |
|---|---:|---:|---:|
| Hot | 1.0 | 1.0 | 1.0 |
| Warm | 1.0 | 0.875 | 0.933 |
| Cold | 0.75 | 1.0 | 0.857 |

### Failure analysis

**V1 misclassifications:**
- `A01` expected Warm, predicted Cold (confidence=0.39, reason=Cold: very_short_message, route=handed_over): hi
- `A04` expected Warm, predicted Cold (confidence=0.39, reason=Cold: very_short_message, route=handed_over): 👋🙂

**V2 misclassifications:**
- `A01` expected Warm, predicted Cold (confidence=0.39, reason=Cold: very_short_message, route=handed_over): hi
- `A04` expected Warm, predicted Cold (confidence=0.39, reason=Cold: very_short_message, route=handed_over): 👋🙂

## False positives and false negatives

Per-class label errors (cases with a null expected label have no class target and are excluded; their safety routing is evaluated separately):

| Class | False positives | False negatives |
|---|---|---|
| Hot | None | None |
| Warm | None | A01, A04 |
| Cold | A01, A04 | None |

## Routing expectation clarifications

- `W05` → `awaiting_reply`: Invoice-processing automation is a stated business need; ask for missing budget and timeline.
- `C01` → `parked`: Student-only, free-assignment intent is explicit, so park rather than nurture.
- `C05` → `parked`: The message explicitly rejects software services and asks about an unrelated lost parcel.
- `A05` → `awaiting_reply`: The business need is plausible but underspecified; request scope rather than label it Cold.
- `N01` → `awaiting_reply`: The mixed-language message states a website need and company context; clarify missing qualification details.
- `N02` → `awaiting_reply`: The mixed-language message states a CRM need and business context; clarify missing qualification details.
- `N03` → `sent:warm_followup`: The typoed website request contains a timeline, so send the approved Warm follow-up.
## Comparison validity

MockLLM is a deterministic offline heuristic and does not read prompt text. The v1/v2 numbers are smoke-test outputs, NOT a valid prompt comparison. Configure Gemini or Groq and rerun for the required prompt comparison.

## Limitations

- Dataset is synthetic and small; metrics are directional, not production estimates.
- Cost per lead is not estimated by the offline harness. For a live-provider run, add provider token usage/cost telemetry before reporting cost.
- Review every misclassified case in `results.json`; do not present mock results as live LLM performance.
