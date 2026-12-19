from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

DB_PATH = Path(os.getenv("DATABASE_PATH", "data/outbound.db"))

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_name TEXT NOT NULL,
    domain TEXT NOT NULL UNIQUE,
    website_url TEXT DEFAULT '',
    industry TEXT DEFAULT '',
    employee_count INTEGER,
    country TEXT DEFAULT '',
    funding_stage TEXT DEFAULT '',
    hiring_signal INTEGER DEFAULT 0,
    hiring_roles TEXT DEFAULT '',
    signal_source_url TEXT DEFAULT '',
    signal_detected_at TEXT DEFAULT '',
    research_notes TEXT DEFAULT '',
    icp_score INTEGER DEFAULT 0,
    icp_tier TEXT DEFAULT 'Unscored',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL,
    contact_name TEXT NOT NULL,
    title TEXT DEFAULT '',
    email TEXT NOT NULL UNIQUE,
    linkedin_url TEXT DEFAULT '',
    verification_status TEXT DEFAULT 'unknown',
    role_relevance TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(company_id) REFERENCES companies(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL,
    contact_id INTEGER NOT NULL,
    research_json TEXT DEFAULT '{}',
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    approved_by TEXT DEFAULT '',
    approved_at TEXT DEFAULT '',
    sent_at TEXT DEFAULT '',
    provider_message_id TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(company_id) REFERENCES companies(id),
    FOREIGN KEY(contact_id) REFERENCES contacts(id)
);
CREATE TABLE IF NOT EXISTS replies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL,
    contact_id INTEGER,
    company_id INTEGER,
    subject TEXT DEFAULT '',
    body TEXT NOT NULL,
    intent TEXT DEFAULT 'unknown',
    sentiment TEXT DEFAULT 'neutral',
    summary TEXT DEFAULT '',
    external_message_id TEXT DEFAULT '',
    received_at TEXT DEFAULT CURRENT_TIMESTAMP,
    processed_at TEXT DEFAULT '',
    FOREIGN KEY(contact_id) REFERENCES contacts(id),
    FOREIGN KEY(company_id) REFERENCES companies(id)
);
CREATE TABLE IF NOT EXISTS suppressions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    reason TEXT NOT NULL DEFAULT 'unsubscribe',
    source TEXT DEFAULT 'manual',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id INTEGER,
    detail TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_contacts_company ON contacts(company_id);
CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(status);
CREATE INDEX IF NOT EXISTS idx_replies_intent ON replies(intent);
"""


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_db() as conn:
        conn.executescript(SCHEMA)


def log_activity(event_type: str, entity_type: str, entity_id: int | None, detail: str = "") -> None:
    with get_db() as conn:
        conn.execute(
            "INSERT INTO activity(event_type, entity_type, entity_id, detail) VALUES (?, ?, ?, ?)",
            (event_type, entity_type, entity_id, detail),
        )
