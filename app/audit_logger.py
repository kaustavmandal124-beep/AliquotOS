import os
import json
from datetime import datetime, timezone
import streamlit as st
from storage_router.vault_router import MultiAccountVaultRouter

LOCAL_AUDIT_DIR = os.path.join(".temp", "audit_logs")
os.makedirs(LOCAL_AUDIT_DIR, exist_ok=True)
LOCAL_AUDIT_FILE = os.path.join(LOCAL_AUDIT_DIR, "master_audit.jsonl")


def log_activity(user: dict, action_type: str, module_name: str, details: str, sync_drive: bool = True):
    """
    Logs user actions locally and routes audit snapshots to the least-burdened Drive
    (Account #3: OPS Vault - grantsplasmadtect@gmail.com).
    """
    if not user:
        return

    entry = {
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "operator_name": user.get("name", "Unknown"),
        "operator_title": user.get("title", ""),
        "operator_role": user.get("role", ""),
        "operator_email": user.get("email", ""),
        "action_type": action_type,
        "module": module_name,
        "details": details,
    }

    with open(LOCAL_AUDIT_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")

    if sync_drive:
        safe_user = user.get("name", "user").replace(" ", "_")
        fname = f"AUDIT_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{safe_user}_{action_type}.json"
        MultiAccountVaultRouter.sync_payload("OPS", fname, entry)


def get_recent_logs(limit: int = 50) -> list[dict]:
    """Reads the most recent audit entries from the local JSONL log."""
    if not os.path.exists(LOCAL_AUDIT_FILE):
        return []
    with open(LOCAL_AUDIT_FILE, "r", encoding="utf-8") as f:
        lines = [line.strip() for line in f if line.strip()]
    parsed = [json.loads(ln) for ln in lines[-limit:]]
    parsed.reverse()
    return parsed