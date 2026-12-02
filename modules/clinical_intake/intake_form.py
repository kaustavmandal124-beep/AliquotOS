import os
import streamlit as st
from datetime import datetime, date
from database.models import SessionLocal, ClinicalIntakeRecord, default_20_slot_grid
from storage_router.vault_router import MultiAccountVaultRouter
from database.models import backup_after_commit
from app.audit_logger import log_activity

EVIDENCE_DIR = os.path.join(".temp", "clinical_evidence")
os.makedirs(EVIDENCE_DIR, exist_ok=True)


def evaluate_qc_deficiencies(record_data: dict, extra_checks: dict) -> tuple[str, list[str]]:
    missing = []
    if not record_data["patient_anon_id"].strip():
        missing.append("Missing Patient Anonymized ID")
    if not record_data["patient_name"].strip():
        missing.append("Missing Patient Name")
    if record_data["blood_volume_ml"] <= 0:
        missing.append("Blood Volume must be > 0 mL")
    elif record_data["blood_volume_ml"] < 6.0:
        missing.append(f"Low Blood Volume ({record_data['blood_volume_ml']} mL < 6 mL minimum)")
    if not record_data["collected_by"].strip():
        missing.append("Missing Phlebotomist / Collector Name")
    if not record_data["protocol_used"].strip():
        missing.append("Missing Processing Protocol")

    if record_data["cold_chain_transit_mins"] is None:
        missing.append("Missing Cold-Chain Transit Time (mins)")
    elif record_data["tube_type"] == "K2-EDTA" and record_data["cold_chain_transit_mins"] > 120:
        missing.append(f"EDTA Cold-Chain Breach ({record_data['cold_chain_transit_mins']} mins > 120 mins)")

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
            ups = st.file_uploader(f"Upload {label} (Multiple)", type=["png", "jpg", "jpeg", "pdf"], accept_multiple_files=True, key=f"{key_prefix}_mup")
            files = _save_files(ups, key_prefix)
            cam = st.camera_input(f"Snap {label}", key=f"{key_prefix}_cam")
            if cam:
                files.extend(_save_files([cam], f"{key_prefix}_cam"))
        else:
            mode = st.radio(f"{label} Source", ["Upload File", "Use Camera"], horizontal=True, key=f"{key_prefix}_md", label_visibility="collapsed")
            photo = st.camera_input(f"Snap {label}", key=f"{key_prefix}_cam") if mode == "Use Camera" else st.file_uploader(f"Attach {label}", type=["png", "jpg", "jpeg", "pdf"], key=f"{key_prefix}_up")
            files = _save_files(photo, key_prefix)
        if files:
            st.caption(f"Saved {len(files)} file(s)")
    return checked, val, files


def render_intake_form(current_user: dict):
    st.subheader("A. Patient & Cohort Identification")
    c1, c2, c3, c4 = st.columns(4)
    anon_id = c1.text_input("Patient Anonymized ID *", placeholder="e.g., PD-CRC-001")
    patient_name = c2.text_input("Patient Full Name *")
    cohort = c3.selectbox("Patient Cohort *", ["Colon", "Rectal", "Colorectal", "Polyp", "Healthy Control"])
    age = c4.number_input("Age (Years)", min_value=1, max_value=120, value=50)

    c5, c6, c7, c8 = st.columns(4)
    sex = c5.selectbox("Sex", ["Male", "Female", "Other"])
    col_date = c6.date_input("Collection Date *", value=date.today())
    col_time = c7.time_input("Collection Time *", value=datetime.now().time())
    tube_type = c8.selectbox("Tube Type *", ["Streck cfDNA BCT", "K2-EDTA", "PaxGene Blood ccfDNA", "Serum SST"])

    st.subheader("B. Phlebotomy, Cold-Chain, Plasma Isolation & Dual-Spin Processing")
    p1, p2, p3, p4 = st.columns(4)
    blood_vol = p1.number_input("Blood Volume Drawn (mL) *", min_value=0.0, max_value=50.0, value=10.0, step=0.5)
    collected_by = p2.text_input("Blood Taken By (Name) *", placeholder="Phlebotomist / Nurse")
    transit_mins = p3.number_input("Cold-Chain Transit Time (mins)", min_value=0, max_value=1440, value=45)
    protocol_used = p4.text_input("Processing Protocol *", value="SOP-PLASMA-2SPIN-v1")

    s1, s2, s3, s4, s5 = st.columns(5)
    isolation_date = s1.date_input("Plasma Isolation Date *", value=col_date)
    spin1_time = s2.time_input("1st Spin Time (1600g)", value=datetime.now().time())
    spin2_time = s3.time_input("2nd Spin Time (12000rpm)", value=datetime.now().time())
    storage_time = s4.time_input("-80°C Cold Storage Time", value=datetime.now().time())
    freezer_loc = s5.text_input("Freezer / Rack / Box ID", placeholder="F1-R2-Box04")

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
    exclusion_triggered = ex1.checkbox("Exclusion Criterion Triggered?")
    exclusion_notes = ex2.text_input("Exclusion / Clinical Notes (if any)")

    st.subheader("D. Initial 20-Slot Aliquot Naming & Volume Setup")
    st.caption("Slot 1 = Tissue | Slot 2 = Buffy Coat | Slots 3–20 = Plasma Aliquots 1–18")
    grid_data = default_20_slot_grid()
    g_cols = st.columns(5)
    for idx in range(1, 21):
        slot_key = f"Slot_{idx}"
        with g_cols[(idx - 1) % 5]:
            lbl = st.text_input(f"Slot {idx}", value=grid_data[slot_key]["label"], key=f"new_lbl_{idx}")
            vol = st.number_input("Vol (uL)", min_value=0, max_value=5000, value=500 if 3 <= idx <= 10 else 0, step=50, key=f"new_vol_{idx}")
            grid_data[slot_key]["label"] = lbl
            grid_data[slot_key]["volume_ul"] = vol
            grid_data[slot_key]["status"] = "Stored" if vol > 0 else "Empty"

    baseline_details = {
        "plasma_isolation_date": str(isolation_date),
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

    if st.button("Save Clinical Intake & Run QC Check", type="primary"):
        db = SessionLocal()
        db_payload = {
            "patient_anon_id": anon_id.strip(),
            "patient_name": patient_name.strip(),
            "age": age,
            "sex": sex,
            "cohort": cohort,
            "collection_datetime": datetime.combine(col_date, col_time),
            "blood_volume_ml": blood_vol,
            "tube_type": tube_type,
            "collected_by": collected_by.strip(),
            "logged_by_email": current_user["email"],
            "cold_chain_transit_mins": transit_mins,
            "protocol_used": protocol_used.strip(),
            "first_spin_datetime": datetime.combine(isolation_date, spin1_time),
            "second_spin_datetime": datetime.combine(isolation_date, spin2_time),
            "cold_storage_datetime": datetime.combine(isolation_date, storage_time),
            "freezer_location": freezer_loc.strip(),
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
        extra = {"chk_consent": chk_consent, "chk_endoscopy": chk_endoscopy, "chk_therapy_negative": chk_therapy_negative}
        qc_status, missing_list = evaluate_qc_deficiencies(db_payload, extra)
        db_payload["qc_status"] = qc_status
        db_payload["missing_fields_summary"] = "; ".join(missing_list) if missing_list else "All Baseline Criteria Verified"

        if db.query(ClinicalIntakeRecord).filter_by(patient_anon_id=anon_id.strip()).first():
            st.error(f"Patient ID {anon_id.strip()} already exists. Nothing was saved.")
            db.close()
            return
        vault_json = {k: v for k, v in db_payload.items() if k != "patient_name"}
        vault_json["baseline_lab_values"] = baseline_details
        vault_ref = MultiAccountVaultRouter.sync_payload(
            "CLINICAL",
            f"{anon_id.strip() or 'UNASSIGNED'}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
            vault_json
        )
        db_payload["gdrive_clinical_file_id"] = vault_ref

        try:
            db.add(ClinicalIntakeRecord(**db_payload))
            db.commit()
            backup_after_commit()
            log_activity(current_user, "CREATE", "Clinical_Intake",
                         f"Created intake {anon_id.strip()} (cohort {cohort}, QC {qc_status}).")
            if qc_status == "Complete":
                st.success(f"Saved {anon_id}! QC Passed 100%. Synced to {vault_ref}")
            elif qc_status == "Excluded":
                st.warning(f"Saved {anon_id} as EXCLUDED. Synced to {vault_ref}")
            else:
                st.error(f"Saved {anon_id} with QC DEFICIENCIES for {current_user['email']}:\n- " + "\n- ".join(missing_list))
        except Exception as e:
            db.rollback()
            st.error(f"Database error: {e}")
        finally:
            db.close()