import os
from datetime import datetime
import pandas as pd
import streamlit as st
from database.models import (
    SessionLocal, ClinicalIntakeRecord, BioEntity, backup_after_commit
)
from app.audit_logger import log_activity
from app.pii_crypto import encrypt_pii, render_pii, is_visitor_session
from modules.clinical_intake.intake_form import evaluate_qc_deficiencies, _save_files

PROJECT_COLOR_PALETTE = {
    "Teal (Screening / Active)": {"bg": "#E0F2F1", "fg": "#0F5C66", "border": "#0F5C66"},
    "Brick Red (Priority / Urgent)": {"bg": "#FDECEA", "fg": "#A63A32", "border": "#A63A32"},
    "Amber Gold (Extraction / Prep)": {"bg": "#FEF5E7", "fg": "#9A6700", "border": "#D48806"},
    "Emerald Green (Validated / Ready)": {"bg": "#E8F8F5", "fg": "#117864", "border": "#1ABC9C"},
    "Royal Blue (Bisulfite / PCR)": {"bg": "#EBF5FB", "fg": "#1B4F72", "border": "#2E86C1"},
    "Plum Purple (MRD / Follow-Up)": {"bg": "#F5EEF8", "fg": "#5B2C6F", "border": "#8E44AD"},
    "Slate Gray (Unassigned / Hold)": {"bg": "#F2F4F4", "fg": "#424949", "border": "#7F8C8D"},
}

DEFAULT_PROJECTS = [
    "Unassigned",
    "Screening",
    "cfDNA Extraction",
    "Bisulfite Conversion",
    "qPCR / dPCR Validation",
    "MRD Follow-Up",
]


def _get_color_style(color_label: str) -> dict:
    return PROJECT_COLOR_PALETTE.get(color_label, PROJECT_COLOR_PALETTE["Slate Gray (Unassigned / Hold)"])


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
        st.caption("No supporting photos or files uploaded yet for this patient. Upload them in the left drawer.")


def render_patient_excel_and_drawer(current_user: dict):
    st.subheader("Patient Master Sheet, Project Clubbing & Slide-Out Clinical / Photo Editor")
    st.caption("Group samples into color-coded projects/stages (e.g., Screening, cfDNA Extraction, qPCR) and click any row to slide out patient details and supporting photos.")

    db = SessionLocal()
    records = db.query(ClinicalIntakeRecord).order_by(ClinicalIntakeRecord.created_at.desc()).all()
    if not records:
        st.info("No clinical patient records available yet.")
        db.close()
        return

    # Collect all existing custom project names across records
    discovered_projects = set(DEFAULT_PROJECTS)
    for r in records:
        l_meta = (r.aliquot_grid or {}).get("_baseline_lab_values", {})
        p_name = str(l_meta.get("project_club", "")).strip()
        if p_name:
            discovered_projects.add(p_name)
    sorted_projects = sorted(discovered_projects)

    # -----------------------------------------------------------------
    # 1. BULK PROJECT / STAGE CLUBBING & COLOR-CODING BAR
    # -----------------------------------------------------------------
    if not is_visitor_session(current_user):
        b1, b2, b3 = st.columns([1.4, 1.4, 1.2])
        preset_proj = b1.selectbox("Choose Existing Project / Stage", ["+ Create New Project Name..."] + sorted_projects, key="bulk_proj_preset")
        custom_proj = b2.text_input(
            "Project / Stage Name",
            value="" if preset_proj == "+ Create New Project Name..." else preset_proj,
            placeholder="e.g., Screening, Batch-1 cfDNA, CRC-Stage-II",
            key="bulk_proj_name",
        )
        chosen_color = b3.selectbox("Project Color Tag", list(PROJECT_COLOR_PALETTE.keys()), key="bulk_proj_color")

        sample_choices = [f"{r.patient_anon_id} ({render_pii(r.patient_name, r.patient_anon_id, current_user)} - {r.cohort})" for r in records]
        selected_samples = st.multiselect(
            "Select Samples to Club into This Project / Stage",
            sample_choices,
            key="bulk_proj_samples",
        )
        stage_desc_note = st.text_input(
            "Stage Description / Purpose (shown in table & slide-out drawer)",
            placeholder="e.g., Primary screening plasma batch scheduled for QIAamp cfDNA isolation",
            key="bulk_proj_desc",
        )

        if st.button("Assign Project & Color Code to Selected Samples", type="primary", key="btn_bulk_assign_proj"):
            final_proj = custom_proj.strip()
            if not final_proj:
                st.error("Enter or select a Project / Stage Name.")
            elif not selected_samples:
                st.error("Select at least one sample to club into this project.")
            else:
                target_ids = [s.split(" (")[0].strip() for s in selected_samples]
                updated_cnt = 0
                for tid in target_ids:
                    rec_item = db.query(ClinicalIntakeRecord).filter_by(patient_anon_id=tid).first()
                    if rec_item:
                        g_copy = dict(rec_item.aliquot_grid or {})
                        l_copy = dict(g_copy.get("_baseline_lab_values") or {})
                        l_copy["project_club"] = final_proj
                        l_copy["project_color"] = chosen_color
                        if stage_desc_note.strip():
                            l_copy["project_stage_note"] = stage_desc_note.strip()
                        g_copy["_baseline_lab_values"] = l_copy
                        rec_item.aliquot_grid = g_copy

                        # Mirror project assignment onto BioEntity lineage root
                        ent = db.query(BioEntity).filter_by(registry_id=f"{tid}-RAW").first()
                        if ent:
                            ent.project_name = final_proj
                        updated_cnt += 1

                db.commit()
                backup_after_commit()
                log_activity(
                    current_user,
                    "UPDATE",
                    "Project_Clubbing",
                    f"Assigned {updated_cnt} sample(s) ({', '.join(target_ids)}) to project '{final_proj}' [{chosen_color}].",
                )
                st.success(f"Clubbed {updated_cnt} sample(s) into '{final_proj}'!")
                st.rerun()

    # -----------------------------------------------------------------
    # 2. FILTER BAR & COLOR-CODED EXCEL-LIKE MASTER TABLE
    # -----------------------------------------------------------------
    f1, f2 = st.columns([1.5, 2])
    filter_proj = f1.selectbox("Filter Table by Project / Stage", ["All Projects"] + sorted_projects, key="filter_sheet_proj")
    filter_text = f2.text_input("Quick Search (Sample ID, Patient Name, Cohort, or Stage Note)", key="filter_sheet_q")

    filtered_records = []
    for r in records:
        labs = (r.aliquot_grid or {}).get("_baseline_lab_values", {})
        p_club = labs.get("project_club") or "Unassigned"
        p_note = labs.get("project_stage_note") or ""
        if filter_proj != "All Projects" and p_club != filter_proj:
            continue
        search_blob = f"{r.patient_anon_id} {r.patient_name} {r.cohort} {p_club} {p_note}".lower()
        if filter_text.strip() and filter_text.strip().lower() not in search_blob:
            continue
        filtered_records.append(r)

    if not filtered_records:
        st.warning("No patient samples match the selected project or search filter.")
        db.close()
        return

    # Render color-coded Project Summary Chips above the Excel table
    proj_counts = {}
    for r in filtered_records:
        labs = (r.aliquot_grid or {}).get("_baseline_lab_values", {})
        p_name = labs.get("project_club") or "Unassigned"
        p_col = labs.get("project_color") or "Slate Gray (Unassigned / Hold)"
        proj_counts.setdefault((p_name, p_col), 0)
        proj_counts[(p_name, p_col)] += 1

    chips_html = '<div style="display:flex; flex-wrap:wrap; gap:8px; margin-bottom:10px;">'
    for (p_name, p_col), cnt in proj_counts.items():
        st_c = _get_color_style(p_col)
        chips_html += (
            f'<span style="background:{st_c["bg"]}; color:{st_c["fg"]}; border:1.5px solid {st_c["border"]}; '
            f'border-radius:14px; padding:3px 11px; font-size:12px; font-weight:700;">'
            f'{p_name}: {cnt} sample(s)</span>'
        )
    chips_html += "</div>"
    st.markdown(chips_html, unsafe_allow_html=True)

    table_rows = []
    row_bg_colors = []
    for r in filtered_records:
        labs = (r.aliquot_grid or {}).get("_baseline_lab_values", {})
        p_club = labs.get("project_club") or "Unassigned"
        p_col = labs.get("project_color") or "Slate Gray (Unassigned / Hold)"
        p_note = labs.get("project_stage_note") or "-"
        c_style = _get_color_style(p_col)
        row_bg_colors.append(c_style["bg"])

        table_rows.append({
            "Sample ID": r.patient_anon_id,
            "Project / Stage": p_club,
            "Color Tag": p_col.split(" (")[0],
            "Stage Description": p_note,
            "Patient Name": render_pii(r.patient_name, r.patient_anon_id, current_user),
            "Cohort": r.cohort,
            "Age/Sex": f"{r.age}/{r.sex}",
            "Blood (mL)": r.blood_volume_ml,
            "Freezer": r.freezer_location or "-",
            "CEA": (labs.get("CEA") or {}).get("value") or "-",
            "CA 19-9": (labs.get("CA 19-9") or {}).get("value") or "-",
            "Biopsy": "Done" if r.chk_biopsy else "Missing",
            "QC Status": r.qc_status,
            "Missing Items": r.missing_fields_summary or "-",
        })

    df_sheet = pd.DataFrame(table_rows)

    def _color_project_row(row):
        bg = row_bg_colors[row.name] if row.name < len(row_bg_colors) else "#FFFFFF"
        return [f"background-color: {bg}; color: #142022;" for _ in row]

    styled_df = df_sheet.style.apply(_color_project_row, axis=1)

    sel_event = st.dataframe(
        styled_df,
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="patient_excel_grid",
    )

    selected_rows = sel_event.selection.rows if (sel_event and hasattr(sel_event, "selection")) else []
    default_idx = selected_rows[0] if selected_rows else 0

    if is_visitor_session(current_user):
        st.caption("Visitor / Observer Mode: Patient names are replaced with in-house sample codes. Slide-out clinical editor and supporting evidence photos are restricted.")
        db.close()
        return

    id_list = [r.patient_anon_id for r in filtered_records]
    c_pick, c_toggle = st.columns([2.5, 1])
    chosen_id = c_pick.selectbox(
        "Active Patient Record (Click any colored row above or select here)",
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
    cur_proj = labs.get("project_club") or "Unassigned"
    cur_color = labs.get("project_color") or "Slate Gray (Unassigned / Hold)"
    cur_stage_note = labs.get("project_stage_note") or ""
    c_badge = _get_color_style(cur_color)

    # -----------------------------------------------------------------
    # 3. SLIDE-OUT LEFT PATIENT & SUPPORTING PHOTO DRAWER
    # -----------------------------------------------------------------
    if drawer_open:
        left_drawer, right_panel = st.columns([1.25, 1.35])

        with left_drawer:
            st.markdown(
                f"""
                <div class="aliquot-left-drawer" style="border-left: 7px solid {c_badge['border']};">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;">
                        <span style="font-size:11px; font-weight:800; color:#A63A32; text-transform:uppercase;">
                            Slide-Out Patient &amp; Evidence Drawer
                        </span>
                        <span style="background:{c_badge['bg']}; color:{c_badge['fg']}; border:1.5px solid {c_badge['border']};
                                     border-radius:12px; padding:2px 10px; font-size:11.5px; font-weight:800;">
                            Project: {cur_proj}
                        </span>
                    </div>
                    <div style="font-size:18px; font-weight:800; color:#0F5C66; margin-top:4px;">
                        {rec.patient_anon_id} - {render_pii(rec.patient_name, rec.patient_anon_id, current_user)}
                    </div>
                    <div style="font-size:12.5px; color:#142022; margin-top:3px;">
                        Cohort: <b>{rec.cohort}</b> | Age/Sex: <b>{rec.age}/{rec.sex}</b> | QC: <b>{rec.qc_status}</b>
                    </div>
                    <div style="font-size:12px; color:#3A4B4E; margin-top:4px;">
                        <b>Stage Description:</b> {cur_stage_note or 'No stage description added yet.'}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.write("")

            with st.form(f"edit_patient_form_{rec.patient_anon_id}"):
                st.markdown("#### Project / Stage Assignment & Color Tag")
                p_col1, p_col2 = st.columns(2)
                new_proj_name = p_col1.text_input(
                    "Project / Stage Name (e.g., Screening)",
                    value=cur_proj,
                )
                color_keys = list(PROJECT_COLOR_PALETTE.keys())
                new_proj_color = p_col2.selectbox(
                    "Row & Badge Color",
                    color_keys,
                    index=color_keys.index(cur_color) if cur_color in color_keys else len(color_keys) - 1,
                )
                new_stage_desc = st.text_input(
                    "Stage Description / Clinical Note",
                    value=cur_stage_note,
                    placeholder="Describe current experimental stage or cohort grouping...",
                )

                st.markdown("#### Edit Remaining Patient & Lab Details")
                e1, e2 = st.columns(2)
                new_name = e1.text_input("Patient Full Name", value=render_pii(rec.patient_name, rec.patient_anon_id, current_user))
                cohorts = ["Colon", "Rectal", "Colorectal", "Polyp", "Healthy Control"]
                new_cohort = e2.selectbox(
                    "Cohort",
                    cohorts,
                    index=cohorts.index(rec.cohort) if rec.cohort in cohorts else 0,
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

                if st.form_submit_button("Save Project, Details & Photos", type="primary", use_container_width=True):
                    rec.patient_name = encrypt_pii(new_name.strip()) if not is_visitor_session(current_user) else rec.patient_name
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

                    labs["project_club"] = new_proj_name.strip() or "Unassigned"
                    labs["project_color"] = new_proj_color
                    labs["project_stage_note"] = new_stage_desc.strip()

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

                    # Sync project assignment onto BioEntity lineage root
                    ent = db.query(BioEntity).filter_by(registry_id=f"{rec.patient_anon_id}-RAW").first()
                    if ent:
                        ent.project_name = labs["project_club"]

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
                        "pre_spin_mins": labs.get("timeline1_pre_spin_mins", 60),
                    }
                    qc_stat, miss_list = evaluate_qc_deficiencies(check_payload, extra)
                    rec.qc_status = qc_stat
                    rec.missing_fields_summary = "; ".join(miss_list) if miss_list else "All Baseline Criteria Verified"

                    db.commit()
                    backup_after_commit()
                    log_activity(
                        current_user,
                        "UPDATE",
                        "Patient_Drawer",
                        f"Updated {rec.patient_anon_id} | Project: {labs['project_club']} | QC: {qc_stat}.",
                    )
                    st.success(f"Saved {rec.patient_anon_id} under '{labs['project_club']}' ({qc_stat})!")
                    st.rerun()

        with right_panel:
            st.markdown("#### Supporting Clinical Evidence & Cold-Chain Summary")
            st.info(
                f"Project: {cur_proj} | Stage: {cur_stage_note or 'Not specified'} | "
                f"Freezer: {rec.freezer_location or 'Not set'} | "
                f"T1 Pre-Spin: {labs.get('timeline1_pre_spin_days', '-')}d | "
                f"T2 Post-2nd-Spin Cold-Chain: {labs.get('timeline2_post_spin2_to_freezer_mins', rec.cold_chain_transit_mins)} mins"
            )
            _render_evidence_gallery(labs)

    db.close()


