import hmac
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
import streamlit as st
from sqlalchemy import event

PROTECTED_MODELS = (
    "ClinicalIntakeRecord",
    "BioEntity",
    "StorageSlot",
    "ELNEntry",
    "CalendarGoalEvent",
)

PROTECTED_TABLES = (
    "clinical_intake_records",
    "bio_entities",
    "storage_slots",
    "eln_entries",
    "calendar_goal_events",
)


def _get_purge_secret() -> str:
    code = ""
    try:
        code = str(st.secrets.get("ARCHITECT_PURGE_PASSCODE", "")).strip()
    except Exception:
        code = ""
    return code or os.getenv("ARCHITECT_PURGE_PASSCODE", "").strip()


def has_architect_or_admin_role(user: dict | None) -> bool:
    if not user:
        return False
    is_admin = user.get("role") == "Admin_PI"
    is_architect = (
        user.get("name", "").strip().lower() == "kaustav mandal"
        or "architect" in user.get("title", "").lower()
    )
    return is_admin or is_architect


def is_purge_unlocked(user: dict | None = None) -> bool:
    """Returns True only if an Admin_PI or Platform Architect unlocked deletion in this session."""
    active_user = user or st.session_state.get("authenticated_user")
    if not has_architect_or_admin_role(active_user):
        return False
    return bool(st.session_state.get("_architect_purge_unlocked", False))


def verify_and_unlock_purge(user: dict | None, passcode_input: str) -> tuple[bool, str]:
    """Verifies the separate Master Purge Password for Admin_PI or Platform Architect."""
    if not has_architect_or_admin_role(user):
        return False, "Access Denied: Only Admin_PI or Platform Architect clearance can unlock data deletion."

    expected = _get_purge_secret()
    if len(expected) < 12:
        return False, "Deletion is permanently locked: ARCHITECT_PURGE_PASSCODE (min 12 chars) is not set in Secrets."

    if not passcode_input or not hmac.compare_digest(passcode_input.strip().encode(), expected.encode()):
        return False, "Invalid Master Purge Password. Deletion remains locked."

    st.session_state["_architect_purge_unlocked"] = True
    st.session_state["_architect_purge_unlocked_by"] = user.get("name", "Unknown")
    return True, f"Deletion clearance unlocked for {user.get('name')} (active for this session only)."


def lock_purge_clearance():
    st.session_state.pop("_architect_purge_unlocked", None)
    st.session_state.pop("_architect_purge_unlocked_by", None)


def count_sqlite_rows(db_path: str) -> dict[str, int]:
    """Counts rows in all protected tables of a SQLite file without modifying it."""
    counts = {t: 0 for t in PROTECTED_TABLES}
    if not os.path.exists(db_path) or os.path.getsize(db_path) == 0:
        return counts
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cur = conn.cursor()
        for tbl in PROTECTED_TABLES:
            try:
                cur.execute(f"SELECT COUNT(*) FROM {tbl}")
                counts[tbl] = int(cur.fetchone()[0])
            except sqlite3.OperationalError:
                counts[tbl] = 0
        conn.close()
    except Exception:
        pass
    return counts


def is_safe_to_overwrite_drive(local_db_path: str, remote_db_bytes: bytes | None) -> tuple[bool, str]:
    """Prevents an empty or stale container SQLite file from wiping fuller data in Google Drive."""
    local_counts = count_sqlite_rows(local_db_path)
    local_total = sum(local_counts.values())

    if not remote_db_bytes:
        return True, "No existing Drive DB found; initial upload permitted."

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as tmp:
            tmp.write(remote_db_bytes)
            tmp_path = tmp.name
        remote_counts = count_sqlite_rows(tmp_path)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)

    remote_total = sum(remote_counts.values())

    # Block overwrite if local DB is completely empty while Drive has saved records
    if local_total == 0 and remote_total > 0:
        return False, f"Blocked empty local DB from overwriting Drive snapshot ({remote_total} protected rows in Drive)."

    # Block unexpected row drops unless Admin/Architect purge mode is explicitly unlocked
    if local_total < remote_total and not is_purge_unlocked():
        return (
            False,
            f"Blocked backup: local DB has {local_total} rows vs {remote_total} rows in Drive. "
            "Unlock Architect/Admin Purge Clearance if intentional deletion occurred.",
        )

    return True, f"Verified safe backup ({local_total} local rows >= {remote_total} Drive rows)."


def install_deletion_guard(session_factory):
    """Attaches a SQLAlchemy ORM hook blocking DELETE statements on protected tables
    unless Admin_PI or Platform Architect clearance is unlocked via ARCHITECT_PURGE_PASSCODE.
    """
    if getattr(session_factory, "_aliquot_delete_guard_installed", False):
        return

    @event.listens_for(session_factory, "before_flush")
    def _block_unauthorized_deletes(session, flush_context, instances):
        if not session.deleted:
            return

        blocked_items = [
            obj for obj in session.deleted if obj.__class__.__name__ in PROTECTED_MODELS
        ]
        if not blocked_items:
            return

        if not is_purge_unlocked():
            summary = ", ".join(f"{o.__class__.__name__}(id={getattr(o, 'id', '?')})" for o in blocked_items)
            try:
                from app.audit_logger import log_activity
                user = st.session_state.get("authenticated_user") or {"name": "Unauthenticated", "role": "None"}
                log_activity(
                    user,
                    action_type="BLOCKED_DELETE",
                    module_name="Vault_Protection",
                    details=f"Blocked unauthorized deletion attempt on: {summary}",
                    sync_drive=True,
                )
            except Exception:
                pass
            raise PermissionError(
                "DATA PROTECTION LOCK: Deleting clinical, registry, freezer, ELN, or reminder records requires "
                "Admin_PI or Platform Architect clearance unlocked with the separate Master Purge Password."
            )

    session_factory._aliquot_delete_guard_installed = True


def render_architect_clearance_panel(current_user: dict):
    """Renders the Architect/Admin Data Protection & Purge Clearance box in the sidebar or Audit tab."""
    st.markdown("#### Vault Persistence & Purge Lock")
    if not has_architect_or_admin_role(current_user):
        st.caption("Append-only mode active. Record deletion is locked (requires Admin_PI or Platform Architect clearance).")
        return

    if is_purge_unlocked(current_user):
        st.warning(f"Purge Clearance UNLOCKED ({current_user['name']}). Deletions are permitted in this session and audited.")
        if st.button("Re-Lock Data Deletion", key="relock_purge_btn", use_container_width=True):
            lock_purge_clearance()
            st.rerun()
    else:
        st.caption("Deletion is currently LOCKED (append-only protection active across all 3 Gmail vaults).")
        with st.expander("Unlock Architect / Admin Deletion Clearance"):
            purge_pwd = st.text_input(
                "Master Purge Password",
                type="password",
                key="architect_purge_pwd_input",
                placeholder="Enter separate 12+ char purge secret",
            )
            if st.button("Verify & Unlock Deletion", key="unlock_purge_btn", use_container_width=True):
                ok, msg = verify_and_unlock_purge(current_user, purge_pwd)
                if ok:
                    from app.audit_logger import log_activity
                    log_activity(
                        current_user,
                        action_type="PURGE_UNLOCKED",
                        module_name="Vault_Protection",
                        details=f"{current_user['name']} unlocked Admin/Architect deletion clearance.",
                        sync_drive=True,
                    )
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)
