from __future__ import annotations

import os
import re
from typing import Any

from .research import _gemini_json


RULES: list[tuple[str, list[str]]] = [
    ("unsubscribe", [r"\bunsubscribe\b", r"\bremove me\b", r"\bstop emailing\b", r"\bdo not contact\b", r"\bdon't contact\b", r"\bplease stop\b", r"\bstop contacting me\b", r"\bnever contact\b"]),
    ("out_of_office", [r"\bout of office\b", r"\baway from the office\b", r"\bon leave\b", r"\bauto.?reply\b"]),
    ("meeting_request", [r"\bbook a time\b", r"\bschedule\b", r"\bcalendar\b", r"\bavailable (on|at)\b", r"\blet's meet\b", r"\b15 minutes\b"]),
    ("referral", [r"\b(speak|talk) to\b", r"\bcontact .* instead\b", r"\bforward this to\b", r"\bcolleague\b"]),
    ("positive", [r"\binterested\b", r"\bsounds good\b", r"\btell me more\b", r"\bsend details\b", r"\byes\b", r"\bthanks for reaching out\b"]),
    ("objection", [r"\bnot the right time\b", r"\bno budget\b", r"\balready use\b", r"\bnot a priority\b", r"\btoo expensive\b"]),
    ("negative", [r"\bnot interested\b", r"\bno thank you\b"]),
]
VALID_INTENTS = {"unsubscribe", "out_of_office", "meeting_request", "referral", "positive", "objection", "negative", "unknown"}


def _format_result(body: str, intent: str, sentiment: str | None = None, summary: str | None = None) -> dict[str, Any]:
    if intent not in VALID_INTENTS:
        intent = "unknown"
    if sentiment not in {"positive", "negative", "neutral"}:
        sentiment = "positive" if intent in {"positive", "meeting_request", "referral"} else "negative" if intent in {"negative", "unsubscribe", "objection"} else "neutral"
    compact = re.sub(r"\s+", " ", body or "").strip()
    return {
        "intent": intent,
        "sentiment": sentiment,
        "summary": (summary or compact)[:220] + ("…" if len(summary or compact) > 220 else ""),
    }


def classify_reply(body: str) -> dict[str, Any]:
    """Use deterministic opt-out detection first, optional LLM second, rules as fallback."""
    text = (body or "").strip().lower()
    if not text:
        return _format_result(body, "unknown")

    # Never let an LLM override a clear opt-out request.
    if any(re.search(pattern, text) for pattern in RULES[0][1]):
        return _format_result(body, "unsubscribe", "negative")

    if os.getenv("GEMINI_API_KEY", "").strip():
        try:
            result = _gemini_json(
                "Classify this inbound B2B email reply. Return JSON with exactly these keys: "
                "intent (one of meeting_request, referral, positive, objection, negative, out_of_office, unknown), "
                "sentiment (positive, negative, neutral), summary (one concise sentence). "
                "Do not classify a simple decline as unsubscribe unless it explicitly asks to stop future contact. "
                f"Reply text: {body}"
            )
            intent = str(result.get("intent", "unknown")).lower()
            sentiment = str(result.get("sentiment", "neutral")).lower()
            summary = str(result.get("summary", "")).strip()
            return _format_result(body, intent, sentiment, summary)
        except Exception:
            # Fall through to local rules if the AI service is unavailable or returns invalid data.
            pass

    for candidate, patterns in RULES[1:]:
        if any(re.search(pattern, text) for pattern in patterns):
            return _format_result(body, candidate)
    return _format_result(body, "unknown")
