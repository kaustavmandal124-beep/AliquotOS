import streamlit as st
from database.models import SessionLocal, ProjectWorkspace, ELNEntry
from modules.eln.notebook_editor import render_notebook_editor
from modules.eln.audit_share import render_audit_and_share


def render_eln_tab(current_user: dict):
    st.header("Electronic Lab Notebook (Projects, Protocols, Results & Sample History)")
    st.caption("Routed to Account #1 (`pdtect@gmail.com`  ELN Vault)")

    db = SessionLocal()
    if db.query(ProjectWorkspace).count() == 0:
        db.add(ProjectWorkspace(
            project_name="CRC_Liquid_Biopsy",
            description="ctDNA methylation and plasma proteomics cohort",
            lead_email=current_user["email"]
        ))
        db.commit()

    projects = [p for p in db.query(ProjectWorkspace).order_by(ProjectWorkspace.project_name).all() if not p.project_name.startswith("__")]
    col_exp, col_work = st.columns([1.1, 3.2])

    with col_exp:
        st.subheader("Projects Explorer")
        selected_project = st.selectbox("Active Project Folder", [p.project_name for p in projects])
        with st.expander("+ New Project Folder"):
            new_p = st.text_input("Folder Name", placeholder="e.g., Gallbladder_cfDNA")
            new_d = st.text_input("Description")
            if st.button("Create Project") and new_p.strip():
                db.add(ProjectWorkspace(project_name=new_p.strip().replace(" ", "_"), description=new_d.strip(), lead_email=current_user["email"]))
                db.commit()
                st.rerun()

        st.divider()
        entries = db.query(ELNEntry).filter_by(project_name=selected_project).order_by(ELNEntry.updated_at.desc()).all()
        choices = ["+ Create New Notebook Entry"] + [f"{e.experiment_code}: {e.title} (v{e.version_number})" for e in entries]
        chosen_label = st.radio("Notebooks", choices, label_visibility="collapsed")
    db.close()

    with col_work:
        active_code = render_notebook_editor(current_user, selected_project, chosen_label)
        st.divider()
        render_audit_and_share(current_user, active_code)


