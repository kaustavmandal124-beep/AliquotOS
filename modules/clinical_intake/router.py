import streamlit as st
from modules.clinical_intake.intake_form import render_intake_form
from modules.clinical_intake.qc_reminders import render_qc_reminders
from modules.clinical_intake.aliquot_grid import render_aliquot_grid


def render_clinical_intake_tab(current_user: dict):
    st.header("Clinical Intake, Inclusion/Exclusion QC & 20-Slot Biobank Grid")
    st.caption("Isolated Storage Target: Account #2 (`dtectplasma@gmail.com` — Clinical Vault)")

    t1, t2, t3 = st.tabs([
        "1. New Patient Intake & Spin Log",
        "2. Missing Criteria & Associate Reminders",
        "3. 20-Slot Aliquot Grid & Thaw Tracker"
    ])
    with t1:
        render_intake_form(current_user)
    with t2:
        render_qc_reminders(current_user)
    with t3:
        render_aliquot_grid(current_user)