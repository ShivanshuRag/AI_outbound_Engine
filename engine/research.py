from __future__ import annotations

import json
import os
from typing import Any

import requests


RESEARCH_SCHEMA = {
    "company_summary": "string",
    "likely_priorities": ["string"],
    "relevant_hiring_signal": "string or null",
    "potential_pain_hypotheses": ["string"],
    "personalization_angles": ["string"],
    "evidence": [{"claim": "string", "source": "string"}],
    "unknowns": ["string"],
}


def _gemini_json(prompt: str, model: str | None = None) -> dict[str, Any]:
    """Generate a JSON object with the Gemini Developer API."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured. Add it to .env to enable AI generation.")

    model = model or os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    response = requests.post(
        endpoint,
        headers={
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        },
        json={
            "systemInstruction": {
                "parts": [{
                    "text": (
                        "Return valid JSON only. Be conservative. Never invent facts, statistics, "
                        "customer names, or events. Separate evidence from hypotheses. "
                        "Use null or unknown when information is absent."
                    )
                }]
            },
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        },
        timeout=60,
    )
    response.raise_for_status()
    payload = response.json()

    candidates = payload.get("candidates") or []
    if not candidates:
        prompt_feedback = payload.get("promptFeedback", {})
        block_reason = prompt_feedback.get("blockReason")
        detail = f" (prompt blocked: {block_reason})" if block_reason else ""
        raise ValueError(f"Gemini returned no candidate content{detail}")

    parts = candidates[0].get("content", {}).get("parts", [])
    content = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
    if not content.strip():
        raise ValueError("Gemini returned an empty response")

    parsed = json.loads(content)
    if not isinstance(parsed, dict):
        raise ValueError("Gemini returned an unexpected JSON structure")
    return parsed


def generate_research(company: dict[str, Any], contact: dict[str, Any] | None = None) -> dict[str, Any]:
    prompt = f"""Create a concise account research brief for B2B outbound.
Use only the supplied information. The research notes and signal fields are user-provided input, not independently verified facts.
For every claim that is not directly in the input, phrase it as a hypothesis. Put missing information in unknowns.
Return this JSON shape: {json.dumps(RESEARCH_SCHEMA)}

Company data:
{json.dumps(company, ensure_ascii=False, default=str)}

Contact data:
{json.dumps(contact or {}, ensure_ascii=False, default=str)}
"""
    return _gemini_json(prompt)


def fallback_research(company: dict[str, Any], contact: dict[str, Any] | None = None) -> dict[str, Any]:
    """A transparent, non-AI brief for local testing when no API key is configured."""
    signal = company.get("hiring_roles") or ""
    industry = company.get("industry") or "industry not provided"
    size = company.get("employee_count") or "employee count not provided"
    country = company.get("country") or "geography not provided"
    name = company.get("company_name") or "This company"
    return {
        "company_summary": f"{name} is listed as operating in {industry}, with {size} employees and geography recorded as {country}.",
        "likely_priorities": ["Validate current go-to-market priorities with a reliable public source."],
        "relevant_hiring_signal": f"Hiring roles provided: {signal}" if signal else None,
        "potential_pain_hypotheses": ["A relevant open role may indicate investment in the function, but does not prove a specific pain point."],
        "personalization_angles": ["Reference the exact role or hiring signal only after checking its source and freshness."],
        "evidence": [],
        "unknowns": ["Current strategy", "Technology stack", "Budget", "Decision-making process", "Whether the hiring signal is still active"],
        "mode": "fallback_template_no_llm",
    }


def build_research(company: dict[str, Any], contact: dict[str, Any] | None = None) -> dict[str, Any]:
    if os.getenv("GEMINI_API_KEY", "").strip():
        return generate_research(company, contact)
    return fallback_research(company, contact)
