
from pathlib import Path

import joblib


ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = ROOT / "ml" / "models"

CATEGORY_MODEL_PATH = MODEL_DIR / "category_model.joblib"
URGENCY_MODEL_PATH = MODEL_DIR / "urgency_model.joblib"

_category_model = None
_urgency_model = None


def _load_models():
    global _category_model, _urgency_model

    if _category_model is None:
        if not CATEGORY_MODEL_PATH.exists():
            raise FileNotFoundError(
                f"Category model not found: {CATEGORY_MODEL_PATH}"
            )
        _category_model = joblib.load(CATEGORY_MODEL_PATH)

    if _urgency_model is None:
        if not URGENCY_MODEL_PATH.exists():
            raise FileNotFoundError(
                f"Urgency model not found: {URGENCY_MODEL_PATH}"
            )
        _urgency_model = joblib.load(URGENCY_MODEL_PATH)

    return _category_model, _urgency_model


def _predict_with_confidence(model, text):
    probabilities = model.predict_proba([text])[0]
    best_index = probabilities.argmax()

    return {
        "label": str(model.classes_[best_index]),
        "confidence": round(float(probabilities[best_index]), 4),
    }


def classify_ticket(subject="", body=""):
    """
    Return suggested category and urgency predictions.

    These are model suggestions only. Routing and security
    overrides must be handled separately.
    """
    text = f"{subject or ''} {body or ''}".strip()

    if not text:
        return {
            "category": "unknown",
            "category_confidence": 0.0,
            "urgency": "unknown",
            "urgency_confidence": 0.0,
            "method": "fallback",
        }

    category_model, urgency_model = _load_models()

    category = _predict_with_confidence(category_model, text)
    urgency = _predict_with_confidence(urgency_model, text)

    return {
        "category": category["label"],
        "category_confidence": category["confidence"],
        "urgency": urgency["label"],
        "urgency_confidence": urgency["confidence"],
        "method": "model",
    }
