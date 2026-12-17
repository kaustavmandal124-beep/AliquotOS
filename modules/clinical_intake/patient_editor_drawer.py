import os
from datetime import datetime
import pandas as pd
import streamlit as st
from database.models import (
    SessionLocal, ClinicalIntakeRecord, BioEntity, default_20_slot_grid, backup_after_commit
)
from app.audit_logger import log_activity
from app.pii_crypto import render_pii, is_visitor_session
from modules.clinical_intake.intake_form import _save_files

BOX_ROWS = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J"]
BOX_COLS = [str(i) for i in range(1, 11)]
ALL_100_SLOTS = [f"{r}{c}" for r in BOX_ROWS for c in BOX_COLS]

FRACTION_COLORS = {
    "Plasma": {"bg": "#CCFBF1", "fg": "#0F766E", "border": "#14B8A6"},
    "Buffy Coat": {"bg": "#FEF3C7", "fg": "#B45309", "border": "#F59E0B"},
    "Tissue": {"bg": "#FEE2E2", "fg": "#B91C1C", "border": "#EF4444"},
    "Serum": {"bg": "#DBEAFE", "fg": "#1D4ED8", "border": "#3B82F6"},
    "cfDNA Extract": {"bg": "#EDE9FE", "fg": "#6D28D9", "border": "#8B5CF6"},
    "Bisulfite DNA": {"bg": "#FCE7F3", "fg": "#BE185D", "border": "#EC4899"},
    "Used / Empty": {"bg": "#F1F5F9", "fg": "#64748B", "border": "#CBD5E1"},
}

EVIDENCE_CATEGORIES = [
    ("CEA", "CEA"),
    ("CA 19-9", "CA 19-9"),
    ("CBC", "CBC"),
    ("LFT", "LFT"),
    ("HIV", "HIV"),
    ("HCV", "HCV"),
    ("HBV", "HBV"),
    ("Biopsy", "Histopathology / Biopsy"),
    ("Imaging", "Imaging"),
    ("Colonoscopy_Endoscopy", "Colonoscopy / Endoscopy"),
    ("Consent", "Signed Consent"),
    ("Extra_Tests", "Extra / Non-Baseline Tests (e.g., Stool Test)"),
]


def _ensure_aliquot_records(grid: dict) -> list[dict]:
    """Returns the individual cryovial ledger for a sample, migrating legacy 20-slot entries if needed."""
    if not isinstance(grid, dict):
        grid = default_20_slot_grid()
    recs = grid.get("_aliquot_tube_log")
    if isinstance(recs, list) and len(recs) > 0:
        return recs

    migrated = []
    for i in range(1, 21):
        slot = grid.get(f"Slot_{i}") or {}
        vol = float(slot.get("volume_ul") or 0.0)
        status_raw = str(slot.get("status") or "Empty")
        if vol <= 0 and status_raw.lower() == "empty":
            continue
        sample_kind = "Tissue" if i == 1 else ("Buffy Coat" if i == 2 else "Plasma")
        is_used = bool(slot.get("used")) or status_raw.lower() in ("used", "depleted", "consumed")
        row_let = BOX_ROWS[(i - 1) // 10]
        col_num = ((i - 1) % 10) + 1
        migrated.append({
            "Vial_Name": f"ALQ-{i:02d}",
            "Derivative": sample_kind,
            "Volume_uL": vol if vol > 0 else 500.0,
            "Cryobox_ID": "",
            "Box_Slot": f"{row_let}{col_num}",
            "Status": "Used" if is_used else "Stored",
            "Thaw_Cycles": int(slot.get("thaw_count") or 0),
            "Notes": slot.get("notes") or "",
        })
    return migrated


def _summarize_aliquots(grid: dict) -> dict:
    """Calculates plasma aliquots left/used, total plasma mL derived, buffy/tissue counts, and total thaws."""
    if not isinstance(grid, dict):
        grid = {}
    meta = dict(grid.get("_plasma_aliquot_meta") or {})
    tube_log = _ensure_aliquot_records(grid)

    plasma_tubes = [t for t in tube_log if str(t.get("Derivative", t.get("Fraction", "Plasma"))).lower() == "plasma"]
    plasma_left = sum(1 for t in plasma_tubes if str(t.get("Status", "Stored")).lower() == "stored")
    plasma_used = sum(1 for t in plasma_tubes if str(t.get("Status", "")).lower() == "used")
    buffy_count = sum(1 for t in tube_log if "buffy" in str(t.get("Derivative", t.get("Fraction", ""))).lower() and str(t.get("Status", "Stored")).lower() == "stored")
    tissue_count = sum(1 for t in tube_log if "tissue" in str(t.get("Derivative", t.get("Fraction", ""))).lower() and str(t.get("Status", "Stored")).lower() == "stored")
    total_thaws = sum(int(t.get("Thaw_Cycles") or 0) for t in tube_log)
    derived_ml = round(sum(float(t.get("Volume_uL") or 0.0) for t in plasma_tubes) / 1000.0, 2)
    if derived_ml == 0 and meta.get("derived_plasma_ml"):
        derived_ml = float(meta["derived_plasma_ml"])

    occupied_slots = sorted({str(t.get("Box_Slot", "")).strip().upper() for t in tube_log if str(t.get("Box_Slot", "")).strip()})
    box_names = sorted({str(t.get("Cryobox_ID", "")).strip() for t in tube_log if str(t.get("Cryobox_ID", "")).strip()})

    return {
        "plasma_left": plasma_left,
        "plasma_used": plasma_used,
        "plasma_total": len(plasma_tubes),
        "buffy_count": buffy_count,
        "tissue_count": tissue_count,
        "derived_plasma_ml": derived_ml,
        "total_thaws": total_thaws,
        "box_name": ", ".join(box_names) or meta.get("box_name", ""),
        "rows_taken": ", ".join(occupied_slots) or meta.get("rows_taken", ""),
        "tube_log": tube_log,
        "meta": meta,
    }


def _render_10x10_cryobox_html(tube_log: list[dict], selected_box: str = "") -> str:
    """Renders an interactive-style 10x10 (A1-J10) visual Cryobox map showing every stored cryovial."""
    slot_map = {}
    for t in tube_log:
        b_id = str(t.get("Cryobox_ID", "")).strip()
        if selected_box and b_id and b_id != selected_box:
            continue
        pos = str(t.get("Box_Slot", "")).strip().upper()
        if pos in ALL_100_SLOTS:
            slot_map[pos] = t

    html = [
        "<div style='overflow-x:auto; border:1px solid #CBD5E1; border-radius:8px; padding:8px; background:#FFFFFF;'>",
        "<table style='border-collapse:collapse; font-family:Segoe UI, sans-serif; font-size:11px; width:100%;'>",
        "<tr><th style='padding:4px; color:#475569;'>10×10</th>",
    ]
    for c in BOX_COLS:
        html.append(f"<th style='padding:4px; text-align:center; color:#334155;'>{c}</th>")
    html.append("</tr>")

    for r in BOX_ROWS:
        html.append(f"<tr><th style='padding:4px 6px; color:#334155; font-weight:700;'>{r}</th>")
        for c in BOX_COLS:
            coord = f"{r}{c}"
            vial = slot_map.get(coord)
            if vial:
                deriv = str(vial.get("Derivative") or vial.get("Fraction") or "Plasma")
                status = str(vial.get("Status") or "Stored")
                vol = vial.get("Volume_uL", "")
                thaws = int(vial.get("Thaw_Cycles") or 0)
                vname = str(vial.get("Vial_Name") or coord)
                pal = FRACTION_COLORS["Used / Empty"] if status.lower() in ("used", "depleted") else FRACTION_COLORS.get(deriv, FRACTION_COLORS["Plasma"])
                short_tag = deriv[:3].upper()
                html.append(
                    f"<td style='border:1px solid {pal['border']}; background:{pal['bg']}; color:{pal['fg']}; "
                    f"padding:4px 2px; text-align:center; min-width:58px; font-weight:600;' "
                    f"title='{coord}: {vname} | {deriv} | {vol} uL | {status} | Thaws: {thaws}'>"
                    f"<div style='font-size:10px;'>{coord} ({short_tag})</div>"
                    f"<div style='font-size:9px; font-weight:400;'>{vol}µL · T{thaws}</div></td>"
                )
            else:
                html.append(
                    f"<td style='border:1px solid #E2E8F0; background:#F8FAFC; color:#94A3B8; "
                    f"padding:4px 2px; text-align:center; min-width:58px;' title='{coord}: Empty'>{coord}</td>"
                )
        html.append("</tr>")
    html.append("</table></div>")
    return "".join(html)


def _collect_lineage_and_derivatives(db, clean_id: str) -> dict:
    """Fetches parent sample and all child derivatives (cfDNA, Bisulfite-converted, qPCR) from BioEntity."""
    all_entities = db.query(BioEntity).order_by(BioEntity.id.asc()).all()
    id_to_reg = {e.id: e.registry_id for e in all_entities}

    matched = []
    for e in all_entities:
        meta = e.metadata_json or {}
        if (
            str(meta.get("patient_anon_id", "")).strip() == clean_id
            or e.registry_id.startswith(f"{clean_id}-")
            or e.registry_id == clean_id
        ):
            matched.append(e)

    cfdna_items = []
    bisulfite_items = []
    rows = []

    for e in matched:
        meta = e.metadata_json or {}
        etype = str(e.entity_type or "")
        parent_code = id_to_reg.get(e.parent_id, "Root (Primary Blood)")
        qty_extracted = meta.get("extracted_qty") or meta.get("initial_qty") or "-"
        qty_used = meta.get("used_qty") or "0"
        qty_left = meta.get("remaining_qty") or qty_extracted
        loc = meta.get("freezer_location") or meta.get("storage_location") or "-"

        entry = {
            "registry_id": e.registry_id,
            "name": e.name,
            "entity_type": etype,
            "parent": parent_code,
            "extracted": qty_extracted,
            "used": qty_used,
            "remaining": qty_left,
            "location": loc,
            "eln_runs": meta.get("eln_runs", ""),
        }
        rows.append(entry)

        low = (etype + " " + e.registry_id + " " + e.name).lower()
        if "bisulfite" in low or "bs-" in low or "converted" in low:
            bisulfite_items.append(entry)
        elif "cfdna" in low or "ctdna" in low or "dna" in low:
            cfdna_items.append(entry)

    return {
        "rows": rows,
        "cfdna": cfdna_items,
        "bisulfite": bisulfite_items,
    }


def render_patient_excel_and_drawer(current_user: dict):
    visitor_mode = is_visitor_session(current_user)
    db = SessionLocal()
    records = db.query(ClinicalIntakeRecord).order_by(ClinicalIntakeRecord.id.asc()).all()

    if not records:
        st.info("No clinical intake records logged yet. Add a sample in Tab 1.")
        db.close()
        return

    # =========================================================================
    # PANE 1 (TOP LANDSCAPE): CLICKABLE PATIENT MASTER SHEET (ID-ONLY, NO NAMES)
    # =========================================================================
    st.markdown("### 1. Patient Master Sheet (Click Any Row to Manage 10×10 Cryobox Vials, Thaw Log, Lineage & Photos)")
    f_col1, f_col2 = st.columns([2, 1])
    search_q = f_col1.text_input(
        "Quick Search (Sample ID, Cohort, Cryobox, Freezer, or QC Status)",
        placeholder="e.g., A001, G005, Colon, Box-04, Incomplete...",
        key="sheet_quick_search",
    ).strip().lower()
    COHORT_ORDER = {
        "Colon": 0,
        "Rectal": 1,
        "Colorectal": 2,
        "Polyp": 3,
        "Healthy Control": 4,
        "Pending / Undocumented Classification": 5,
    }
    COHORT_LABELS = {
        "All Cohorts": "All Cohorts",
        "Colon": "Colon",
        "Rectal": "Rectal",
        "Colorectal": "Colorectal (FG)",
        "Polyp": "Polyp",
        "Healthy Control": "Healthy Control",
        "Pending / Undocumented Classification": "Pending / Undocumented",
    }

    cohort_filter = st.radio(
        "Quick Filter by Cohort",
        list(COHORT_LABELS.keys()),
        format_func=lambda x: COHORT_LABELS.get(x, x),
        horizontal=True,
        key="sheet_cohort_filter",
    )

    import re as _re_sort
    def _natural_id_key(rec_obj):
        cohort_rank = COHORT_ORDER.get(rec_obj.cohort or "", 99)
        sid = str(rec_obj.patient_anon_id or "")
        parts = [int(p) if p.isdigit() else p.lower() for p in _re_sort.split(r"(\d+)", sid)]
        return (cohort_rank, parts)

    sorted_records = sorted(records, key=_natural_id_key)

    import re as _re_grp

    _COHORT_RANK = {
        "colon": 0,
        "rectal": 1,
        "colorectal": 2,
        "polyp": 3,
        "healthy control": 4,
        "healthy": 4,
        "pending / undocumented classification": 5,
    }

    def _master_group_sort_key(rec_obj):
        c_raw = str(rec_obj.cohort or "").strip().lower()
        rank = _COHORT_RANK.get(c_raw, 99)
        sid = str(rec_obj.patient_anon_id or "").strip()
        parts = [int(p) if p.isdigit() else p.lower() for p in _re_grp.split(r"(\d+)", sid)]
        return (rank, c_raw, parts)

    if "sorted_records" in locals():
        sorted_records = sorted(sorted_records, key=_master_group_sort_key)
    else:
        records = sorted(records, key=_master_group_sort_key)

    table_rows = []
    filtered_records = []
    for r in sorted_records:
        if cohort_filter != "All Cohorts" and (r.cohort or "") != cohort_filter:
            continue
        aliq = _summarize_aliquots(r.aliquot_grid or {})
        lin = _collect_lineage_and_derivatives(db, r.patient_anon_id)
        age_sex = f"{r.age if r.age else '?'}/{r.sex or '?'}"
        plasma_str = f"{aliq['plasma_left']} Left / {aliq['plasma_used']} Used ({aliq['derived_plasma_ml']} mL)"
        box_row_str = f"{aliq['box_name']} [{aliq['rows_taken']}]".strip(" []") or (r.freezer_location or "Not set")
        deriv_str = f"Buffy: {aliq['buffy_count']} | Tissue: {aliq['tissue_count']} | cfDNA: {len(lin['cfdna'])} | BS: {len(lin['bisulfite'])}"
        row_dict = {
            "Sample ID": r.patient_anon_id,
            "Cohort": "Colorectal (FG)" if (r.cohort or "") == "Colorectal" else (r.cohort or "-"),
            "Age / Sex": age_sex,
            "Blood (mL)": round(float(r.blood_volume_ml or 0.0), 1),
            "Plasma Aliquots": plasma_str,
            "Thaws": aliq["total_thaws"],
            "Whole-Blood Derivatives": deriv_str,
            "10×10 Cryobox & Slots": box_row_str,
            "QC Status": r.qc_status or "Pending",
        }
        if search_q:
            blob = " ".join(str(v) for v in row_dict.values()).lower()
            if search_q not in blob:
                continue
        table_rows.append(row_dict)
        filtered_records.append(r)

    if not table_rows:
        st.warning("No samples match your filter.")
        db.close()
        return

    # FINAL_DEFINITIVE_COHORT_SORT
    import re as _re_final
    def _final_cohort_sort_key(pair):
        rec_obj, row_d = pair
        c_low = str(rec_obj.cohort or row_d.get("Cohort") or "").strip().lower()
        if "colorectal" in c_low:
            rank = 2
        elif "colon" in c_low:
            rank = 0
        elif "rectal" in c_low:
            rank = 1
        elif "polyp" in c_low:
            rank = 3
        elif "healthy" in c_low:
            rank = 4
        elif "pending" in c_low or "undoc" in c_low:
            rank = 5
        else:
            rank = 6
        sid = str(rec_obj.patient_anon_id or "").strip()
        parts = [int(p) if p.isdigit() else p.lower() for p in _re_final.split(r"(\d+)", sid)]
        return (rank, c_low, parts)

    _paired = sorted(zip(filtered_records, table_rows), key=_final_cohort_sort_key)
    filtered_records = [p[0] for p in _paired]
    table_rows = [p[1] for p in _paired]

    df_master = pd.DataFrame(table_rows)
    event = st.dataframe(
        df_master,
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="master_landscape_table",
    )

    selected_id = st.session_state.get("active_three_pane_patient_id")
    if event and getattr(event, "selection", None) and event.selection.rows:
        sel_idx = event.selection.rows[0]
        if 0 <= sel_idx < len(filtered_records):
            selected_id = filtered_records[sel_idx].patient_anon_id
            st.session_state["active_three_pane_patient_id"] = selected_id

    valid_ids = [r.patient_anon_id for r in filtered_records]
    if selected_id not in valid_ids:
        selected_id = valid_ids[0]
        st.session_state["active_three_pane_patient_id"] = selected_id

    rec = next(r for r in filtered_records if r.patient_anon_id == selected_id)
    grid = dict(rec.aliquot_grid or {})
    base = dict(grid.get("_baseline_lab_values") or {})
    aliq_summary = _summarize_aliquots(grid)
    lineage_info = _collect_lineage_and_derivatives(db, rec.patient_anon_id)

    st.divider()

    # =========================================================================
    # PANES 2 & 3 (BOTTOM SPLIT):
    # LEFT = GENERAL + 10x10 CRYOBOX PER-VIAL LOG + LINEAGE
    # RIGHT = PINPOINTED BASELINE PICTURES
    # =========================================================================
    left_pane, right_pane = st.columns([1.35, 1.0], gap="large")

    with left_pane:
        st.markdown(f"### 2. Sample Profile, 10×10 Cryobox Vials & Lineage — `{rec.patient_anon_id}`")

        display_identity = (
            f"Coded Sample: {rec.patient_anon_id}"
            if visitor_mode
            else f"{rec.patient_anon_id} — {render_pii(rec.patient_name, rec.patient_anon_id, current_user)}"
        )
        st.info(
            f"**{display_identity}** | **Cohort:** {rec.cohort} | **Age/Sex:** {rec.age or '?'}/{rec.sex or '?'} | "
            f"**Whole Blood:** {rec.blood_volume_ml or 0} mL ({rec.tube_type or 'Undocumented'}) | **QC:** `{rec.qc_status}`"
        )

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Plasma Derived", f"{aliq_summary['derived_plasma_ml']} mL")
        m2.metric("Plasma Left / Used", f"{aliq_summary['plasma_left']} / {aliq_summary['plasma_used']}")
        m3.metric("Buffy / Tissue Vials", f"{aliq_summary['buffy_count']} / {aliq_summary['tissue_count']}")
        m4.metric("Total Thaw Cycles", f"{aliq_summary['total_thaws']}")

        st.caption(
            f"**Freezer:** {rec.freezer_location or 'Not set'} | "
            f"**Cryobox:** {aliq_summary['box_name'] or 'Not set'} | "
            f"**10×10 Slots Occupied:** {aliq_summary['rows_taken'] or 'None yet'} | "
            f"**T1 Pre-Spin:** {base.get('timeline1_pre_spin_mins', 'Undocumented')} mins | "
            f"**T2 Cold-Chain:** {rec.cold_chain_transit_mins if rec.cold_chain_transit_mins is not None else 'Undocumented'} mins"
        )
        if (base.get("operator_indication") or "").strip():
            st.caption(f"**Attendant / Operator Indication:** {base['operator_indication'].strip()}")
        extra_summary = base.get("Extra_Tests") or {}
        if extra_summary.get("stool_test") or extra_summary.get("other_tests"):
            ex_parts = []
            if extra_summary.get("stool_test"):
                ex_parts.append(f"Stool Test: {extra_summary['stool_test']}")
            if extra_summary.get("other_tests"):
                ex_parts.append(f"Other: {extra_summary['other_tests']}")
            st.caption("**Extra / Non-Baseline Tests:** " + " | ".join(ex_parts))

        # ---------------------------------------------------------------------
        # A. 10x10 CRYOBOX MATRIX (A1-J10) & SINGLE CRYOVIAL MEASUREMENT SAVER
        # ---------------------------------------------------------------------
        with st.expander("10×10 Cryobox Grid (A1–J10), Individual Cryovial Entry & Thaw Cycle Log", expanded=True):
            # Live visual 10x10 grid map
            st.markdown("**10×10 Cryobox Map (`A1–J10` — Hover any slot for Vial Name, Derivative, µL & Thaw Count)**")
            st.markdown(_render_10x10_cryobox_html(aliq_summary["tube_log"]), unsafe_allow_html=True)

            if not visitor_mode:
                st.markdown("**Add / Save Single Cryovial Measurement into 10×10 Box**")
                v_c1, v_c2, v_c3, v_c4 = st.columns([1.3, 1.2, 0.9, 0.9])
                used_slots = {str(t.get("Box_Slot", "")).strip().upper() for t in aliq_summary["tube_log"]}
                next_free_slot = next((s for s in ALL_100_SLOTS if s not in used_slots), "A1")

                vial_name_inp = v_c1.text_input(
                    "Vial Name / Label",
                    value=f"{rec.patient_anon_id}-V{len(aliq_summary['tube_log']) + 1:02d}",
                    key=f"sv_name_{rec.patient_anon_id}",
                )
                vial_deriv_inp = v_c2.selectbox(
                    "Whole-Blood Derivative",
                    ["Plasma", "Buffy Coat", "Tissue", "Serum", "cfDNA Extract", "Bisulfite DNA"],
                    key=f"sv_deriv_{rec.patient_anon_id}",
                )
                vial_vol_inp = v_c3.number_input(
                    "Volume (µL)",
                    min_value=0.0,
                    max_value=10000.0,
                    value=500.0,
                    step=25.0,
                    key=f"sv_vol_{rec.patient_anon_id}",
                )
                vial_slot_inp = v_c4.selectbox(
                    "10×10 Slot (A1–J10)",
                    ALL_100_SLOTS,
                    index=ALL_100_SLOTS.index(next_free_slot),
                    key=f"sv_slot_{rec.patient_anon_id}",
                )

                v_b1, v_b2, v_b3, v_b4 = st.columns([1.2, 1.2, 0.8, 1.2])
                vial_box_inp = v_b1.text_input(
                    "Cryobox Name / ID",
                    value=aliq_summary["box_name"] or "Cryobox-01",
                    key=f"sv_box_{rec.patient_anon_id}",
                )
                vial_frz_inp = v_b2.text_input(
                    "Freezer Unit",
                    value=rec.freezer_location or "-80 degC Ultra-Low Freezer",
                    key=f"sv_frz_{rec.patient_anon_id}",
                )
                vial_thaw_inp = v_b3.number_input(
                    "Thaw Cycles",
                    min_value=0,
                    max_value=20,
                    value=0,
                    step=1,
                    key=f"sv_thaw_{rec.patient_anon_id}",
                )
                vial_note_inp = v_b4.text_input(
                    "Vial Notes / Color / Quality",
                    placeholder="e.g., Clear straw plasma, no hemolysis",
                    key=f"sv_note_{rec.patient_anon_id}",
                )

                if st.button("Save Single Cryovial to 10×10 Cryobox", type="primary", key=f"btn_add_single_vial_{rec.patient_anon_id}"):
                    clean_vname = vial_name_inp.strip()
                    if not clean_vname:
                        st.error("Vial Name cannot be empty.")
                    else:
                        tube_list = list(aliq_summary["tube_log"])
                        # Replace if exact same Box_Slot in same box or same Vial_Name is updated
                        updated_existing = False
                        for item in tube_list:
                            if str(item.get("Vial_Name", "")).strip() == clean_vname or (
                                str(item.get("Box_Slot", "")).strip().upper() == vial_slot_inp
                                and str(item.get("Cryobox_ID", "")).strip() == vial_box_inp.strip()
                            ):
                                item.update({
                                    "Vial_Name": clean_vname,
                                    "Derivative": vial_deriv_inp,
                                    "Volume_uL": float(vial_vol_inp),
                                    "Cryobox_ID": vial_box_inp.strip(),
                                    "Box_Slot": vial_slot_inp,
                                    "Status": "Stored",
                                    "Thaw_Cycles": int(vial_thaw_inp),
                                    "Notes": vial_note_inp.strip(),
                                })
                                updated_existing = True
                                break
                        if not updated_existing:
                            tube_list.append({
                                "Vial_Name": clean_vname,
                                "Derivative": vial_deriv_inp,
                                "Volume_uL": float(vial_vol_inp),
                                "Cryobox_ID": vial_box_inp.strip(),
                                "Box_Slot": vial_slot_inp,
                                "Status": "Stored",
                                "Thaw_Cycles": int(vial_thaw_inp),
                                "Notes": vial_note_inp.strip(),
                            })

                        grid["_aliquot_tube_log"] = tube_list
                        rec.freezer_location = vial_frz_inp.strip()
                        rec.aliquot_grid = grid
                        db.commit()
                        backup_after_commit()
                        st.session_state[f"aliq_tbl_rev_{rec.patient_anon_id}"] = st.session_state.get(f"aliq_tbl_rev_{rec.patient_anon_id}", 0) + 1
                        log_activity(current_user, "CREATE", "Cryovial_10x10", f"Saved {clean_vname} ({vial_deriv_inp}, {vial_vol_inp} uL) at {vial_box_inp}:{vial_slot_inp}")
                        st.success(f"Saved cryovial **{clean_vname}** ({vial_deriv_inp}, {vial_vol_inp} µL) at **{vial_box_inp} · {vial_slot_inp}**!")
                        st.rerun()

            st.markdown("**Complete Cryovial Ledger (Edit Volume, Derivative, 10×10 Slot, Status, or Thaw Cycles)**")
            rev_key = f"aliq_tbl_rev_{rec.patient_anon_id}"
            tbl_rev = st.session_state.get(rev_key, 0)
            tube_rows = aliq_summary["tube_log"]
            if not tube_rows:
                tube_rows = [{
                    "Vial_Name": f"{rec.patient_anon_id}-V01",
                    "Derivative": "Plasma",
                    "Volume_uL": 500.0,
                    "Cryobox_ID": "Cryobox-01",
                    "Box_Slot": "A1",
                    "Status": "Stored",
                    "Thaw_Cycles": 0,
                    "Notes": "",
                }]

            # Normalize legacy keys ('Tube_ID'/'Fraction'/'Box_Row_Slot') if present
            norm_rows = []
            for t in tube_rows:
                norm_rows.append({
                    "Vial_Name": t.get("Vial_Name") or t.get("Tube_ID") or "",
                    "Derivative": t.get("Derivative") or t.get("Fraction") or "Plasma",
                    "Volume_uL": float(t.get("Volume_uL") or 0.0),
                    "Cryobox_ID": t.get("Cryobox_ID") or "",
                    "Box_Slot": t.get("Box_Slot") or t.get("Box_Row_Slot") or "",
                    "Status": t.get("Status") or "Stored",
                    "Thaw_Cycles": int(t.get("Thaw_Cycles") or 0),
                    "Notes": t.get("Notes") or "",
                })

            df_tubes = pd.DataFrame(norm_rows)
            col_cfg = {
                "Derivative": st.column_config.SelectboxColumn(
                    "Derivative",
                    options=["Plasma", "Buffy Coat", "Tissue", "Serum", "cfDNA Extract", "Bisulfite DNA"],
                ),
                "Box_Slot": st.column_config.SelectboxColumn("10×10 Slot", options=ALL_100_SLOTS),
                "Status": st.column_config.SelectboxColumn("Status", options=["Stored", "Used", "Depleted"]),
                "Thaw_Cycles": st.column_config.NumberColumn("Thaw Cycles", min_value=0, max_value=20, step=1),
                "Volume_uL": st.column_config.NumberColumn("Volume (µL)", min_value=0.0, step=25.0),
            }
            edited_tubes_df = st.data_editor(
                df_tubes,
                num_rows="dynamic" if not visitor_mode else "fixed",
                use_container_width=True,
                hide_index=True,
                column_config=col_cfg,
                disabled=visitor_mode,
                key=f"tube_editor_{rec.patient_anon_id}_v{tbl_rev}",
            )

            if not visitor_mode:
                if st.button("Save All Cryovial Ledger & Thaw Changes", type="primary", key=f"btn_save_tubes_{rec.patient_anon_id}"):
                    cleaned_tubes = edited_tubes_df.fillna("").to_dict(orient="records")
                    for item in cleaned_tubes:
                        item["Thaw_Cycles"] = int(float(item.get("Thaw_Cycles") or 0))
                        item["Volume_uL"] = float(item.get("Volume_uL") or 0.0)
                    grid["_aliquot_tube_log"] = cleaned_tubes
                    rec.aliquot_grid = grid
                    db.commit()
                    backup_after_commit()
                    st.session_state[rev_key] = tbl_rev + 1
                    log_activity(current_user, "UPDATE", "Cryovial_Ledger", f"Saved 10x10 cryovial ledger for {rec.patient_anon_id}")
                    st.success("All cryovial measurements, 10×10 positions & thaw cycles saved to F:\\AliquotOS_Vault!")
                    st.rerun()

        # ---------------------------------------------------------------------
        # B. PARENT -> CHILD DERIVATIVE LINEAGE (cfDNA / BISULFITE / qPCR)
        # ---------------------------------------------------------------------
        st.markdown("#### Parent → Child Derivative Lineage (cfDNA / Bisulfite / Stored)")
        if lineage_info["rows"]:
            df_lin = pd.DataFrame([
                {
                    "Node ID": item["registry_id"],
                    "Parent Lineage": item["parent"],
                    "Type": item["entity_type"],
                    "Extracted / Input": item["extracted"],
                    "Used": item["used"],
                    "Stored Left": item["remaining"],
                    "Location": item["location"],
                    "Linked ELN Runs": item["eln_runs"] or "-",
                }
                for item in lineage_info["rows"]
            ])
            st.dataframe(df_lin, use_container_width=True, hide_index=True)
        else:
            st.caption("No downstream cfDNA or bisulfite derivatives recorded yet for this sample.")

        if not visitor_mode:
            with st.expander("Log Downstream Derivative (cfDNA Extraction / Bisulfite Conversion)", expanded=False):
                d_c1, d_c2, d_c3 = st.columns(3)
                deriv_stage = d_c1.selectbox(
                    "Derivative Stage",
                    ["cfDNA_Extract", "Bisulfite_Converted_DNA", "qPCR_Working_Stock"],
                    key=f"deriv_stage_{rec.patient_anon_id}",
                )
                parent_choices = [item["registry_id"] for item in lineage_info["rows"]] or [f"{rec.patient_anon_id}-RAW"]
                parent_sel = d_c2.selectbox(
                    "Parent Node",
                    parent_choices,
                    key=f"deriv_parent_{rec.patient_anon_id}",
                )
                deriv_code = d_c3.text_input(
                    "New Derivative ID",
                    value=f"{rec.patient_anon_id}-{'cfDNA' if 'cfDNA' in deriv_stage else ('BS' if 'Bisulfite' in deriv_stage else 'qPCR')}-{len(lineage_info['rows'])}",
                    key=f"deriv_id_{rec.patient_anon_id}",
                )
                q_c1, q_c2, q_c3 = st.columns(3)
                qty_ext = q_c1.text_input("Extracted / Input Qty", placeholder="e.g., 45 uL (18.4 ng)", key=f"deriv_ext_{rec.patient_anon_id}")
                qty_usd = q_c2.text_input("Used Qty", value="0 uL", key=f"deriv_usd_{rec.patient_anon_id}")
                qty_rem = q_c3.text_input("Stored Remaining Qty", placeholder="e.g., 45 uL (18.4 ng)", key=f"deriv_rem_{rec.patient_anon_id}")
                deriv_loc = st.text_input("Storage Freezer / Box", value=rec.freezer_location or "-80 degC", key=f"deriv_loc_{rec.patient_anon_id}")

                if st.button("Save Derivative to Parent-Child Lineage", key=f"btn_save_deriv_{rec.patient_anon_id}", type="primary"):
                    clean_did = deriv_code.strip()
                    if not clean_did:
                        st.error("Derivative ID cannot be empty.")
                    elif db.query(BioEntity).filter_by(registry_id=clean_did).first():
                        st.error(f"Derivative ID {clean_did} already exists.")
                    else:
                        parent_obj = db.query(BioEntity).filter_by(registry_id=parent_sel).first()
                        db.add(BioEntity(
                            registry_id=clean_did,
                            name=f"{rec.patient_anon_id} - {deriv_stage}",
                            entity_type=deriv_stage,
                            project_name=f"{rec.cohort}_Liquid_Biopsy",
                            parent_id=parent_obj.id if parent_obj else None,
                            metadata_json={
                                "patient_anon_id": rec.patient_anon_id,
                                "parent_registry_id": parent_sel,
                                "extracted_qty": qty_ext.strip() or "-",
                                "used_qty": qty_usd.strip() or "0",
                                "remaining_qty": qty_rem.strip() or qty_ext.strip() or "-",
                                "freezer_location": deriv_loc.strip(),
                            },
                        ))
                        db.commit()
                        backup_after_commit()
                        log_activity(current_user, "CREATE", "Derivative_Lineage", f"Added {clean_did} under {parent_sel}")
                        st.success(f"Added {clean_did} under parent {parent_sel}!")
                        st.rerun()

            with st.expander("Edit All Patient Details, Collection & Spin Timestamps, Freezer & Lab Parameters", expanded=True):
                from datetime import date as _d_cls, time as _t_cls
                from app.pii_crypto import encrypt_pii

                st.markdown("**1. Identity, Cohort & Whole-Blood Collection Timestamps**")
                id1, id2, id3 = st.columns(3)
                new_anon_id = id1.text_input(
                    "Sample ID",
                    value=rec.patient_anon_id or "",
                    key=f"upd_anon_{rec.patient_anon_id}",
                )
                dec_name = render_pii(rec.patient_name, rec.patient_anon_id, current_user) if rec.patient_name else ""
                new_patient_name = id2.text_input(
                    "Patient Full Name",
                    value=dec_name,
                    key=f"upd_pname_{rec.patient_anon_id}",
                )
                cohort_opts = ["Colon", "Rectal", "Colorectal", "Polyp", "Healthy Control", "Pending / Undocumented Classification"]
                new_cohort = id3.selectbox(
                    "Cohort",
                    cohort_opts,
                    index=cohort_opts.index(rec.cohort) if rec.cohort in cohort_opts else 0,
                    key=f"upd_cohort_{rec.patient_anon_id}",
                )

                id4, id5, id6, id7 = st.columns(4)
                new_age = id4.number_input(
                    "Age (0 = Undocumented)",
                    min_value=0,
                    max_value=120,
                    value=int(rec.age or 0),
                    key=f"upd_age_{rec.patient_anon_id}",
                )
                sex_opts = ["Male", "Female", "Other", "Undocumented"]
                new_sex = id5.selectbox(
                    "Sex",
                    sex_opts,
                    index=sex_opts.index(rec.sex) if rec.sex in sex_opts else 3,
                    key=f"upd_sex_{rec.patient_anon_id}",
                )
                col_undoc = id6.checkbox(
                    "Collection Time Undocumented",
                    value=(rec.collection_datetime is None),
                    key=f"upd_col_undoc_{rec.patient_anon_id}",
                )
                def_col_d = rec.collection_datetime.date() if rec.collection_datetime else _d_cls.today()
                def_col_t = rec.collection_datetime.time() if rec.collection_datetime else _t_cls(9, 0)
                new_col_date = id7.date_input(
                    "Collection Date",
                    value=def_col_d,
                    disabled=col_undoc,
                    key=f"upd_col_d_{rec.patient_anon_id}",
                )

                wb1, wb2, wb3, wb4, wb5 = st.columns(5)
                new_col_time = wb1.time_input(
                    "Collection Time",
                    value=def_col_t,
                    disabled=col_undoc,
                    key=f"upd_col_t_{rec.patient_anon_id}",
                )
                tube_opts = ["Streck cfDNA BCT", "K2-EDTA", "PaxGene Blood ccfDNA", "Serum SST", "Undocumented"]
                new_tube = wb2.selectbox(
                    "Tube Type",
                    tube_opts,
                    index=tube_opts.index(rec.tube_type) if rec.tube_type in tube_opts else 0,
                    key=f"upd_tube_{rec.patient_anon_id}",
                )
                new_bvol = wb3.number_input(
                    "Blood Vol (mL)",
                    min_value=0.0,
                    max_value=50.0,
                    value=float(rec.blood_volume_ml or 0.0),
                    step=0.5,
                    key=f"upd_bvol_{rec.patient_anon_id}",
                )
                new_col_by = wb4.text_input(
                    "Blood Taken By",
                    value="" if (rec.collected_by or "") == "Undocumented" else (rec.collected_by or ""),
                    key=f"upd_colby_{rec.patient_anon_id}",
                )
                new_proto = wb5.text_input(
                    "Protocol",
                    value=rec.protocol_used or "SOP-PLASMA-2SPIN-v1",
                    key=f"upd_proto_{rec.patient_anon_id}",
                )

                st.markdown("**2. Plasma Isolation Date, Spin Timings & Freezer Storage**")
                had_iso = bool(base.get("plasma_isolation_completed")) or bool(rec.first_spin_datetime)
                upd_iso_done = st.checkbox(
                    "Yes ? Plasma Isolated (Tick to enter/edit Isolation Date, 1st/2nd Spin & Freezer Shift Times)",
                    value=had_iso,
                    key=f"upd_iso_chk_{rec.patient_anon_id}",
                )
                if upd_iso_done:
                    def_iso_d = rec.first_spin_datetime.date() if rec.first_spin_datetime else def_col_d
                    def_s1_t = rec.first_spin_datetime.time() if rec.first_spin_datetime else _t_cls(10, 0)
                    def_s2_t = rec.second_spin_datetime.time() if rec.second_spin_datetime else _t_cls(10, 20)
                    def_frz_t = rec.cold_storage_datetime.time() if rec.cold_storage_datetime else _t_cls(10, 30)
                    iso_c1, iso_c2, iso_c3, iso_c4 = st.columns(4)
                    upd_iso_date = iso_c1.date_input("Plasma Isolation Date", value=def_iso_d, key=f"upd_iso_d_{rec.patient_anon_id}")
                    upd_s1_time = iso_c2.time_input("1st Spin Time (1600g)", value=def_s1_t, key=f"upd_s1_t_{rec.patient_anon_id}")
                    upd_s2_time = iso_c3.time_input("2nd Spin Time (12000rpm)", value=def_s2_t, key=f"upd_s2_t_{rec.patient_anon_id}")
                    upd_frz_time = iso_c4.time_input("Freezer Shift Time (Post-2nd Spin)", value=def_frz_t, key=f"upd_frz_t_{rec.patient_anon_id}")

                fz1, fz2 = st.columns([2, 1])
                new_frz = fz1.text_input(
                    "Freezer / Rack / Box Location",
                    value=rec.freezer_location or "",
                    placeholder="e.g., -80 degC Ultra-Low Freezer | F1-R2-Box04",
                    key=f"upd_frz_{rec.patient_anon_id}",
                )
                new_dur_days = fz2.number_input(
                    "Planned Storage Duration (Days)",
                    min_value=1,
                    max_value=3650,
                    value=int(base.get("storage_duration_days") or 365),
                    step=30,
                    key=f"upd_dur_{rec.patient_anon_id}",
                )

                st.markdown("**3. Baseline Lab Values, Clinical Checkboxes & Exclusion Status**")
                l1, l2, l3, l4, l5 = st.columns(5)
                val_cbc = l1.text_input("CBC", value=(base.get("CBC") or {}).get("value", ""), key=f"upd_cbc_{rec.patient_anon_id}")
                val_lft = l2.text_input("LFT", value=(base.get("LFT") or {}).get("value", ""), key=f"upd_lft_{rec.patient_anon_id}")
                val_cea = l3.text_input("CEA (ng/mL)", value=(base.get("CEA") or {}).get("value", ""), key=f"upd_cea_{rec.patient_anon_id}")
                val_ca199 = l4.text_input("CA 19-9 (U/mL)", value=(base.get("CA 19-9") or {}).get("value", ""), key=f"upd_ca199_{rec.patient_anon_id}")
                val_endo = l5.text_input(
                    "Endoscopy / Colonoscopy",
                    value=(base.get("Colonoscopy_Endoscopy") or {}).get("brief", "") or (base.get("Colonoscopy_Endoscopy") or {}).get("value", ""),
                    key=f"upd_endo_v_{rec.patient_anon_id}",
                )

                c_b1, c_b2, c_b3, c_b4 = st.columns(4)
                chk_hiv = c_b1.checkbox("HIV", value=bool(rec.chk_hiv), key=f"upd_hiv_{rec.patient_anon_id}")
                chk_hcv = c_b2.checkbox("HCV", value=bool(rec.chk_hcv), key=f"upd_hcv_{rec.patient_anon_id}")
                chk_hbv = c_b3.checkbox("HBV", value=bool(rec.chk_hbv), key=f"upd_hbv_{rec.patient_anon_id}")
                chk_biopsy = c_b4.checkbox("Histopathology / Biopsy", value=bool(rec.chk_biopsy), key=f"upd_biopsy_{rec.patient_anon_id}")

                c_b5, c_b6, c_b7, c_b8 = st.columns(4)
                chk_consent = c_b5.checkbox("Signed Consent", value=bool((base.get("Consent") or {}).get("checked", False)), key=f"upd_consent_{rec.patient_anon_id}")
                chk_imaging = c_b6.checkbox("Imaging", value=bool((base.get("Imaging") or {}).get("checked", False)), key=f"upd_img_{rec.patient_anon_id}")
                chk_endo = c_b7.checkbox(
                    "Colonoscopy / Endoscopy Done",
                    value=bool((base.get("Colonoscopy_Endoscopy") or {}).get("checked", False)) or bool(val_endo.strip()),
                    key=f"upd_endo_chk_{rec.patient_anon_id}",
                )
                chk_therapy_neg = c_b8.checkbox(
                    "Therapy Negative (Naive)",
                    value=bool(base.get("therapy_negative", True)),
                    key=f"upd_tneg_{rec.patient_anon_id}",
                )

                ex_c1, ex_c2 = st.columns([1, 2.5])
                upd_excl = ex_c1.checkbox(
                    "Exclusion Criterion Triggered?",
                    value=bool(rec.exclusion_triggered),
                    key=f"upd_excl_{rec.patient_anon_id}",
                )
                upd_excl_notes = ex_c2.text_input(
                    "Exclusion / Undocumented Parameter Notes",
                    value=rec.exclusion_notes or "",
                    key=f"upd_excl_notes_{rec.patient_anon_id}",
                )

                st.markdown("**4. Extra / Non-Baseline Tests & Attendant / Operator Indication (Optional)**")
                ex_t1, ex_t2 = st.columns(2)
                extra_sec_cur = dict(base.get("Extra_Tests") or {})
                upd_stool = ex_t1.text_input(
                    "Stool Test (e.g., FIT / Occult Blood / Calprotectin)",
                    value=extra_sec_cur.get("stool_test", ""),
                    key=f"upd_stool_{rec.patient_anon_id}",
                )
                upd_other_tests = ex_t2.text_input(
                    "Other Extra / Non-Baseline Tests & Results",
                    value=extra_sec_cur.get("other_tests", ""),
                    key=f"upd_other_tests_{rec.patient_anon_id}",
                )
                upd_op_ind = st.text_area(
                    "Attendant / Lab Operator Indication & Patient Remarks",
                    value=base.get("operator_indication", ""),
                    placeholder="e.g., Follow-up 3 months post-op, mild hemolysis noted, physician flagged for priority ctDNA...",
                    height=80,
                    key=f"upd_op_ind_{rec.patient_anon_id}",
                )

                if st.button("Save All Changes to Master Sheet", key=f"btn_upd_params_{rec.patient_anon_id}", type="primary", use_container_width=True):
                    old_id = rec.patient_anon_id
                    clean_new_id = new_anon_id.strip() or old_id
                    if clean_new_id != old_id and db.query(ClinicalIntakeRecord).filter_by(patient_anon_id=clean_new_id).first():
                        st.error(f"Sample ID '{clean_new_id}' already exists. Choose a unique Sample ID.")
                    else:
                        rec.patient_anon_id = clean_new_id
                        if new_patient_name.strip():
                            rec.patient_name = encrypt_pii(new_patient_name.strip())
                        rec.cohort = new_cohort
                        rec.age = int(new_age) if int(new_age) > 0 else None
                        rec.sex = new_sex
                        rec.tube_type = new_tube
                        rec.blood_volume_ml = float(new_bvol)
                        rec.collected_by = new_col_by.strip() or "Undocumented"
                        rec.protocol_used = new_proto.strip() or "SOP-PLASMA-2SPIN-v1"
                        rec.freezer_location = new_frz.strip()
                        base["storage_duration_days"] = int(new_dur_days)

                        if col_undoc:
                            rec.collection_datetime = None
                        else:
                            rec.collection_datetime = datetime.combine(new_col_date, new_col_time)

                        if upd_iso_done:
                            dt_s1 = datetime.combine(upd_iso_date, upd_s1_time)
                            dt_s2 = datetime.combine(upd_iso_date, upd_s2_time)
                            dt_frz = datetime.combine(upd_iso_date, upd_frz_time)
                            rec.first_spin_datetime = dt_s1
                            rec.second_spin_datetime = dt_s2
                            rec.cold_storage_datetime = dt_frz
                            rec.cold_chain_transit_mins = int(round((dt_frz - dt_s2).total_seconds() / 60.0))
                            base["plasma_isolation_completed"] = True
                            base["plasma_isolation_date"] = str(upd_iso_date)
                            base["timestamps_undocumented"] = False
                            if rec.collection_datetime:
                                p_mins = int(round((dt_s1 - rec.collection_datetime).total_seconds() / 60.0))
                                base["timeline1_pre_spin_mins"] = p_mins
                                base["timeline1_pre_spin_days"] = round(p_mins / 1440.0, 2)
                            else:
                                base["timeline1_pre_spin_mins"] = None
                                base["timeline1_pre_spin_days"] = 0.0
                            base["timeline2_post_spin2_to_freezer_mins"] = rec.cold_chain_transit_mins
                            base["spin1_to_spin2_mins"] = int(round((dt_s2 - dt_s1).total_seconds() / 60.0))
                        else:
                            rec.first_spin_datetime = None
                            rec.second_spin_datetime = None
                            rec.cold_storage_datetime = None
                            rec.cold_chain_transit_mins = None
                            base["plasma_isolation_completed"] = False
                            base["plasma_isolation_date"] = ""
                            base["timestamps_undocumented"] = bool(col_undoc)
                            base["timeline1_pre_spin_mins"] = None
                            base["timeline1_pre_spin_days"] = 0.0
                            base["timeline2_post_spin2_to_freezer_mins"] = None
                            base["spin1_to_spin2_mins"] = 0

                        rec.chk_cbc = bool(val_cbc.strip()) or rec.chk_cbc
                        rec.chk_lft = bool(val_lft.strip()) or rec.chk_lft
                        rec.chk_cea = bool(val_cea.strip()) or rec.chk_cea
                        rec.chk_ca19_9 = bool(val_ca199.strip()) or rec.chk_ca19_9
                        rec.chk_hiv = chk_hiv
                        rec.chk_hcv = chk_hcv
                        rec.chk_hbv = chk_hbv
                        rec.chk_biopsy = chk_biopsy
                        rec.exclusion_triggered = upd_excl
                        rec.exclusion_notes = upd_excl_notes.strip()

                        for k_lab, v_lab in (("CBC", val_cbc), ("LFT", val_lft), ("CEA", val_cea), ("CA 19-9", val_ca199)):
                            sec = dict(base.get(k_lab) or {})
                            sec["value"] = v_lab.strip()
                            base[k_lab] = sec

                        endo_sec = dict(base.get("Colonoscopy_Endoscopy") or {})
                        endo_sec["checked"] = bool(chk_endo or val_endo.strip())
                        endo_sec["brief"] = val_endo.strip()
                        endo_sec["value"] = val_endo.strip()
                        base["Colonoscopy_Endoscopy"] = endo_sec

                        c_sec = dict(base.get("Consent") or {})
                        c_sec["checked"] = chk_consent
                        base["Consent"] = c_sec

                        img_sec = dict(base.get("Imaging") or {})
                        img_sec["checked"] = chk_imaging
                        base["Imaging"] = img_sec

                        base["therapy_negative"] = chk_therapy_neg
                        extra_save = dict(base.get("Extra_Tests") or {})
                        extra_save["stool_test"] = upd_stool.strip()
                        extra_save["other_tests"] = upd_other_tests.strip()
                        if upd_stool.strip() or upd_other_tests.strip():
                            extra_save["checked"] = True
                        base["Extra_Tests"] = extra_save
                        base["operator_indication"] = upd_op_ind.strip()
                        grid["_baseline_lab_values"] = base
                        rec.aliquot_grid = grid

                        if clean_new_id != old_id:
                            old_raw = db.query(BioEntity).filter_by(registry_id=f"{old_id}-RAW").first()
                            if old_raw:
                                old_raw.registry_id = f"{clean_new_id}-RAW"
                                old_raw.name = f"{clean_new_id} ({new_patient_name.strip() or dec_name}) - Primary {new_tube}"
                            st.session_state["active_three_pane_patient_id"] = clean_new_id

                        from modules.clinical_intake.intake_form import evaluate_qc_deficiencies
                        q_status, m_list = evaluate_qc_deficiencies(
                            {
                                "patient_anon_id": rec.patient_anon_id or "",
                                "patient_name": new_patient_name.strip() or dec_name or "ENCRYPTED",
                                "cohort": rec.cohort or "",
                                "age": rec.age,
                                "sex": rec.sex,
                                "blood_volume_ml": rec.blood_volume_ml,
                                "tube_type": rec.tube_type or "",
                                "collected_by": rec.collected_by or "",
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
                            },
                            {
                                "storage_duration_days": int(new_dur_days),
                                "timestamps_undocumented": bool(col_undoc),
                                "plasma_isolation_completed": bool(upd_iso_done),
                                "pre_spin_mins": base.get("timeline1_pre_spin_mins"),
                                "spin1_to_spin2_mins": base.get("spin1_to_spin2_mins", 0),
                                "chk_consent": chk_consent,
                                "chk_endoscopy": bool(chk_endo or val_endo.strip()),
                                "chk_therapy_negative": chk_therapy_neg,
                            },
                        )
                        rec.qc_status = q_status
                        rec.missing_fields_summary = "; ".join(m_list) if m_list else "All Baseline Criteria Verified"

                        db.commit()
                        backup_after_commit()
                        log_activity(current_user, "UPDATE", "Clinical_Intake", f"Full Master Sheet edit saved for {rec.patient_anon_id} (QC: {q_status})")
                        st.success(f"Saved all updates for {rec.patient_anon_id}! (QC Status: {q_status})")
                        st.rerun()

    # =========================================================================
    # BOTTOM-RIGHT WINDOW: PINPOINTED BASELINE PICTURES
    # =========================================================================
    with right_pane:
        st.markdown(f"### 3. Pinpointed Baseline Reports & Photos — `{rec.patient_anon_id}`")

        tagged_items = []
        for cat_key, cat_label in EVIDENCE_CATEGORIES:
            sec = base.get(cat_key) or {}
            ev_list = sec.get("evidence") or []
            file_notes = sec.get("file_notes") or {}
            fallback_note = sec.get("value") or sec.get("brief") or ""
            for fpath in ev_list:
                bname = os.path.basename(fpath) if fpath else ""
                per_file_note = file_notes.get(fpath) or file_notes.get(bname) or fallback_note or bname
                tagged_items.append({
                    "tag": cat_label,
                    "cat_key": cat_key,
                    "value": per_file_note,
                    "path": fpath,
                })

        if tagged_items:
            tag_filter_opts = ["All Baseline Tags"] + sorted({item["tag"] for item in tagged_items})
            chosen_tag = st.selectbox("Filter Pictures by Baseline Parameter", tag_filter_opts, key=f"pic_tag_flt_{rec.patient_anon_id}")
            shown_items = [it for it in tagged_items if chosen_tag == "All Baseline Tags" or it["tag"] == chosen_tag]

            for idx, item in enumerate(shown_items, start=1):
                badge_val = f" — **{item['value']}**" if item["value"] else ""
                st.markdown(f"**[{item['tag']}]**{badge_val} (`{os.path.basename(item['path'])}`)")
                if os.path.exists(item["path"]):
                    ext = os.path.splitext(item["path"])[1].lower()
                    if ext in (".png", ".jpg", ".jpeg", ".webp"):
                        st.image(item["path"], caption=f"{rec.patient_anon_id} | {item['tag']} {item['value']}", use_container_width=True)
                    else:
                        with open(item["path"], "rb") as fp:
                            st.download_button(
                                label=f"Open / Download {item['tag']} PDF ({os.path.basename(item['path'])})",
                                data=fp.read(),
                                file_name=os.path.basename(item["path"]),
                                key=f"dl_{rec.patient_anon_id}_{idx}",
                            )
                else:
                    st.caption(f"File path recorded: `{item['path']}` (reconnect F:\\ drive if stored externally)")
                if not visitor_mode:
                    if st.button(f"Delete This {item['tag']} File", key=f"del_pic_{rec.patient_anon_id}_{idx}", type="secondary"):
                        sec = dict(base.get(item["cat_key"]) or {})
                        ev_list = list(sec.get("evidence") or [])
                        if item["path"] in ev_list:
                            ev_list.remove(item["path"])
                        sec["evidence"] = ev_list
                        fnotes = dict(sec.get("file_notes") or {})
                        fnotes.pop(item["path"], None)
                        fnotes.pop(os.path.basename(item["path"]), None)
                        sec["file_notes"] = fnotes
                        base[item["cat_key"]] = sec
                        grid["_baseline_lab_values"] = base
                        rec.aliquot_grid = grid
                        if os.path.exists(item["path"]):
                            try:
                                os.remove(item["path"])
                            except Exception:
                                pass
                        db.commit()
                        backup_after_commit()
                        log_activity(current_user, "DELETE", "Baseline_Photo", f"Deleted {os.path.basename(item['path'])} from [{item['tag']}] for {rec.patient_anon_id}")
                        st.success(f"Deleted {os.path.basename(item['path'])}.")
                        st.rerun()
                st.divider()
        else:
            st.info("No baseline pictures uploaded yet for this sample. Pinpoint and upload one below.")

        if not visitor_mode:
            st.markdown("#### Pinpoint & Attach Baseline Photo / Report")
            u_cat_label = st.selectbox(
                "Pinpoint Baseline Parameter",
                [lbl for _, lbl in EVIDENCE_CATEGORIES],
                key=f"pin_cat_{rec.patient_anon_id}",
            )
            u_cat_key = next(k for k, lbl in EVIDENCE_CATEGORIES if lbl == u_cat_label)
            u_note = st.text_input(
                f"{u_cat_label} Value / Pinpoint Annotation",
                placeholder="e.g., 13.69 ng/mL or Lesion in sigmoid colon",
                key=f"pin_note_{rec.patient_anon_id}",
            )
            u_files = st.file_uploader(
                f"Upload {u_cat_label} Photo or PDF (Saved to F:\\AliquotOS_Vault)",
                type=["png", "jpg", "jpeg", "pdf"],
                accept_multiple_files=True,
                key=f"pin_files_{rec.patient_anon_id}",
            )
            if st.button(f"Pinpoint & Save to {u_cat_label}", key=f"btn_pin_save_{rec.patient_anon_id}", type="primary"):
                if not u_files:
                    st.error("Choose at least one image or PDF file first.")
                else:
                    
                    dec_pname = render_pii(rec.patient_name, rec.patient_anon_id, current_user) if rec.patient_name else ""
                    import re as _re_lbl
                    safe_lbl = _re_lbl.sub(r"[^A-Za-z0-9_-]+", "_", u_note.strip())[:40].strip("_") if u_note.strip() else ""
                    prefix_lbl = f"{rec.patient_anon_id}_{u_cat_key.lower()}" + (f"_{safe_lbl}" if safe_lbl else "")
                    saved_paths = _save_files(u_files, prefix_lbl, anon_id=rec.patient_anon_id, patient_name=dec_pname)
                    sec = dict(base.get(u_cat_key) or {})
                    existing_ev = list(sec.get("evidence") or [])
                    existing_ev.extend(saved_paths)
                    sec["evidence"] = existing_ev
                    fnotes = dict(sec.get("file_notes") or {})
                    for sp in saved_paths:
                        if u_note.strip():
                            fnotes[sp] = u_note.strip()
                            fnotes[os.path.basename(sp)] = u_note.strip()
                    sec["file_notes"] = fnotes
                    if u_note.strip() and not sec.get("value"):
                        sec["value"] = u_note.strip()
                    if u_cat_key in ("Biopsy", "Consent", "Imaging", "Colonoscopy_Endoscopy", "Extra_Tests"):
                        sec["checked"] = True
                    base[u_cat_key] = sec
                    grid["_baseline_lab_values"] = base
                    rec.aliquot_grid = grid

                    if u_cat_key == "CEA":
                        rec.chk_cea = True
                    elif u_cat_key == "CA 19-9":
                        rec.chk_ca19_9 = True
                    elif u_cat_key == "CBC":
                        rec.chk_cbc = True
                    elif u_cat_key == "LFT":
                        rec.chk_lft = True
                    elif u_cat_key == "HIV":
                        rec.chk_hiv = True
                    elif u_cat_key == "HCV":
                        rec.chk_hcv = True
                    elif u_cat_key == "HBV":
                        rec.chk_hbv = True
                    elif u_cat_key == "Biopsy":
                        rec.chk_biopsy = True

                    db.commit()
                    backup_after_commit()
                    log_activity(current_user, "UPLOAD", "Baseline_Photo", f"Pinned {len(saved_paths)} file(s) to {u_cat_label} for {rec.patient_anon_id}")
                    st.success(f"Pinned {len(saved_paths)} file(s) under [{u_cat_label}] inside {os.path.dirname(saved_paths[0])}!")
                    st.rerun()

    db.close()