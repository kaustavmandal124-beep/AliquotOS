import streamlit as st
from database.models import SessionLocal, ClinicalIntakeRecord, default_20_slot_grid
from database.models import backup_after_commit
from app.audit_logger import log_activity


def render_aliquot_grid(current_user: dict):
    st.subheader("20-Slot Sample Grid (Tissue, Buffy Coat & Plasma 118)")
    db = SessionLocal()
    records = db.query(ClinicalIntakeRecord).order_by(ClinicalIntakeRecord.patient_anon_id).all()

    if not records:
        st.info("Log a patient sample in Tab 1 to manage its 20-slot aliquot grid.")
        db.close()
        return

    chosen_id = st.selectbox("Select Patient Anonymized ID", [r.patient_anon_id for r in records])
    rec = db.query(ClinicalIntakeRecord).filter_by(patient_anon_id=chosen_id).first()

    if rec:
        grid = dict(rec.aliquot_grid or {})
        for k, v in default_20_slot_grid().items():
            if k not in grid:
                grid[k] = v

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Cohort", rec.cohort)
        m2.metric("Aliquots Used", f"{rec.total_aliquots_used} / 20")
        m3.metric("Total Thaw Cycles", rec.thaw_cycles)
        m4.metric("Freezer Location", rec.freezer_location or "Unassigned")

        cols = st.columns(5)
        used_count = 0
        max_thaw = rec.thaw_cycles

        for idx in range(1, 21):
            slot_key = f"Slot_{idx}"
            slot = grid[slot_key]
            with cols[(idx - 1) % 5]:
                st.markdown(f"**{slot['label']}**")
                new_name = st.text_input("Label", value=slot["label"], key=f"ed_lbl_{chosen_id}_{idx}")
                is_used = st.checkbox("Used", value=slot["used"], key=f"ed_use_{chosen_id}_{idx}")
                thaw_c = st.number_input("Thaws", min_value=0, max_value=20, value=slot["thaw_cycles"], key=f"ed_thw_{chosen_id}_{idx}")
                grid[slot_key]["label"] = new_name
                grid[slot_key]["used"] = is_used
                grid[slot_key]["thaw_cycles"] = thaw_c
                grid[slot_key]["status"] = "Used" if is_used else ("Stored" if slot["volume_ul"] > 0 else "Empty")
                if is_used:
                    used_count += 1
                if thaw_c > max_thaw:
                    max_thaw = thaw_c

        reason = st.text_input("Reason for change *", key=f"reason_grid_{chosen_id}")
        if st.button("Update 20-Slot Grid & Thaw Count", type="primary"):
            if not reason.strip():
                st.error("Enter a reason for the change.")
                db.close()
                return
            old = dict(rec.aliquot_grid or {})
            changes = []
            for k in [f"Slot_{i}" for i in range(1, 21)]:
                o, n = old.get(k, {}), grid[k]
                for fld in ("label", "used", "thaw_cycles"):
                    if o.get(fld) != n.get(fld):
                        changes.append(f"{k}.{fld}: {o.get(fld)} -> {n.get(fld)}")
                if o.get("thaw_cycles", 0) > n.get("thaw_cycles", 0):
                    st.error(f"{k}: thaw count cannot go down ({o.get('thaw_cycles')} -> {n.get('thaw_cycles')}).")
                    db.close()
                    return
            rec.aliquot_grid = grid
            rec.total_aliquots_used = used_count
            rec.thaw_cycles = max_thaw
            db.commit()
            backup_after_commit()
            log_activity(current_user, "UPDATE", "Aliquot_Grid",
                         f"{chosen_id}: {'; '.join(changes) or 'no field changes'}. Reason: {reason.strip()}")
            st.success(f"Updated 20-slot aliquot grid for {chosen_id} ({used_count}/20 used).")
            st.rerun()
    db.close()
