import streamlit as st
from database.models import (
    SessionLocal, ProjectWorkspace, ELNEntry, ClinicalIntakeRecord, BioEntity, backup_after_commit
)
from modules.eln.notebook_editor import render_notebook_editor


def render_eln_tab(current_user: dict):
    st.header("Electronic Lab Notebook")
    st.caption("Primary Storage: F:\\AliquotOS_Vault (Mirrored to E:\\AliquotOS_Temp_Vault)")

    db = SessionLocal()
    if db.query(ProjectWorkspace).count() == 0:
        db.add(ProjectWorkspace(
            project_name="CRC_Liquid_Biopsy",
            description="ctDNA methylation and plasma liquid biopsy runs",
            lead_email=current_user["email"]
        ))
        db.commit()
        backup_after_commit()

    projects = [
        p for p in db.query(ProjectWorkspace).order_by(ProjectWorkspace.project_name).all()
        if not p.project_name.startswith("__")
    ]
    project_names = [p.project_name for p in projects] or ["CRC_Liquid_Biopsy"]

    col_exp, col_work = st.columns([1.15, 3.35], gap="large")

    with col_exp:
        st.subheader("Projects & Samples")
        selected_project = st.selectbox("Active Project", project_names, key="eln_active_project")

        with st.expander("+ New Project Folder", expanded=False):
            new_p = st.text_input("Project Name", placeholder="e.g., Gallbladder_cfDNA", key="eln_new_proj_name")
            new_d = st.text_input("Description", key="eln_new_proj_desc")
            if st.button("Create Project", key="eln_btn_create_proj", use_container_width=True) and new_p.strip():
                clean_p = new_p.strip().replace(" ", "_")
                if not db.query(ProjectWorkspace).filter_by(project_name=clean_p).first():
                    db.add(ProjectWorkspace(
                        project_name=clean_p,
                        description=new_d.strip(),
                        lead_email=current_user["email"]
                    ))
                    db.commit()
                    backup_after_commit()
                    st.rerun()

        # Project Samples Explorer (Primary Clinical Samples + Downstream Derivatives)
        with st.expander("Project Samples & Derivatives", expanded=True):
            clinical_recs = db.query(ClinicalIntakeRecord).order_by(ClinicalIntakeRecord.patient_anon_id).all()
            bio_entities = db.query(BioEntity).order_by(BioEntity.registry_id).all()
            proj_entities = [
                e for e in bio_entities
                if (e.project_name or "") == selected_project or selected_project == "CRC_Liquid_Biopsy"
            ]
            if clinical_recs:
                st.markdown("**Clinical Samples:**")
                for r in clinical_recs:
                    st.caption(f"• `{r.patient_anon_id}` ({r.cohort or 'Unassigned'})")
            if proj_entities:
                st.markdown("**Tracked Lineage Nodes:**")
                for e in proj_entities[:25]:
                    st.caption(f"• `{e.registry_id}` — {e.entity_type}")
            if not clinical_recs and not proj_entities:
                st.caption("No samples registered yet.")

        st.divider()
        st.markdown("**Notebook Entries**")
        entries = (
            db.query(ELNEntry)
            .filter_by(project_name=selected_project)
            .order_by(ELNEntry.updated_at.desc())
            .all()
        )
        choices = ["+ Create New Notebook Entry"] + [
            f"{e.experiment_code} | {e.title}" for e in entries
        ]
        chosen_label = st.radio("Entries", choices, label_visibility="collapsed", key="eln_entry_selector")

    db.close()

    with col_work:
        render_notebook_editor(current_user, selected_project, chosen_label)