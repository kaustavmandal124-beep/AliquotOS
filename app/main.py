import sys
import os

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import streamlit as st
import pandas as pd
from database.models import init_db, DB_MODE
from storage_router.vault_router import MultiAccountVaultRouter
from app.ui_branding import (
    COMPANY_LOGO_PATH,
    CREATOR_LOGO_PATH,
    apply_plasmadtect_theme,
    render_opening_banner,
    render_login_gate,
    show_goals_reminders_popup,
    keep_session_awake,
)
from app.device_views import inject_device_responsive_views
from app.pii_crypto import is_visitor_session
from app.audit_logger import log_activity, get_recent_logs
from modules.clinical_intake.router import render_clinical_intake_tab
from modules.registry_lims.router import render_registry_tab
from modules.eln.router import render_eln_tab
from modules.molbio.router import render_molbio_tab
from modules.calendar_goals.router import render_calendar_tab
from modules.ai_agents.router import render_insights_tab

st.set_page_config(
    page_title="AliquotOS | PlasmaDtect LIMS, ELN & Clinical Ops",
    page_icon="PD",
    layout="wide",
    initial_sidebar_state="collapsed",
)

apply_plasmadtect_theme()
inject_device_responsive_views()
init_db()


@st.cache_data(ttl=300, show_spinner=False)
def _cached_vault_status():
    return MultiAccountVaultRouter.check_vault_status()


# 1. MANDATORY LOGIN GATE
current_user = render_login_gate()
if not current_user:
    st.stop()

visitor_mode = is_visitor_session(current_user)

# Log session sign-in once per session to OPS Vault
if not st.session_state.get("login_logged"):
    log_activity(
        current_user,
        action_type="LOGIN",
        module_name="Auth_Gate",
        details=f"{current_user['name']} ({current_user['title']}) signed into AliquotOS.",
        sync_drive=True,
    )
    st.session_state["login_logged"] = True

# 2. AUTHENTICATED SIDEBAR
with st.sidebar:
    if os.path.exists(COMPANY_LOGO_PATH):
        st.image(COMPANY_LOGO_PATH, use_container_width=True)
    st.markdown("### AliquotOS - PlasmaDtect")
    st.caption(f"Engine: `{DB_MODE.upper()}` | Audit Sync: OPS Drive")

    st.subheader("Signed-In Session")
    st.markdown(
        f"**{current_user['name']}**<br>"
        f"<small>{current_user['title']}</small><br>"
        f"<small>Role: `{current_user['role']}` | `{current_user['email']}`</small>",
        unsafe_allow_html=True,
    )

    if not visitor_mode:
        if st.button("Open Goals & Reminders Pop-Up", use_container_width=True):
            show_goals_reminders_popup(current_user)

    if st.button("Sign Out / Switch Operator", use_container_width=True):
        log_activity(
            current_user,
            action_type="LOGOUT",
            module_name="Auth_Gate",
            details=f"{current_user['name']} signed out of AliquotOS.",
            sync_drive=True,
        )
        st.session_state.pop("authenticated_user", None)
        st.session_state.pop("login_logged", None)
        st.session_state.pop("_awake_bound", None)
        st.session_state.pop("_architect_purge_unlocked", None)
        st.session_state.pop("_visitor_privacy_shield", None)
        st.rerun()

    st.divider()
    if not visitor_mode:
        st.subheader("3-Account Segregated Vaults")
        for v_name, info in _cached_vault_status().items():
            badge = "[CONNECTED]" if info["connected"] else "[LOCAL]"
            st.markdown(
                f"**{badge} {v_name}** (`{info['email']}`)<br><small>{info['mode']}</small>",
                unsafe_allow_html=True,
            )

        st.divider()
        if os.path.exists(CREATOR_LOGO_PATH):
            st.image(CREATOR_LOGO_PATH, width=76)
        st.caption("Platform Architect: Kaustav Mandal (Associate Scientist)")
        st.divider()
        from storage_router.vault_protection import render_architect_clearance_panel
        render_architect_clearance_panel(current_user)
    else:
        st.info("Visitor Privacy Lock Active: Patient names, clinical photos, reminders, AI agents, and audit logs are hidden.")

# 3. MAIN WORKSPACE
render_opening_banner()

if not st.session_state.get("_awake_bound"):
    keep_session_awake()
    st.session_state["_awake_bound"] = True

# Auto-trigger Goals & Reminders pop-up window once right after staff sign-in
if not visitor_mode and st.session_state.pop("show_startup_popup", False):
    show_goals_reminders_popup(current_user)

if visitor_mode:
    MODULES = [
        "Clinical Biobank & Sample Tree",
        "Electronic Lab Notebook",
    ]
else:
    MODULES = [
        "Clinical Intake & QC",
        "Registry & Freezer Inventory",
        "Electronic Lab Notebook",
        "Molecular Biology Suite",
        "Team Calendar & Goals",
        "Insights & AI Agents",
        "Operator Audit Log",
    ]

active_module = st.radio(
    "Workspace Module",
    MODULES,
    horizontal=True,
    label_visibility="collapsed",
)
st.divider()

if active_module in ("Clinical Intake & QC", "Clinical Biobank & Sample Tree"):
    render_clinical_intake_tab(current_user)
elif active_module == "Electronic Lab Notebook":
    render_eln_tab(current_user)
elif visitor_mode:
    st.error("Access Denied: This module is restricted to authorized PlasmaDtect staff.")
elif active_module == "Registry & Freezer Inventory":
    render_registry_tab(current_user)
elif active_module == "Molecular Biology Suite":
    render_molbio_tab(current_user)
elif active_module == "Team Calendar & Goals":
    render_calendar_tab(current_user)
elif active_module == "Insights & AI Agents":
    render_insights_tab(current_user)
elif active_module == "Operator Audit Log":
    st.header("AliquotOS - Operator Activity & Change Audit Log")
    st.caption("Automatically synced to Account #3: OPS Vault (grantsplasmadtect@gmail.com)")
    if st.session_state.get("_last_drive_sync_error"):
        st.error(f"Google Drive Sync Status: {st.session_state['_last_drive_sync_error']}")
    c_rec1, c_rec2 = st.columns(2)
    if c_rec1.button("Pull Master DB from OPS Drive Now"):
        from storage_router.drive_db_sync import restore_db_from_drive
        from database.models import SQLITE_PATH
        if restore_db_from_drive(SQLITE_PATH):
            st.success("Master database restored from OPS Drive!")
            st.rerun()
        else:
            st.error(st.session_state.get("_last_drive_sync_error", "Could not restore from OPS Drive."))
    if c_rec2.button("Recover Missing Patients from CLINICAL Drive JSONs"):
        from storage_router.drive_db_sync import recover_clinical_jsons_from_drive
        cnt, msg = recover_clinical_jsons_from_drive()
        if cnt > 0:
            st.success(msg)
            st.rerun()
        else:
            st.info(msg)
    if st.button("Record Manual Bench Checkpoint Note"):
        log_activity(
            current_user,
            action_type="CHECKPOINT",
            module_name="Audit_Log",
            details="Manual operator session heartbeat verified.",
            sync_drive=True,
        )
        st.success("Checkpoint synced to OPS Drive!")
    logs = get_recent_logs(100)
    if logs:
        st.dataframe(pd.DataFrame(logs), use_container_width=True)
    else:
        st.info("No audit entries recorded yet.")