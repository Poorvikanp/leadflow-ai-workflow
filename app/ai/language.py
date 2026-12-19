
import re
from pathlib import Path

import joblib


ROOT = Path(__file__).resolve().parents[2]
MODEL_PATH = ROOT / "ml" / "models" / "language_latin.joblib"

DEVANAGARI = re.compile(r"[\u0900-\u0963\u0966-\u097F]")
BENGALI = re.compile(r"[\u0980-\u09FF]")

MIN_TEXT_LETTERS = 4
MIN_MODEL_CONFIDENCE = 0.55

_model = None


def _load_model():
    """Load the trained Latin-script classifier once."""
    global _model

    if _model is None:
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                f"Language model not found: {MODEL_PATH}. "
                "Run: python -m ml.train_language_model"
            )

        _model = joblib.load(MODEL_PATH)

    return _model


def _result(language, script, confidence, method):
    return {
        "language": language,
        "script": script,
        "confidence": round(float(confidence), 4),
        "method": method,
    }


def detect_language(subject="", body=""):
    """
    Detect English, Hindi, or Bangla.

    Native Hindi/Bangla: Unicode script detection.
    English/Romanised Hindi/Romanised Bangla: trained ML model.

    Uncertain messages return language='unknown' for safe triage.
    """
    text = f"{subject or ''} {body or ''}".strip()

    if not text:
        return _result("unknown", "unknown", 0.0, "fallback")

    devanagari_count = len(DEVANAGARI.findall(text))
    bengali_count = len(BENGALI.findall(text))

    # Native-script detection takes priority over the Latin model.
    if devanagari_count >= 2 or bengali_count >= 2:

        if devanagari_count and bengali_count:
            larger = max(devanagari_count, bengali_count)
            smaller = min(devanagari_count, bengali_count)

            # Avoid guessing when both native scripts are similarly present.
            if larger < smaller * 1.5:
                return _result("unknown", "unknown", 0.0, "rule")

        if devanagari_count > bengali_count:
            return _result("hi", "native", 1.0, "rule")

        return _result("bn", "native", 1.0, "rule")

    # Avoid unreliable predictions on very short messages.
    letter_count = sum(1 for char in text if char.isalpha())

    if letter_count < MIN_TEXT_LETTERS:
        return _result("unknown", "unknown", 0.0, "fallback")

    # ML classification for English and romanised Hindi/Bangla.
    model = _load_model()

    probabilities = model.predict_proba([text])[0]
    best_index = probabilities.argmax()

    language = model.classes_[best_index]
    confidence = probabilities[best_index]

    if confidence < MIN_MODEL_CONFIDENCE:
        return _result("unknown", "unknown", confidence, "model")

    script = "latin" if language == "en" else "romanised"

    return _result(language, script, confidence, "model")
