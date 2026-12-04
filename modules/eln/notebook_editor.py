import os
import json
import string
from datetime import datetime
import streamlit as st
import pandas as pd
from database.models import (
    SessionLocal, ELNEntry, ELNVersionLog,
    BioEntity, ClinicalIntakeRecord, ProjectWorkspace,
    backup_after_commit
)
from storage_router.vault_router import MultiAccountVaultRouter
from app.audit_logger import log_activity
from app.pii_crypto import is_visitor_session

ELN_ATTACH_DIR = os.path.join(".temp", "eln_attachments")
os.makedirs(ELN_ATTACH_DIR, exist_ok=True)

TEMPLATE_STORE_KEY = "__ELN_TEMPLATE_LIBRARY__"

PLATE_DIMS = {
    "96-well (8 x 12)": (8, 12),
    "48-well (6 x 8)": (6, 8),
    "24-well (4 x 6)": (4, 6),
    "12-well (3 x 4)": (3, 4),
    "6-well (2 x 3)": (2, 3),
    "384-well (16 x 24)": (16, 24),
}

DEFAULT_FORMULA_ROWS = [
    {"Reagent": "2X ddPCR Supermix (No dUTP)", "1x_uL": 10.0, "Reactions": 10, "Notes": "Bio-Rad"},
    {"Reagent": "Forward + Reverse Primer Mix", "1x_uL": 1.8, "Reactions": 10, "Notes": "900 nM"},
    {"Reagent": "FAM/HEX Probe Mix", "1x_uL": 0.5, "Reactions": 10, "Notes": "250 nM"},
    {"Reagent": "Bisulfite cfDNA Template", "1x_uL": 5.0, "Reactions": 10, "Notes": "Sample"},
    {"Reagent": "Nuclease-Free Water", "1x_uL": 2.7, "Reactions": 10, "Notes": "QS 20 uL"},
]

BUILTIN_TEMPLATES = {
    "QIAamp ccfDNA Extraction Log": {
        "kind": "text",
        "text": (
            "\n### QIAamp MinElute ccfDNA Extraction\n"
            "- **Input Plasma Volume:** ___ mL\n"
            "- **Carrier RNA Added:** Yes / No\n"
            "- **Elution Buffer & Volume:** ___ uL AVE\n"
            "- **Qubit dsDNA HS Conc:** ___ ng/uL\n"
        ),
        "table": None,
    },
    "Bisulfite Conversion & Recovery Table": {
        "kind": "table",
        "text": "\n**[Bisulfite Conversion Tracking Table Attached Below]**\n",
        "table": [
            {"Sample_ID": "", "Input_cfDNA_ng": "", "Kit_Lot": "", "Elution_uL": "15", "Post_BS_ng_uL": "", "Notes": ""},
            {"Sample_ID": "", "Input_cfDNA_ng": "", "Kit_Lot": "", "Elution_uL": "15", "Post_BS_ng_uL": "", "Notes": ""},
        ],
    },
    "qPCR / dPCR Methylation Run Sheet": {
        "kind": "table",
        "text": "\n**[qPCR / dPCR Methylation Run Table Attached Below]**\n",
        "table": [
            {"Well": "A1", "Sample_ID": "100% Meth Ctrl", "Target_Gene": "", "Ct_FAM": "", "Ct_HEX": "", "Call": "Positive"},
            {"Well": "A2", "Sample_ID": "0% Unmeth Ctrl", "Target_Gene": "", "Ct_FAM": "", "Ct_HEX": "", "Call": "Negative"},
            {"Well": "A3", "Sample_ID": "NTC", "Target_Gene": "", "Ct_FAM": "", "Ct_HEX": "", "Call": "Clean"},
            {"Well": "A4", "Sample_ID": "", "Target_Gene": "", "Ct_FAM": "", "Ct_HEX": "", "Call": ""},
        ],
    },
}


def _make_empty_plate_df(rows: int, cols: int) -> pd.DataFrame:
    row_labels = list(string.ascii_uppercase[:rows])
    col_labels = [str(c) for c in range(1, cols + 1)]
    return pd.DataFrame("", index=row_labels, columns=col_labels)


def _load_saved_templates(db) -> dict:
    templates = dict(BUILTIN_TEMPLATES)
    rec = db.query(ProjectWorkspace).filter_by(project_name=TEMPLATE_STORE_KEY).first()
    if rec and rec.description:
        try:
            custom = json.loads(rec.description)
            if isinstance(custom, dict):
                templates.update(custom)
        except Exception:
            pass
    return templates


def _save_custom_template(db, tpl_name: str, kind: str, text_body: str, table_rows: list[dict] | None):
    rec = db.query(ProjectWorkspace).filter_by(project_name=TEMPLATE_STORE_KEY).first()
    existing = {}
    if rec and rec.description:
        try:
            existing = json.loads(rec.description)
        except Exception:
            existing = {}

    existing[tpl_name] = {
        "kind": kind,
        "text": text_body,
        "table": table_rows,
    }
    serialized = json.dumps(existing)
    if rec:
        rec.description = serialized
    else:
        db.add(ProjectWorkspace(
            project_name=TEMPLATE_STORE_KEY,
            description=serialized,
            lead_email="pdtect@gmail.com",
        ))
    db.commit()
    backup_after_commit()


def render_notebook_editor(current_user: dict, selected_project: str, chosen_entry_label: str):
    db = SessionLocal()
    visitor_mode = is_visitor_session(current_user)

    editing_existing = not chosen_entry_label.startswith("+ Create")
    existing_obj = None
    if editing_existing:
        exp_code_target = chosen_entry_label.split(":")[0]
        existing_obj = db.query(ELNEntry).filter_by(experiment_code=exp_code_target).first()

    all_entities = db.query(BioEntity).order_by(BioEntity.registry_id).all()
    reg_samples = [e.registry_id for e in all_entities]
    clin_samples = [c.patient_anon_id for c in db.query(ClinicalIntakeRecord).all()]
    all_sample_ids = ["None"] + sorted(list(set(reg_samples + clin_samples)))

    m1, m2, m3 = st.columns([1.2, 2, 1.3])
    exp_code = m1.text_input(
        "Experiment ID",
        value=existing_obj.experiment_code if existing_obj else f"EXP-{datetime.now().strftime('%y%m%d-%H%M')}",
        disabled=editing_existing,
    )
    exp_title = m2.text_input(
        "Notebook Title",
        value=existing_obj.title if existing_obj else "",
        placeholder="e.g., Bisulfite Conversion & ddPCR Run 04",
        disabled=visitor_mode,
    )
    default_idx = (
        all_sample_ids.index(existing_obj.linked_sample_id)
        if (existing_obj and existing_obj.linked_sample_id in all_sample_ids)
        else 0
    )
    linked_sample = m3.selectbox("Primary Linked Sample ID", all_sample_ids, index=default_idx, disabled=visitor_mode)

    plate_meta = dict(existing_obj.well_plate_json or {}) if (existing_obj and existing_obj.well_plate_json) else {}
    saved_tagged_samples = list(plate_meta.get("tagged_samples") or [])

    # ---------------------------------------------------------
    # SAMPLE TAGGING & DIRECT PARENT -> CHILD DERIVATIVE BUILDER
    # ---------------------------------------------------------
    with st.expander("Tag Samples & Register Parent -> Child Derivatives Directly to Database", expanded=False):
        tagged_samples = st.multiselect(
            "Tag Additional Samples Used in This Notebook Entry",
            [s for s in all_sample_ids if s != "None"],
            default=[s for s in saved_tagged_samples if s in all_sample_ids],
            disabled=visitor_mode,
            key=f"eln_tagged_{exp_code}",
        )

        if linked_sample != "None":
            ent = db.query(BioEntity).filter_by(registry_id=linked_sample).first()
            if ent:
                parent_info = "Root Sample"
                if ent.parent_id:
                    p_obj = db.query(BioEntity).filter_by(id=ent.parent_id).first()
                    if p_obj:
                        parent_info = f"{p_obj.registry_id} ({p_obj.entity_type})"
                children = db.query(BioEntity).filter_by(parent_id=ent.id).all()
                child_str = ", ".join([f"{c.registry_id} ({c.entity_type})" for c in children]) or "None yet"
                st.markdown(f"**Current Sample Lineage (`{linked_sample}`):** Parent = `{parent_info}` | Children = `{child_str}`")

        if not visitor_mode:
            st.markdown("---")
            st.markdown("**Create New Child Derivative Sample Directly in Database**")
            d1, d2, d3, d4 = st.columns([1.2, 1.3, 1.4, 1.1])
            parent_choices = reg_samples if reg_samples else [s for s in clin_samples]
            default_p_idx = (
                parent_choices.index(linked_sample)
                if linked_sample in parent_choices
                else (parent_choices.index(f"{linked_sample}-RAW") if f"{linked_sample}-RAW" in parent_choices else 0)
            ) if parent_choices else 0

            parent_reg = d1.selectbox(
                "Parent Sample ID",
                parent_choices if parent_choices else ["No Parent Samples Yet"],
                index=default_p_idx,
                key=f"deriv_parent_{exp_code}",
            )
            deriv_type = d2.selectbox(
                "Child Derivative Type",
                ["cfDNA_Extract", "Bisulfite_Converted_DNA", "qPCR_Library", "dPCR_Reaction_Pool", "gDNA_Extract", "Custom_Derivative"],
                key=f"deriv_type_{exp_code}",
            )
            suggested_child = f"{parent_reg}-cfDNA1" if parent_choices else "SAMPLE-DERIV-01"
            child_reg_id = d3.text_input(
                "New Child Sample Code / ID",
                value=suggested_child,
                key=f"deriv_child_id_{exp_code}",
            )
            child_vol_conc = d4.text_input(
                "Volume / Conc",
                placeholder="e.g., 35 uL | 1.8 ng/uL",
                key=f"deriv_meta_{exp_code}",
            )
            child_desc_name = st.text_input(
                "Child Sample Label / Description",
                placeholder="e.g., Eluted cfDNA from 2 mL Colon plasma (QIAamp MinElute)",
                key=f"deriv_name_{exp_code}",
            )

            if st.button("Create Parent -> Child Derivative in Database", type="secondary", key=f"btn_create_deriv_{exp_code}"):
                clean_child = child_reg_id.strip()
                if not parent_choices or parent_reg == "No Parent Samples Yet":
                    st.error("Create or log a parent sample first before deriving a child sample.")
                elif not clean_child:
                    st.error("Enter a Child Sample Code / ID.")
                elif db.query(BioEntity).filter_by(registry_id=clean_child).first():
                    st.error(f"Sample ID `{clean_child}` already exists in the database.")
                else:
                    parent_obj = db.query(BioEntity).filter_by(registry_id=parent_reg).first()
                    if not parent_obj:
                        clin_obj = db.query(ClinicalIntakeRecord).filter_by(patient_anon_id=parent_reg).first()
                        parent_obj = BioEntity(
                            registry_id=parent_reg,
                            name=f"{parent_reg} - Primary Sample",
                            entity_type="Primary_Clinical_Sample",
                            project_name=selected_project,
                            metadata_json={"cohort": clin_obj.cohort if clin_obj else selected_project},
                        )
                        db.add(parent_obj)
                        db.flush()

                    new_child = BioEntity(
                        registry_id=clean_child,
                        name=child_desc_name.strip() or f"{clean_child} ({deriv_type})",
                        entity_type=deriv_type,
                        project_name=selected_project,
                        parent_id=parent_obj.id,
                        metadata_json={
                            "derived_in_eln": exp_code.strip(),
                            "parent_registry_id": parent_reg,
                            "volume_conc": child_vol_conc.strip(),
                            "notes": child_desc_name.strip(),
                        },
                    )
                    db.add(new_child)
                    db.commit()
                    backup_after_commit()
                    log_activity(
                        current_user,
                        "CREATE",
                        "ELN_Sample_Derivative",
                        f"Derived child sample '{clean_child}' ({deriv_type}) from parent '{parent_reg}' inside {exp_code}.",
                    )
                    if clean_child not in tagged_samples:
                        tagged_samples.append(clean_child)
                    st.success(f"Created derivative `{clean_child}` under parent `{parent_reg}` in the database!")
                    st.rerun()

    # 3 Clean Tabs (Formula/Results Table is now an inline insertable block inside Tab 1)
    t_notes, t_proto, t_attach = st.tabs([
        "Notes, Templates & Insertable Tables",
        "Protocol & Change Log",
        "Attachments (Gels / Traces)",
    ])

    # ---------------------------------------------------------
    # TAB 1: NOTES, 1-CLICK TEMPLATES & INLINE INSERTABLE TABLES
    # ---------------------------------------------------------
    with t_notes:
        buf_key = f"notes_buf_{exp_code}"
        plate_open_key = f"plate_open_{exp_code}"
        ctable_open_key = f"ctable_open_{exp_code}"
        ctable_df_key = f"ctable_df_{exp_code}"
        ftable_open_key = f"ftable_open_{exp_code}"
        ftable_df_key = f"ftable_df_{exp_code}"

        if buf_key not in st.session_state:
            st.session_state[buf_key] = existing_obj.content_markdown if existing_obj else ""
        if plate_open_key not in st.session_state:
            st.session_state[plate_open_key] = bool(plate_meta.get("grid"))
        if ctable_open_key not in st.session_state:
            st.session_state[ctable_open_key] = bool(plate_meta.get("custom_table"))
        if ftable_open_key not in st.session_state:
            st.session_state[ftable_open_key] = bool(existing_obj and existing_obj.results_table_json)

        if ctable_df_key not in st.session_state:
            saved_ct = plate_meta.get("custom_table")
            if saved_ct and isinstance(saved_ct, list) and len(saved_ct) > 0:
                st.session_state[ctable_df_key] = pd.DataFrame(saved_ct)
            else:
                st.session_state[ctable_df_key] = pd.DataFrame([
                    {"Sample_Code": "", "Parameter_1": "", "Parameter_2": "", "Result_Notes": ""},
                    {"Sample_Code": "", "Parameter_1": "", "Parameter_2": "", "Result_Notes": ""},
                ])

        if ftable_df_key not in st.session_state:
            saved_ft = existing_obj.results_table_json if (existing_obj and existing_obj.results_table_json) else DEFAULT_FORMULA_ROWS
            clean_ft = [{k: v for k, v in r.items() if k != "Total_MasterMix_uL"} for r in saved_ft]
            st.session_state[ftable_df_key] = pd.DataFrame(clean_ft if clean_ft else DEFAULT_FORMULA_ROWS)

        # Row 1: 1-Click Reusable Typing & Table Template Bar
        templates_dict = _load_saved_templates(db)
        if not visitor_mode:
            t_col1, t_col2 = st.columns([2.6, 1.2])
            chosen_tpl = t_col1.selectbox(
                "1-Click Typing / Table Template Library",
                list(templates_dict.keys()),
                key=f"sel_tpl_{exp_code}",
            )
            if t_col2.button("Insert Selected Template", type="secondary", use_container_width=True, key=f"btn_ins_tpl_{exp_code}"):
                tpl_obj = templates_dict[chosen_tpl]
                if tpl_obj.get("text"):
                    st.session_state[buf_key] += tpl_obj["text"]
                if tpl_obj.get("table"):
                    st.session_state[ctable_df_key] = pd.DataFrame(tpl_obj["table"])
                    st.session_state[ctable_open_key] = True
                st.rerun()

            # Row 2: Inline Block Insertion Toolbar (Custom Table, Master-Mix Formula Table, Well Plate, Day Header, QC)
            b1, b2, b3, b4, b5 = st.columns(5)
            if b1.button("+ Insert Custom Table", use_container_width=True, key=f"btn_open_ctbl_{exp_code}"):
                st.session_state[ctable_open_key] = True
                if "[Custom Data Table Attached Below]" not in st.session_state[buf_key]:
                    st.session_state[buf_key] += "\n\n**[Custom Data Table Attached Below]**\n"
                st.rerun()
            if b2.button("+ Insert Formula Table", use_container_width=True, key=f"btn_open_ftbl_{exp_code}"):
                st.session_state[ftable_open_key] = True
                if "[Master-Mix / Formula Table Attached Below]" not in st.session_state[buf_key]:
                    st.session_state[buf_key] += "\n\n**[Master-Mix / Formula Table Attached Below]**\n"
                st.rerun()
            if b3.button("+ Insert Well Plate", use_container_width=True, key=f"btn_plt_{exp_code}"):
                st.session_state[plate_open_key] = True
                if "[Well Plate Layout Attached Below]" not in st.session_state[buf_key]:
                    st.session_state[buf_key] += "\n\n**[Well Plate Layout Attached Below]**\n"
                st.rerun()
            if b4.button("+ Insert Day Header", use_container_width=True, key=f"btn_day_{exp_code}"):
                st.session_state[buf_key] += f"\n\n### {datetime.now().strftime('%A, %d %B %Y (%H:%M)')}\n- **Objective:** \n- **Observations:** \n"
                st.rerun()
            if b5.button("+ Insert QC Block", use_container_width=True, key=f"btn_qc_{exp_code}"):
                st.session_state[buf_key] += "\n\n> **QC Checkpoint:** Qubit Conc = ___ ng/uL | Fragment Peak = ___ bp\n"
                st.rerun()

        notes_text = st.text_area(
            "Experiment Notes (Markdown + @mentions)",
            value=st.session_state[buf_key],
            height=210,
            key=f"ta_{exp_code}",
            disabled=visitor_mode,
        )
        st.session_state[buf_key] = notes_text

        # ---------------------------------------------------------
        # INSERTABLE BLOCK A: CUSTOM MULTI-CELL TABLE (Add Rows / Columns / Cells)
        # ---------------------------------------------------------
        custom_table_records = None
        if st.session_state[ctable_open_key]:
            st.markdown("---")
            st.subheader("Custom Notebook Data Table (Add Rows / Columns / Cells)")
            if not visitor_mode:
                cc1, cc2, cc3, cc4 = st.columns([1.6, 0.9, 1.3, 0.9])
                new_col_name = cc1.text_input("New Column Header", placeholder="e.g., Ct_Value or Elution_uL", key=f"new_col_{exp_code}")
                if cc2.button("+ Add Column", use_container_width=True, key=f"btn_add_col_{exp_code}"):
                    clean_c = new_col_name.strip().replace(" ", "_")
                    cur_df = st.session_state[ctable_df_key].copy()
                    if clean_c and clean_c not in cur_df.columns:
                        cur_df[clean_c] = ""
                        st.session_state[ctable_df_key] = cur_df
                        st.rerun()

                cur_cols = list(st.session_state[ctable_df_key].columns)
                del_col = cc3.selectbox("Column to Remove", cur_cols, key=f"del_col_sel_{exp_code}")
                if cc4.button("Remove Col", use_container_width=True, key=f"btn_del_col_{exp_code}"):
                    if len(cur_cols) > 1:
                        cur_df = st.session_state[ctable_df_key].drop(columns=[del_col])
                        st.session_state[ctable_df_key] = cur_df
                        st.rerun()

            st.caption("Click '+' at the bottom of the table to add new rows/cells, or click any cell to edit:")
            edited_custom_df = st.data_editor(
                st.session_state[ctable_df_key],
                num_rows="dynamic" if not visitor_mode else "fixed",
                use_container_width=True,
                key=f"ctbl_editor_{exp_code}",
            )
            st.session_state[ctable_df_key] = edited_custom_df
            custom_table_records = edited_custom_df.fillna("").to_dict(orient="records")

            if not visitor_mode and st.button("Remove Custom Table Block", key=f"btn_rm_ctbl_{exp_code}"):
                st.session_state[ctable_open_key] = False
                custom_table_records = None
                st.rerun()

        # ---------------------------------------------------------
        # INSERTABLE BLOCK B: MASTER-MIX / FORMULA CALCULATION TABLE
        # ---------------------------------------------------------
        results_records = []
        if st.session_state[ftable_open_key]:
            st.markdown("---")
            st.subheader("Master-Mix & Formula Calculation Table")
            st.caption("Edit `1x_uL` and `Reactions` (or click '+' to add reagents) - `Total_MasterMix_uL` computes automatically.")
            edited_formula_df = st.data_editor(
                st.session_state[ftable_df_key],
                num_rows="dynamic" if not visitor_mode else "fixed",
                use_container_width=True,
                key=f"ftbl_editor_{exp_code}",
            )
            st.session_state[ftable_df_key] = edited_formula_df
            calc_df = edited_formula_df.copy()
            if "1x_uL" in calc_df.columns and "Reactions" in calc_df.columns:
                calc_df["Total_MasterMix_uL"] = (
                    pd.to_numeric(calc_df["1x_uL"], errors="coerce").fillna(0)
                    * pd.to_numeric(calc_df["Reactions"], errors="coerce").fillna(0)
                )
                st.dataframe(calc_df, use_container_width=True, hide_index=True)
            results_records = calc_df.fillna("").to_dict(orient="records")

            if not visitor_mode and st.button("Remove Formula Table Block", key=f"btn_rm_ftbl_{exp_code}"):
                st.session_state[ftable_open_key] = False
                results_records = []
                st.rerun()

        # ---------------------------------------------------------
        # SAVE CURRENT TYPING OR TABLE AS REUSABLE 1-CLICK TEMPLATE
        # ---------------------------------------------------------
        if not visitor_mode:
            with st.expander("Save Current Typing or Table as a Reusable 1-Click Template"):
                st1, st2, st3 = st.columns([2, 1.3, 1])
                new_tpl_name = st1.text_input("Template Name", placeholder="e.g., CRC Bisulfite PCR Setup", key=f"save_tpl_name_{exp_code}")
                tpl_scope = st2.selectbox(
                    "What to Save",
                    ["Current Text + Table", "Current Text Only", "Current Table Only"],
                    key=f"save_tpl_scope_{exp_code}",
                )
                if st3.button("Save Template", type="secondary", use_container_width=True, key=f"btn_save_tpl_{exp_code}"):
                    if not new_tpl_name.strip():
                        st.error("Enter a Template Name.")
                    else:
                        save_txt = f"\n{notes_text}\n" if "Text" in tpl_scope else ""
                        save_tbl = custom_table_records if ("Table" in tpl_scope and custom_table_records) else None
                        _save_custom_template(db, new_tpl_name.strip(), tpl_scope, save_txt, save_tbl)
                        st.success(f"Saved template '{new_tpl_name.strip()}'! It is now available in the 1-Click dropdown.")
                        st.rerun()

        # ---------------------------------------------------------
        # INSERTABLE BLOCK C: INTERACTIVE WELL PLATE
        # ---------------------------------------------------------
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
                key=f"pfmt_{exp_code}",
                disabled=visitor_mode,
            )
            plate_title = p_c2.text_input(
                "Plate Name / Assay Label",
                value=plate_meta.get("summary", "ddPCR / Bisulfite Plate 01"),
                key=f"pttl_{exp_code}",
                disabled=visitor_mode,
            )
            if not visitor_mode and p_c3.button("Remove Plate Block", key=f"rm_plt_{exp_code}"):
                st.session_state[plate_open_key] = False
                plate_meta.pop("grid", None)
                st.rerun()

            n_rows, n_cols = PLATE_DIMS[plate_size]
            saved_grid = plate_meta.get("grid")
            if saved_grid and plate_meta.get("format") == plate_size:
                plate_df = pd.DataFrame(saved_grid)
            else:
                plate_df = _make_empty_plate_df(n_rows, n_cols)

            edited_plate_df = st.data_editor(plate_df, use_container_width=True, key=f"pedit_{exp_code}_{plate_size}")
            plate_meta["format"] = plate_size
            plate_meta["summary"] = plate_title
            plate_meta["grid"] = edited_plate_df.to_dict()
        else:
            plate_meta.pop("grid", None)

        plate_meta["custom_table"] = custom_table_records
        plate_meta["tagged_samples"] = tagged_samples

    # ---------------------------------------------------------
    # TAB 2: PROTOCOL & CHANGE SUMMARY
    # ---------------------------------------------------------
    with t_proto:
        tpl = st.selectbox(
            "Load Standard SOP Template",
            ["Keep Current", "QIAamp Circulating Nucleic Acid Extraction", "EZ DNA Methylation-Gold Bisulfite Conversion", "ddPCR Methylation Assay Setup"],
            disabled=visitor_mode,
        )
        default_proto = existing_obj.protocol_text if (existing_obj and existing_obj.protocol_text) else (
            "1. Thaw plasma aliquots on ice.\n2. Lyse with Proteinase K at 60C for 30 min.\n3. Elute cfDNA in 35 uL AVE buffer."
        )
        if tpl != "Keep Current" and not (existing_obj and existing_obj.protocol_text):
            default_proto = f"### SOP: {tpl}\n1. Prepare fresh reagents.\n2. Include 100% Methylated, 0% Unmethylated, and NTC controls.\n3. Log lot numbers."
        protocol_text = st.text_area("Step-by-Step Protocol", value=default_proto, height=200, disabled=visitor_mode)
        change_summary = st.text_input(
            "Revision Summary (Who changed what)",
            value="Initial creation" if not existing_obj else "Updated protocol/notes/table",
            disabled=visitor_mode,
        )

    # ---------------------------------------------------------
    # TAB 3: ATTACHMENTS
    # ---------------------------------------------------------
    with t_attach:
        saved_attach = list(existing_obj.attachments_json or []) if existing_obj else []
        if not visitor_mode:
            uploaded_imgs = st.file_uploader(
                "Attach Gel Photos, Bioanalyzer Traces, or CSVs",
                type=["png", "jpg", "jpeg", "pdf", "csv"],
                accept_multiple_files=True,
            )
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
            st.caption(f"`{os.path.basename(ap)}`")
            if ap.lower().endswith((".png", ".jpg", ".jpeg")) and os.path.exists(ap):
                st.image(ap, width=260)

    # ---------------------------------------------------------
    # SAVE ENTRY & RECORD VERSION HISTORY
    # ---------------------------------------------------------
    if visitor_mode:
        st.info("Visitor / Observer Mode: Notebook entries are read-only.")
    elif st.button("Save Notebook Entry & Log Version", type="primary"):
        if not exp_title.strip():
            st.error("Please enter a Notebook Title.")
        else:
            new_ver = (existing_obj.version_number + 1) if existing_obj else 1

            eln_snapshot = {
                "project_name": selected_project,
                "experiment_code": exp_code.strip(),
                "title": exp_title.strip(),
                "author_email": current_user["email"],
                "linked_sample_id": None if linked_sample == "None" else linked_sample,
                "tagged_samples": tagged_samples,
                "protocol_text": protocol_text,
                "content_markdown": notes_text,
                "results_table": results_records,
                "well_plate": plate_meta,
                "version": new_ver,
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
                    gdrive_eln_file_id=vault_ref,
                ))

            db.add(ELNVersionLog(
                experiment_code=exp_code.strip(),
                version_number=new_ver,
                edited_by=f"{current_user['name']} ({current_user['email']})",
                change_summary=change_summary.strip() or "Updated entry",
                protocol_snapshot=protocol_text,
                notes_snapshot=notes_text,
            ))
            db.commit()
            backup_after_commit()
            log_activity(
                current_user,
                "UPDATE" if existing_obj else "CREATE",
                "ELN",
                f"{exp_code.strip()} v{new_ver}: {change_summary.strip() or 'Updated entry'}",
            )
            st.success(f"Saved `{exp_code}` (v{new_ver})! Synced to {vault_ref}")
            st.rerun()

    db.close()
    return exp_code