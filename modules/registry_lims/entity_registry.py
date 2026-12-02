import streamlit as st
import pandas as pd
from database.models import SessionLocal, BioEntity, ProjectWorkspace
from database.models import backup_after_commit
from app.audit_logger import log_activity


def render_entity_registry(current_user: dict):
    st.subheader("Register Biomolecule, Plasmid, Cell Line, or Extracted Sample")
    db = SessionLocal()
    existing_entities = db.query(BioEntity).order_by(BioEntity.registry_id).all()
    projects = [p.project_name for p in db.query(ProjectWorkspace).all()] or ["CRC_Liquid_Biopsy"]

    parent_options = {"None (Root / Primary Sample)": None}
    for ent in existing_entities:
        parent_options[f"{ent.registry_id} - {ent.name} ({ent.entity_type})"] = ent.id

    with st.form("register_entity_form"):
        c1, c2, c3, c4 = st.columns(4)
        reg_id = c1.text_input("Unique Registry ID *", placeholder="e.g., PD-CRC-001-cfDNA-01")
        ent_name = c2.text_input("Entity Name *", placeholder="e.g., Patient 001 cfDNA")
        ent_type = c3.selectbox(
            "Entity Type *",
            ["Primary_Blood", "Plasma_Aliquot", "Buffy_Coat", "Tissue", "cfDNA_Extract", "Bisulfite_Library", "Plasmid", "Primer", "Cell_Line", "Reagent"]
        )
        proj_name = c4.selectbox("Project Folder", projects)

        c5, c6 = st.columns([2, 1])
        parent_label = c5.selectbox("Parent Sample (Auto-Builds Lineage)", list(parent_options.keys()))
        conc_notes = c6.text_input("Concentration / Metadata", placeholder="e.g., 14.2 ng/uL")
        seq_text = st.text_area("Sequence / Construct / Notes (Optional)", height=70)

        if st.form_submit_button("Register Entity", type="primary"):
            if not reg_id.strip() or not ent_name.strip():
                st.error("Registry ID and Entity Name are required.")
            else:
                try:
                    db.add(BioEntity(
                        registry_id=reg_id.strip(),
                        name=ent_name.strip(),
                        entity_type=ent_type,
                        project_name=proj_name,
                        parent_id=parent_options[parent_label],
                        sequence_data=seq_text.strip(),
                        metadata_json={"notes": conc_notes.strip(), "created_by": current_user["email"]}
                    ))
                    db.commit()
                    backup_after_commit()
                    log_activity(current_user, "CREATE", "Registry", f"Registered {reg_id.strip()} ({ent_type}), parent id {parent_options[parent_label]}.")
                    st.success(f"Registered `{reg_id}`!")
                    st.rerun()
                except Exception as e:
                    db.rollback()
                    st.error(f"Error registering entity: {e}")

    if existing_entities:
        st.dataframe(pd.DataFrame([
            {
                "Registry ID": e.registry_id,
                "Name": e.name,
                "Type": e.entity_type,
                "Project": e.project_name,
                "Parent ID": e.parent_id or "Root",
                "Notes": (e.metadata_json or {}).get("notes", ""),
            }
            for e in existing_entities
        ]), use_container_width=True)
    db.close()