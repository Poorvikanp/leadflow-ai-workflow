import pytest

from app.normalize import normalize_website
from app.pipeline import process_lead


@pytest.mark.parametrize(
    "event_id,message,expected_outcome",
    [
        ("invoice", "We need to automate invoice processing. Can you explain what information you need to provide an estimate?", "awaiting_reply"),
        ("short-need", "Need app", "handed_over"),
        ("generic-help", "Can you help?", "handed_over"),
        ("generic-interest", "Interested", "handed_over"),
        ("generic-business-need", "Need software solution for business", "awaiting_reply"),
        ("mixed-kannada", "Hi sir, nam company ge website redesign beku. Budget decide agilla, details share madi.", "awaiting_reply"),
        ("mixed-hindi", "Hume apne business ke liye CRM integration chahiye, budget abhi final nahi hai.", "awaiting_reply"),
        ("typoed-need", "We need a webiste for our small busines, maybe next month. Budget not fixed.", "sent:warm_followup"),
    ],
)
def test_positive_incomplete_needs_are_warm_and_safely_routed(
    db, llm, cfg, event_id, message, expected_outcome
):
    lead = normalize_website({
        "submission_id": event_id,
        "name": event_id,
        "email": f"{event_id}@example.test",
        "message": message,
    })

    result = process_lead(db, llm, lead, cfg)
    row = db.get_lead(result["lead_id"])

    assert row["label"] == "Warm"
    assert result["outcome"] == expected_outcome
    assert row["confidence"] < 0.55 if expected_outcome == "handed_over" else row["confidence"] >= 0.55
    assert not any(item["template"] == "hot_booking" for item in db.messages(result["lead_id"]))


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
