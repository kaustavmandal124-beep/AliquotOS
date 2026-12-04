import streamlit as st
from app.pii_crypto import is_visitor_session
from modules.clinical_intake.intake_form import render_intake_form
from modules.clinical_intake.aliquot_setup_tab import render_initial_aliquot_setup_tab
from modules.clinical_intake.qc_reminders import render_qc_reminders
from modules.clinical_intake.aliquot_grid import render_aliquot_grid
from modules.clinical_intake.patient_editor_drawer import render_patient_excel_and_drawer
from modules.clinical_intake.patient_lineage_views import (
    render_internal_roster_and_lineage,
    render_anonymised_cohort_tab,
)


def render_clinical_intake_tab(current_user: dict):
    if is_visitor_session(current_user):
        st.header("Clinical Biobank - Coded Sample Overview & Lineage")
        st.caption("Visitor / Observer View: Patient identities are masked with in-house sample codes.")

        v1, v2, v3 = st.tabs([
            "1. Patient Master Sheet (Coded View)",
            "2. 20-Slot Aliquot Grid & Thaw Tracker",
            "3. Sample Tree & Anonymised Export",
        ])
        with v1:
            render_patient_excel_and_drawer(current_user)
        with v2:
            render_aliquot_grid(current_user)
        with v3:
            render_internal_roster_and_lineage(current_user)
            st.divider()
            render_anonymised_cohort_tab(current_user)
        return

    st.header("Clinical Intake, Patient Roster, Sample Tree & Biobank Grid")
    st.caption("Isolated Storage Target: Account #2 (dtectplasma@gmail.com - Clinical Vault)")

    t1, t2, t3, t4, t5, t6 = st.tabs([
        "1. New Patient Intake & Cold-Chain Log",
        "2. Initial 20-Slot Aliquot Setup",
        "3. Missing Criteria & Reminders",
        "4. Patient Sheet & Slide-Out Photo Drawer",
        "5. 20-Slot Aliquot Grid & Thaw Tracker",
        "6. Sample Tree & Anonymised Export",
    ])
    with t1:
        render_intake_form(current_user)
    with t2:
        render_initial_aliquot_setup_tab(current_user)
    with t3:
        render_qc_reminders(current_user)
    with t4:
        render_patient_excel_and_drawer(current_user)
    with t5:
        render_aliquot_grid(current_user)
    with t6:
        render_internal_roster_and_lineage(current_user)
        st.divider()
        render_anonymised_cohort_tab(current_user)