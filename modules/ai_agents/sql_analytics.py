import streamlit as st
import pandas as pd
import plotly.express as px
from sqlalchemy import text
from database.models import engine, SessionLocal, ClinicalIntakeRecord, BioEntity, StorageSlot, ELNEntry


def render_sql_analytics(current_user: dict):
    st.subheader("Cross-Experiment & Clinical Cohort SQL Analytics")
    db = SessionLocal()
    clin_count = db.query(ClinicalIntakeRecord).count()
    ent_count = db.query(BioEntity).count()
    slot_used = db.query(StorageSlot).filter(StorageSlot.entity_registry_id.isnot(None)).count()
    eln_count = db.query(ELNEntry).count()
    db.close()

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Clinical Patients Logged", clin_count)
    k2.metric("Registered Bio-Entities", ent_count)
    k3.metric("Occupied Freezer Wells", slot_used)
    k4.metric("ELN Notebook Entries", eln_count)

    df_clin = pd.read_sql("SELECT cohort, qc_status, blood_volume_ml, tube_type, total_aliquots_used FROM clinical_intake_records", engine)
    if not df_clin.empty:
        c1, c2 = st.columns(2)
        with c1:
            fig1 = px.bar(
                df_clin.groupby(["cohort", "qc_status"]).size().reset_index(name="Count"),
                x="cohort", y="Count", color="qc_status", barmode="group",
                title="Cohort Enrollment & Baseline QC Readiness"
            )
            st.plotly_chart(fig1, use_container_width=True)
        with c2:
            fig2 = px.box(
                df_clin, x="cohort", y="blood_volume_ml", color="tube_type",
                title="Blood Draw Volume Distribution by Cohort & Tube"
            )
            st.plotly_chart(fig2, use_container_width=True)
    else:
        st.info("Log patient records in Clinical Intake to populate live cohort charts.")

    if current_user.get("role") != "Admin_PI":
        return
    with st.expander("Read-Only SQL Query Runner (Admin only)"):
        query_str = st.text_area(
            "SQL SELECT Query",
            value="SELECT patient_anon_id, cohort, blood_volume_ml, qc_status, total_aliquots_used FROM clinical_intake_records LIMIT 50;",
            height=90
        )
        if st.button("Run SQL Query"):
            clean_q = query_str.strip()
            if not clean_q.lower().startswith("select"):
                st.error("Only read-only SELECT queries are permitted here.")
            else:
                try:
                    with engine.connect() as conn:
                        res_df = pd.read_sql(text(clean_q), conn)
                    st.dataframe(res_df, use_container_width=True)
                except Exception as e:
                    st.error(f"SQL Error: {e}")