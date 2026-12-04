from app.pii_crypto import render_pii
from datetime import datetime, timedelta
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from database.models import (
    SessionLocal, ClinicalIntakeRecord, BioEntity, CalendarGoalEvent, backup_after_commit
)
from app.audit_logger import log_activity


def render_internal_roster_and_lineage(current_user: dict):
    st.subheader("Authorized Internal Roster, Full Patient Tracking & Parent-to-Child Tree")
    st.caption("Restricted to signed-in PlasmaDtect lab staff. Full patient names, sample trees, and reminders are visible here.")

    db = SessionLocal()
    records = db.query(ClinicalIntakeRecord).order_by(ClinicalIntakeRecord.created_at.desc()).all()

    if not records:
        st.info("No clinical intake records logged yet. Add a patient in Tab 1.")
        db.close()
        return

    # Search & Cohort Filter
    f1, f2 = st.columns([2, 1])
    search_q = f1.text_input("Search by Patient Name, Sample ID, or Collector", placeholder="e.g. PD-C001 or patient name...")
    cohorts = ["All Cohorts"] + sorted({r.cohort for r in records if r.cohort})
    sel_cohort = f2.selectbox("Filter Cohort", cohorts)

    filtered = []
    for r in records:
        if sel_cohort != "All Cohorts" and r.cohort != sel_cohort:
            continue
        blob = f"{r.patient_anon_id} {render_pii(r.patient_name, r.patient_anon_id, current_user)} {r.collected_by} {r.freezer_location}".lower()
        if search_q.strip() and search_q.strip().lower() not in blob:
            continue
        filtered.append(r)

    roster_rows = []
    for r in filtered:
        roster_rows.append({
            "Sample ID": r.patient_anon_id,
            "Patient Name": render_pii(r.patient_name, r.patient_anon_id, current_user),
            "Age/Sex": f"{r.age or '-'} / {r.sex or '-'}",
            "Cohort": r.cohort,
            "Collected": r.collection_datetime.strftime("%d-%b-%Y %H:%M") if r.collection_datetime else "-",
            "Blood (mL)": r.blood_volume_ml,
            "Aliquots Used": f"{r.total_aliquots_used}/20",
            "Freezer": r.freezer_location or "-",
            "QC Status": r.qc_status,
            "Pending / Missing": r.missing_fields_summary or "-",
            "Collected By": r.collected_by,
        })

    st.dataframe(pd.DataFrame(roster_rows), use_container_width=True, hide_index=True)

    st.divider()
    st.markdown("### Patient Sample Ancestry: Parent Sample  Child Derivatives & Reminders")

    id_options = [f"{r.patient_anon_id}  {render_pii(r.patient_name, r.patient_anon_id, current_user)} ({r.cohort})" for r in filtered]
    if not id_options:
        db.close()
        return

    chosen_label = st.selectbox("Select Patient to Inspect Tree & Add Derivatives", id_options)
    chosen_anon_id = chosen_label.split("  ")[0].strip()
    rec = db.query(ClinicalIntakeRecord).filter_by(patient_anon_id=chosen_anon_id).first()

    # Ensure root BioEntity exists even for records logged prior to this update
    root_reg_id = f"{chosen_anon_id}-RAW"
    root_ent = db.query(BioEntity).filter_by(registry_id=root_reg_id).first()
    if not root_ent and rec:
        root_ent = BioEntity(
            registry_id=root_reg_id,
            name=f"{rec.patient_anon_id} ({rec.patient_name}) - Primary {rec.tube_type}",
            entity_type="Primary_Clinical_Sample",
            project_name=f"{rec.cohort}_Liquid_Biopsy",
            parent_id=None,
            metadata_json={
                "patient_anon_id": rec.patient_anon_id,
                "patient_name": rec.patient_name,
                "cohort": rec.cohort,
                "freezer_location": rec.freezer_location,
                "notes": f"Auto-linked primary blood draw ({rec.blood_volume_ml} mL)"
            }
        )
        db.add(root_ent)
        db.commit()
        backup_after_commit()

    # Gather full family tree starting from root_ent
    all_ents = db.query(BioEntity).all()
    by_id = {e.id: e for e in all_ents}
    children_map = {}
    for e in all_ents:
        children_map.setdefault(e.parent_id, []).append(e)

    family = []
    if root_ent:
        stack = [root_ent]
        while stack:
            curr = stack.pop(0)
            family.append(curr)
            stack.extend(children_map.get(curr.id, []))

    c_tree, c_act = st.columns([1.45, 1])

    with c_tree:
        if family:
            labels, parents, hover_texts = [], [], []
            fam_ids = {e.id for e in family}
            for e in family:
                labels.append(f"{e.registry_id}\n[{e.entity_type}]")
                if e.parent_id and e.parent_id in fam_ids:
                    p = by_id[e.parent_id]
                    parents.append(f"{p.registry_id}\n[{p.entity_type}]")
                else:
                    parents.append("")
                notes = (e.metadata_json or {}).get("notes", "")
                hover_texts.append(f"{e.name}<br>Type: {e.entity_type}<br>{notes}")

            fig = go.Figure(go.Treemap(
                labels=labels,
                parents=parents,
                text=hover_texts,
                hoverinfo="label+text",
                marker=dict(colorscale="Tealgrn")
            ))
            fig.update_layout(margin=dict(t=15, l=5, r=5, b=5), height=340)
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No linked derivatives yet.")

    with c_act:
        st.markdown("#### Log Downstream Child Derivative")
        parent_choices = {f"{e.registry_id} ({e.entity_type})": e for e in family}
        sel_parent_lbl = st.selectbox("Parent Sample *", list(parent_choices.keys()))
        parent_obj = parent_choices[sel_parent_lbl]

        deriv_type = st.selectbox("Derivative Type *", [
            "Plasma_Aliquot",
            "cfDNA_Extract",
            "Bisulfite_Converted_DNA",
            "gDNA_PBMC",
            "qPCR_ddPCR_Assay",
            "Tissue_Section"
        ])
        suggested_suffix = {
            "Plasma_Aliquot": "PLASMA",
            "cfDNA_Extract": "cfDNA",
            "Bisulfite_Converted_DNA": "BIS",
            "gDNA_PBMC": "gDNA",
            "qPCR_ddPCR_Assay": "qPCR",
            "Tissue_Section": "TISSUE"
        }[deriv_type]
        child_id_input = st.text_input(
            "Child Derivative ID *",
            value=f"{parent_obj.registry_id}-{suggested_suffix}-1"
        )
        deriv_notes = st.text_input("Volume / Yield / Kit Notes", placeholder="e.g. 35 uL eluate, QIAamp MinElute, 18.4 ng")
        create_rem = st.checkbox("Schedule follow-up lab reminder for this derivative", value=True)
        rem_hours = st.number_input("Remind in (hours)", min_value=1, max_value=720, value=24, disabled=not create_rem)

        if st.button("Add Child Derivative to Tree", type="primary", use_container_width=True):
            cid = child_id_input.strip()
            if not cid:
                st.error("Child Derivative ID is required.")
            elif db.query(BioEntity).filter_by(registry_id=cid).first():
                st.error(f"Registry ID `{cid}` already exists.")
            else:
                db.add(BioEntity(
                    registry_id=cid,
                    name=f"{rec.patient_anon_id} ({rec.patient_name}) - {deriv_type}",
                    entity_type=deriv_type,
                    project_name=parent_obj.project_name,
                    parent_id=parent_obj.id,
                    metadata_json={
                        "patient_anon_id": rec.patient_anon_id,
                        "patient_name": rec.patient_name,
                        "notes": deriv_notes.strip() or f"Derived from {parent_obj.registry_id}"
                    }
                ))
                if create_rem:
                    db.add(CalendarGoalEvent(
                        owner_email=current_user["email"],
                        title=f"Next Step [{cid} | {rec.patient_name}]: Process {deriv_type} ({deriv_notes.strip() or 'pending'})",
                        event_category="Sample_Processing_Reminder",
                        start_time=datetime.now() + timedelta(hours=int(rem_hours)),
                        end_time=datetime.now() + timedelta(hours=int(rem_hours) + 1),
                        status="Pending",
                        urgency="High"
                    ))
                db.commit()
                backup_after_commit()
                log_activity(
                    current_user,
                    "CREATE",
                    "Sample_Lineage",
                    f"Linked child {cid} ({deriv_type}) under {parent_obj.registry_id} for {rec.patient_anon_id}"
                )
                st.success(f"Added `{cid}` under `{parent_obj.registry_id}`!")
                st.rerun()

    # Active Reminders linked to this patient
    st.markdown("#### Active Reminders for This Patient")
    rems = (
        db.query(CalendarGoalEvent)
        .filter(CalendarGoalEvent.title.contains(chosen_anon_id))
        .order_by(CalendarGoalEvent.start_time.asc())
        .all()
    )
    if not rems:
        st.caption("No active reminders linked to this sample ID.")
    else:
        for rm in rems:
            r1, r2 = st.columns([4, 1])
            r1.markdown(f"**[{rm.status}]** {rm.title}  Due `{rm.start_time.strftime('%d %b %Y %H:%M')}`")
            if rm.status != "Completed":
                if r2.button("Mark Done", key=f"pat_rem_done_{rm.id}"):
                    rm.status = "Completed"
                    db.commit()
                    backup_after_commit()
                    log_activity(current_user, "UPDATE", "Reminder", f"Completed reminder #{rm.id} ({rm.title})")
                    st.rerun()

    db.close()


def render_anonymised_cohort_tab(current_user: dict):
    st.subheader("Anonymised / De-Identified Cohort View (External & Collaborator Safe)")
    st.caption("All patient names, collector identities, and direct identifiers are stripped from this table and CSV export.")

    db = SessionLocal()
    records = db.query(ClinicalIntakeRecord).order_by(ClinicalIntakeRecord.patient_anon_id.asc()).all()
    db.close()

    if not records:
        st.info("No clinical records available yet.")
        return

    anon_rows = []
    for r in records:
        anon_rows.append({
            "Sample_Anon_ID": r.patient_anon_id,
            "Cohort": r.cohort,
            "Age": r.age,
            "Sex": r.sex,
            "Blood_Volume_mL": r.blood_volume_ml,
            "Tube_Type": r.tube_type,
            "Transit_Mins": r.cold_chain_transit_mins,
            "Protocol": r.protocol_used,
            "Aliquots_Used": r.total_aliquots_used,
            "Max_Thaw_Cycles": r.thaw_cycles,
            "QC_Status": r.qc_status,
            "CBC_Done": r.chk_cbc,
            "LFT_Done": r.chk_lft,
            "Viral_Screen_Done": bool(r.chk_hiv and r.chk_hcv and r.chk_hbv),
            "CEA_Done": r.chk_cea,
            "CA19_9_Done": r.chk_ca19_9,
            "Biopsy_Confirmed": r.chk_biopsy,
            "Excluded": r.exclusion_triggered,
        })

    df_anon = pd.DataFrame(anon_rows)
    st.dataframe(df_anon, use_container_width=True, hide_index=True)

    csv_bytes = df_anon.to_csv(index=False).encode("utf-8")
    st.download_button(
        label="Download De-Identified Cohort CSV",
        data=csv_bytes,
        file_name=f"PlasmaDtect_DeIdentified_Cohort_{datetime.now().strftime('%Y%m%d')}.csv",
        mime="text/csv",
        type="primary",
    )


