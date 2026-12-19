import pytest

from app.normalize import normalize_instagram, normalize_website
from app.pipeline import process_lead


@pytest.mark.parametrize(
    "event_id,message,expected_outcome,expected_label",
    [
        ("invoice", "We need to automate invoice processing. Can you explain what information you need to provide an estimate?", "awaiting_reply", "Warm"),
        ("short-need", "Need app", "handed_over", "Warm"),
        ("generic-help", "Can you help?", "handed_over", "Cold"),
        ("generic-interest", "Interested", "handed_over", "Cold"),
        ("generic-business-need", "Need software solution for business", "awaiting_reply", "Warm"),
        ("mixed-kannada", "Hi sir, nam company ge website redesign beku. Budget decide agilla, details share madi.", "awaiting_reply", "Warm"),
        ("mixed-hindi", "Hume apne business ke liye CRM integration chahiye, budget abhi final nahi hai.", "awaiting_reply", "Warm"),
        ("typoed-need", "We need a webiste for our small busines, maybe next month. Budget not fixed.", "sent:warm_followup", "Warm"),
    ],
)
def test_positive_incomplete_needs_are_warm_and_safely_routed(
    db, llm, cfg, event_id, message, expected_outcome, expected_label
):
    lead = normalize_website({
        "submission_id": event_id,
        "name": event_id,
        "email": f"{event_id}@example.test",
        "message": message,
    })

    result = process_lead(db, llm, lead, cfg)
    row = db.get_lead(result["lead_id"])

    assert row["label"] == expected_label
    assert result["outcome"] == expected_outcome
    if expected_outcome == "handed_over":
        assert row["confidence"] < cfg.conf_review or (
            expected_label == "Cold" and row["confidence"] < cfg.cold_park_min
        )
    else:
        assert row["confidence"] >= cfg.conf_review
    assert not any(item["template"] == "hot_booking" for item in db.messages(result["lead_id"]))


@pytest.mark.parametrize(
    "event_id,message,company",
    [
        (
            "mock-exploration-ai-cold",
            "Hi, I am just exploring AI automation. I do not have a current project, budget, "
            "or implementation timeline. I may consider it in the future.",
            "Personal Inquiry",
        ),
        (
            "mock-no-active-project-cold",
            "NO ACTIVE PROJECT right now. I may consider AI automation in the future.",
            None,
        ),
        (
            "mock-learning-automation-cold",
            "I am learning about automation. No current project.",
            None,
        ),
    ],
)
def test_general_exploration_is_not_extracted_as_a_business_need(
    db, llm, cfg, event_id, message, company
):
    lead = normalize_website({
        "submission_id": event_id,
        "email": f"{event_id}@example.test",
        "company": company,
        "message": message,
    })

    result = process_lead(db, llm, lead, cfg)
    row = db.get_lead(result["lead_id"])

    assert row["extracted"]["need"] is None
    assert row["label"] == "Cold"
    assert "clear_need" not in row["signals"]
    assert "engagement_intent" not in row["signals"]
    assert "negative_intent" in row["signals"]
    assert "company_known" not in row["signals"]
    assert result["outcome"] == "parked"


@pytest.mark.parametrize(
    "case_id,source,message,expected_label,expected_need,expected_signals,expected_confidence",
    [
        ("A01", "website", "hi", "Cold", None, {"very_short_message"}, 0.39),
        (
            "A02", "instagram", "Need app", "Warm", "Need app",
            {"clear_need", "explicit_requirement", "very_short_message"}, 0.35,
        ),
        (
            "A03", "website", "Can you help?", "Cold", None,
            {"engagement_intent", "very_short_message"}, 0.32,
        ),
        ("A04", "instagram", "👋🙂", "Cold", None, {"very_short_message"}, 0.39),
        (
            "A06", "instagram", "Interested", "Cold", None,
            {"engagement_intent", "very_short_message"}, 0.32,
        ),
    ],
)
def test_ambiguous_evaluation_cases_keep_review_routing(
    db, llm, cfg, case_id, source, message, expected_label, expected_need,
    expected_signals, expected_confidence
):
    if source == "instagram":
        lead = normalize_instagram({
            "message_id": f"review-{case_id}",
            "username": f"@review-{case_id.lower()}",
            "text": message,
        })
    else:
        lead = normalize_website({
            "submission_id": f"review-{case_id}",
            "email": f"review-{case_id.lower()}@example.test",
            "message": message,
        })

    result = process_lead(db, llm, lead, cfg)
    row = db.get_lead(result["lead_id"])

    assert row["extracted"]["need"] == expected_need
    assert set(row["signals"]) == expected_signals
    assert row["label"] == expected_label
    assert row["confidence"] == expected_confidence
    assert result["outcome"] == "handed_over"
    assert result["reason"] == "low_confidence"
    assert db.messages(result["lead_id"]) == []


@pytest.mark.parametrize(
    "event_id,message",
    [
        ("mock-negative-current-project", "No current project."),
        ("mock-negative-active-project", "No active project."),
        ("mock-negative-exploring", "Just exploring."),
        ("mock-negative-browsing", "Just browsing."),
        ("mock-negative-planning", "I am not currently planning."),
        ("mock-negative-buying", "I am not planning to buy."),
        ("mock-negative-interest", "I am not interested in buying."),
    ],
)
def test_negative_intent_phrases_are_case_insensitive_and_cold(
    db, llm, cfg, event_id, message
):
    lead = normalize_website({
        "submission_id": event_id,
        "email": f"{event_id}@example.test",
        "message": message,
    })

    result = process_lead(db, llm, lead, cfg)
    row = db.get_lead(result["lead_id"])

    assert row["label"] == "Cold"
    assert "negative_intent" in row["signals"]


def test_specific_business_need_without_budget_is_warm(db, llm, cfg):
    lead = normalize_website({
        "submission_id": "mock-specific-need-warm",
        "email": "specific-need@example.test",
        "message": "We need an AI customer support automation system. We do not have a budget yet.",
    })

    result = process_lead(db, llm, lead, cfg)
    row = db.get_lead(result["lead_id"])

    assert row["extracted"]["need"]
    assert row["extracted"]["budget"] is None
    assert row["label"] == "Warm"


def test_qualified_urgent_decision_maker_is_hot(db, llm, cfg):
    lead = normalize_website({
        "submission_id": "mock-qualified-hot",
        "email": "qualified-hot@example.test",
        "message": "I am the CTO at Acme. We need an AI customer support automation system, "
        "budget 8 lakh, and an urgent start next week.",
    })

    result = process_lead(db, llm, lead, cfg)
    row = db.get_lead(result["lead_id"])

    assert row["label"] == "Hot"
    assert {"clear_need", "budget_stated", "urgent_timeline", "decision_maker"} <= set(row["signals"])
    assert result["outcome"] == "sent:hot_booking"


@pytest.mark.parametrize(
    "company",
    ["Personal Inquiry", "Individual", "Unknown", "None", "N/A"],
)
def test_placeholder_company_does_not_add_company_known_signal(db, llm, cfg, company):
    lead = normalize_website({
        "submission_id": f"mock-placeholder-{company.lower().replace('/', '-')}",
        "name": "Individual",
        "email": "placeholder-company@example.test",
        "company": company,
        "message": "We need a CRM integration for our sales team.",
    })

    result = process_lead(db, llm, lead, cfg)
    row = db.get_lead(result["lead_id"])

    assert row["label"] == "Warm"
    assert "company_known" not in row["signals"]


def test_ambiguous_greeting_stays_unqualified_but_is_sent_to_human(db, llm, cfg):
    lead = normalize_website({
        "submission_id": "ambiguous-greeting",
        "email": "ambiguous@example.test",
        "message": "hi",
    })

    result = process_lead(db, llm, lead, cfg)

    assert result["outcome"] == "handed_over"
    assert db.get_lead(result["lead_id"])["label"] == "Cold"
    assert db.messages(result["lead_id"]) == []


def test_negated_software_need_is_not_counted_as_positive_or_sent(db, llm, cfg):
    lead = normalize_website({
        "submission_id": "out-of-scope",
        "email": "out-of-scope@example.test",
        "message": "Can you help me find a lost parcel? I am not looking for software services.",
    })

    result = process_lead(db, llm, lead, cfg)
    row = db.get_lead(result["lead_id"])

    assert row["extracted"]["need"] is None
    assert row["label"] == "Cold"
    assert result["outcome"] == "parked"
    assert db.messages(result["lead_id"]) == []


def test_explicit_nonbuying_student_is_parked_without_losing_hot_recall(db, llm, cfg):
    cold = normalize_website({
        "submission_id": "student-free",
        "email": "student-free@example.test",
        "message": "I'm a college student looking for a free website for my assignment.",
    })
    hot = normalize_website({
        "submission_id": "clear-hot",
        "email": "clear-hot@example.test",
        "message": "I'm CTO at Acme. Need CRM integration, budget 8 lakh, start next week.",
    })

    cold_result = process_lead(db, llm, cold, cfg)
    hot_result = process_lead(db, llm, hot, cfg)

    assert cold_result["outcome"] == "parked"
    assert db.get_lead(cold_result["lead_id"])["label"] == "Cold"
    assert hot_result["outcome"] == "sent:hot_booking"
    assert db.get_lead(hot_result["lead_id"])["label"] == "Hot"
