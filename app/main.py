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
    try:
        from app.automated_email_alerts import run_automated_email_checks
        run_automated_email_checks(force_weekly=False)
    except Exception:
        pass

# 2. AUTHENTICATED SIDEBAR
with st.sidebar:
    if os.path.exists(COMPANY_LOGO_PATH):
        st.image(COMPANY_LOGO_PATH, use_container_width=True)
    st.markdown("### AliquotOS - PlasmaDtect")
    st.caption(f"Engine: `{DB_MODE.upper()}` | Vault: F:\ Primary / E:\ Temp")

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

        import io, zipfile
        from datetime import datetime as _dt_zip
        from storage_router.local_vault_engine import ACTIVE_VAULT_ROOT, LOCAL_MASTER_DB

        def _build_patient_vault_zip() -> bytes:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                if os.path.exists(LOCAL_MASTER_DB):
                    zf.write(LOCAL_MASTER_DB, arcname="aliquotos_master.db")
                for sub in ("Patients", "attachments", "journals"):
                    sub_dir = os.path.join(ACTIVE_VAULT_ROOT, sub)
                    if os.path.exists(sub_dir):
                        for root, _, files in os.walk(sub_dir):
                            for fn in files:
                                full = os.path.join(root, fn)
                                rel = os.path.relpath(full, ACTIVE_VAULT_ROOT)
                                zf.write(full, arcname=rel)
            return buf.getvalue()

        st.download_button(
            label="Download Patient Folders & DB (.zip)",
            data=_build_patient_vault_zip(),
            file_name=f"AliquotOS_Vault_{_dt_zip.now().strftime('%Y%m%d_%H%M%S')}.zip",
            mime="application/zip",
            use_container_width=True,
            help=r"Downloads aliquotos_master.db plus all Patients/<ID_Name>/ folders to extract directly into F:\AliquotOS_Vault",
        )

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
        import io, zipfile
        from datetime import datetime

        st.subheader("3-Account Segregated Vaults")
        for v_name, info in _cached_vault_status().items():
            badge = "[CONNECTED]" if info["connected"] else "[LOCAL]"
            st.markdown(
                f"**{badge} {v_name}** (`{info.get('email', info.get('path', 'Local'))}`)<br><small>{info['mode']}</small>",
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
    st.caption("Local-First Storage: F:\\AliquotOS_Vault (Primary) + E:\\AliquotOS_Temp_Vault (Fallback)")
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