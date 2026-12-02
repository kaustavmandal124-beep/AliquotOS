import streamlit as st
from database.models import SessionLocal, BioEntity, StorageSlot
from database.models import backup_after_commit
from app.audit_logger import log_activity


def render_freezer_map(current_user: dict):
    st.subheader("Digital Twin Freezer Box & Plate Well Map")
    db = SessionLocal()
    b1, b2, b3 = st.columns(3)
    freezer_name = b1.text_input("Freezer Unit", value="-80C_Freezer_01")
    box_name = b2.text_input("Rack / Box / Plate ID", value="RackA_Box01")
    grid_format = b3.selectbox("Container Format", ["9x9 Cryobox (81 wells)", "8x12 Plate (96 wells)"])

    rows_list = list("ABCDEFGHI") if "9x9" in grid_format else list("ABCDEFGH")
    cols_list = list(range(1, 10)) if "9x9" in grid_format else list(range(1, 13))

    slots = db.query(StorageSlot).filter_by(freezer_name=freezer_name, rack_box_name=box_name).all()
    slot_lookup = {s.well_coordinate: s for s in slots}

    st.markdown(f"**Container Map: `{freezer_name} -> {box_name}`** (`🟢 Occupied` | `⬜ Empty`)")
    for r_char in rows_list:
        row_cols = st.columns(len(cols_list))
        for idx, c_num in enumerate(cols_list):
            coord = f"{r_char}{c_num}"
            s_obj = slot_lookup.get(coord)
            if s_obj and s_obj.entity_registry_id:
                row_cols[idx].markdown(f"🟢 **{coord}**<br><small>{s_obj.entity_registry_id}</small>", unsafe_allow_html=True)
            else:
                row_cols[idx].markdown(f"⬜ {coord}", unsafe_allow_html=True)

    st.divider()
    st.subheader("Assign / Update Well Position")
    u1, u2, u3, u4 = st.columns(4)
    all_coords = [f"{r}{c}" for r in rows_list for c in cols_list]
    target_coord = u1.selectbox("Well Coordinate", all_coords)
    entities = db.query(BioEntity).order_by(BioEntity.registry_id).all()
    chosen_reg = u2.selectbox("Assign Registry ID (Blank to Empty)", [""] + [e.registry_id for e in entities])
    vol_ul = u3.number_input("Volume (uL)", min_value=0.0, max_value=5000.0, value=500.0, step=25.0)
    thaw_inc = u4.number_input("Freeze-Thaw Count", min_value=0, max_value=30, value=0)

    if st.button("Save Well Assignment", type="primary"):
        existing_slot = slot_lookup.get(target_coord)
        if chosen_reg and existing_slot and existing_slot.entity_registry_id and existing_slot.entity_registry_id != chosen_reg:
            st.error(f"Well {target_coord} already holds {existing_slot.entity_registry_id}. Empty it first.")
            db.close()
            return
        if chosen_reg:
            elsewhere = db.query(StorageSlot).filter(StorageSlot.entity_registry_id == chosen_reg).all()
            elsewhere = [s for s in elsewhere if not (s.freezer_name == freezer_name and s.rack_box_name == box_name and s.well_coordinate == target_coord)]
            if elsewhere:
                s0 = elsewhere[0]
                st.error(f"{chosen_reg} is already placed at {s0.freezer_name}/{s0.rack_box_name}/{s0.well_coordinate}. Empty that well first.")
                db.close()
                return
        before = (existing_slot.entity_registry_id, existing_slot.volume_ul, existing_slot.thaw_count) if existing_slot else None
        if existing_slot:
            existing_slot.entity_registry_id = chosen_reg if chosen_reg else None
            existing_slot.volume_ul = vol_ul if chosen_reg else 0.0
            existing_slot.thaw_count = thaw_inc if chosen_reg else 0
        else:
            db.add(StorageSlot(
                freezer_name=freezer_name, rack_box_name=box_name, well_coordinate=target_coord,
                entity_registry_id=chosen_reg if chosen_reg else None,
                volume_ul=vol_ul if chosen_reg else 0.0, thaw_count=thaw_inc if chosen_reg else 0
            ))
        db.commit()
        backup_after_commit()
        log_activity(current_user, "UPDATE", "Freezer_Map",
                     f"{freezer_name}/{box_name}/{target_coord}: {before} -> ({chosen_reg or None}, {vol_ul if chosen_reg else 0.0}, {thaw_inc if chosen_reg else 0})")
        st.success(f"Updated {freezer_name} / {box_name} well {target_coord}!")
        st.rerun()
    db.close()