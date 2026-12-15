import streamlit as st
from app.pii_crypto import is_visitor_session
from modules.clinical_intake.intake_form import render_intake_form
from modules.clinical_intake.qc_reminders import render_qc_reminders
from modules.clinical_intake.patient_editor_drawer import render_patient_excel_and_drawer


def render_clinical_intake_tab(current_user: dict):
    if is_visitor_session(current_user):
        st.header("Clinical Biobank - Coded Master Sheet & Sample Lineage")
        st.caption("Visitor / Observer View: Patient identities are masked with in-house sample codes.")
        render_patient_excel_and_drawer(current_user)
        return

    st.header("Clinical Intake, Master Sheet, Aliquot Inventory & QC")
    st.caption("Primary Vault: F:\\AliquotOS_Vault (422 GB) | Temporary Fallback: E:\\AliquotOS_Temp_Vault")

    t1, t2, t3 = st.tabs([
        "1. New Patient Entry & Cold-Chain Log",
        "2. Master Sheet, Aliquots, Lineage & Baseline Photos",
        "3. Missing Criteria & Reminders",
    ])
    with t1:
        render_intake_form(current_user)
    with t2:
        render_patient_excel_and_drawer(current_user)
    with t3:
        render_qc_reminders(current_user)