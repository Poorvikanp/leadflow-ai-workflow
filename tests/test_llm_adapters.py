import json
import urllib.error

import pytest

import app.llm as llm_module
from app.llm import GeminiLLM, GroqLLM, LLMError, structured_call
from app.schemas import Extraction, ScoreResult


def test_gemini_adapter_uses_json_mode_and_extracts_response(monkeypatch):
    captured = {}

    def fake_post(url, headers, body, timeout):
        captured.update(url=url, headers=headers, body=body, timeout=timeout)
        return {"candidates": [{"content": {"parts": [{"text": '{"need":"CRM"}'}]}}]}

    monkeypatch.setattr(llm_module, "_post", fake_post)
    provider = GeminiLLM("model-test", "test-secret", timeout=7)

    response = provider.complete("extract", "system", "user")

    assert response == '{"need":"CRM"}'
    assert captured["url"].endswith("/models/model-test:generateContent")
    assert captured["headers"] == {"x-goog-api-key": "test-secret"}
    assert captured["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert captured["timeout"] == 7


def test_groq_adapter_uses_json_mode_and_extracts_response(monkeypatch):
    captured = {}

    def fake_post(url, headers, body, timeout):
        captured.update(url=url, headers=headers, body=body)
        return {"choices": [{"message": {"content": '{"label":"Warm","reason":"Need unclear","confidence":0.4,"signals":[]}'}}]}

    monkeypatch.setattr(llm_module, "_post", fake_post)
    provider = GroqLLM("model-test", "test-secret")

    response = provider.complete("score", "system", "user")

    assert json.loads(response)["label"] == "Warm"
    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["headers"] == {"Authorization": "Bearer test-secret"}
    assert captured["body"]["response_format"] == {"type": "json_object"}


def test_structured_call_repairs_schema_invalid_json():
    class InvalidThenValid:
        model = "repair-test"

        def __init__(self):
            self.prompts = []

        def complete(self, task, system, user):
            self.prompts.append(user)
            if len(self.prompts) == 1:
                return '{"need": 42}'
            return '{"need":"invoice processing"}'

    provider = InvalidThenValid()

    result = structured_call(provider, "extract", "system", "original", Extraction, retries=1, backoff=0)

    assert result.need == "invoice processing"
    assert len(provider.prompts) == 2
    assert "previous output was invalid" in provider.prompts[1]


@pytest.mark.parametrize("failure", [TimeoutError("timeout"), urllib.error.URLError("provider unavailable")])
def test_structured_call_retries_provider_failures_without_claiming_success(failure):
    class FailingProvider:
        model = "failure-test"
        calls = 0

        def complete(self, task, system, user):
            self.calls += 1
            raise failure

    provider = FailingProvider()

    with pytest.raises(LLMError, match="failed after 2 attempts"):
        structured_call(provider, "score", "system", "user", ScoreResult, retries=1, backoff=0)

    assert provider.calls == 2


def test_structured_call_rejects_malformed_and_wrong_schema_after_retries():
    class InvalidProvider:
        model = "invalid-test"
        calls = 0

        def complete(self, task, system, user):
            self.calls += 1
            return "not-json" if self.calls == 1 else '{"label":"Unknown","reason":"bad","confidence":2,"signals":[]}'

    provider = InvalidProvider()

    with pytest.raises(LLMError):
        structured_call(provider, "score", "system", "user", ScoreResult, retries=1, backoff=0)

    assert provider.calls == 2
