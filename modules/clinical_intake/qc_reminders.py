import streamlit as st
import pandas as pd
from datetime import datetime
from database.models import SessionLocal, ClinicalIntakeRecord
from storage_router.vault_router import MultiAccountVaultRouter
from app.pii_crypto import render_pii


def render_qc_reminders(current_user: dict):
    st.subheader("Deficiency Audit & Associate Reminder Queue")
    db = SessionLocal()
    records = db.query(ClinicalIntakeRecord).order_by(ClinicalIntakeRecord.created_at.desc()).all()

    if not records:
        st.info("No clinical intake records logged yet.")
        db.close()
        return

    rows = []
    for r in records:
        labs = (r.aliquot_grid or {}).get("_baseline_lab_values", {})
        rows.append({
            "Anon ID": r.patient_anon_id,
            "Patient Name": render_pii(r.patient_name, r.patient_anon_id, current_user),
            "Cohort": r.cohort,
            "Isolation Date": labs.get("plasma_isolation_date", "-"),
            "Vol (mL)": r.blood_volume_ml,
            "CEA": labs.get("CEA", {}).get("value") or "-",
            "CA 19-9": labs.get("CA 19-9", {}).get("value") or "-",
            "Collected By": r.collected_by,
            "Associate Email": r.logged_by_email,
            "QC Status": r.qc_status,
            "Missing / Flagged Details": r.missing_fields_summary,
            "Reminders Sent": r.reminder_count
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True)

    flagged = [r for r in records if r.qc_status == "Incomplete_Flagged"]
    if flagged:
        st.warning(f"{len(flagged)} record(s) have incomplete baseline inclusion/exclusion criteria.")
        selected_flag = st.selectbox(
            "Select Flagged Record to Trigger Associate Email Reminder",
            [f"{r.patient_anon_id} ({r.logged_by_email})" for r in flagged]
        )
        if st.button("Send Escalation Reminder Email Now"):
            target_id = selected_flag.split(" (")[0]
            rec = db.query(ClinicalIntakeRecord).filter_by(patient_anon_id=target_id).first()
            if rec:
                subj = f"[BioSync QC Alert] Missing Baseline Data for {rec.patient_anon_id}"
                body = (
                    f"Hello,\n\nRecord {rec.patient_anon_id} ({rec.cohort} cohort) logged by {rec.logged_by_email} "
                    f"(Blood drawn: {rec.blood_volume_ml} mL by {rec.collected_by}) is missing required baseline items:\n\n"
                    f"{rec.missing_fields_summary}\n\nPlease update the record in BioSync Clinical Intake."
                )
                sent, msg = MultiAccountVaultRouter.send_reminder_email(rec.logged_by_email, subj, body)
                rec.reminder_count += 1
                rec.last_reminder_sent_at = datetime.utcnow()
                db.commit()
                if sent:
                    st.success(f"Reminder #{rec.reminder_count} emailed! ({msg})")
                else:
                    st.warning(f"Reminder #{rec.reminder_count} logged in DB. ({msg})")
    db.close()


    st.divider()
    st.markdown("#### Automated Email Scheduler (`grantsplasmadtect@gmail.com` -> 6 Team Recipients)")
    st.caption(
        "Active triggers: (1) Day 3?4 post-BCT collection plasma isolation alert | "
        "(2) Weekly missing baseline data digest | (3) Day 1?30 post-plasma isolation ctDNA extraction window."
    )
    c_em1, c_em2 = st.columns(2)
    if c_em1.button("Run Due Automated Email Checks Now", key="btn_run_auto_emails"):
        from app.automated_email_alerts import run_automated_email_checks
        res = run_automated_email_checks(force_weekly=False)
        if res:
            st.success("Dispatched: " + " | ".join(res))
        else:
            st.info("All due Day 3?4 BCT, Weekly Digest, and 30-Day ctDNA emails are already up to date for today.")
    if c_em2.button("Force Send Weekly Missing-Data Digest Now", key="btn_force_weekly_email"):
        from app.automated_email_alerts import run_automated_email_checks
        res = run_automated_email_checks(force_weekly=True)
        if res:
            st.success("Dispatched: " + " | ".join(res))
        else:
            st.warning("No incomplete records found or SMTP App Password needs verification.")
