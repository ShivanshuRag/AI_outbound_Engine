from __future__ import annotations

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
from email.utils import parseaddr
import re
from dotenv import load_dotenv
import os

from engine.db import init_db
from engine.workflow import store_reply

load_dotenv()
init_db()
app = FastAPI(title="AI Outbound Engine Webhooks", version="1.0.0")


class ReplyPayload(BaseModel):
    email: str
    subject: str = ""
    body: str
    message_id: str = ""


@app.get("/health")
def health():
    return {"ok": True, "service": "ai-outbound-engine-webhooks"}


@app.post("/webhook/reply")
def receive_reply(payload: ReplyPayload, x_webhook_secret: str | None = Header(default=None)):
    expected = os.getenv("WEBHOOK_SECRET", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="Set WEBHOOK_SECRET before enabling inbound webhooks")
    if x_webhook_secret != expected:
        raise HTTPException(status_code=401, detail="Invalid webhook secret")
    if not payload.body.strip():
        raise HTTPException(status_code=422, detail="Reply body is required")
    _, parsed_email = parseaddr(payload.email)
    parsed_email = parsed_email or payload.email.strip()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", parsed_email):
        raise HTTPException(status_code=422, detail="Sender must contain a valid email address")
    return store_reply(parsed_email, payload.subject, payload.body, payload.message_id)
