import json
import os
import smtplib
from datetime import datetime, date
from email.message import EmailMessage

DEFAULT_SENDER = "grantsplasmadtect@gmail.com"
DEFAULT_RECIPIENTS = [
    "kaustavmandal124@gmail.com",
    "kankadeb@gmail.com",
    "bioshalini@gmail.com",
    "acharyaipsha22@gmail.com",
    "mondalkuntal136@gmail.com",
    "satadhapatra26@gmail.com",
]


def _get_vault_log_path() -> str:
    root = r"F:\AliquotOS_Vault" if os.path.exists("F:\\") else (
        r"E:\AliquotOS_Temp_Vault" if os.path.exists("E:\\") else ".temp"
    )
    os.makedirs(root, exist_ok=True)
    return os.path.join(root, "email_dispatch_log.json")


def _load_dispatch_log() -> dict:
    path = _get_vault_log_path()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"bct_day3_4_sent": {}, "ctdna_window_sent": {}, "last_weekly_digest": ""}


def _save_dispatch_log(log_data: dict):
    path = _get_vault_log_path()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(log_data, f, indent=2)


def _read_smtp_config() -> tuple[str, str, list[str]]:
    sender = os.getenv("SMTP_SENDER_EMAIL", "").strip()
    app_pw = os.getenv("SMTP_APP_PASSWORD", "").strip()
    recips_raw = os.getenv("ALERT_RECIPIENTS", "").strip()

    try:
        import streamlit as st
        sender = sender or str(st.secrets.get("SMTP_SENDER_EMAIL", "")).strip()
        app_pw = app_pw or str(st.secrets.get("SMTP_APP_PASSWORD", "")).strip()
        recips_raw = recips_raw or str(st.secrets.get("ALERT_RECIPIENTS", "")).strip()
    except Exception:
        pass

    if not app_pw and os.path.exists(r".streamlit\secrets.toml"):
        try:
            import tomllib
            with open(r".streamlit\secrets.toml", "rb") as f:
                sec = tomllib.load(f)
            sender = sender or str(sec.get("SMTP_SENDER_EMAIL", "")).strip()
            app_pw = app_pw or str(sec.get("SMTP_APP_PASSWORD", "")).strip()
            recips_raw = recips_raw or str(sec.get("ALERT_RECIPIENTS", "")).strip()
        except Exception:
            pass

    sender = sender or DEFAULT_SENDER
    app_pw = app_pw.replace(" ", "")
    recipients = [r.strip() for r in recips_raw.split(",") if r.strip()] or DEFAULT_RECIPIENTS
    return sender, app_pw, recipients


def send_team_email(subject: str, body: str, to_emails: list[str] | None = None) -> tuple[bool, str]:
    sender, app_pw, default_recips = _read_smtp_config()
    targets = to_emails or default_recips
    if not app_pw:
        return False, "SMTP_APP_PASSWORD missing in .streamlit/secrets.toml"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"AliquotOS Lab Alerts <{sender}>"
    msg["To"] = ", ".join(targets)
    msg.set_content(body)

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as smtp:
            smtp.login(sender, app_pw)
            smtp.send_message(msg)
        return True, f"Sent to {len(targets)} recipient(s) via {sender}"
    except Exception as e:
        return False, f"SMTP error: {e}"


def run_automated_email_checks(force_weekly: bool = False) -> list[str]:
    """Evaluates all 3 clinical time-point alerts and dispatches non-duplicate emails:
    1. Day 3-4 post-BCT blood collection -> Plasma isolation due alert.
    2. Weekly (every 7 days) -> Digest of all samples missing basic data or baseline parameters.
    3. Day 1 to Day 30 post-plasma isolation -> ctDNA isolation window alert.
    """
    from database.models import SessionLocal, ClinicalIntakeRecord

    db = SessionLocal()
    records = db.query(ClinicalIntakeRecord).all()
    db.close()

    if not records:
        return []

    today = date.today()
    log_data = _load_dispatch_log()
    bct_sent = log_data.setdefault("bct_day3_4_sent", {})
    ctdna_sent = log_data.setdefault("ctdna_window_sent", {})
    actions = []

    # -------------------------------------------------------------------------
    # 1. BCT BLOOD COLLECTION -> DAY 3 OR DAY 4 PLASMA ISOLATION ALERT
    # -------------------------------------------------------------------------
    bct_due_by_date: dict[str, list[str]] = {}
    for r in records:
        if not r.collection_datetime:
            continue
        base = (r.aliquot_grid or {}).get("_baseline_lab_values", {})
        iso_done = bool(base.get("plasma_isolation_completed")) or bool(r.first_spin_datetime)
        if iso_done:
            continue
        if "bct" not in (r.tube_type or "").lower():
            continue

        col_d = r.collection_datetime.date()
        days_held = (today - col_d).days
        if days_held in (3, 4) and r.patient_anon_id not in bct_sent:
            col_key = col_d.strftime("%Y-%m-%d")
            bct_due_by_date.setdefault(col_key, []).append(
                f"- {r.patient_anon_id} ({r.cohort} | {r.blood_volume_ml or 0} mL | Day {days_held} hold — {7 - days_held}d left before 7-day BCT limit)"
            )

    for col_key, lines in bct_due_by_date.items():
        subj = f"[AliquotOS Action] BCT Plasma Isolation Due (Collected {col_key})"
        body = (
            f"Hello PlasmaDtect Team,\n\n"
            f"The following Streck cfDNA BCT whole-blood sample(s) collected on {col_key} are now on Day 3–4 post-collection "
            f"and ready for 2-spin plasma isolation:\n\n"
            + "\n".join(lines)
            + "\n\nOnce spun down, open AliquotOS -> Clinical Intake -> Patient Master Sheet and tick 'Plasma Isolation Completed' "
            "to log the isolation date/timings and start the 30-day ctDNA extraction tracker.\n\n— AliquotOS Automated Scheduler"
        )
        ok, msg = send_team_email(subj, body)
        if ok:
            for ln in lines:
                sid = ln.split(" ")[1]
                bct_sent[sid] = today.isoformat()
            actions.append(f"BCT Day 3-4 Isolation Alert ({col_key}): {msg}")

    # -------------------------------------------------------------------------
    # 2. WEEKLY DIGEST -> MISSING BASIC DATA OR PARAMETERS
    # -------------------------------------------------------------------------
    last_wk = log_data.get("last_weekly_digest", "")
    days_since_wk = 999
    if last_wk:
        try:
            days_since_wk = (today - date.fromisoformat(last_wk)).days
        except Exception:
            days_since_wk = 999

    if force_weekly or days_since_wk >= 7:
        incomplete_lines = []
        for r in records:
            if r.qc_status == "Excluded":
                continue
            if r.qc_status != "Complete" or (r.missing_fields_summary and "Verified" not in r.missing_fields_summary):
                incomplete_lines.append(
                    f"- {r.patient_anon_id} [{r.cohort}]: {r.missing_fields_summary or 'Incomplete parameters'}"
                )
        if incomplete_lines:
            subj = f"[AliquotOS Weekly QC Digest] {len(incomplete_lines)} Sample(s) with Missing Data / Parameters ({today.isoformat()})"
            body = (
                f"Hello PlasmaDtect Team,\n\n"
                f"Weekly summary of samples currently missing basic clinical data, pending plasma isolation, or missing baseline parameters:\n\n"
                + "\n".join(incomplete_lines)
                + "\n\nPlease update these records in AliquotOS -> Clinical Intake -> Patient Master Sheet.\n\n— AliquotOS Weekly QC Monitor"
            )
            ok, msg = send_team_email(subj, body)
            if ok:
                log_data["last_weekly_digest"] = today.isoformat()
                actions.append(f"Weekly Missing-Data Digest: {msg}")

    # -------------------------------------------------------------------------
    # 3. PLASMA ISOLATION DATE -> DAY 1 TO DAY 30 ctDNA EXTRACTION WINDOW
    # -------------------------------------------------------------------------
    ctdna_milestones = (1, 15, 25, 30)
    ctdna_lines = []
    newly_marked = []

    for r in records:
        base = (r.aliquot_grid or {}).get("_baseline_lab_values", {})
        iso_str = str(base.get("plasma_isolation_date") or "").strip()
        if not iso_str and r.first_spin_datetime:
            iso_str = r.first_spin_datetime.strftime("%Y-%m-%d")
        if not iso_str:
            continue

        try:
            iso_d = date.fromisoformat(iso_str[:10])
        except Exception:
            continue

        days_post_iso = (today - iso_d).days
        if 0 <= days_post_iso <= 30:
            milestone = 1 if days_post_iso in (0, 1) else (days_post_iso if days_post_iso in ctdna_milestones else None)
            if milestone is not None:
                mark_key = f"{r.patient_anon_id}_D{milestone}"
                if mark_key not in ctdna_sent:
                    days_left = 30 - days_post_iso
                    ctdna_lines.append(
                        f"- {r.patient_anon_id} ({r.cohort}) | Isolated: {iso_d.isoformat()} | Day {days_post_iso}/30 ({days_left} days left for ctDNA isolation)"
                    )
                    newly_marked.append(mark_key)

    if ctdna_lines:
        subj = f"[AliquotOS ctDNA Window] {len(ctdna_lines)} Isolated Plasma Sample(s) Due for ctDNA Extraction (30-Day Window)"
        body = (
            f"Hello PlasmaDtect Team,\n\n"
            f"The following sample(s) have completed plasma isolation and are within the 30-day ctDNA isolation window:\n\n"
            + "\n".join(ctdna_lines)
            + "\n\nPlease schedule cfDNA/ctDNA isolation before Day 30 and log the downstream derivative in AliquotOS.\n\n— AliquotOS Automated Scheduler"
        )
        ok, msg = send_team_email(subj, body)
        if ok:
            for mk in newly_marked:
                ctdna_sent[mk] = today.isoformat()
            actions.append(f"ctDNA 30-Day Window Alert: {msg}")

    _save_dispatch_log(log_data)
    return actions


if __name__ == "__main__":
    res = run_automated_email_checks(force_weekly=False)
    print("Automated email check completed:", res or "No new alerts due today.")
