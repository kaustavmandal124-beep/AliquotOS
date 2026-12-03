import os
from datetime import datetime
import pandas as pd
import streamlit as st
from database.models import SessionLocal, ClinicalIntakeRecord, backup_after_commit
from storage_router.vault_router import MultiAccountVaultRouter
from app.audit_logger import log_activity
from modules.clinical_intake.intake_form import evaluate_qc_deficiencies, _save_files


def _render_evidence_gallery(labs: dict):
    """Displays all uploaded supporting images/files (CEA, CA 19-9, CBC, LFT, Consent, Imaging, Endoscopy, Biopsy)."""
    st.markdown("#### Uploaded Supporting Reports & Photos")
    found_any = False
    categories = [
        ("Consent", "Signed Informed Consent"),
        ("CBC", "CBC Report"),
        ("LFT", "LFT Report"),
        ("HIV", "HIV Report"),
        ("HCV", "HCV Report"),
        ("HBV", "HBV Report"),
        ("CEA", "CEA Tumor Marker Report"),
        ("CA 19-9", "CA 19-9 Tumor Marker Report"),
        ("Biopsy", "Histopathology / Biopsy Report"),
        ("Imaging", "Clinical Imaging"),
        ("Colonoscopy_Endoscopy", "Colonoscopy / Endoscopy"),
    ]
    for key, title in categories:
        entry = labs.get(key, {}) if isinstance(labs.get(key), dict) else {}
        ev_list = entry.get("evidence", []) or []
        val_txt = entry.get("value") or entry.get("brief") or ""
        if ev_list or val_txt:
            found_any = True
            st.markdown(f"**{title}**" + (f" - `{val_txt}`" if val_txt else ""))
            for ref in ev_list:
                if os.path.exists(ref) and ref.lower().endswith((".png", ".jpg", ".jpeg")):
                    st.image(ref, caption=os.path.basename(ref), use_container_width=True)
                elif ref.startswith("gdrive://"):
                    st.caption(f"Stored in Clinical Drive Vault: `{ref}`")
                else:
                    st.caption(f"Attached File: `{os.path.basename(ref)}`")
    if not found_any:
        st.caption("No supporting photos or files uploaded yet for this patient. Upload them below.")


def render_patient_excel_and_drawer(current_user: dict):
    st.subheader("Patient Master Sheet & Slide-Out Clinical / Photo Editor")
    st.caption("Click any row or choose a Sample ID to slide out full patient details, edit missing values, and view/upload CEA, CA 19-9, and biopsy photos.")

    db = SessionLocal()
    records = db.query(ClinicalIntakeRecord).order_by(ClinicalIntakeRecord.created_at.desc()).all()
    if not records:
        st.info("No clinical patient records available yet.")
        db.close()
        return

    # Excel-like overview table with row selection
    table_rows = []
    for r in records:
        labs = (r.aliquot_grid or {}).get("_baseline_lab_values", {})
        table_rows.append({
            "Sample ID": r.patient_anon_id,
            "Patient Name": r.patient_name,
            "Cohort": r.cohort,
            "Age": r.age,
            "Sex": r.sex,
            "Blood (mL)": r.blood_volume_ml,
            "Freezer": r.freezer_location or "-",
            "CEA": labs.get("CEA", {}).get("value") or "-",
            "CA 19-9": labs.get("CA 19-9", {}).get("value") or "-",
            "CBC": labs.get("CBC", {}).get("value") or ("Done" if r.chk_cbc else "Missing"),
            "LFT": labs.get("LFT", {}).get("value") or ("Done" if r.chk_lft else "Missing"),
            "Biopsy": "Done" if r.chk_biopsy else "Missing",
            "QC Status": r.qc_status,
            "Missing Items": r.missing_fields_summary or "-",
        })

    df_sheet = pd.DataFrame(table_rows)

    sel_event = st.dataframe(
        df_sheet,
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="patient_excel_grid",
    )

    selected_rows = sel_event.selection.rows if (sel_event and hasattr(sel_event, "selection")) else []
    default_idx = selected_rows[0] if selected_rows else 0

    id_list = [r.patient_anon_id for r in records]
    c_pick, c_toggle = st.columns([2.5, 1])
    chosen_id = c_pick.selectbox(
        "Active Patient Record (Click a table row above or select here)",
        id_list,
        index=min(default_idx, len(id_list) - 1),
        key="drawer_patient_selector",
    )
    drawer_open = c_toggle.toggle("Show Left Detail & Photo Drawer", value=True, key="toggle_left_drawer")

    rec = db.query(ClinicalIntakeRecord).filter_by(patient_anon_id=chosen_id).first()
    if not rec:
        db.close()
        return

    grid_obj = dict(rec.aliquot_grid or {})
    labs = dict(grid_obj.get("_baseline_lab_values") or {})

    if drawer_open:
        # Left slide-out drawer (left column) + Right Excel / Lab Summary (right column)
        left_drawer, right_panel = st.columns([1.25, 1.35])

        with left_drawer:
            st.markdown(
                f"""
                <div class="aliquot-left-drawer">
                    <div style="font-size:11px; font-weight:800; color:#A63A32; text-transform:uppercase;">
                        Slide-Out Patient &amp; Evidence Drawer
                    </div>
                    <div style="font-size:18px; font-weight:800; color:#0F5C66; margin-top:2px;">
                        {rec.patient_anon_id} - {rec.patient_name}
                    </div>
                    <div style="font-size:12.5px; color:#142022; margin-top:4px;">
                        Cohort: <b>{rec.cohort}</b> | Age/Sex: <b>{rec.age}/{rec.sex}</b> | QC: <b>{rec.qc_status}</b>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.write("")

            with st.form(f"edit_patient_form_{rec.patient_anon_id}"):
                st.markdown("#### Edit Remaining Patient & Lab Details")
                e1, e2 = st.columns(2)
                new_name = e1.text_input("Patient Full Name", value=rec.patient_name or "")
                new_cohort = e2.selectbox(
                    "Cohort",
                    ["Colon", "Rectal", "Colorectal", "Polyp", "Healthy Control"],
                    index=["Colon", "Rectal", "Colorectal", "Polyp", "Healthy Control"].index(rec.cohort)
                    if rec.cohort in ["Colon", "Rectal", "Colorectal", "Polyp", "Healthy Control"]
                    else 0,
                )
                e3, e4 = st.columns(2)
                new_age = e3.number_input("Age", min_value=1, max_value=120, value=int(rec.age or 50))
                new_freezer = e4.text_input("Freezer / Rack / Box", value=rec.freezer_location or "")

                st.markdown("**Lab Values & Checklists**")
                l1, l2 = st.columns(2)
                chk_cbc = l1.checkbox("CBC Verified", value=bool(rec.chk_cbc))
                val_cbc = l2.text_input("CBC Value", value=(labs.get("CBC") or {}).get("value", ""))

                l3, l4 = st.columns(2)
                chk_lft = l3.checkbox("LFT Verified", value=bool(rec.chk_lft))
                val_lft = l4.text_input("LFT Value", value=(labs.get("LFT") or {}).get("value", ""))

                l5, l6 = st.columns(2)
                chk_cea = l5.checkbox("CEA Verified", value=bool(rec.chk_cea))
                val_cea = l6.text_input("CEA (ng/mL)", value=(labs.get("CEA") or {}).get("value", ""))

                l7, l8 = st.columns(2)
                chk_ca199 = l7.checkbox("CA 19-9 Verified", value=bool(rec.chk_ca19_9))
                val_ca199 = l8.text_input("CA 19-9 (U/mL)", value=(labs.get("CA 19-9") or {}).get("value", ""))

                v1, v2, v3 = st.columns(3)
                chk_hiv = v1.checkbox("HIV", value=bool(rec.chk_hiv))
                chk_hcv = v2.checkbox("HCV", value=bool(rec.chk_hcv))
                chk_hbv = v3.checkbox("HBV", value=bool(rec.chk_hbv))

                c_b1, c_b2, c_b3 = st.columns(3)
                chk_biopsy = c_b1.checkbox("Biopsy", value=bool(rec.chk_biopsy))
                chk_consent = c_b2.checkbox("Consent", value=bool((labs.get("Consent") or {}).get("checked", False)))
                chk_endoscopy = c_b3.checkbox("Endoscopy", value=bool((labs.get("Colonoscopy_Endoscopy") or {}).get("checked", False)))

                chk_therapy = st.checkbox("Therapy Negative (Treatment-Naive)", value=bool(labs.get("therapy_negative", False)))

                st.markdown("**Add / Append Supporting Photos or PDFs**")
                up_cat = st.selectbox("Report Category", ["CEA", "CA 19-9", "CBC", "LFT", "Biopsy", "Consent", "Imaging", "Colonoscopy_Endoscopy"])
                new_files = st.file_uploader(
                    "Upload Report Photo / PDF",
                    type=["png", "jpg", "jpeg", "pdf"],
                    accept_multiple_files=True,
                    key=f"drawer_up_{rec.patient_anon_id}",
                )

                if st.form_submit_button("Save Updated Patient Details & Photos", type="primary", use_container_width=True):
                    rec.patient_name = new_name.strip()
                    rec.cohort = new_cohort
                    rec.age = int(new_age)
                    rec.freezer_location = new_freezer.strip()
                    rec.chk_cbc = chk_cbc
                    rec.chk_lft = chk_lft
                    rec.chk_cea = chk_cea
                    rec.chk_ca19_9 = chk_ca199
                    rec.chk_hiv = chk_hiv
                    rec.chk_hcv = chk_hcv
                    rec.chk_hbv = chk_hbv
                    rec.chk_biopsy = chk_biopsy

                    for k_name, v_str in [("CBC", val_cbc), ("LFT", val_lft), ("CEA", val_cea), ("CA 19-9", val_ca199)]:
                        entry = dict(labs.get(k_name) or {})
                        entry["value"] = v_str.strip()
                        labs[k_name] = entry

                    c_ent = dict(labs.get("Consent") or {})
                    c_ent["checked"] = chk_consent
                    labs["Consent"] = c_ent

                    e_ent = dict(labs.get("Colonoscopy_Endoscopy") or {})
                    e_ent["checked"] = chk_endoscopy
                    labs["Colonoscopy_Endoscopy"] = e_ent
                    labs["therapy_negative"] = chk_therapy

                    if new_files:
                        saved_refs = _save_files(new_files, f"{rec.patient_anon_id}_{up_cat}")
                        cat_obj = dict(labs.get(up_cat) or {})
                        prev_list = list(cat_obj.get("evidence") or [])
                        prev_list.extend(saved_refs)
                        cat_obj["evidence"] = prev_list
                        labs[up_cat] = cat_obj

                    grid_obj["_baseline_lab_values"] = labs
                    rec.aliquot_grid = grid_obj

                    check_payload = {
                        "patient_anon_id": rec.patient_anon_id,
                        "patient_name": rec.patient_name,
                        "age": rec.age,
                        "sex": rec.sex,
                        "cohort": rec.cohort,
                        "blood_volume_ml": rec.blood_volume_ml,
                        "tube_type": rec.tube_type,
                        "collected_by": rec.collected_by,
                        "protocol_used": rec.protocol_used or "",
                        "freezer_location": rec.freezer_location or "",
                        "cold_chain_transit_mins": rec.cold_chain_transit_mins,
                        "chk_cbc": rec.chk_cbc,
                        "chk_lft": rec.chk_lft,
                        "chk_hiv": rec.chk_hiv,
                        "chk_hcv": rec.chk_hcv,
                        "chk_hbv": rec.chk_hbv,
                        "chk_cea": rec.chk_cea,
                        "chk_ca19_9": rec.chk_ca19_9,
                        "chk_biopsy": rec.chk_biopsy,
                        "exclusion_triggered": rec.exclusion_triggered,
                    }
                    extra = {
                        "chk_consent": chk_consent,
                        "chk_endoscopy": chk_endoscopy,
                        "chk_therapy_negative": chk_therapy,
                        "storage_duration_days": labs.get("storage_duration_days", 365),
                    }
                    qc_stat, miss_list = evaluate_qc_deficiencies(check_payload, extra)
                    rec.qc_status = qc_stat
                    rec.missing_fields_summary = "; ".join(miss_list) if miss_list else "All Baseline Criteria Verified"

                    db.commit()
                    backup_after_commit()
                    log_activity(current_user, "UPDATE", "Patient_Drawer", f"Updated patient record & evidence for {rec.patient_anon_id}.")
                    st.success(f"Updated {rec.patient_anon_id} ({qc_stat})!")
                    st.rerun()

        with right_panel:
            st.markdown("#### Supporting Clinical Evidence & Cold-Chain Summary")
            st.info(
                f"Freezer: {rec.freezer_location or 'Not set'} | "
                f"Stored: {labs.get('storage_start_datetime', '-')} -> {labs.get('storage_until_datetime', '-')} | "
                f"T1 Pre-Spin: {labs.get('timeline1_pre_spin_days', '-')}d | T2 Post-2nd-Spin Cold-Chain: {labs.get('timeline2_post_spin2_to_freezer_mins', rec.cold_chain_transit_mins)} mins"
            )
            _render_evidence_gallery(labs)

    db.close()

