import urllib.parse
from datetime import datetime, date
import streamlit as st
from fpdf import FPDF
from database.models import SessionLocal, ELNEntry, ELNVersionLog, CalendarGoalEvent
from database.models import backup_after_commit
from app.audit_logger import log_activity


def _build_pdf(entry: ELNEntry, logs: list) -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 10, f"BioSync ELN: {entry.experiment_code} - {entry.title}", ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Project: {entry.project_name} | Author: {entry.author_email} | v{entry.version_number}", ln=True)
    pdf.cell(0, 6, f"Linked Sample: {entry.linked_sample_id or 'None'} | Updated: {entry.updated_at}", ln=True)
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "1. Protocol", ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(0, 5, (entry.protocol_text or "None").encode("latin-1", "replace").decode("latin-1"))
    pdf.ln(3)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "2. Lab Notes", ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(0, 5, (entry.content_markdown or "None").encode("latin-1", "replace").decode("latin-1"))
    pdf.ln(3)

    if logs:
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "3. Protocol Revision Audit Log", ln=True)
        pdf.set_font("Helvetica", "", 9)
        for v in logs:
            line = f"v{v.version_number} by {v.edited_by} ({v.timestamp.strftime('%Y-%m-%d %H:%M')}): {v.change_summary}"
            pdf.multi_cell(0, 5, line.encode("latin-1", "replace").decode("latin-1"))

    return bytes(pdf.output())


def render_audit_and_share(current_user: dict, exp_code: str):
    db = SessionLocal()
    entry = db.query(ELNEntry).filter_by(experiment_code=exp_code).first()
    logs = db.query(ELNVersionLog).filter_by(experiment_code=exp_code).order_by(ELNVersionLog.version_number.desc()).all()

    t_hist, t_comm, t_share = st.tabs(["Version History & Diffs", "Comments & Reminders", "Share Link & PDF Export"])

    with t_hist:
        if not logs:
            st.caption("Save the notebook entry first to view version history.")
        else:
            for lg in logs:
                with st.expander(f"v{lg.version_number} — {lg.edited_by} | {lg.timestamp.strftime('%Y-%m-%d %H:%M')} — {lg.change_summary}"):
                    st.code(lg.protocol_snapshot or "", language="markdown")

    with t_comm:
        c1, c2 = st.columns(2)
        with c1:
            st.subheader("Team Comments")
            if entry:
                comments = list(entry.comments_json or [])
                for cm in comments:
                    st.markdown(f"**{cm['author']}** ({cm['time']}): {cm['text']}")
                new_cm = st.text_input("Write a comment", key=f"cm_{exp_code}")
                if st.button("Post Comment") and new_cm.strip():
                    comments.append({"author": current_user["name"], "time": datetime.now().strftime("%Y-%m-%d %H:%M"), "text": new_cm.strip()})
                    entry.comments_json = comments
                    db.commit()
                    backup_after_commit()
                    log_activity(current_user, "CREATE", "ELN_Comment", f"{exp_code}: {new_cm.strip()[:200]}")
                    st.rerun()
        with c2:
            st.subheader("Add Experiment Reminder")
            rem_title = st.text_input("Reminder Task", placeholder="e.g., Load PCR gel", key=f"rt_{exp_code}")
            rem_date = st.date_input("Date", value=date.today(), key=f"rd_{exp_code}")
            rem_time = st.time_input("Time", value=datetime.now().time(), key=f"rtm_{exp_code}")
            if st.button("Schedule Reminder") and rem_title.strip():
                dt_start = datetime.combine(rem_date, rem_time)
                db.add(CalendarGoalEvent(
                    owner_email=current_user["email"],
                    title=f"[{exp_code}] {rem_title.strip()}",
                    event_category="Lab_Run",
                    start_time=dt_start,
                    end_time=dt_start,
                    urgency="Critical"
                ))
                db.commit()
                st.success("Reminder scheduled in Calendar & Escalation Engine!")

    with t_share:
        if not entry:
            st.info("Save the notebook entry first to generate a PDF or messaging share link.")
        else:
            pdf_bytes = _build_pdf(entry, logs)
            st.download_button(
                "Download Notebook PDF",
                data=pdf_bytes,
                file_name=f"{entry.experiment_code}_v{entry.version_number}.pdf",
                mime="application/pdf",
                type="primary"
            )
            vault_loc = entry.gdrive_eln_file_id if entry.gdrive_eln_file_id else "Local F:\\"
            share_text = (
                f"*BioSync ELN Note*\nProject: {entry.project_name}\n"
                f"Entry: {entry.experiment_code} - {entry.title} (v{entry.version_number})\n"
                f"Sample: {entry.linked_sample_id or 'N/A'}\nVault: {vault_loc}"
            )
            s1, s2 = st.columns(2)
            s1.link_button("Share via WhatsApp", f"https://wa.me/?text={urllib.parse.quote(share_text)}")
            s2.link_button("Share via Telegram", f"https://t.me/share/url?url={urllib.parse.quote('https://biosync.lab')}&text={urllib.parse.quote(share_text)}")
            st.text_area("Copy Shareable Message / Link", value=share_text, height=120)

    db.close()