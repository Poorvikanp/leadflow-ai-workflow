"""LLM access: providers + schema-validated call with retry and repair."""
import json
import re
import time
import urllib.request
from typing import Protocol, Type
from pydantic import BaseModel, ValidationError


class LLMError(Exception):
    pass


class LLM(Protocol):
    model: str
    def complete(self, task: str, system: str, user: str) -> str: ...


def _post(url: str, headers: dict, body: dict, timeout: int) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


class GeminiLLM:
    def __init__(self, model: str, api_key: str, timeout: int = 20):
        self.model, self.key, self.timeout = model, api_key, timeout

    def complete(self, task, system, user):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        out = _post(url, {"x-goog-api-key": self.key}, {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0}}, self.timeout)
        return out["candidates"][0]["content"]["parts"][0]["text"]


class GroqLLM:
    def __init__(self, model: str, api_key: str, timeout: int = 20):
        self.model, self.key, self.timeout = model, api_key, timeout

    def complete(self, task, system, user):
        out = _post("https://api.groq.com/openai/v1/chat/completions", {"Authorization": f"Bearer {self.key}"}, {
            "model": self.model, "temperature": 0, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, self.timeout)
        return out["choices"][0]["message"]["content"]


def _parse(raw: str) -> dict:
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    return json.loads(raw)


def structured_call(llm: LLM, task: str, system: str, user: str, model_cls: Type[BaseModel],
                    retries: int = 2, backoff: float = 0.5) -> BaseModel:
    """Call the LLM, validate against a Pydantic schema. On timeout/malformed output:
    retry with backoff; on schema errors, feed the error back for one repair attempt."""
    last = None
    prompt = user
    for attempt in range(retries + 1):
        try:
            raw = llm.complete(task, system, prompt)
            return model_cls.model_validate(_parse(raw))
        except (json.JSONDecodeError, ValidationError) as e:
            last = e
            prompt = (user + f"\n\nYour previous output was invalid ({str(e)[:200]}). "
                             "Return ONLY valid JSON matching the schema.")
        except Exception as e:          # timeouts, HTTP errors, rate limits
            last = e
            time.sleep(backoff * (2 ** attempt))
    raise LLMError(f"{task} failed after {retries + 1} attempts: {type(last).__name__}")


class MockLLM:
    """Deterministic heuristic stand-in so the pipeline, tests and demo run offline/free.
    Real runs use Gemini/Groq; the eval harness compares them against this baseline."""
    model = "mock-heuristic-v2"
    _URGENT = r"asap|urgent|immediately|this week|next week|this month|within \d+ ?(days?|weeks?)|right away"
    _TIME = _URGENT + r"|within \d+ ?months?|\d+ ?(weeks?|months?)|next (month|quarter)|q[1-4]|by (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*"
    _BUDGET = r"(?:₹|rs\.?|inr|\$|usd|eur)\s?[\d,.]+\s?(?:k|l|lakhs?|lacs?|cr|crores?|m)?|[\d,.]+\s?(?:k|lakhs?|lacs?|crores?)\s?(?:budget|rupees|inr|usd)?"
    _NEED = r"website|webiste|web app|app\b|mobile|chatbot|customer support automation|support automation|invoice processing|crm|software|integration|dashboard|\bapi\b|ecommerce|e-commerce|redesign|erp|saas|portal|platform|workflow"
    _DM = r"founder|co-?founder|ceo|cto|coo|owner|director|head of|\bvp\b|managing|i run|i own|proprietor"
    _ORG = r"\b(?:we|our|company|business|team|organization|organisation)\b"
    _ENGAGEMENT = r"\b(?:interested|can you help|help me|looking for|follow(?:ing)? up)\b"
    _NEGATED_NEED = r"\b(?:not looking for|not interested in|do not need|don't need|no need for)\b.{0,60}\b(?:software|website|web app|app|technology service)\b"
    _EXPLICIT_REQUIREMENT = r"\b(?:need|needs|want|wants|looking for)\b.{0,50}\b(?:website|webiste|web app|app\b|mobile|chatbot|customer support automation|support automation|invoice processing|crm|software|integration|dashboard|\bapi\b|ecommerce|e-commerce|redesign|erp|saas|portal|platform|workflow)\b"
    _NEG = r"student|college project|assignment|just exploring|just browsing|just looking|free of cost|for free|seo spam|buy followers|casino|crypto giveaway|not currently planning|not planning to buy|not interested in buying|no (?:current|active) project|no project right now|not looking for (?:software|software services|technology services)|lost parcel"
    _PLACEHOLDER_COMPANIES = {"personal inquiry", "individual", "unknown", "none", "n/a"}
    _CITIES = ["bengaluru", "bangalore", "mysuru", "mumbai", "delhi", "hyderabad", "chennai", "pune", "kolkata", "london", "dubai", "singapore"]

    def complete(self, task, system, user):
        msg = re.search(r"<lead_message>(.*?)</lead_message>", user, re.S)
        msg = (msg.group(1) if msg else user).strip()
        low = msg.lower()
        if task == "extract":
            need = re.search(self._NEED, low)
            if re.search(self._NEGATED_NEED, low):
                need = None
            budget = re.search(self._BUDGET, low)
            time_ = re.search(self._TIME, low)
            comp = re.search(r"\b(?:at|from)\s+([A-Z][\w&.-]*(?:\s[A-Z][\w&.-]*)*)", msg)
            fc = re.search(r'"company": "([^"]+)"', user)
            city = next((c for c in self._CITIES if c in low), None)
            dm = True if re.search(self._DM, low) else (False if re.search(r"student|intern\b", low) else None)
            return json.dumps({
                "need": msg[:120] if need else None, "budget": budget.group(0).strip() if budget and re.search(r"\d", budget.group(0)) else None,
                "timeline": time_.group(0) if time_ else None, "decision_maker": dm,
                "company": (fc.group(1) if fc else (comp.group(1) if comp else None)), "location": city})
        # score
        ex = json.loads(re.search(r"extraction: (\{.*\})", user).group(1))
        pts, sig = 0, []
        negative = bool(re.search(self._NEG, low))
        engagement = bool(re.search(self._ENGAGEMENT, low))
        explicit_requirement = (
            bool(re.search(self._EXPLICIT_REQUIREMENT, low))
            and not negative
            and not re.search(self._NEGATED_NEED, low)
        )
        if ex.get("need"): pts += 2; sig.append("clear_need")
        if ex.get("budget"): pts += 2; sig.append("budget_stated")
        if ex.get("timeline"):
            if re.search(self._URGENT, ex["timeline"], re.I): pts += 2; sig.append("urgent_timeline")
            else: pts += 1; sig.append("timeline_stated")
        if ex.get("decision_maker") is True: pts += 2; sig.append("decision_maker")
        company = ex.get("company")
        if company and company.strip().casefold() not in self._PLACEHOLDER_COMPANIES:
            pts += 1; sig.append("company_known")
        if re.search(self._ORG, low): pts += 1; sig.append("organisation_language")
        if engagement: pts += 1; sig.append("engagement_intent")
        if explicit_requirement: sig.append("explicit_requirement")
        if negative:
            pts -= 3
            sig.append("negative_intent")
            label, conf = "Cold", 0.95
        elif pts >= 6:
            label, dist = "Hot", pts - 6
            conf = min(0.95, 0.6 + 0.07 * dist)
        elif pts >= 3 or explicit_requirement:
            qualification_pts = max(pts, 3) if explicit_requirement else pts
            label, dist = "Warm", min(qualification_pts - 3, 5 - qualification_pts)
            conf = max(0.05, 0.6 + 0.07 * dist)
        else:
            label, dist = "Cold", 2 - pts
            conf = min(0.95, 0.6 + 0.07 * dist)
        if len(msg) < 20: conf -= 0.25; sig.append("very_short_message")
        return json.dumps({"label": label, "reason": f"{label}: {', '.join(sig) or 'no business signals'}",
                           "confidence": round(max(conf, 0.05), 2), "signals": sig})


def build_llm(settings) -> LLM:
    p = settings.llm_provider
    if p == "gemini":
        if not settings.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is required when LLM_PROVIDER=gemini")
        return GeminiLLM(settings.llm_model, settings.gemini_api_key, settings.llm_timeout)
    if p == "groq":
        if not settings.groq_api_key:
            raise ValueError("GROQ_API_KEY is required when LLM_PROVIDER=groq")
        return GroqLLM(settings.llm_model, settings.groq_api_key, settings.llm_timeout)
    if p == "mock":
        return MockLLM()
    raise ValueError(f"Unsupported LLM_PROVIDER: {p}")
