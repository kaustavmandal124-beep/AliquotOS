import streamlit as st
from database.models import (
    SessionLocal, ClinicalIntakeRecord, BioEntity, default_20_slot_grid, backup_after_commit
)
from app.audit_logger import log_activity


def render_initial_aliquot_setup_tab(current_user: dict):
    st.subheader("Initial 20-Slot Aliquot Naming & Volume Setup")
    st.caption("Slot 1 = Tissue | Slot 2 = Buffy Coat | Slots 3 to 20 = Plasma Aliquots 1 to 18")

    db = SessionLocal()
    records = db.query(ClinicalIntakeRecord).order_by(ClinicalIntakeRecord.created_at.desc()).all()
    if not records:
        st.info("Log a patient in Sub-Tab 1 first before configuring initial 20-slot aliquots.")
        db.close()
        return

    options = [f"{r.patient_anon_id} - {r.patient_name} ({r.cohort})" for r in records]
    selected = st.selectbox("Select Patient Record to Configure Initial 20-Slot Aliquots", options, key="init_aliq_select")
    chosen_id = selected.split(" - ")[0].strip()
    rec = db.query(ClinicalIntakeRecord).filter_by(patient_anon_id=chosen_id).first()

    existing_grid = dict(rec.aliquot_grid or default_20_slot_grid())
    baseline_meta = existing_grid.get("_baseline_lab_values")

    g_cols = st.columns(5)
    updated_grid = {}
    used_count = 0

    for idx in range(1, 21):
        slot_key = f"Slot_{idx}"
        cur = existing_grid.get(slot_key, {
            "label": f"{idx}: Plasma Aliquot {idx - 2}" if idx >= 3 else ("1: Tissue" if idx == 1 else "2: Buffy Coat"),
            "volume_ul": 0,
            "status": "Empty",
            "used": False,
            "thaw_cycles": 0,
        })
        default_vol = int(cur.get("volume_ul", 0) or 0)
        if default_vol == 0 and 3 <= idx <= 10 and cur.get("status") == "Empty":
            default_vol = 500

        with g_cols[(idx - 1) % 5]:
            lbl = st.text_input(f"Slot {idx}", value=cur.get("label", slot_key), key=f"setup_lbl_{chosen_id}_{idx}")
            vol = st.number_input("Vol (uL)", min_value=0, max_value=5000, value=default_vol, step=50, key=f"setup_vol_{chosen_id}_{idx}")
            is_used = bool(cur.get("used", False))
            if is_used:
                used_count += 1
            updated_grid[slot_key] = {
                "label": lbl,
                "volume_ul": vol,
                "status": "Used" if is_used else ("Stored" if vol > 0 else "Empty"),
                "used": is_used,
                "thaw_cycles": int(cur.get("thaw_cycles", 0) or 0),
            }

    if baseline_meta is not None:
        updated_grid["_baseline_lab_values"] = baseline_meta

    if st.button("Save Initial 20-Slot Aliquot Setup & Link Derivatives", type="primary"):
        rec.aliquot_grid = updated_grid
        rec.total_aliquots_used = used_count

        parent_ent = db.query(BioEntity).filter_by(registry_id=f"{chosen_id}-RAW").first()
        if parent_ent:
            for idx in range(1, 21):
                s_val = updated_grid[f"Slot_{idx}"]
                if s_val["volume_ul"] > 0:
                    child_id = f"{chosen_id}-S{idx}"
                    if not db.query(BioEntity).filter_by(registry_id=child_id).first():
                        lbl = s_val["label"]
                        d_type = "Tissue_Derivative" if "Tissue" in lbl else ("Buffy_Coat" if "Buffy" in lbl else "Plasma_Aliquot")
                        db.add(BioEntity(
                            registry_id=child_id,
                            name=f"{chosen_id} - {lbl}",
                            entity_type=d_type,
                            project_name=parent_ent.project_name,
                            parent_id=parent_ent.id,
                            metadata_json={
                                "patient_anon_id": chosen_id,
                                "volume_ul": s_val["volume_ul"],
                                "notes": f"{lbl} ({s_val['volume_ul']} uL)",
                            },
                        ))

        db.commit()
        backup_after_commit()
        log_activity(current_user, "UPDATE", "Initial_Aliquot_Setup", f"Configured 20-slot aliquot volumes for {chosen_id}.")
        st.success(f"Saved initial 20-slot aliquot setup for {chosen_id} and linked active derivatives to the sample tree.")
        st.rerun()

    db.close()
