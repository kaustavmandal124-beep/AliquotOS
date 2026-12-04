import os
import streamlit as st
from datetime import datetime, date, time, timedelta
from database.models import (
    SessionLocal, ClinicalIntakeRecord, BioEntity, CalendarGoalEvent,
    default_20_slot_grid, backup_after_commit
)
from storage_router.vault_router import MultiAccountVaultRouter
from app.audit_logger import log_activity
from app.pii_crypto import encrypt_pii, is_visitor_session

EVIDENCE_DIR = os.path.join(".temp", "clinical_evidence")
os.makedirs(EVIDENCE_DIR, exist_ok=True)

STRECK_STABILITY_DAYS = 7
STRECK_STABILITY_MINS = STRECK_STABILITY_DAYS * 24 * 60


def evaluate_qc_deficiencies(record_data: dict, extra_checks: dict) -> tuple[str, list[str]]:
    """Checks every clinical, 2-timeline stability/cold-chain, freezer, and baseline lab field."""
    missing = []
    if not record_data["patient_anon_id"].strip():
        missing.append("Missing Patient Sample ID")
    if not record_data["patient_name"].strip():
        missing.append("Missing Patient Full Name")
    if not record_data.get("age"):
        missing.append("Missing Patient Age")
    if not record_data.get("sex"):
        missing.append("Missing Patient Sex")
    if record_data["blood_volume_ml"] <= 0:
        missing.append("Blood Volume must be > 0 mL")
    elif record_data["blood_volume_ml"] < 6.0:
        missing.append(f"Low Blood Volume ({record_data['blood_volume_ml']} mL < 6 mL minimum)")
    if not record_data["collected_by"].strip():
        missing.append("Missing Phlebotomist / Collector Name")
    if not record_data["protocol_used"].strip():
        missing.append("Missing Processing Protocol")
    if not record_data.get("freezer_location", "").strip():
        missing.append("Missing Freezer Unit / Rack / Box Location")
    if not extra_checks.get("storage_duration_days") or extra_checks.get("storage_duration_days", 0) <= 0:
        missing.append("Missing Planned Freezer Storage Duration")

    # Timeline 1: Whole-Blood Pre-Isolation Stability Window (Collection -> 1st Spin)
    pre_spin_mins = extra_checks.get("pre_spin_mins")
    if pre_spin_mins is None or pre_spin_mins < 0:
        missing.append("Invalid Timeline 1 Timestamps (1st Spin before Collection)")
    elif record_data["tube_type"] == "Streck cfDNA BCT":
        if pre_spin_mins > STRECK_STABILITY_MINS:
            days_elapsed = round(pre_spin_mins / 1440.0, 2)
            missing.append(f"Streck BCT 7-Day Window Exceeded ({days_elapsed} days > 7 days)")
    else:
        if pre_spin_mins > 120:
            missing.append(f"{record_data['tube_type']} Pre-Spin Window Exceeded ({pre_spin_mins} mins > 120 mins)")

    # Timeline 2: Spin-to-Freezer Cold-Chain Window (1st Spin -> 2nd Spin -> -20/-80 Freezer)
    if extra_checks.get("spin1_to_spin2_mins", 0) < 0:
        missing.append("2nd Spin Time cannot be earlier than 1st Spin Time")

    post_spin2_to_freezer = record_data.get("cold_chain_transit_mins")
    if post_spin2_to_freezer is None or post_spin2_to_freezer < 0:
        missing.append("Invalid Timeline 2 Timestamps (Freezer Storage before 2nd Spin)")
    elif post_spin2_to_freezer > 30:
        missing.append(f"Post-2nd-Spin Plasma Cold-Chain Delay ({post_spin2_to_freezer} mins > 30 mins before freezing)")

    if not extra_checks.get("chk_consent"):
        missing.append("Missing Signed Informed Consent Upload")
    if not extra_checks.get("chk_therapy_negative"):
        missing.append("Therapy-Negative Status Not Confirmed")

    lab_checks = {
        "CBC": record_data["chk_cbc"],
        "LFT": record_data["chk_lft"],
        "HIV": record_data["chk_hiv"],
        "HCV": record_data["chk_hcv"],
        "HBV": record_data["chk_hbv"],
        "CEA": record_data["chk_cea"],
        "CA 19-9": record_data["chk_ca19_9"],
    }
    if record_data["cohort"] in ["Colon", "Rectal", "Colorectal", "Polyp"]:
        lab_checks["Biopsy Report"] = record_data["chk_biopsy"]
        lab_checks["Colonoscopy / Endoscopy"] = extra_checks.get("chk_endoscopy", False)

    missing_labs = [name for name, done in lab_checks.items() if not done]
    if missing_labs:
        missing.append("Missing Baseline Reports: " + ", ".join(missing_labs))

    if record_data["exclusion_triggered"]:
        return "Excluded", missing
    if missing:
        return "Incomplete_Flagged", missing
    return "Complete", []


def _save_files(files_list, prefix: str) -> list[str]:
    saved = []
    if not files_list:
        return saved
    if not isinstance(files_list, list):
        files_list = [files_list]
    for idx, f_obj in enumerate(files_list, start=1):
        if f_obj is not None:
            fname = f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{idx}_{f_obj.name}"
            path = os.path.join(EVIDENCE_DIR, fname)
            with open(path, "wb") as f:
                f.write(f_obj.getbuffer())
            ref = MultiAccountVaultRouter.upload_file("CLINICAL", path)
            saved.append(ref if ref.startswith("gdrive://") else path)
    return saved


def _criterion_widget(label: str, key_prefix: str, needs_value: bool = True, placeholder: str = "", allow_multiple: bool = False):
    checked = st.checkbox(label, key=f"{key_prefix}_chk")
    val = ""
    files = []
    if checked:
        if needs_value:
            val = st.text_input(f"{label} Value / Brief", placeholder=placeholder, key=f"{key_prefix}_val")
        if allow_multiple:
            ups = st.file_uploader(
                f"Upload {label} (Multiple)",
                type=["png", "jpg", "jpeg", "pdf"],
                accept_multiple_files=True,
                key=f"{key_prefix}_mup",
            )
            files = _save_files(ups, key_prefix)
            cam = st.camera_input(f"Snap {label}", key=f"{key_prefix}_cam")
            if cam:
                files.extend(_save_files([cam], f"{key_prefix}_cam"))
        else:
            mode = st.radio(
                f"{label} Source",
                ["Upload File", "Use Camera"],
                horizontal=True,
                key=f"{key_prefix}_md",
                label_visibility="collapsed",
            )
            photo = (
                st.camera_input(f"Snap {label}", key=f"{key_prefix}_cam")
                if mode == "Use Camera"
                else st.file_uploader(f"Attach {label}", type=["png", "jpg", "jpeg", "pdf"], key=f"{key_prefix}_up")
            )
            files = _save_files(photo, key_prefix)
        if files:
            st.caption(f"Saved {len(files)} file(s)")
    return checked, val, files


def _reset_intake_form_state():
    """Clears all intake widgets so the operator can start the second/next patient entry immediately."""
    prefixes = (
        "intake_", "cbc_", "lft_", "hiv_", "hcv_", "hbv_", "cea_", "ca199_",
        "biopsy_", "consent_", "imaging_", "endoscopy_", "therapy_neg_chk", "excl_"
    )
    for k in list(st.session_state.keys()):
        if k.startswith(prefixes):
            st.session_state.pop(k, None)
    st.session_state.pop("_last_saved_patient_banner", None)


def render_intake_form(current_user: dict):
    top_l, top_r = st.columns([3, 1.2])
    with top_l:
        st.caption("Timeline 1 tracks whole-blood stability (7 days for Streck BCT; 120 mins for EDTA). Timeline 2 starts post-2nd-spin cold-chain into -20/-80 degC.")
    with top_r:
        if st.button("Start Second / Next Patient Entry", type="secondary", use_container_width=True, key="btn_start_next_entry"):
            _reset_intake_form_state()
            st.rerun()

    if st.session_state.get("_last_saved_patient_banner"):
        st.success(st.session_state["_last_saved_patient_banner"])

    st.subheader("A. Patient & Cohort Identification")
    c1, c2, c3, c4 = st.columns(4)
    anon_id = c1.text_input("Patient Sample ID", placeholder="e.g., PD-CRC-001", key="intake_anon_id")
    patient_name = c2.text_input("Patient Full Name", key="intake_patient_name")
    cohort = c3.selectbox("Patient Cohort", ["Colon", "Rectal", "Colorectal", "Polyp", "Healthy Control"], key="intake_cohort")
    age = c4.number_input("Age (Years)", min_value=1, max_value=120, value=50, key="intake_age")

    c5, c6, c7, c8 = st.columns(4)
    sex = c5.selectbox("Sex", ["Male", "Female", "Other"], key="intake_sex")
    col_date = c6.date_input("Collection Date", value=date.today(), key="intake_col_date")
    col_time = c7.time_input("Collection Time", value=time(9, 0), key="intake_col_time")
    tube_type = c8.selectbox("Tube Type", ["Streck cfDNA BCT", "K2-EDTA", "PaxGene Blood ccfDNA", "Serum SST"], key="intake_tube_type")

    st.subheader("B. 2-Timeline Processing: Whole-Blood Window & Post-2nd-Spin Freezer Cold-Chain")
    p1, p2, p3 = st.columns(3)
    blood_vol = p1.number_input("Blood Volume Drawn (mL)", min_value=0.0, max_value=50.0, value=10.0, step=0.5, key="intake_blood_vol")
    collected_by = p2.text_input("Blood Taken By (Name)", placeholder="Phlebotomist / Nurse", key="intake_collected_by")
    protocol_used = p3.text_input("Processing Protocol", value="SOP-PLASMA-2SPIN-v1", key="intake_protocol")

    s1, s2, s3, s4 = st.columns(4)
    isolation_date = s1.date_input("Plasma Isolation Date", value=col_date, key="intake_iso_date")
    spin1_time = s2.time_input("1st Spin Time (1600g)", value=time(9, 45), key="intake_spin1_time")
    spin2_time = s3.time_input("2nd Spin Time (12000rpm)", value=time(10, 5), key="intake_spin2_time")
    storage_time = s4.time_input("Freezer Shift Time (Post-2nd Spin)", value=time(10, 15), key="intake_storage_time")

    dt_collection = datetime.combine(col_date, col_time)
    dt_spin1 = datetime.combine(isolation_date, spin1_time)
    dt_spin2 = datetime.combine(isolation_date, spin2_time)
    dt_storage = datetime.combine(isolation_date, storage_time)

    # Timeline 1: Whole-Blood Pre-Isolation Stability (Collection -> 1st Spin)
    pre_spin_mins = int(round((dt_spin1 - dt_collection).total_seconds() / 60.0))
    pre_spin_hours = round(pre_spin_mins / 60.0, 1)
    pre_spin_days = round(pre_spin_mins / 1440.0, 2)

    # Timeline 2: Dual-Spin & Post-2nd-Spin Cold-Chain into Freezer
    spin1_to_spin2_mins = int(round((dt_spin2 - dt_spin1).total_seconds() / 60.0))
    post_spin2_cold_chain_mins = int(round((dt_storage - dt_spin2).total_seconds() / 60.0))

    if tube_type == "Streck cfDNA BCT":
        remaining_days = round(STRECK_STABILITY_DAYS - pre_spin_days, 2)
        t1_label = "Timeline 1: Streck BCT Blood Hold"
        t1_val = f"{pre_spin_days}d / 7.0d ({pre_spin_hours}h)"
        t1_note = f"{max(remaining_days, 0)}d stability buffer left" if pre_spin_mins <= STRECK_STABILITY_MINS else "EXCEEDED 7-DAY LIMIT"
    else:
        t1_label = f"Timeline 1: {tube_type} Pre-Spin"
        t1_val = f"{pre_spin_mins} / 120 mins"
        t1_note = "Within 2h EDTA window" if pre_spin_mins <= 120 else "EXCEEDED 120m LIMIT"

    m1, m2, m3, m4 = st.columns(4)
    m1.metric(t1_label, t1_val, delta=t1_note, delta_color="normal" if "EXCEEDED" not in t1_note else "inverse")
    m2.metric("1st Spin -> 2nd Spin", f"{spin1_to_spin2_mins} mins")
    m3.metric("Timeline 2: 2nd Spin -> Freezer", f"{post_spin2_cold_chain_mins} mins", delta="Cold-chain starts after 2nd spin")
    m4.metric("Freezer Cold-Chain Start", dt_storage.strftime("%d-%b %H:%M"))

    f1, f2, f3, f4 = st.columns(4)
    freezer_temp = f1.selectbox("Freezer Storage Temp", ["-80 degC Ultra-Low Freezer", "-20 degC Freezer"], key="intake_freezer_temp")
    freezer_box = f2.text_input("Freezer / Rack / Box ID", placeholder="e.g., F1-R2-Box04", key="intake_freezer_box")
    storage_duration_days = f3.number_input("Planned Storage Duration (Days)", min_value=1, max_value=3650, value=365, step=30, key="intake_storage_days")
    storage_until_dt = dt_storage + timedelta(days=int(storage_duration_days))
    f4.text_input("Stored From -> Until (Auto)", value=f"{dt_storage.strftime('%d-%b-%Y %H:%M')} -> {storage_until_dt.strftime('%d-%b-%Y %H:%M')}", disabled=True)

    full_freezer_loc = f"{freezer_temp} | {freezer_box.strip()}" if freezer_box.strip() else ""

    st.subheader("C. Baseline Inclusion / Exclusion Criteria")
    r1_1, r1_2, r1_3, r1_4 = st.columns(4)
    with r1_1:
        chk_cbc, val_cbc, img_cbc = _criterion_widget("CBC", "cbc", True, "Hb 13.2 / WBC 7.4")
    with r1_2:
        chk_lft, val_lft, img_lft = _criterion_widget("LFT", "lft", True, "Bili 0.8 / ALT 28")
    with r1_3:
        chk_hiv, val_hiv, img_hiv = _criterion_widget("HIV", "hiv", True, "Non-Reactive")
    with r1_4:
        chk_hcv, val_hcv, img_hcv = _criterion_widget("HCV", "hcv", True, "Non-Reactive")

    r2_1, r2_2, r2_3, r2_4 = st.columns(4)
    with r2_1:
        chk_hbv, val_hbv, img_hbv = _criterion_widget("HBV", "hbv", True, "Non-Reactive")
    with r2_2:
        chk_cea, val_cea, img_cea = _criterion_widget("CEA", "cea", True, "ng/mL (e.g., 4.2)")
    with r2_3:
        chk_ca19_9, val_ca19_9, img_ca19_9 = _criterion_widget("CA 19-9", "ca199", True, "U/mL (e.g., 22.0)")
    with r2_4:
        chk_biopsy, _, img_biopsy = _criterion_widget("Histopathology / Biopsy", "biopsy", needs_value=False)

    st.markdown("**Clinical Consent, Imaging, Endoscopy & Therapy Status**")
    r3_1, r3_2, r3_3, r3_4 = st.columns(4)
    with r3_1:
        chk_consent, _, img_consent = _criterion_widget("Signed Consent (Upload Only)", "consent", needs_value=False, allow_multiple=False)
    with r3_2:
        chk_imaging, _, img_imaging = _criterion_widget("Imaging (Multiple Pictures)", "imaging", needs_value=False, allow_multiple=True)
    with r3_3:
        chk_endoscopy, val_endoscopy, img_endoscopy = _criterion_widget("Colonoscopy / Endoscopy", "endoscopy", True, "Brief findings...", allow_multiple=True)
    with r3_4:
        chk_therapy_negative = st.checkbox("Therapy Negative (Treatment-Naive)", key="therapy_neg_chk")

    ex1, ex2 = st.columns([1, 3])
    exclusion_triggered = ex1.checkbox("Exclusion Criterion Triggered?", key="excl_chk")
    exclusion_notes = ex2.text_input("Exclusion / Clinical Notes (if any)", key="excl_notes")

    grid_data = default_20_slot_grid()
    baseline_details = {
        "plasma_isolation_date": str(isolation_date),
        "timeline1_pre_spin_mins": pre_spin_mins,
        "timeline1_pre_spin_days": pre_spin_days,
        "timeline2_post_spin2_to_freezer_mins": post_spin2_cold_chain_mins,
        "spin1_to_spin2_mins": spin1_to_spin2_mins,
        "freezer_temp": freezer_temp,
        "freezer_box": freezer_box.strip(),
        "storage_start_datetime": dt_storage.strftime("%Y-%m-%d %H:%M"),
        "storage_until_datetime": storage_until_dt.strftime("%Y-%m-%d %H:%M"),
        "storage_duration_days": int(storage_duration_days),
        "therapy_negative": chk_therapy_negative,
        "Consent": {"checked": chk_consent, "evidence": img_consent},
        "Imaging": {"checked": chk_imaging, "evidence": img_imaging},
        "Colonoscopy_Endoscopy": {"checked": chk_endoscopy, "brief": val_endoscopy, "evidence": img_endoscopy},
        "CBC": {"value": val_cbc, "evidence": img_cbc},
        "LFT": {"value": val_lft, "evidence": img_lft},
        "HIV": {"value": val_hiv, "evidence": img_hiv},
        "HCV": {"value": val_hcv, "evidence": img_hcv},
        "HBV": {"value": val_hbv, "evidence": img_hbv},
        "CEA": {"value": val_cea, "evidence": img_cea},
        "CA 19-9": {"value": val_ca19_9, "evidence": img_ca19_9},
        "Biopsy": {"checked": chk_biopsy, "evidence": img_biopsy},
    }
    grid_data["_baseline_lab_values"] = baseline_details

    b_save, b_next = st.columns([2, 1])
    save_clicked = b_save.button("Save Clinical Intake & Run QC Check", type="primary", use_container_width=True)
    if b_next.button("Clear & Start Second Entry", type="secondary", use_container_width=True, key="btn_bottom_next_entry"):
        _reset_intake_form_state()
        st.rerun()

    if save_clicked:
        db = SessionLocal()
        db_payload = {
            "patient_anon_id": anon_id.strip(),
            "patient_name": encrypt_pii(patient_name.strip()),
            "age": age,
            "sex": sex,
            "cohort": cohort,
            "collection_datetime": dt_collection,
            "blood_volume_ml": blood_vol,
            "tube_type": tube_type,
            "collected_by": collected_by.strip(),
            "logged_by_email": current_user["email"],
            "cold_chain_transit_mins": post_spin2_cold_chain_mins,
            "protocol_used": protocol_used.strip(),
            "first_spin_datetime": dt_spin1,
            "second_spin_datetime": dt_spin2,
            "cold_storage_datetime": dt_storage,
            "freezer_location": full_freezer_loc,
            "chk_cbc": chk_cbc,
            "chk_lft": chk_lft,
            "chk_hiv": chk_hiv,
            "chk_hcv": chk_hcv,
            "chk_hbv": chk_hbv,
            "chk_cea": chk_cea,
            "chk_ca19_9": chk_ca19_9,
            "chk_biopsy": chk_biopsy,
            "exclusion_triggered": exclusion_triggered,
            "exclusion_notes": exclusion_notes,
            "aliquot_grid": grid_data,
        }
        extra = {
            "chk_consent": chk_consent,
            "chk_endoscopy": chk_endoscopy,
            "chk_therapy_negative": chk_therapy_negative,
            "storage_duration_days": storage_duration_days,
            "pre_spin_mins": pre_spin_mins,
            "spin1_to_spin2_mins": spin1_to_spin2_mins,
        }
        qc_status, missing_list = evaluate_qc_deficiencies(db_payload, extra)
        db_payload["qc_status"] = qc_status
        db_payload["missing_fields_summary"] = "; ".join(missing_list) if missing_list else "All Baseline Criteria Verified"

        if not anon_id.strip():
            st.error("Patient Sample ID cannot be empty.")
            db.close()
            return

        if db.query(ClinicalIntakeRecord).filter_by(patient_anon_id=anon_id.strip()).first():
            st.error(f"Patient ID {anon_id.strip()} already exists. Use Sub-Tab 4 (Patient Master Editor) to update it.")
            db.close()
            return

        vault_json = {k: v for k, v in db_payload.items() if k != "patient_name"}
        vault_json["baseline_lab_values"] = baseline_details
        vault_ref = MultiAccountVaultRouter.sync_payload(
            "CLINICAL",
            f"{anon_id.strip()}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
            vault_json,
        )
        db_payload["gdrive_clinical_file_id"] = vault_ref

        try:
            db.add(ClinicalIntakeRecord(**db_payload))

            clean_id = anon_id.strip()
            parent_reg_id = f"{clean_id}-RAW"
            if not db.query(BioEntity).filter_by(registry_id=parent_reg_id).first():
                db.add(BioEntity(
                    registry_id=parent_reg_id,
                    name=f"{clean_id} ({patient_name.strip()}) - Primary {tube_type}",
                    entity_type="Primary_Clinical_Sample",
                    project_name=f"{cohort}_Liquid_Biopsy",
                    parent_id=None,
                    metadata_json={
                        "patient_anon_id": clean_id,
                        "patient_name": encrypt_pii(patient_name.strip()),
                        "cohort": cohort,
                        "freezer_location": full_freezer_loc,
                        "storage_until": storage_until_dt.strftime("%Y-%m-%d %H:%M"),
                        "notes": f"T1 Pre-Spin: {pre_spin_days}d ({pre_spin_mins}m) | T2 Post-2nd-Spin to Freezer: {post_spin2_cold_chain_mins}m",
                    },
                ))

            # Reminder for ANY missing field
            if missing_list:
                db.add(CalendarGoalEvent(
                    owner_email=current_user["email"],
                    title=f"Missing Data Alert [{clean_id} - {patient_name.strip()}]: {'; '.join(missing_list)[:130]}",
                    event_category="Clinical_QC_Reminder",
                    start_time=datetime.now() + timedelta(hours=2),
                    end_time=datetime.now() + timedelta(hours=3),
                    status="Pending",
                    urgency="Critical",
                ))

            # Reminder when planned freezer storage duration expires
            db.add(CalendarGoalEvent(
                owner_email=current_user["email"],
                title=f"Freezer Storage Review Due [{clean_id}]: {full_freezer_loc or 'Unassigned Freezer'} ({storage_duration_days}d completed)",
                event_category="Freezer_Storage_Expiry",
                start_time=storage_until_dt,
                end_time=storage_until_dt + timedelta(hours=1),
                status="Pending",
                urgency="High",
            ))

            db.commit()
            backup_after_commit()
            log_activity(current_user, "CREATE", "Clinical_Intake", f"Created intake {clean_id} (QC {qc_status}).")

            st.session_state["_last_saved_patient_banner"] = (
                f"Saved {clean_id} ({patient_name.strip()}) | Status: {qc_status} | "
                f"T1 Blood Hold: {pre_spin_days}d ({pre_spin_mins}m) | T2 Post-2nd-Spin Cold-Chain: {post_spin2_cold_chain_mins}m | "
                f"Click 'Start Second / Next Patient Entry' above to log another patient."
            )
            if qc_status == "Complete":
                st.success(f"Saved {clean_id}! QC Passed 100%. Proceed to Sub-Tab 2 to set up Initial 20-Slot Aliquots.")
            elif qc_status == "Excluded":
                st.warning(f"Saved {clean_id} as EXCLUDED.")
            else:
                st.error(f"Saved {clean_id} with {len(missing_list)} missing item(s) added to Reminders:\n- " + "\n- ".join(missing_list))
        except Exception as e:
            db.rollback()
            st.error(f"Database error: {e}")
        finally:
            db.close()
