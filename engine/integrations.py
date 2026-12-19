from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from typing import Any

import requests


def verify_email(email: str) -> tuple[str, str]:
    """ZeroBounce adapter. Returns (status, detail); never treats unknown as valid."""
    api_key = os.getenv("ZEROBOUNCE_API_KEY", "").strip()
    if not api_key:
        return "unknown", "ZEROBOUNCE_API_KEY not configured"
    response = requests.get(
        "https://api.zerobounce.net/v2/validate",
        params={"api_key": api_key, "email": email},
        timeout=25,
    )
    response.raise_for_status()
    data = response.json()
    raw = str(data.get("status", "unknown")).lower()
    mapped = "valid" if raw == "valid" else "invalid" if raw in {"invalid", "spamtrap", "abuse"} else "risky" if raw in {"catch-all", "catch_all", "do_not_mail"} else "unknown"
    return mapped, str(data.get("sub_status") or raw)


def send_email(to_email: str, subject: str, body: str) -> str:
    """SMTP sender. Called only after application-level send guards pass."""
    required = ["SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD", "FROM_EMAIL"]
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise RuntimeError("Missing SMTP settings: " + ", ".join(missing))
    msg = EmailMessage()
    msg["From"] = os.environ["FROM_EMAIL"]
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["List-Unsubscribe"] = f"<mailto:{os.environ['FROM_EMAIL']}?subject=unsubscribe>"
    msg.set_content(body)
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ["SMTP_PORT"])) as server:
        server.starttls()
        server.login(os.environ["SMTP_USERNAME"], os.environ["SMTP_PASSWORD"])
        server.send_message(msg)
    return "smtp-submitted"


def sync_contact_to_hubspot(contact: dict[str, Any], reply: dict[str, Any] | None = None) -> dict[str, Any]:
    token = os.getenv("HUBSPOT_PRIVATE_APP_TOKEN", "").strip()
    if not token:
        raise RuntimeError("HUBSPOT_PRIVATE_APP_TOKEN is not configured")
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    email = str(contact.get("email", "")).strip()
    if not email:
        raise ValueError("Contact email is required for HubSpot sync")
    search = requests.post(
        "https://api.hubapi.com/crm/v3/objects/contacts/search",
        headers=headers,
        json={"filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": email}]}], "properties": ["email"], "limit": 1},
        timeout=30,
    )
    search.raise_for_status()
    props = {"email": email}
    name_parts = str(contact.get("contact_name", "")).split(" ", 1)
    if name_parts and name_parts[0]:
        props["firstname"] = name_parts[0]
    if len(name_parts) > 1:
        props["lastname"] = name_parts[1]
    if contact.get("title"):
        props["jobtitle"] = str(contact["title"])
    if reply:
        # Uses standard HubSpot notes only via a contact property that is not assumed to exist.
        props["hs_lead_status"] = "IN_PROGRESS" if reply.get("intent") in {"positive", "meeting_request", "referral"} else "NEW"
    result = search.json().get("results", [])
    if result:
        object_id = result[0]["id"]
        response = requests.patch(f"https://api.hubapi.com/crm/v3/objects/contacts/{object_id}", headers=headers, json={"properties": props}, timeout=30)
        action = "updated"
    else:
        response = requests.post("https://api.hubapi.com/crm/v3/objects/contacts", headers=headers, json={"properties": props}, timeout=30)
        action = "created"
    response.raise_for_status()
    return {"action": action, "id": response.json().get("id"), "email": email}
