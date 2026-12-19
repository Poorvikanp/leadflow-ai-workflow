"""Repeatable offline/LLM evaluation for LeadFlow.

Run: python -m eval.run_eval
Optional real-provider run: set LLM_PROVIDER=gemini and GEMINI_API_KEY, or groq.
The mock provider is useful for deterministic smoke tests, but it does NOT consume prompts;
therefore prompt A/B is explicitly marked not comparable in mock mode.
"""
from __future__ import annotations
import json, os, tempfile, time
from collections import Counter
from pathlib import Path

from app.config import Settings
from app.db import Database
from app.llm import build_llm
from app.normalize import normalize_instagram, normalize_website
from app.pipeline import process_lead

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "eval" / "dataset.json").read_text(encoding="utf-8"))
LABELS = ["Hot", "Warm", "Cold"]
PREDICTIONS = LABELS + ["Unclassified"]
PRE_CHANGE_BASELINE = {
    "model": "mock-heuristic-v1",
    "evaluated_labels": 31,
    "accuracy": 0.677,
    "hot_recall": 1.0,
    "warm_recall": 0.375,
    "warm_false_negatives": ["W05", "A01", "A02", "A03", "A04", "A05", "A06", "N01", "N02", "N03"],
}


def payload(case):
    if case["source"] == "instagram":
        return normalize_instagram({"message_id": case.get("external_id"), "username": case.get("username"),
            "full_name": case.get("name"), "email": case.get("email"), "text": case["message"]})
    return normalize_website({"submission_id": case.get("external_id"), "name": case.get("name"),
        "email": case.get("email"), "message": case["message"]})


def metrics(y_true, y_pred):
    matrix = {a: {b: 0 for b in PREDICTIONS} for a in LABELS}
    for a, b in zip(y_true, y_pred):
        if a in LABELS:
            matrix[a][b if b in LABELS else "Unclassified"] += 1
    per_class = {}
    for label in LABELS:
        tp = matrix[label][label]
        fp = sum(matrix[t][label] for t in LABELS if t != label)
        fn = sum(matrix[label][t] for t in PREDICTIONS if t != label)
        precision = tp/(tp+fp) if tp+fp else 0.0
        recall = tp/(tp+fn) if tp+fn else 0.0
        per_class[label] = {"precision": round(precision, 3), "recall": round(recall, 3),
                            "f1": round(2*precision*recall/(precision+recall), 3)
                            if precision+recall else 0.0}
    return {"confusion_matrix": matrix, "accuracy": round(sum(matrix[x][x] for x in LABELS)/len(y_true), 3) if y_true else 0.0,
            "per_class": per_class, "hot_recall": per_class["Hot"]["recall"], "evaluated_labels": len(y_true)}


def run_version(version, provider):
    with tempfile.TemporaryDirectory(prefix="leadflow_eval_") as td:
        cfg = Settings.from_env()
        cfg.db_path = str(Path(td) / "eval.sqlite")
        cfg.prompt_version = version
        cfg.llm_provider = provider
        db, llm = Database(cfg.db_path), build_llm(cfg)
        outputs, lead_ids, elapsed = {}, {}, []
        for case in DATA:
            start = time.perf_counter()
            try:
                result = process_lead(db, llm, payload(case), cfg)
            except Exception as exc:
                result = {"outcome": "harness_error", "error": type(exc).__name__}
            elapsed.append((time.perf_counter()-start)*1000)
            row = db.get_lead(result["lead_id"]) if result.get("lead_id") else None
            outputs[case["id"]] = {
                **result,
                "label": row.get("label") if row else None,
                "confidence": row.get("confidence") if row else None,
                "reason": row.get("reason") if row else None,
                "routing_reason": result.get("reason"),
                "signals": row.get("signals") if row else None,
                "extracted": row.get("extracted") if row else None,
            }
            if result.get("lead_id"): lead_ids[case["id"]] = result["lead_id"]
        y_true, y_pred = [], []
        for case in DATA:
            if case.get("expected_label") is not None:
                y_true.append(case["expected_label"])
                y_pred.append(outputs[case["id"]].get("label") or "")
        scored = metrics(y_true, y_pred)
        unique_ids = set(lead_ids.values())
        extraction_attempted = sum(
            1 for lid in unique_ids
            if any(row["step"] == "extract" for row in db.audit_rows(lid))
        )
        extraction_valid = sum(
            1 for lid in unique_ids
            if db.get_lead(lid).get("extracted") is not None
        )
        misclassified = [{"id": c["id"], "expected": c["expected_label"],
                          "predicted": outputs[c["id"]].get("label"),
                          "confidence": outputs[c["id"]].get("confidence"),
                          "reason": outputs[c["id"]].get("reason"),
                          "outcome": outputs[c["id"]].get("outcome"),
                          "message": c["message"][:160]}
                         for c in DATA if c.get("expected_label") is not None
                         and outputs[c["id"]].get("label") != c["expected_label"]]
        class_errors = {
            label: {
                "false_positives": [
                    c["id"] for c in DATA
                    if c.get("expected_label") is not None
                    and c["expected_label"] != label
                    and outputs[c["id"]].get("label") == label
                ],
                "false_negatives": [
                    c["id"] for c in DATA
                    if c.get("expected_label") == label
                    and outputs[c["id"]].get("label") != label
                ],
            }
            for label in LABELS
        }
        expected_actions = [c for c in DATA if c.get("expected_outcome")]
        action_correct = sum(outputs[c["id"]].get("outcome") == c["expected_outcome"] for c in expected_actions)
        duplicate_cases = [c for c in DATA if c.get("expected_duplicate_of")]
        duplicate_correct = sum(lead_ids.get(c["id"]) == lead_ids.get(c["expected_duplicate_of"]) for c in duplicate_cases)
        handover_cases = [
            {"id": c["id"], "reason": outputs[c["id"]].get("routing_reason")
             or outputs[c["id"]].get("reason")}
            for c in DATA if outputs[c["id"]].get("outcome") == "handed_over"
        ]
        failures = [
            {"id": c["id"], "outcome": outputs[c["id"]].get("outcome"),
             "error": outputs[c["id"]].get("error")}
            for c in DATA if outputs[c["id"]].get("outcome") in {"error", "harness_error"}
        ]
        return {"provider": provider, "model": llm.model, "prompt_version": version, **scored,
            "routing_correct": action_correct, "routing_total": len(expected_actions),
            "routing_accuracy": round(action_correct/len(expected_actions), 3) if expected_actions else 0,
            "duplicate_correct": duplicate_correct, "duplicate_total": len(duplicate_cases),
            "duplicate_accuracy": round(duplicate_correct/len(duplicate_cases), 3) if duplicate_cases else 0,
            "extraction_schema_valid_records": extraction_valid,
            "extraction_attempted_records": extraction_attempted,
            "extraction_schema_valid_rate": round(extraction_valid/extraction_attempted, 3) if extraction_attempted else 0,
            "human_handover_cases": handover_cases,
            "failure_cases": failures,
            "class_error_analysis": class_errors,
            "mean_latency_ms": round(sum(elapsed)/len(elapsed), 2), "max_latency_ms": round(max(elapsed), 2),
            "estimated_cost_per_lead": None,
            "cost_note": "Not measured: provider token-usage telemetry and a pinned pricing schedule are not implemented.",
            "misclassified_cases": misclassified, "cases": outputs}


def main():
    provider = os.getenv("LLM_PROVIDER", "mock")
    v1 = run_version("v1", provider)
    v2 = run_version("v2", provider)
    comparable = provider != "mock"
    no_target_cases = [
        {
            "id": case["id"],
            "expected_label": None,
            "actual_label": v1["cases"][case["id"]].get("label"),
            "outcome": v1["cases"][case["id"]].get("outcome"),
            "routing_reason": v1["cases"][case["id"]].get("routing_reason"),
        }
        for case in DATA if case.get("expected_label") is None
    ]
    report = {"dataset_size": len(DATA), "category_counts": dict(Counter(x["category"] for x in DATA)),
        "provider": provider, "prompt_comparison_valid": comparable,
        "no_target_cases": no_target_cases,
        "pre_change_scoring_baseline": PRE_CHANGE_BASELINE,
        "routing_expectation_notes": [
            {"id": c["id"], "expected_outcome": c["expected_outcome"],
             "rationale": c["routing_rationale"]}
            for c in DATA if c.get("routing_rationale")
        ],
        "comparison_note": ("Both prompt versions were run with the configured live provider." if comparable else
          "MockLLM is a deterministic offline heuristic and does not read prompt text. The v1/v2 numbers are smoke-test outputs, NOT a valid prompt comparison. Configure Gemini or Groq and rerun for the required prompt comparison."),
        "v1": v1, "v2": v2}
    (ROOT / "eval" / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    lines = ["# LeadFlow evaluation report", "", f"- Dataset: {len(DATA)} synthetic webhook events",
        f"- Provider: `{provider}`", f"- Prompt comparison valid: **{comparable}**", "",
        "## Dataset coverage", "", "| Category | Cases |", "|---|---:|"]
    lines += [f"| {k} | {v} |" for k,v in report["category_counts"].items()]
    lines += [
        "", "## Cases excluded from the classification confusion matrix", "",
        "The 36-case suite contains 31 classification targets. These five cases have `expected_label: null`, so they are excluded from class metrics but remain in routing metrics and the per-case results:",
        "", "| Case | Actual label (not scored) | Outcome | Routing reason |", "|---|---|---|---|",
    ]
    lines += [
        f"| `{item['id']}` | {item['actual_label'] or 'None'} | `{item['outcome']}` | "
        f"{item['routing_reason'] or ('opt-out' if item['outcome'] == 'opted_out' else 'not recorded')} |"
        for item in report["no_target_cases"]
    ]
    lines += [
        "", "## Scoring change comparison", "",
        f"- Previous mock ({PRE_CHANGE_BASELINE['model']}): accuracy {PRE_CHANGE_BASELINE['accuracy']}, "
        f"Hot recall {PRE_CHANGE_BASELINE['hot_recall']}, Warm recall {PRE_CHANGE_BASELINE['warm_recall']}.",
        f"- Current mock ({v1['model']}): accuracy {v1['accuracy']}, Hot recall {v1['hot_recall']}, "
        f"Warm recall {v1['per_class']['Warm']['recall']}.",
        "- Expected classification labels were retained. This before/after is a deterministic-heuristic comparison, not a live-provider or prompt A/B test.",
        "- Seven routing cases have explicit rationale notes; routing accuracy is measured against those documented expectations.",
    ]
    for name, result in (("V1",v1),("V2",v2)):
        lines += ["", f"## {name} metrics", "", f"- Accuracy: {result['accuracy']}",
          f"- Hot recall: {result['hot_recall']}", f"- Routing accuracy: {result['routing_accuracy']} ({result['routing_correct']}/{result['routing_total']})",
          f"- Duplicate handling: {result['duplicate_accuracy']} ({result['duplicate_correct']}/{result['duplicate_total']})",
          f"- Extraction schema-valid rate: {result['extraction_schema_valid_rate']}",
          f"- Human handovers: {len(result['human_handover_cases'])}",
          f"- Pipeline failures: {len(result['failure_cases'])}",
          f"- Mean latency: {result['mean_latency_ms']} ms", f"- Estimated cost/lead: not measured ({result['cost_note']})", "", "### Confusion matrix (rows=actual, columns=predicted)", "",
          "| Actual \\ Predicted | Hot | Warm | Cold | Unclassified |", "|---|---:|---:|---:|---:|"]
        lines += [f"| {label} | " + " | ".join(str(result['confusion_matrix'][label][pred]) for pred in PREDICTIONS) + " |" for label in LABELS]
        if result["human_handover_cases"]:
            handovers = ", ".join(
                f"{item['id']} ({item['reason'] or 'unspecified'})"
                for item in result["human_handover_cases"])
            lines += ["", f"Human-handover cases: {handovers}"]
        lines += ["", "### Precision / recall", "",         "| Class | Precision | Recall | F1 |", "|---|---:|---:|---:|"]
        lines += [f"| {label} | {result['per_class'][label]['precision']} | {result['per_class'][label]['recall']} | {result['per_class'][label]['f1']} |" for label in LABELS]
    lines += ["", "### Failure analysis", ""]
    for name, result in (("V1",v1),("V2",v2)):
        lines.append(f"**{name} misclassifications:**")
        if not result["misclassified_cases"]: lines.append("- None in the labelled sample.")
        for item in result["misclassified_cases"]:
            lines.append(f"- `{item['id']}` expected {item['expected']}, predicted {item['predicted']} "
                         f"(confidence={item['confidence']}, reason={item['reason']}, route={item['outcome']}): "
                         f"{item['message']}")
        lines.append("")
    lines += ["## False positives and false negatives", "",
              "Per-class label errors (cases with a null expected label have no class target and are excluded; their safety routing is evaluated separately):", "",
              "| Class | False positives | False negatives |", "|---|---|---|"]
    lines += [
        f"| {label} | {', '.join(v1['class_error_analysis'][label]['false_positives']) or 'None'} "
        f"| {', '.join(v1['class_error_analysis'][label]['false_negatives']) or 'None'} |"
        for label in LABELS
    ]
    if report["routing_expectation_notes"]:
        lines += ["", "## Routing expectation clarifications", ""]
        lines += [f"- `{item['id']}` → `{item['expected_outcome']}`: {item['rationale']}"
                  for item in report["routing_expectation_notes"]]
    lines += ["## Comparison validity", "", report["comparison_note"], "",
      "## Limitations", "", "- Dataset is synthetic and small; metrics are directional, not production estimates.",
      "- Cost per lead is not estimated by the offline harness. For a live-provider run, add provider token usage/cost telemetry before reporting cost.",
      "- Review every misclassified case in `results.json`; do not present mock results as live LLM performance.", ""]
    (ROOT / "eval" / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote eval/results.json and eval/report.md ({len(DATA)} events; provider={provider}; prompt comparison valid={comparable})")
    print(f"V1 accuracy={v1['accuracy']} | Hot recall={v1['hot_recall']} | routing={v1['routing_accuracy']} | dedup={v1['duplicate_accuracy']}")
    if not comparable: print("NOTE: configure a real provider to make the prompt comparison meaningful.")

if __name__ == "__main__": main()
