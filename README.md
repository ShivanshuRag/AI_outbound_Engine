# AI-Powered Outbound Engine (MVP)

A local portfolio project for account-first B2B prospecting. It demonstrates the full outbound workflow while keeping human review and compliance controls in the critical path.

> **Important:** `data/sample_companies.csv` and `data/sample_contacts.csv` contain fictional DEMO records and `.example` domains. They are only for testing the app. Replace them with accounts, contacts, and evidence that you have permission to use. No message is sent by importing data or generating a draft.

## What is included

| Workflow stage | MVP feature | Implementation |
|---|---|---|
| Company database | CSV import, manual entry, SQLite storage | Streamlit + SQLite |
| ICP & account scoring | Explainable 0–100 rules and A/B/C/D tiers | Python |
| Trigger detection | Hiring-signal fields, source URL and date | CSV/manual entry; no scraping assumed |
| Contact enrichment | Contact import and decision-maker mapping | Clay export → CSV import/manual entry |
| Email verification | Optional ZeroBounce validation adapter | ZeroBounce API |
| AI research | Structured research JSON; evidence vs. hypotheses | Gemini API or transparent fallback |
| AI messaging | Short, problem-led email draft | Gemini API or safe template |
| Human approval | Draft must be approved separately | Streamlit review queue |
| Sending | Explicit per-message send action with gates | SMTP; disabled by default |
| Reply classification | Intent + sentiment + unsubscribe detection | Python rules |
| CRM | Optional contact create/update | HubSpot Private App API |
| Analytics | Funnel, ICP tiers, reply-intent chart, activity | Streamlit |
| Reply automation | Gmail Trigger → webhook workflow | n8n + FastAPI |

## Architecture

```text
Company CSV / Manual input
          |
          v
  SQLite company database
          |
          v
  Python ICP scoring  <--- Hiring signal + source/date
          |
          v
  Contacts CSV / decision-maker mapping
          |
          v
  Email verification (optional ZeroBounce)
          |
          v
  Research JSON (Gemini; fallback without key)
          |
          v
  Personalized draft (Gemini; fallback without key)
          |
          v
  Human approval queue
          |
          +----> Suppression + verification + approval gates
          |                    |
          |                    v
          |              Explicit SMTP send
          |                    |
          v                    v
     Reply intake <------- Gmail / n8n
          |
          v
  Rule-based reply classification
          |
          +----> Unsubscribe -> suppression list
          |
          +----> HubSpot contact sync (optional)
          |
          v
      Dashboard / CSV exports
```

## Run locally (macOS)

Open Terminal in this folder.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
streamlit run app.py
```

Streamlit opens the dashboard in your browser. The initial database is created automatically at `data/outbound.db`.

### Start the reply webhook API

In a second Terminal tab, activate the same virtual environment and run:

```bash
uvicorn api:app --reload --port 8000
```

Health check: `http://localhost:8000/health`

Webhook endpoint: `POST http://localhost:8000/webhook/reply`

Example test:

```bash
curl -X POST http://localhost:8000/webhook/reply \
  -H 'Content-Type: application/json' \
  -H 'x-webhook-secret: change-this-to-a-long-random-secret' \
  -d '{"email":"alex.morgan@example.com","subject":"Re: Hello","body":"Please unsubscribe me.","message_id":"demo-001"}'
```

Set the same `WEBHOOK_SECRET` in `.env`. The webhook fails closed (503) until a non-empty secret is configured, and rejects incorrect headers (401).

## First end-to-end demo (10 accounts)

1. Open **Companies & ICP** and upload `data/sample_companies.csv`.
2. Open **Contacts** and upload `data/sample_contacts.csv`.
3. Inspect ICP tiers and the scoring explanation. Update hiring signals only when you have a source and a date checked.
4. Open **Research & Drafts**, select an account and contact, then generate the research JSON and email draft.
5. Open **Approval & Sending**, review the content, and approve it. Draft generation never sends.
6. In safe mode, use **Simulate send**. No email leaves the app.
7. Open **Replies & CRM**, paste a test reply such as “Let's schedule 15 minutes next week.” The app classifies it.
8. Paste “Please unsubscribe me” and verify the sender is added to **Compliance** suppression list.

## Optional integrations

### Gemini (AI research and writing)

Add to `.env`:

```env
GEMINI_API_KEY=your_key
GEMINI_MODEL=gemini-3.8-flash
```

Create a Gemini API key in [Google AI Studio](https://aistudio.google.com/app/apikey), then add it to `.env`. Without a key, the app uses a basic transparent template. The model is instructed not to invent evidence; it can only use fields and research notes supplied to the app. Verify every factual claim and source before approval.

### Clay (account and contact enrichment)

Use Clay for provider-based company/contact enrichment and export the final table as CSV. Map company exports to the **Companies** import (`company_name`, `domain`, `industry`, `employee_count`, `country`, `funding_stage`, `hiring_signal`, `hiring_roles`, `signal_source_url`, `signal_detected_at`, `research_notes`). Map people exports to the **Contacts** import (`email`, `domain`, `contact_name`, `title`, `linkedin_url`, `verification_status`, `role_relevance`). Import companies before contacts. Keep provider/source attribution and last-checked dates in your Clay table so the account evidence remains auditable. This MVP does not call Clay's API directly; CSV import is the integration boundary.

### ZeroBounce (email verification)

```env
ZEROBOUNCE_API_KEY=your_key
```

In **Contacts**, select a contact and click **Verify selected email**. Unknown, risky, and invalid addresses cannot pass the live-send gate. The sample `.example` addresses are fictional and should not be sent.

### HubSpot

Create a HubSpot Private App with the required CRM contacts read/write scopes, then set:

```env
HUBSPOT_PRIVATE_APP_TOKEN=your_private_app_token
```

In **Replies & CRM**, select a matched reply and choose **Sync contact to HubSpot**. The MVP upserts the contact by email and sets basic contact properties plus a standard lead status. A full production CRM integration should also create engagement records and map custom properties after they are defined in the portal.

### Gmail + n8n reply intake

1. Run the FastAPI webhook (`uvicorn api:app --reload --port 8000`).
2. In n8n, import `n8n/reply_to_engine.json`. Set `OUTBOUND_WEBHOOK_SECRET` in n8n's environment to the same value as `WEBHOOK_SECRET` (or set the header securely in the HTTP Request node).
3. Connect your Gmail OAuth credential to the Gmail Trigger node.
4. Configure the HTTP Request node to send the sender email, subject, plain-text body and message ID to `/webhook/reply`.
5. Ensure the header `x-webhook-secret` matches `WEBHOOK_SECRET` in `.env`. Configure the same value in n8n's environment as `OUTBOUND_WEBHOOK_SECRET`, or enter it using n8n's credential/secret management.
6. Inspect a test Gmail event and adjust the `from`, `textPlain`, or `text` field expressions to match the actual output of your Gmail Trigger node before activating the workflow.

For a cloud-hosted n8n instance, `host.docker.internal` will not point to your Mac. Deploy the API to a secure HTTPS endpoint and use that URL. Do not expose the local API publicly without authentication and TLS.

## Live email sending: deliberately opt-in

The app starts with `ENABLE_LIVE_EMAIL=false`. To use SMTP, complete all checks below first:

- Configure SMTP settings and sender identity in `.env`.
- Set `ENABLE_LIVE_EMAIL=true` only after testing in a controlled environment.
- Verify each recipient with your verification provider; status must be `valid`.
- Keep the recipient off the suppression list.
- Review and approve each individual email in the app.
- Confirm the lawful basis/consent requirements for the sender and recipient jurisdictions.
- Configure SPF, DKIM and DMARC for the sending domain; use conservative provider-approved volume limits; monitor bounces and spam complaints.
- Include and honor a working opt-out process. Here, replying `unsubscribe` automatically suppresses the sender; manual suppression is also available.

The system does **not** implement bulk blasting, automated follow-up sequences, web scraping, or automatic sending. Add those only with appropriate compliance, quality, deliverability and human-control safeguards.

## CSV formats

### Companies

Required: `company_name`, `domain`

Optional: `website_url`, `industry`, `employee_count`, `country`, `funding_stage`, `hiring_signal`, `hiring_roles`, `signal_source_url`, `signal_detected_at`, `research_notes`.

### Contacts

Required: `email`, `domain`, `contact_name`

Optional: `title`, `linkedin_url`, `verification_status`, `role_relevance`.

## ICP scoring model

| Criterion | Points |
|---|---:|
| Target industry | 25 |
| Employee count in configured range (20–1,000 by default) | 25 |
| Target geography | 15 |
| Active hiring signal | 20 |
| Funding stage recorded (excluding unknown/bootstrapped) | 10 |
| Company domain present | 5 |

Tiers: A ≥75, B ≥50, C ≥25, D <25. These are starter assumptions, not universal truths. Edit `engine/scoring.py` to match the product's actual ICP. Missing information receives zero points instead of being guessed.

## Run tests

```bash
pytest -q
```

## Known MVP limitations

- Hiring signals are imported or entered by a human. There is no live jobs-board crawler or signal vendor connection.
- Contact discovery is imported/manual; this build does not scrape LinkedIn or discover personal email addresses.
- Research uses supplied fields/notes; it does not browse the web to verify company facts.
- Reply classification is rule-based; edge cases require human review.
- The basic HubSpot sync updates contacts; it does not create a full activity timeline or custom object model.
- Gmail reply field mappings may need adjustment to the exact n8n Gmail Trigger payload.
- SMTP sending is intentionally minimal; production sending should use a dedicated provider, rate limits, bounce handling, idempotency and robust unsubscribe handling.

## Suggested next build milestones

1. Add a real signal provider (or a controlled public-source collector) with source URL, detected date and signal expiry.
2. Add a contact enrichment waterfall behind provider adapters and cost tracking.
3. Add a queue/worker, idempotent sends, rate limits, bounce events and retries.
4. Add HubSpot engagement creation and lifecycle-stage mapping.
5. Add tests for authorization, suppression, duplicate events and send gating before any campaign scale-up.
# AI_outbound_Engine
