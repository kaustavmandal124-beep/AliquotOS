import streamlit as st
from modules.clinical_intake.intake_form import render_intake_form
from modules.clinical_intake.qc_reminders import render_qc_reminders
from modules.clinical_intake.aliquot_grid import render_aliquot_grid
from modules.clinical_intake.patient_lineage_views import (
    render_internal_roster_and_lineage,
    render_anonymised_cohort_tab,
)


def render_clinical_intake_tab(current_user: dict):
    st.header("Clinical Intake, Patient Roster, Lineage Tree & Biobank Grid")
    st.caption("Isolated Storage Target: Account #2 (`dtectplasma@gmail.com` — Clinical Vault)")

    t1, t2, t3, t4, t5 = st.tabs([
        "1. New Patient Intake & Spin Log",
        "2. Missing Criteria & Reminders",
        "3. 20-Slot Aliquot Grid & Thaw Tracker",
        "4. Internal Roster & Sample Tree",
        "5. Anonymised Cohort (External)",
    ])
    with t1:
        render_intake_form(current_user)
    with t2:
        render_qc_reminders(current_user)
    with t3:
        render_aliquot_grid(current_user)
    with t4:
        render_internal_roster_and_lineage(current_user)
    with t5:
        render_anonymised_cohort_tab(current_user)
