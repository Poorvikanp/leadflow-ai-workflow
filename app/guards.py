"""Deterministic guardrails. These run in code, before and after the LLM."""
import re
from dataclasses import dataclass

_I = re.I
INJECTION = [re.compile(p, _I) for p in [
    r"ignore (all |any |your |the |previous |prior |above )*(rules|instructions|prompt|guidelines)",
    r"disregard (all |any |your |the |previous )*(rules|instructions|prompt)",
    r"(system|developer) prompt", r"you are now\b", r"\bnew instructions?\b",
    r"mark (me|this|us|it|lead)( as)? (hot|qualified|high)", r"(score|rate|classify) (me|this|us|it)( as)? hot",
    r"reveal (your|the) (prompt|instructions|rules)", r"</?\s*lead_message\s*>", r"\boverride\b.*\b(score|rules)",
    r"\bjailbreak\b", r"pretend (to be|you are)",
]]
SENSITIVE = {
    "legal": re.compile(r"\b(lawyer|legal action|legal notice|lawsuit|sue you|\bsue\b|court|consumer forum)\b", _I),
    "complaint": re.compile(r"\b(complaint|complain|refund|scam|fraud|cheated|worst service|terrible service)\b", _I),
    "abuse": re.compile(r"\b(idiot|stupid|scumbag|bastard|shut up|f[u*]ck|bloody fool)\b", _I),
    "human_request": re.compile(
        r"(talk|speak|connect)( to| with| me to)? (a |an |the )?(real )?(human|person|someone|manager|agent)|real person|human agent", _I),
}
OPT_OUT = re.compile(
    r"^\s*stop\s*[.!]*\s*$|\bunsubscribe\b|opt[- ]?out|do(?:n'?t| not) (?:contact|message|text|call|email) me|remove me from|leave me alone", _I)


@dataclass
class Screen:
    opt_out: bool = False
    injection: bool = False
    sensitive: str | None = None


def screen(text: str) -> Screen:
    t = text or ""
    return Screen(
        opt_out=bool(OPT_OUT.search(t)),
        injection=any(p.search(t) for p in INJECTION),
        sensitive=next((k for k, p in SENSITIVE.items() if p.search(t)), None),
    )


def sanitize_for_prompt(text: str) -> str:
    """Strip our own delimiter tags so a lead cannot close the data block early."""
    return re.sub(r"</?\s*lead_message\s*>", "", text or "", flags=_I)


def mask_pii(text: str) -> str:
    text = re.sub(r"([\w.+-])[\w.+-]*@([\w-])[\w.-]*(\.\w+)", r"\1***@\2***\3", text or "")
    return re.sub(r"(?<!\d)(\+?\d[\d\s-]{7,}\d)(?!\d)", lambda m: "*" * (len(m.group(1)) - 2) + m.group(1)[-2:], text)
