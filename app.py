from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from engine.db import get_db, init_db, log_activity
from engine.integrations import send_email, sync_contact_to_hubspot, verify_email
from engine.messaging import generate_email
from engine.research import build_research
from engine.scoring import score_company
from engine.workflow import add_suppression, is_suppressed, store_reply

load_dotenv()
init_db()

st.set_page_config(page_title="AI-Powered Outbound Engine", page_icon="🎯", layout="wide")

st.title("🎯 AI-Powered Outbound Engine")
st.caption("Account-first prospecting · ICP scoring · signal tracking · researched drafts · human approval · reply intelligence")


def qdf(query: str, params: tuple = ()) -> pd.DataFrame:
    with get_db() as conn:
        return pd.read_sql_query(query, conn, params=params)


def get_company(company_id: int) -> dict:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM companies WHERE id=?", (company_id,)).fetchone()
    return dict(row) if row else {}


def get_contact(contact_id: int) -> dict:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM contacts WHERE id=?", (contact_id,)).fetchone()
    return dict(row) if row else {}


def clean_str(value) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip()


def import_companies(df: pd.DataFrame) -> tuple[int, list[str]]:
    df = df.copy()
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    if "company_name" not in df.columns or "domain" not in df.columns:
        raise ValueError("CSV must include company_name and domain columns.")
    imported, errors = 0, []
    for idx, row in df.iterrows():
        name, domain = clean_str(row.get("company_name")), clean_str(row.get("domain")).lower().replace("https://", "").replace("http://", "").strip("/")
        if not name or not domain:
            errors.append(f"Row {idx + 2}: missing company_name or domain")
            continue
        raw_hiring = row.get("hiring_signal", "0")
        hiring_text = clean_str(raw_hiring).lower()
        hiring_numeric = pd.to_numeric(raw_hiring, errors="coerce")
        hiring_active = hiring_text in {"1", "true", "yes", "y"} or (not pd.isna(hiring_numeric) and hiring_numeric > 0)
        record = {
            "company_name": name,
            "domain": domain,
            "website_url": clean_str(row.get("website_url")) or (f"https://{domain}" if "." in domain else ""),
            "industry": clean_str(row.get("industry")),
            "employee_count": pd.to_numeric(row.get("employee_count"), errors="coerce"),
            "country": clean_str(row.get("country")),
            "funding_stage": clean_str(row.get("funding_stage")),
            "hiring_signal": int(hiring_active),
            "hiring_roles": clean_str(row.get("hiring_roles")),
            "signal_source_url": clean_str(row.get("signal_source_url")),
            "signal_detected_at": clean_str(row.get("signal_detected_at")),
            "research_notes": clean_str(row.get("research_notes")),
        }
        if pd.isna(record["employee_count"]):
            record["employee_count"] = None
        else:
            record["employee_count"] = int(record["employee_count"])
        score, tier, _ = score_company(record)
        record.update(icp_score=score, icp_tier=tier)
        with get_db() as conn:
            conn.execute(
                """INSERT INTO companies(company_name, domain, website_url, industry, employee_count, country, funding_stage,
                   hiring_signal, hiring_roles, signal_source_url, signal_detected_at, research_notes, icp_score, icp_tier)
                   VALUES(:company_name, :domain, :website_url, :industry, :employee_count, :country, :funding_stage,
                   :hiring_signal, :hiring_roles, :signal_source_url, :signal_detected_at, :research_notes, :icp_score, :icp_tier)
                   ON CONFLICT(domain) DO UPDATE SET company_name=excluded.company_name, website_url=excluded.website_url,
                   industry=excluded.industry, employee_count=excluded.employee_count, country=excluded.country,
                   funding_stage=excluded.funding_stage, hiring_signal=excluded.hiring_signal, hiring_roles=excluded.hiring_roles,
                   signal_source_url=excluded.signal_source_url, signal_detected_at=excluded.signal_detected_at,
                   research_notes=excluded.research_notes, icp_score=excluded.icp_score, icp_tier=excluded.icp_tier,
                   updated_at=CURRENT_TIMESTAMP""",
                record,
            )
        imported += 1
    return imported, errors


def import_contacts(df: pd.DataFrame) -> tuple[int, list[str]]:
    df = df.copy()
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    required = {"email", "domain", "contact_name"}
    if not required.issubset(df.columns):
        raise ValueError("Contacts CSV must include email, domain, contact_name columns.")
    imported, errors = 0, []
    for idx, row in df.iterrows():
        email = clean_str(row.get("email")).lower()
        domain = clean_str(row.get("domain")).lower().replace("https://", "").replace("http://", "").strip("/")
        name = clean_str(row.get("contact_name"))
        with get_db() as conn:
            company = conn.execute("SELECT id FROM companies WHERE lower(domain)=lower(?)", (domain,)).fetchone()
            if not company:
                errors.append(f"Row {idx + 2}: company domain '{domain}' not found; import companies first")
                continue
            if not email or "@" not in email or not name:
                errors.append(f"Row {idx + 2}: invalid or missing email/contact_name")
                continue
            conn.execute(
                """INSERT INTO contacts(company_id, contact_name, title, email, linkedin_url, verification_status, role_relevance)
                   VALUES(?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(email) DO UPDATE SET company_id=excluded.company_id, contact_name=excluded.contact_name,
                   title=excluded.title, linkedin_url=excluded.linkedin_url, role_relevance=excluded.role_relevance""",
                (company["id"], name, clean_str(row.get("title")), email, clean_str(row.get("linkedin_url")),
                 clean_str(row.get("verification_status")) or "unknown", clean_str(row.get("role_relevance"))),
            )
        imported += 1
    return imported, errors


with st.sidebar:
    st.subheader("Workspace")
    page = st.radio("Go to", ["Overview", "Companies & ICP", "Contacts", "Research & Drafts", "Approval & Sending", "Replies & CRM", "Compliance"], label_visibility="collapsed")
    st.divider()
    live_mode = os.getenv("ENABLE_LIVE_EMAIL", "false").lower() == "true"
    st.markdown("**Sending mode**")
    st.success("LIVE sending enabled") if live_mode else st.warning("Safe mode · live sending disabled")
    st.caption("Configure integrations in `.env`. The app never sends automatically during draft creation.")


if page == "Overview":
    companies = qdf("SELECT * FROM companies")
    contacts = qdf("SELECT * FROM contacts")
    drafts = qdf("SELECT * FROM drafts")
    replies = qdf("SELECT * FROM replies")
    suppressed = qdf("SELECT * FROM suppressions")
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Accounts", len(companies))
    c2.metric("Contacts", len(contacts))
    c3.metric("Drafts", len(drafts))
    c4.metric("Replies", len(replies))
    c5.metric("Suppressed", len(suppressed))
    st.subheader("Outbound funnel")
    funnel = pd.DataFrame({"Stage": ["Accounts", "Contacts", "Drafts", "Approved", "Sent", "Replies"], "Count": [
        len(companies), len(contacts), len(drafts), int((drafts.status == "approved").sum()) if not drafts.empty else 0,
        int((drafts.status == "sent").sum()) if not drafts.empty else 0, len(replies)
    ]})
    st.bar_chart(funnel.set_index("Stage"))
    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown("**ICP distribution**")
        if not companies.empty:
            st.bar_chart(companies.groupby("icp_tier").size())
        else:
            st.info("Import your first 10 target accounts to begin.")
    with col_b:
        st.markdown("**Reply intent**")
        if not replies.empty:
            st.bar_chart(replies.groupby("intent").size())
        else:
            st.info("Replies will appear here after you paste one or connect n8n.")
    st.subheader("Recent activity")
    activity = qdf("SELECT * FROM activity ORDER BY id DESC LIMIT 12")
    st.dataframe(activity, use_container_width=True, hide_index=True)


elif page == "Companies & ICP":
    st.subheader("1 · Import target companies")
    st.write("Start with 10 accounts. Required CSV columns: `company_name`, `domain`. Other fields are optional.")
    uploaded = st.file_uploader("Upload companies CSV", type=["csv"], key="companies_csv")
    if uploaded and st.button("Import / update companies", type="primary"):
        try:
            count, errors = import_companies(pd.read_csv(uploaded))
            st.success(f"Imported or updated {count} companies.")
            for err in errors[:10]: st.warning(err)
        except Exception as exc:
            st.error(str(exc))
    with st.expander("Add one company manually"):
        with st.form("company_form"):
            a, b = st.columns(2)
            company_name = a.text_input("Company name")
            domain = b.text_input("Domain (example.com)")
            industry = a.text_input("Industry", "SaaS")
            employees = b.number_input("Employee count", min_value=0, value=100, step=10)
            country = a.text_input("Country", "United States")
            funding = b.selectbox("Funding stage", ["Unknown", "Bootstrapped", "Seed", "Series A", "Series B", "Series C", "Public", "PE-backed"])
            hiring = a.checkbox("Hiring signal detected")
            hiring_roles = b.text_input("Hiring roles / signal")
            signal_url = st.text_input("Signal source URL")
            notes = st.text_area("Research notes / evidence (paste verified source details)")
            submit_company = st.form_submit_button("Save company")
        if submit_company:
            if not company_name.strip() or not domain.strip():
                st.error("Company name and domain are required.")
            else:
                rec = {"company_name": company_name.strip(), "domain": domain.strip().lower(), "industry": industry,
                       "employee_count": int(employees) or None, "country": country, "funding_stage": funding,
                       "hiring_signal": int(hiring), "hiring_roles": hiring_roles, "signal_source_url": signal_url,
                       "research_notes": notes, "website_url": f"https://{domain.strip().lower()}"}
                score, tier, _ = score_company(rec)
                with get_db() as conn:
                    conn.execute("""INSERT INTO companies(company_name,domain,website_url,industry,employee_count,country,funding_stage,
                    hiring_signal,hiring_roles,signal_source_url,research_notes,icp_score,icp_tier)
                    VALUES(:company_name,:domain,:website_url,:industry,:employee_count,:country,:funding_stage,:hiring_signal,
                    :hiring_roles,:signal_source_url,:research_notes,:icp_score,:icp_tier)
                    ON CONFLICT(domain) DO UPDATE SET company_name=excluded.company_name, industry=excluded.industry,
                    employee_count=excluded.employee_count, country=excluded.country, funding_stage=excluded.funding_stage,
                    hiring_signal=excluded.hiring_signal, hiring_roles=excluded.hiring_roles, signal_source_url=excluded.signal_source_url,
                    research_notes=excluded.research_notes, icp_score=excluded.icp_score, icp_tier=excluded.icp_tier""",
                    {**rec, "icp_score": score, "icp_tier": tier})
                st.success(f"Saved {company_name} · ICP {score}/100 · Tier {tier}")
    st.subheader("2 · Score and inspect accounts")
    companies = qdf("SELECT * FROM companies ORDER BY icp_score DESC, company_name")
    if not companies.empty:
        if st.button("Recalculate all ICP scores"):
            for _, r in companies.iterrows():
                score, tier, _ = score_company(r.to_dict())
                with get_db() as conn:
                    conn.execute("UPDATE companies SET icp_score=?, icp_tier=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (score, tier, int(r.id)))
            st.rerun()
        st.dataframe(companies[["company_name", "domain", "industry", "employee_count", "country", "hiring_signal", "hiring_roles", "icp_score", "icp_tier"]], use_container_width=True, hide_index=True)
        selected_id = st.selectbox("See scoring explanation", companies.id.tolist(), format_func=lambda x: f"{companies.loc[companies.id == x, 'company_name'].iloc[0]} (ID {x})")
        selected = get_company(int(selected_id))
        _, _, reasons = score_company(selected)
        st.write(f"**{selected['company_name']} — {selected['icp_score']}/100 · Tier {selected['icp_tier']}**")
        for reason in reasons: st.write(f"• {reason}")
        st.download_button("Download scored companies CSV", companies.to_csv(index=False).encode("utf-8"), "scored_companies.csv", "text/csv")
    else:
        st.info("No companies yet. Upload the sample CSV from `data/sample_companies.csv` to test the workflow.")
    st.subheader("3 · Hiring signal update")
    if not companies.empty:
        with st.form("signal_form"):
            signal_company_id = st.selectbox("Company", companies.id.tolist(), format_func=lambda x: companies.loc[companies.id == x, "company_name"].iloc[0])
            signal_active = st.checkbox("Signal is active")
            roles = st.text_input("Roles / hiring evidence")
            source_url = st.text_input("Public source URL")
            freshness = st.text_input("Date checked (YYYY-MM-DD)")
            update_signal = st.form_submit_button("Save signal & rescore")
        if update_signal:
            rec = get_company(int(signal_company_id))
            rec.update(hiring_signal=int(signal_active), hiring_roles=roles, signal_source_url=source_url, signal_detected_at=freshness)
            score, tier, _ = score_company(rec)
            with get_db() as conn:
                conn.execute("UPDATE companies SET hiring_signal=?, hiring_roles=?, signal_source_url=?, signal_detected_at=?, icp_score=?, icp_tier=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                             (int(signal_active), roles, source_url, freshness, score, tier, int(signal_company_id)))
            st.success(f"Signal updated. New score: {score} · Tier {tier}")


elif page == "Contacts":
    st.subheader("Import decision-makers")
    st.write("Required CSV columns: `email`, `domain`, `contact_name`. Import companies first.")
    uploaded = st.file_uploader("Upload contacts CSV", type=["csv"], key="contacts_csv")
    if uploaded and st.button("Import / update contacts", type="primary"):
        try:
            count, errors = import_contacts(pd.read_csv(uploaded))
            st.success(f"Imported or updated {count} contacts.")
            for err in errors[:10]: st.warning(err)
        except Exception as exc:
            st.error(str(exc))
    companies = qdf("SELECT id, company_name, domain FROM companies ORDER BY company_name")
    if not companies.empty:
        with st.expander("Add a contact manually"):
            with st.form("contact_form"):
                company_id = st.selectbox("Company", companies.id.tolist(), format_func=lambda x: companies.loc[companies.id == x, "company_name"].iloc[0])
                name = st.text_input("Full name")
                title = st.text_input("Job title")
                email = st.text_input("Work email")
                linkedin = st.text_input("LinkedIn URL")
                relevance = st.text_input("Why this role is relevant")
                add_contact = st.form_submit_button("Save contact")
            if add_contact:
                if not name.strip() or "@" not in email:
                    st.error("Enter a name and a valid-looking email address.")
                else:
                    with get_db() as conn:
                        conn.execute("INSERT INTO contacts(company_id,contact_name,title,email,linkedin_url,role_relevance) VALUES(?,?,?,?,?,?) ON CONFLICT(email) DO UPDATE SET company_id=excluded.company_id,contact_name=excluded.contact_name,title=excluded.title,linkedin_url=excluded.linkedin_url,role_relevance=excluded.role_relevance",
                                     (int(company_id), name.strip(), title, email.strip().lower(), linkedin, relevance))
                    st.success("Contact saved.")
    contacts = qdf("SELECT contacts.*, companies.company_name, companies.domain FROM contacts JOIN companies ON companies.id=contacts.company_id ORDER BY companies.company_name")
    st.subheader("Contact list & verification")
    if not contacts.empty:
        st.dataframe(contacts[["company_name", "contact_name", "title", "email", "verification_status", "linkedin_url"]], use_container_width=True, hide_index=True)
        contact_id = st.selectbox("Choose contact to verify", contacts.id.tolist(), format_func=lambda x: f"{contacts.loc[contacts.id == x, 'contact_name'].iloc[0]} · {contacts.loc[contacts.id == x, 'email'].iloc[0]}")
        if st.button("Verify selected email"):
            contact = get_contact(int(contact_id))
            try:
                status, detail = verify_email(contact["email"])
                with get_db() as conn:
                    conn.execute("UPDATE contacts SET verification_status=? WHERE id=?", (status, int(contact_id)))
                st.success(f"Verification: {status} · {detail}")
            except Exception as exc:
                st.error(f"Verification provider error: {exc}")
        st.caption("Only contacts marked valid by the verifier can pass the live-send safety check. Unknown, risky and invalid are blocked.")
        st.download_button("Download contacts CSV", contacts.to_csv(index=False).encode("utf-8"), "contacts.csv", "text/csv")
    else:
        st.info("No contacts yet. Add a decision-maker whose role is relevant to your offer.")


elif page == "Research & Drafts":
    st.subheader("Generate account research and a personalized draft")
    companies = qdf("SELECT id, company_name, domain, icp_score, icp_tier FROM companies ORDER BY icp_score DESC")
    if companies.empty:
        st.info("Import target companies first.")
    else:
        company_id = st.selectbox("Target account", companies.id.tolist(), format_func=lambda x: f"{companies.loc[companies.id == x, 'company_name'].iloc[0]} · ICP {companies.loc[companies.id == x, 'icp_score'].iloc[0]}/100")
        contacts = qdf("SELECT id, contact_name, title, email, verification_status FROM contacts WHERE company_id=? ORDER BY contact_name", (int(company_id),))
        if contacts.empty:
            st.warning("Add at least one contact to this company first.")
        else:
            contact_id = st.selectbox("Decision-maker", contacts.id.tolist(), format_func=lambda x: f"{contacts.loc[contacts.id == x, 'contact_name'].iloc[0]} · {contacts.loc[contacts.id == x, 'title'].iloc[0]} · {contacts.loc[contacts.id == x, 'email'].iloc[0]}")
            company = get_company(int(company_id))
            contact = get_contact(int(contact_id))
            if st.button("Generate research JSON + email draft", type="primary"):
                try:
                    research = build_research(company, contact)
                    email_draft = generate_email(company, contact, research)
                    with get_db() as conn:
                        cursor = conn.execute("INSERT INTO drafts(company_id,contact_id,research_json,subject,body,status) VALUES(?,?,?,?,?,'draft')",
                                              (int(company_id), int(contact_id), json.dumps(research, ensure_ascii=False), email_draft["subject"], email_draft["body"]))
                        draft_id = cursor.lastrowid
                    log_activity("draft_created", "draft", int(draft_id), f"{company['company_name']} -> {contact['email']}")
                    st.session_state["latest_research"] = research
                    st.session_state["latest_draft"] = email_draft
                    st.session_state["latest_draft_id"] = int(draft_id)
                    st.success(f"Draft #{draft_id} created. It is NOT sent.")
                except Exception as exc:
                    st.error(f"Could not generate draft: {exc}")
            if "latest_research" in st.session_state:
                with st.expander("Latest research JSON", expanded=True):
                    st.json(st.session_state["latest_research"])
                with st.expander("Latest email draft", expanded=True):
                    st.write(f"**Subject:** {st.session_state['latest_draft']['subject']}")
                    st.text(st.session_state["latest_draft"]["body"])
                    st.caption(f"Draft ID: {st.session_state['latest_draft_id']} · Status: draft")
    st.subheader("Saved drafts")
    drafts = qdf("SELECT drafts.*, companies.company_name, contacts.contact_name, contacts.email FROM drafts JOIN companies ON companies.id=drafts.company_id JOIN contacts ON contacts.id=drafts.contact_id ORDER BY drafts.id DESC")
    if not drafts.empty:
        st.dataframe(drafts[["id", "company_name", "contact_name", "email", "subject", "status", "created_at"]], use_container_width=True, hide_index=True)
        chosen = st.selectbox("Inspect saved draft", drafts.id.tolist(), format_func=lambda x: f"#{x} · {drafts.loc[drafts.id == x, 'company_name'].iloc[0]} · {drafts.loc[drafts.id == x, 'status'].iloc[0]}")
        with get_db() as conn:
            row = conn.execute("SELECT * FROM drafts WHERE id=?", (int(chosen),)).fetchone()
        if row:
            st.write(f"**Subject:** {row['subject']}")
            st.text_area("Body", row["body"], height=220, key=f"draft_view_{chosen}", disabled=True)
            try: st.json(json.loads(row["research_json"]))
            except json.JSONDecodeError: st.code(row["research_json"])


elif page == "Approval & Sending":
    st.subheader("Human approval queue")
    drafts = qdf("SELECT drafts.*, companies.company_name, contacts.contact_name, contacts.email, contacts.verification_status FROM drafts JOIN companies ON companies.id=drafts.company_id JOIN contacts ON contacts.id=drafts.contact_id WHERE drafts.status IN ('draft','pending','approved') ORDER BY drafts.id DESC")
    if drafts.empty:
        st.info("No drafts waiting for review.")
    else:
        st.dataframe(drafts[["id", "company_name", "contact_name", "email", "verification_status", "subject", "status"]], use_container_width=True, hide_index=True)
        draft_id = st.selectbox("Choose draft", drafts.id.tolist(), format_func=lambda x: f"#{x} · {drafts.loc[drafts.id == x, 'company_name'].iloc[0]} · {drafts.loc[drafts.id == x, 'status'].iloc[0]}")
        with get_db() as conn:
            draft = conn.execute("SELECT drafts.*, contacts.email, contacts.verification_status, contacts.contact_name, companies.company_name FROM drafts JOIN contacts ON contacts.id=drafts.contact_id JOIN companies ON companies.id=drafts.company_id WHERE drafts.id=?", (int(draft_id),)).fetchone()
        st.markdown(f"**To:** {draft['contact_name']} ({draft['email']})  \n**Company:** {draft['company_name']}  \n**Status:** `{draft['status']}`  \n**Email verification:** `{draft['verification_status']}`")
        st.caption("Review and edit the email before approval. Save any changes first; approval and sending use the saved version.")
        edited_subject = st.text_input("Subject", value=draft["subject"], key=f"approval_subject_{draft_id}")
        edited_body = st.text_area("Email body", value=draft["body"], height=230, key=f"approval_body_{draft_id}")
        if st.button("Save message edits", key=f"save_edits_{draft_id}"):
            if not edited_subject.strip() or not edited_body.strip():
                st.error("Subject and body cannot be empty.")
            else:
                with get_db() as conn:
                    conn.execute("UPDATE drafts SET subject=?, body=? WHERE id=? AND status!='sent'", (edited_subject.strip(), edited_body.strip(), int(draft_id)))
                log_activity("draft_edited", "draft", int(draft_id), draft["email"])
                st.success("Edits saved.")
                st.rerun()
        suppressed = is_suppressed(draft["email"])
        if suppressed: st.error("This email is on the suppression list. Approval and sending are blocked.")
        col1, col2, col3 = st.columns(3)
        with col1:
            if st.button("Approve draft", type="primary", disabled=(draft["status"] == "sent" or suppressed)):
                with get_db() as conn:
                    conn.execute("UPDATE drafts SET status='approved', approved_by='human-review', approved_at=CURRENT_TIMESTAMP WHERE id=?", (int(draft_id),))
                log_activity("draft_approved", "draft", int(draft_id), draft["email"])
                st.success("Approved. Sending is still a separate action.")
                st.rerun()
        with col2:
            if st.button("Reject draft", disabled=(draft["status"] == "sent")):
                with get_db() as conn:
                    conn.execute("UPDATE drafts SET status='rejected' WHERE id=?", (int(draft_id),))
                log_activity("draft_rejected", "draft", int(draft_id), draft["email"])
                st.warning("Draft rejected.")
                st.rerun()
        with col3:
            if st.button("Add recipient to suppression", disabled=suppressed):
                add_suppression(draft["email"], "manual_suppression", "approval_screen")
                st.success("Suppressed. Future sending is blocked.")
                st.rerun()
        st.divider()
        st.subheader("Send approved email")
        if draft["status"] != "approved":
            st.warning("Approve this draft first.")
        elif suppressed:
            st.error("Cannot send: recipient is suppressed.")
        elif draft["verification_status"] != "valid":
            st.error("Cannot send: contact email must have verification_status = valid.")
        elif not live_mode:
            st.info("Safe mode is active. A real email will not be sent. Set ENABLE_LIVE_EMAIL=true in .env only after reviewing all controls.")
            if st.button("Simulate send (no email leaves this app)"):
                with get_db() as conn:
                    conn.execute("UPDATE drafts SET status='simulated', sent_at=CURRENT_TIMESTAMP WHERE id=?", (int(draft_id),))
                log_activity("send_simulated", "draft", int(draft_id), draft["email"])
                st.success("Simulation recorded. No email was sent.")
                st.rerun()
        else:
            acknowledge = st.checkbox("I reviewed this recipient, message, lawful basis/consent requirements, suppression status, and sending limits.")
            if st.button("Send this approved email", type="primary", disabled=not acknowledge):
                try:
                    provider_id = send_email(draft["email"], draft["subject"], draft["body"])
                    with get_db() as conn:
                        conn.execute("UPDATE drafts SET status='sent', sent_at=CURRENT_TIMESTAMP, provider_message_id=? WHERE id=?", (provider_id, int(draft_id)))
                    log_activity("email_sent", "draft", int(draft_id), draft["email"])
                    st.success("Email submitted to the configured SMTP server.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Send failed: {exc}")


elif page == "Replies & CRM":
    st.subheader("Reply inbox")
    st.write("Paste a reply here for testing, or connect the n8n Gmail workflow to the webhook endpoint.")
    with st.form("reply_form"):
        reply_email = st.text_input("Sender email")
        reply_subject = st.text_input("Subject")
        reply_body = st.text_area("Reply body", height=140)
        add_reply = st.form_submit_button("Classify and save reply")
    if add_reply:
        if "@" not in reply_email or not reply_body.strip():
            st.error("Enter a sender email and reply body.")
        else:
            result = store_reply(reply_email, reply_subject, reply_body)
            st.success(f"Saved reply #{result['id']} · Intent: {result['intent']} · Sentiment: {result['sentiment']}")
            if result["intent"] == "unsubscribe": st.error("Unsubscribe detected. Sender added to suppression list automatically.")
    replies = qdf("SELECT replies.*, companies.company_name FROM replies LEFT JOIN companies ON companies.id=replies.company_id ORDER BY replies.id DESC")
    if not replies.empty:
        st.dataframe(replies[["id", "email", "company_name", "subject", "intent", "sentiment", "summary", "received_at"]], use_container_width=True, hide_index=True)
        reply_id = st.selectbox("Select reply for CRM sync", replies.id.tolist(), format_func=lambda x: f"#{x} · {replies.loc[replies.id == x, 'email'].iloc[0]} · {replies.loc[replies.id == x, 'intent'].iloc[0]}")
        selected_reply = replies.loc[replies.id == reply_id].iloc[0].to_dict()
        if selected_reply.get("contact_id"):
            contact = get_contact(int(selected_reply["contact_id"]))
            st.write(f"**Reply:** {selected_reply['body']}")
            if st.button("Sync contact to HubSpot"):
                try:
                    result = sync_contact_to_hubspot(contact, selected_reply)
                    st.success(f"HubSpot contact {result['action']}: {result['email']} (ID {result['id']})")
                    log_activity("hubspot_sync", "contact", int(contact["id"]), result["action"])
                except Exception as exc:
                    st.error(f"HubSpot sync failed: {exc}")
        else:
            st.info("No matching contact found for this reply. Add the contact with the same email to enable CRM sync.")
        st.download_button("Export replies CSV", replies.to_csv(index=False).encode("utf-8"), "replies.csv", "text/csv")
    else:
        st.info("No replies received yet.")


elif page == "Compliance":
    st.subheader("Suppression list & compliance guardrails")
    st.warning("This tool does not determine whether a campaign is lawful. You must establish and document an appropriate legal basis, respect local privacy/marketing rules, and honor provider terms before outreach.")
    with st.form("suppress_form"):
        email_to_suppress = st.text_input("Email to suppress")
        reason = st.selectbox("Reason", ["unsubscribe", "manual_suppression", "complaint", "invalid_address", "do_not_contact"])
        add_supp = st.form_submit_button("Add to suppression list")
    if add_supp:
        if "@" not in email_to_suppress:
            st.error("Enter a valid-looking email address.")
        else:
            add_suppression(email_to_suppress, reason, "compliance_page")
            st.success("Email added to suppression list.")
    suppressions = qdf("SELECT * FROM suppressions ORDER BY id DESC")
    st.dataframe(suppressions, use_container_width=True, hide_index=True)
    st.markdown("**Built-in controls**")
    st.write("- Human approval is required before each send.")
    st.write("- Live sending is disabled by default (`ENABLE_LIVE_EMAIL=false`).")
    st.write("- Only verifier status `valid` can pass the send gate.")
    st.write("- Suppressed recipients are blocked at send time.")
    st.write("- An inbound unsubscribe reply is automatically added to suppression.")
    st.write("- Draft generation does not send email.")
    st.write("- No automated scraping or indiscriminate bulk sending is included.")
    st.caption("Before scaling: configure SPF, DKIM and DMARC; use a reputable email provider; enforce conservative rate limits; monitor bounces/complaints; keep source URLs and signal dates; and check applicable Indian and recipient-country requirements.")
