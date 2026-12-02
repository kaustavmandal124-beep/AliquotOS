import os
import string
from datetime import datetime
import streamlit as st
import pandas as pd
from database.models import (
    SessionLocal, ELNEntry, ELNVersionLog,
    BioEntity, ClinicalIntakeRecord
)
from storage_router.vault_router import MultiAccountVaultRouter
from database.models import backup_after_commit
from app.audit_logger import log_activity

ELN_ATTACH_DIR = os.path.join(".temp", "eln_attachments")
os.makedirs(ELN_ATTACH_DIR, exist_ok=True)

PLATE_DIMS = {
    "96-well (8 x 12)": (8, 12),
    "48-well (6 x 8)": (6, 8),
    "24-well (4 x 6)": (4, 6),
    "12-well (3 x 4)": (3, 4),
    "6-well (2 x 3)": (2, 3),
    "384-well (16 x 24)": (16, 24),
}


def _make_empty_plate_df(rows: int, cols: int) -> pd.DataFrame:
    row_labels = list(string.ascii_uppercase[:rows])
    col_labels = [str(c) for c in range(1, cols + 1)]
    return pd.DataFrame("", index=row_labels, columns=col_labels)


def render_notebook_editor(current_user: dict, selected_project: str, chosen_entry_label: str):
    db = SessionLocal()
    editing_existing = not chosen_entry_label.startswith("+ Create")
    existing_obj = None
    if editing_existing:
        exp_code_target = chosen_entry_label.split(":")[0]
        existing_obj = db.query(ELNEntry).filter_by(experiment_code=exp_code_target).first()

    reg_samples = [e.registry_id for e in db.query(BioEntity).all()]
    clin_samples = [c.patient_anon_id for c in db.query(ClinicalIntakeRecord).all()]
    all_sample_ids = ["None"] + sorted(list(set(reg_samples + clin_samples)))

    m1, m2, m3 = st.columns([1.2, 2, 1.3])
    exp_code = m1.text_input(
        "Experiment ID *",
        value=existing_obj.experiment_code if existing_obj else f"EXP-{datetime.now().strftime('%y%m%d-%H%M')}",
        disabled=editing_existing
    )
    exp_title = m2.text_input(
        "Notebook Title *",
        value=existing_obj.title if existing_obj else "",
        placeholder="e.g., Bisulfite Conversion & ddPCR Run 04"
    )
    default_idx = all_sample_ids.index(existing_obj.linked_sample_id) if (existing_obj and existing_obj.linked_sample_id in all_sample_ids) else 0
    linked_sample = m3.selectbox("Linked Sample ID", all_sample_ids, index=default_idx)

    # Pull parent-child lineage + prior notes for the selected sample
    if linked_sample != "None":
        with st.expander(f"Sample Lineage & Prior Notes for `{linked_sample}`", expanded=False):
            ent = db.query(BioEntity).filter_by(registry_id=linked_sample).first()
            if ent:
                parent_info = "Root Sample"
                if ent.parent_id:
                    p_obj = db.query(BioEntity).filter_by(id=ent.parent_id).first()
                    if p_obj:
                        parent_info = f"{p_obj.registry_id} ({p_obj.entity_type})"
                children = db.query(BioEntity).filter_by(parent_id=ent.id).all()
                child_str = ", ".join([f"{c.registry_id} ({c.entity_type})" for c in children]) or "None yet"
                st.markdown(f"**Parent:** `{parent_info}` | **Derivatives:** `{child_str}`")
            prior_notes = db.query(ELNEntry).filter(
                ELNEntry.linked_sample_id == linked_sample,
                ELNEntry.experiment_code != exp_code
            ).all()
            if prior_notes:
                for pn in prior_notes:
                    st.markdown(f"- **{pn.experiment_code} ({pn.title})** by `{pn.author_email}`: {(pn.content_markdown or '')[:160]}...")
            else:
                st.caption("No prior notebook entries linked to this sample yet.")

    t_notes, t_proto, t_results, t_attach = st.tabs([
        "Notes, Day Blocks & Well Plate",
        "Protocol & Change Log",
        "Results & Formula Table",
        "Attachments (Gels / Traces)"
    ])

    # ---------------------------------------------------------
    # TAB 1: NOTES, QUICK INSERT TOOLBAR & INLINE WELL PLATE
    # ---------------------------------------------------------
    with t_notes:
        b1, b2, b3, b4 = st.columns(4)
        buf_key = f"notes_buf_{exp_code}"
        plate_open_key = f"plate_open_{exp_code}"

        if buf_key not in st.session_state:
            st.session_state[buf_key] = existing_obj.content_markdown if existing_obj else ""
        if plate_open_key not in st.session_state:
            st.session_state[plate_open_key] = bool(existing_obj and existing_obj.well_plate_json and existing_obj.well_plate_json.get("grid"))

        if b1.button("+ Insert Day Header"):
            st.session_state[buf_key] += f"\n\n### 📅 {datetime.now().strftime('%A, %d %B %Y (%H:%M)')}\n- **Objective:** \n- **Observations:** \n"
        if b2.button("+ Insert QC Checkpoint"):
            st.session_state[buf_key] += "\n\n> **QC Checkpoint:** Qubit Conc = ___ ng/uL | Fragment Peak = ___ bp\n"
        if b3.button("+ Insert Well Plate"):
            st.session_state[plate_open_key] = True
            if "[Well Plate Attached Below]" not in st.session_state[buf_key]:
                st.session_state[buf_key] += "\n\n**[Well Plate Layout Attached Below]**\n"
        if b4.button("+ Tag Collaborator (@mention)"):
            st.session_state[buf_key] += " @Dr_Shalini @Kuntal "

        notes_text = st.text_area(
            "Experiment Notes (Markdown + @mentions)",
            value=st.session_state[buf_key],
            height=220,
            key=f"ta_{exp_code}"
        )
        st.session_state[buf_key] = notes_text

        # Inline Interactive Well Plate Block (Benchling-style)
        plate_meta = existing_obj.well_plate_json if (existing_obj and existing_obj.well_plate_json) else {}
        if st.session_state[plate_open_key]:
            st.markdown("---")
            st.subheader("Interactive Experiment Well Plate")
            p_c1, p_c2, p_c3 = st.columns([1.3, 1.7, 1])
            saved_fmt = plate_meta.get("format", "96-well (8 x 12)")
            fmt_list = list(PLATE_DIMS.keys())
            plate_size = p_c1.selectbox(
                "Plate Format",
                fmt_list,
                index=fmt_list.index(saved_fmt) if saved_fmt in fmt_list else 0,
                key=f"pfmt_{exp_code}"
            )
            plate_title = p_c2.text_input(
                "Plate Name / Assay Label",
                value=plate_meta.get("summary", "ddPCR / Bisulfite Plate 01"),
                key=f"pttl_{exp_code}"
            )
            if p_c3.button("Remove Plate Block", key=f"rm_plt_{exp_code}"):
                st.session_state[plate_open_key] = False
                plate_meta = {}
                st.rerun()

            n_rows, n_cols = PLATE_DIMS[plate_size]
            saved_grid = plate_meta.get("grid")
            if saved_grid and plate_meta.get("format") == plate_size:
                plate_df = pd.DataFrame(saved_grid)
            else:
                plate_df = _make_empty_plate_df(n_rows, n_cols)

            st.caption("Click any well (e.g., A1, B4) to type Sample ID, Control (`NTC`, `100% Meth`, `0% Unmeth`), or dilution:")
            edited_plate_df = st.data_editor(plate_df, use_container_width=True, key=f"pedit_{exp_code}_{plate_size}")
            plate_meta = {
                "format": plate_size,
                "summary": plate_title,
                "grid": edited_plate_df.to_dict()
            }

    # ---------------------------------------------------------
    # TAB 2: PROTOCOL & CHANGE SUMMARY
    # ---------------------------------------------------------
    with t_proto:
        tpl = st.selectbox(
            "Load Standard SOP Template",
            ["Keep Current", "QIAamp Circulating Nucleic Acid Extraction", "EZ DNA Methylation-Gold Bisulfite Conversion", "ddPCR Methylation Assay Setup"]
        )
        default_proto = existing_obj.protocol_text if (existing_obj and existing_obj.protocol_text) else (
            "1. Thaw plasma aliquots on ice.\n2. Lyse with Proteinase K at 60°C for 30 min.\n3. Elute cfDNA in 35 uL AVE buffer."
        )
        if tpl != "Keep Current" and not (existing_obj and existing_obj.protocol_text):
            default_proto = f"### SOP: {tpl}\n1. Prepare fresh reagents.\n2. Include 100% Methylated, 0% Unmethylated, and NTC controls.\n3. Log lot numbers."
        protocol_text = st.text_area("Step-by-Step Protocol", value=default_proto, height=200)
        change_summary = st.text_input(
            "Revision Summary (Who changed what) *",
            value="Initial creation" if not existing_obj else "Updated protocol/notes/plate"
        )

    # ---------------------------------------------------------
    # TAB 3: FORMULA RESULTS / MASTER-MIX TABLE
    # ---------------------------------------------------------
    with t_results:
        st.caption("Edit `1x_uL` and `Reactions` — `Total_MasterMix_uL` calculates automatically.")
        default_rows = existing_obj.results_table_json if (existing_obj and existing_obj.results_table_json) else [
            {"Reagent": "2X ddPCR Supermix (No dUTP)", "1x_uL": 10.0, "Reactions": 10, "Notes": "Bio-Rad"},
            {"Reagent": "Forward + Reverse Primer Mix", "1x_uL": 1.8, "Reactions": 10, "Notes": "900 nM"},
            {"Reagent": "FAM/HEX Probe Mix", "1x_uL": 0.5, "Reactions": 10, "Notes": "250 nM"},
            {"Reagent": "Bisulfite cfDNA Template", "1x_uL": 5.0, "Reactions": 10, "Notes": "Sample"},
            {"Reagent": "Nuclease-Free Water", "1x_uL": 2.7, "Reactions": 10, "Notes": "QS 20 uL"},
        ]
        edited_df = st.data_editor(pd.DataFrame(default_rows), num_rows="dynamic", use_container_width=True)
        if "1x_uL" in edited_df.columns and "Reactions" in edited_df.columns:
            edited_df["Total_MasterMix_uL"] = pd.to_numeric(edited_df["1x_uL"], errors="coerce").fillna(0) * pd.to_numeric(edited_df["Reactions"], errors="coerce").fillna(0)
            st.dataframe(edited_df, use_container_width=True)

    # ---------------------------------------------------------
    # TAB 4: ATTACHMENTS
    # ---------------------------------------------------------
    with t_attach:
        uploaded_imgs = st.file_uploader("Attach Gel Photos, Bioanalyzer Traces, or CSVs", type=["png", "jpg", "jpeg", "pdf", "csv"], accept_multiple_files=True)
        saved_attach = list(existing_obj.attachments_json or []) if existing_obj else []
        if uploaded_imgs:
            for f_obj in uploaded_imgs:
                f_path = os.path.join(ELN_ATTACH_DIR, f"{exp_code}_{f_obj.name}")
                with open(f_path, "wb") as f:
                    f.write(f_obj.getbuffer())
                ref = MultiAccountVaultRouter.upload_file("ELN", f_path)
                keep = ref if ref.startswith("gdrive://") else f_path
                if keep not in saved_attach:
                    saved_attach.append(keep)
        for ap in saved_attach:
            st.caption(f"📎 `{os.path.basename(ap)}`")
            if ap.lower().endswith((".png", ".jpg", ".jpeg")) and os.path.exists(ap):
                st.image(ap, width=260)

    # ---------------------------------------------------------
    # SAVE ENTRY & RECORD VERSION HISTORY
    # ---------------------------------------------------------
    if st.button("Save Notebook Entry & Log Version", type="primary"):
        if not exp_title.strip():
            st.error("Please enter a Notebook Title.")
        else:
            new_ver = (existing_obj.version_number + 1) if existing_obj else 1
            results_records = edited_df.to_dict(orient="records")

            eln_snapshot = {
                "project_name": selected_project,
                "experiment_code": exp_code.strip(),
                "title": exp_title.strip(),
                "author_email": current_user["email"],
                "linked_sample_id": None if linked_sample == "None" else linked_sample,
                "protocol_text": protocol_text,
                "content_markdown": notes_text,
                "results_table": results_records,
                "well_plate": plate_meta,
                "version": new_ver
            }
            vault_ref = MultiAccountVaultRouter.sync_payload(
                "ELN", f"{selected_project}_{exp_code.strip()}_v{new_ver}.json", eln_snapshot
            )

            if existing_obj:
                existing_obj.title = exp_title.strip()
                existing_obj.linked_sample_id = None if linked_sample == "None" else linked_sample
                existing_obj.protocol_text = protocol_text
                existing_obj.content_markdown = notes_text
                existing_obj.results_table_json = results_records
                existing_obj.well_plate_json = plate_meta
                existing_obj.attachments_json = saved_attach
                existing_obj.version_number = new_ver
                existing_obj.gdrive_eln_file_id = vault_ref
            else:
                db.add(ELNEntry(
                    project_name=selected_project,
                    experiment_code=exp_code.strip(),
                    title=exp_title.strip(),
                    author_email=current_user["email"],
                    linked_sample_id=None if linked_sample == "None" else linked_sample,
                    protocol_text=protocol_text,
                    content_markdown=notes_text,
                    results_table_json=results_records,
                    well_plate_json=plate_meta,
                    attachments_json=saved_attach,
                    comments_json=[],
                    version_number=1,
                    gdrive_eln_file_id=vault_ref
                ))

            db.add(ELNVersionLog(
                experiment_code=exp_code.strip(),
                version_number=new_ver,
                edited_by=f"{current_user['name']} ({current_user['email']})",
                change_summary=change_summary.strip() or "Updated entry",
                protocol_snapshot=protocol_text,
                notes_snapshot=notes_text
            ))
            db.commit()
            backup_after_commit()
            log_activity(current_user, "UPDATE" if existing_obj else "CREATE", "ELN",
                         f"{exp_code.strip()} v{new_ver}: {change_summary.strip() or 'Updated entry'}")
            st.success(f"Saved `{exp_code}` (v{new_ver})! Synced to {vault_ref}")
            st.rerun()

    db.close()
    return exp_code