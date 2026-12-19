from __future__ import annotations

import json
import os
from typing import Any

from .research import _gemini_json


def generate_email(company: dict[str, Any], contact: dict[str, Any], research: dict[str, Any]) -> dict[str, str]:
    if os.getenv("GEMINI_API_KEY", "").strip():
        prompt = f"""Write one short, respectful B2B cold email (80-120 words max) to the supplied contact.
Lead with a relevant business hypothesis, not a generic compliment. Use only evidence in the inputs; clearly frame unverified ideas as questions or hypotheses.
Do not claim prior relationship, results, customer proof, or urgency. One low-friction CTA. Plain language. Avoid fake familiarity.
Include an unobtrusive opt-out line: 'If this is not relevant, reply unsubscribe and I will not follow up.'
Return JSON: {{\"subject\":\"...\",\"body\":\"...\"}}
Company: {json.dumps(company, ensure_ascii=False, default=str)}
Contact: {json.dumps(contact, ensure_ascii=False, default=str)}
Research: {json.dumps(research, ensure_ascii=False, default=str)}
"""
        data = _gemini_json(prompt)
        subject = str(data.get("subject", "")).strip()
        body = str(data.get("body", "")).strip()
        if not subject or not body:
            raise ValueError("AI did not return both subject and body")
        return {"subject": subject, "body": body}

    company_name = str(company.get("company_name") or "your team")
    contact_name = str(contact.get("contact_name") or "there").split()[0]
    roles = str(company.get("hiring_roles") or "")
    subject = f"Question about {company_name}'s go-to-market plans"
    if roles:
        opener = f"I noticed the hiring information you shared mentions {roles}. If that is still active, it may mean the team is investing in this area."
    else:
        opener = f"I am researching how teams like {company_name} approach pipeline generation and account research."
    body = (
        f"Hi {contact_name},\n\n{opener}\n\n"
        "I am building workflows that help B2B teams prioritize accounts, bring useful buying signals into one place, "
        "and prepare researched outreach for human review. I do not know whether this is a priority for your team, "
        "but would comparing notes for 15 minutes be useful?\n\n"
        "If this is not relevant, reply unsubscribe and I will not follow up.\n\n"
        "Best,\n[Your name]"
    )
    return {"subject": subject, "body": body}
