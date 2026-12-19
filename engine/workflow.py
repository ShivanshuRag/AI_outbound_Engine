from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .classifier import classify_reply
from .db import get_db, log_activity


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def add_suppression(email: str, reason: str = "unsubscribe", source: str = "manual") -> None:
    email = email.strip().lower()
    if not email:
        return
    with get_db() as conn:
        conn.execute(
            "INSERT INTO suppressions(email, reason, source) VALUES (?, ?, ?) ON CONFLICT(email) DO UPDATE SET reason=excluded.reason, source=excluded.source",
            (email, reason, source),
        )
    log_activity("suppressed", "email", None, f"{email}: {reason} ({source})")


def is_suppressed(email: str) -> bool:
    with get_db() as conn:
        row = conn.execute("SELECT 1 FROM suppressions WHERE lower(email)=lower(?)", (email.strip(),)).fetchone()
    return row is not None


def store_reply(email: str, subject: str, body: str, external_message_id: str = "") -> dict[str, Any]:
    classification = classify_reply(body)
    email_clean = email.strip().lower()
    with get_db() as conn:
        contact = conn.execute("SELECT id, company_id FROM contacts WHERE lower(email)=lower(?)", (email_clean,)).fetchone()
        contact_id = contact["id"] if contact else None
        company_id = contact["company_id"] if contact else None
        cursor = conn.execute(
            "INSERT INTO replies(email, contact_id, company_id, subject, body, intent, sentiment, summary, external_message_id, processed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (email_clean, contact_id, company_id, subject, body, classification["intent"], classification["sentiment"], classification["summary"], external_message_id, utc_now()),
        )
        reply_id = cursor.lastrowid
    if classification["intent"] == "unsubscribe":
        add_suppression(email_clean, "unsubscribe", "inbound_reply")
    log_activity("reply_received", "reply", int(reply_id), f"{email_clean}: {classification['intent']}")
    return {"id": reply_id, "email": email_clean, **classification, "matched_contact": contact_id is not None}
