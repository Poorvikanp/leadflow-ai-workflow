"""Approved message templates. Slot-filling only (name, link). No LLM free text is ever
sent to a lead, so it cannot invent prices, commitments or availability."""
from string import Template

TEMPLATES = {
    "hot_booking": Template(
        "Hi $name, thanks for reaching out! Based on what you shared, a short consultation call "
        "would be the best next step. You can pick a slot here: $link"),
    "warm_followup": Template(
        "Hi $name, thanks for your interest! We'd love to learn more about what you're planning. "
        "Could you share a rough timeline and budget range so we can suggest the right approach?"),
    "cold_nurture": Template(
        "Hi $name, thanks for getting in touch. We'll keep you posted with useful updates; "
        "reply anytime if you'd like to talk about a project. Reply STOP to opt out."),
    "clarify_need": Template(
        "Hi $name, thanks for your message! Could you tell us a little more about what you'd like to build or automate?"),
    "clarify_scope": Template(
        "Hi $name, to point you in the right direction, roughly what timeline and budget range do you have in mind?"),
}


def render(name: str, lead_name: str | None, link: str = "") -> str:
    return TEMPLATES[name].substitute(name=(lead_name or "there").split()[0][:30], link=link)
