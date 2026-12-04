import streamlit as st
from database.models import (
    SessionLocal, ClinicalIntakeRecord, BioEntity, StorageSlot,
    default_20_slot_grid, backup_after_commit
)
from app.audit_logger import log_activity
from app.pii_crypto import render_pii, is_visitor_session


def render_initial_aliquot_setup_tab(current_user: dict):
    st.subheader("Initial 20-Slot Aliquot Naming, Cryobox Storage & Straight-Away Biobanking")
    st.caption("Configure Slots 1 to 20, assign Freezer Unit + Cryobox Name, and deposit aliquots straight into the 9x9 Biobank Storage Grid in one step.")

    db = SessionLocal()
    records = db.query(ClinicalIntakeRecord).order_by(ClinicalIntakeRecord.created_at.desc()).all()
    if not records:
        st.info("Log a patient in Sub-Tab 1 first before configuring initial 20-slot aliquots.")
        db.close()
        return

    options = [
        f"{r.patient_anon_id} | {render_pii(r.patient_name, r.patient_anon_id, current_user)} ({r.cohort})"
        for r in records
    ]
    selected = st.selectbox("Select Patient Record for Aliquot & Biobank Storage", options, key="init_aliq_select")
    chosen_id = selected.split(" | ")[0].strip()
    rec = db.query(ClinicalIntakeRecord).filter_by(patient_anon_id=chosen_id).first()

    existing_grid = dict(rec.aliquot_grid or default_20_slot_grid())
    baseline_meta = dict(existing_grid.get("_baseline_lab_values") or {})

    # Parse existing freezer & box details if already entered during intake
    raw_loc = rec.freezer_location or ""
    default_freezer = "-80 degC Ultra-Low Freezer"
    default_box = baseline_meta.get("freezer_box", "")
    if "|" in raw_loc:
        parts = [p.strip() for p in raw_loc.split("|", 1)]
        if parts[0]:
            default_freezer = parts[0]
        if parts[1] and not default_box:
            default_box = parts[1]
    elif raw_loc and not default_box:
        default_box = raw_loc

    st.markdown("#### 1. Direct Freezer & Cryobox Storage Location")
    s1, s2, s3, s4 = st.columns([1.3, 1.3, 1, 1])
    freezer_options = ["-80 degC Ultra-Low Freezer", "-20 degC Freezer", "Liquid Nitrogen (-196 degC)"]
    f_idx = freezer_options.index(default_freezer) if default_freezer in freezer_options else 0
    freezer_unit = s1.selectbox("Freezer Unit / Temperature", freezer_options, index=f_idx, key=f"biobank_freezer_{chosen_id}")
    box_name = s2.text_input(
        "Cryobox Name / Rack-Box ID",
        value=default_box or "CRC-BOX-01",
        placeholder="e.g., F1-R2-CRC-BOX-01",
        key=f"biobank_box_{chosen_id}",
    )
    start_row = s3.selectbox("Start Cryobox Row", ["A", "B", "C", "D", "E", "F", "G", "H", "I"], index=0, key=f"biobank_row_{chosen_id}")
    start_col = s4.number_input("Start Cryobox Col (1-9)", min_value=1, max_value=9, value=1, key=f"biobank_col_{chosen_id}")

    auto_biobank = st.checkbox(
        "Straight-Away Biobanking: Automatically assign all non-empty aliquots into consecutive 9x9 Cryobox slots upon saving",
        value=True,
        key=f"biobank_auto_{chosen_id}",
    )

    st.markdown("#### 2. 20-Slot Aliquot Naming & Volume Setup")
    st.caption("Slot 1 = Tissue | Slot 2 = Buffy Coat | Slots 3 to 20 = Plasma Aliquots 1 to 18")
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
                "freezer_unit": freezer_unit if vol > 0 else "",
                "box_name": box_name.strip() if vol > 0 else "",
            }

    if is_visitor_session(current_user):
        st.info("Visitor / Observer Mode: Saving or modifying biobank storage slots is disabled.")
        db.close()
        return

    if st.button("Save Aliquots & Execute Straight-Away Biobanking", type="primary", use_container_width=True):
        clean_box = box_name.strip()
        if not clean_box:
            st.error("Please enter a Cryobox Name / Rack-Box ID before biobanking.")
            db.close()
            return

        full_location = f"{freezer_unit} | {clean_box}"
        rec.freezer_location = full_location
        baseline_meta["freezer_temp"] = freezer_unit
        baseline_meta["freezer_box"] = clean_box
        updated_grid["_baseline_lab_values"] = baseline_meta
        rec.aliquot_grid = updated_grid
        rec.total_aliquots_used = used_count

        parent_ent = db.query(BioEntity).filter_by(registry_id=f"{chosen_id}-RAW").first()
        rows_alpha = ["A", "B", "C", "D", "E", "F", "G", "H", "I"]
        linear_idx = rows_alpha.index(start_row) * 9 + (int(start_col) - 1)

        stored_slots_summary = []
        for idx in range(1, 21):
            s_val = updated_grid[f"Slot_{idx}"]
            if s_val["volume_ul"] <= 0:
                continue

            child_id = f"{chosen_id}-S{idx}"
            lbl = s_val["label"]
            d_type = "Tissue_Derivative" if "Tissue" in lbl else ("Buffy_Coat" if "Buffy" in lbl else "Plasma_Aliquot")

            # Ensure BioEntity derivative exists
            ent = db.query(BioEntity).filter_by(registry_id=child_id).first()
            if not ent and parent_ent:
                ent = BioEntity(
                    registry_id=child_id,
                    name=f"{chosen_id} - {lbl}",
                    entity_type=d_type,
                    project_name=parent_ent.project_name,
                    parent_id=parent_ent.id,
                    metadata_json={
                        "patient_anon_id": chosen_id,
                        "volume_ul": s_val["volume_ul"],
                        "freezer_location": full_location,
                        "notes": f"{lbl} ({s_val['volume_ul']} uL)",
                    },
                )
                db.add(ent)
                db.flush()

            # Straight-Away Biobanking into 9x9 StorageSlot table
            if auto_biobank and ent:
                placed = False
                while linear_idx < 81:
                    r_let = rows_alpha[linear_idx // 9]
                    c_num = (linear_idx % 9) + 1
                    linear_idx += 1

                    existing_slot = (
                        db.query(StorageSlot)
                        .filter_by(freezer_name=freezer_unit, box_name=clean_box, row_label=r_let, col_number=c_num)
                        .first()
                    )
                    if existing_slot is None:
                        db.add(StorageSlot(
                            freezer_name=freezer_unit,
                            box_name=clean_box,
                            row_label=r_let,
                            col_number=c_num,
                            bio_entity_id=ent.id,
                            status="Occupied",
                        ))
                        updated_grid[f"Slot_{idx}"]["cryobox_coord"] = f"{clean_box} [{r_let}{c_num}]"
                        stored_slots_summary.append(f"S{idx}->{r_let}{c_num}")
                        placed = True
                        break
                    elif existing_slot.bio_entity_id == ent.id:
                        updated_grid[f"Slot_{idx}"]["cryobox_coord"] = f"{clean_box} [{r_let}{c_num}]"
                        stored_slots_summary.append(f"S{idx}->{r_let}{c_num}")
                        placed = True
                        break

                if not placed:
                    st.warning(f"Cryobox '{clean_box}' became full (81/81 slots) before placing {child_id}.")

        rec.aliquot_grid = updated_grid
        db.commit()
        backup_after_commit()
        log_activity(
            current_user,
            "UPDATE",
            "Biobank_Direct_Storage",
            f"Biobanked {chosen_id} into {full_location} ({', '.join(stored_slots_summary[:8])}).",
        )
        st.success(
            f"Saved 20-slot setup & biobanked {len(stored_slots_summary)} aliquot(s) into **{full_location}** "
            f"({', '.join(stored_slots_summary) if stored_slots_summary else 'No new empty slots needed'})."
        )

    db.close()