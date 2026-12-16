import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from datetime import datetime
import streamlit as st

# Strictly F:\ FIRST (Primary), E:\ SECOND (Temporary Fallback), NEVER C:\
F_ROOT = r"F:\AliquotOS_Vault"
E_ROOT = r"E:\AliquotOS_Temp_Vault"

F_AVAILABLE = os.name == "nt" and os.path.exists("F:\\")
if os.name != "nt":
    ACTIVE_VAULT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".cloud_vault"))
elif F_AVAILABLE:
    ACTIVE_VAULT_ROOT = F_ROOT
elif os.path.exists("E:\\"):
    ACTIVE_VAULT_ROOT = E_ROOT
else:
    raise RuntimeError("CRITICAL STORAGE ERROR: Neither F:\\ nor E:\\ is available. Refusing to write to C:\\ drive.")

for _root in ([F_ROOT, E_ROOT] if (F_AVAILABLE and os.path.exists("E:\\")) else [ACTIVE_VAULT_ROOT]):
    for _sub in (
        "",
        "backups",
        os.path.join("attachments", "clinical"),
        os.path.join("attachments", "eln"),
        "journals",
        "temp",
    ):
        os.makedirs(os.path.join(_root, _sub) if _sub else _root, exist_ok=True)

LOCAL_MASTER_DB = os.path.join(ACTIVE_VAULT_ROOT, "aliquotos_master.db")
SQLITE_MAGIC_HEADER = b"SQLite format 3\x00"

ALL_TRACKED_TABLES = (
    "clinical_intake_records",
    "bio_entities",
    "storage_slots",
    "project_workspaces",
    "eln_entries",
    "eln_version_logs",
    "calendar_goal_events",
)


def _detect_drive_letter_mismatch() -> str | None:
    """Checks if F:\\ is missing on Windows and hints if the external drive mounted under another letter."""
    if os.name != "nt" or os.path.exists("F:\\"):
        return None
    found_elsewhere = []
    for letter in ("D", "G", "H", "I", "J"):
        candidate = f"{letter}:\\AliquotOS_Vault"
        if os.path.exists(candidate) or os.path.exists(f"{letter}:\\BioSync_Platform"):
            found_elsewhere.append(f"{letter}:\\")
    if found_elsewhere:
        return (
            f"DRIVE LETTER MISMATCH: Expected F:\\, but found AliquotOS files on {', '.join(found_elsewhere)}. "
            f"Using E:\\AliquotOS_Temp_Vault as temporary storage until drive letter is restored to F:\\."
        )
    return "EXTERNAL DRIVE F:\\ NOT DETECTED: Using E:\\AliquotOS_Temp_Vault as temporary backup/storage (C:\\ untouched)."


def get_attachment_dir(category: str = "clinical") -> str:
    """Stores images/PDFs on F:\\ first (Windows), E:\\ fallback, or .cloud_vault on Linux."""
    sub = "clinical" if category.lower() == "clinical" else "eln"
    if os.name != "nt":
        base = ACTIVE_VAULT_ROOT
    else:
        base = F_ROOT if os.path.exists("F:\\") else E_ROOT
    target = os.path.join(base, "attachments", sub)
    os.makedirs(target, exist_ok=True)
    return target


def inspect_local_sqlite(db_path: str) -> tuple[bool, dict[str, int], str]:
    if not os.path.exists(db_path) or os.path.getsize(db_path) < 100:
        return False, {}, ""
    with open(db_path, "rb") as f:
        raw = f.read()
    if not raw.startswith(SQLITE_MAGIC_HEADER):
        return False, {}, ""

    digest = hashlib.sha256(raw).hexdigest()
    counts = {t: 0 for t in ALL_TRACKED_TABLES}
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cur = conn.cursor()
        cur.execute("PRAGMA quick_check;")
        if (cur.fetchone() or [""])[0].lower() != "ok":
            conn.close()
            return False, {}, digest
        for tbl in ALL_TRACKED_TABLES:
            try:
                cur.execute(f"SELECT COUNT(*) FROM {tbl}")
                counts[tbl] = int(cur.fetchone()[0])
            except sqlite3.OperationalError:
                counts[tbl] = 0
        conn.close()
        return True, counts, digest
    except Exception:
        return False, {}, digest


def reconcile_f_and_e_on_boot():
    """On every app startup/restart:
    1. Reads F:\\AliquotOS_Vault\\aliquotos_master.db first and verifies integrity.
    2. Checks E:\\ and F:\\ backups so if an update/restart ever left fewer patient rows,
       the richest intact vault is automatically restored onto F:\\ without deleting data.
    3. Saves a pre-boot safety snapshot onto F:\\AliquotOS_Vault\\backups\\.
    """
    if os.name != "nt":
        return

    mismatch_msg = _detect_drive_letter_mismatch()
    if mismatch_msg:
        try:
            st.warning(mismatch_msg)
        except Exception:
            pass
        return

    f_db = os.path.join(F_ROOT, "aliquotos_master.db")
    e_db = os.path.join(E_ROOT, "aliquotos_master.db")
    f_ok, f_counts, _ = inspect_local_sqlite(f_db)
    e_ok, e_counts, _ = inspect_local_sqlite(e_db)
    f_patients = f_counts.get("clinical_intake_records", 0) if f_ok else -1
    f_rows = sum(f_counts.values()) if f_ok else -1
    e_patients = e_counts.get("clinical_intake_records", 0) if e_ok else -1
    e_rows = sum(e_counts.values()) if e_ok else -1

    # Check if E:\ collected more patient records or total rows while F:\ was unplugged
    if e_ok and (e_patients > f_patients or (e_patients == f_patients and e_rows > f_rows)):
        os.makedirs(F_ROOT, exist_ok=True)
        shutil.copy2(e_db, f_db)
        f_ok, f_counts, _ = inspect_local_sqlite(f_db)
        f_patients = f_counts.get("clinical_intake_records", 0) if f_ok else -1
        f_rows = sum(f_counts.values()) if f_ok else -1

    # Also check rolling backups on F:\ in case master DB was ever reset
    f_bkp_dir = os.path.join(F_ROOT, "backups")
    if os.path.exists(f_bkp_dir):
        for fn in sorted(os.listdir(f_bkp_dir), reverse=True)[:10]:
            if not fn.endswith(".db"):
                continue
            cand = os.path.join(f_bkp_dir, fn)
            b_ok, b_counts, _ = inspect_local_sqlite(cand)
            if b_ok:
                b_pat = b_counts.get("clinical_intake_records", 0)
                b_tot = sum(b_counts.values())
                if b_pat > f_patients or (b_pat == f_patients and b_tot > f_rows):
                    shutil.copy2(cand, f_db)
                    f_ok, f_counts, _ = inspect_local_sqlite(f_db)
                    f_patients = f_counts.get("clinical_intake_records", 0)
                    f_rows = sum(f_counts.values())
                    break

    # Save an immutable pre-boot snapshot on F:\ and mirror to E:    if f_ok and f_rows > 0:
        os.makedirs(f_bkp_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(f_db, os.path.join(f_bkp_dir, f"preboot_F_{ts}.db"))
        if os.path.exists("E:\\"):
            os.makedirs(E_ROOT, exist_ok=True)
            shutil.copy2(f_db, e_db)


def _get_highest_backup_rows() -> int:
    highest = 0
    for folder in (os.path.join(F_ROOT, "backups"), os.path.join(E_ROOT, "backups")):
        if not os.path.exists(folder):
            continue
        for fn in sorted(os.listdir(folder), reverse=True)[:5]:
            if fn.endswith(".db"):
                ok, counts, _ = inspect_local_sqlite(os.path.join(folder, fn))
                if ok:
                    highest = max(highest, sum(counts.values()))
    return highest


def local_firewall_backup(source_db_path: str = LOCAL_MASTER_DB) -> tuple[bool, str]:
    """Verifies SQLite integrity + row count, blocks shrinkage, saves primary to F:\\ and mirrors to E:\\."""
    from storage_router.vault_protection import is_purge_unlocked

    ok, counts, digest = inspect_local_sqlite(source_db_path)
    if not ok:
        return False, "Local Firewall blocked backup: SQLite file failed integrity check."

    total_rows = sum(counts.values())
    prev_high = _get_highest_backup_rows()
    if total_rows < prev_high and not is_purge_unlocked():
        msg = f"LOCAL FIREWALL BLOCKED OVERWRITE: Current DB has {total_rows} rows vs {prev_high} in backup."
        st.error(msg)
        return False, msg

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    f_connected = os.path.exists("F:\\")

    if f_connected:
        f_bkp_dir = os.path.join(F_ROOT, "backups")
        os.makedirs(f_bkp_dir, exist_ok=True)
        shutil.copy2(source_db_path, os.path.join(f_bkp_dir, f"aliquotos_F_{ts}.db"))
        # Keep last 60 rolling snapshots on F:\ (422 GB available)
        f_files = sorted([f for f in os.listdir(f_bkp_dir) if f.endswith(".db")])
        for old_f in f_files[:-60]:
            try:
                os.remove(os.path.join(f_bkp_dir, old_f))
            except Exception:
                pass

    if os.path.exists("E:\\"):
        e_bkp_dir = os.path.join(E_ROOT, "backups")
        os.makedirs(e_bkp_dir, exist_ok=True)
        shutil.copy2(source_db_path, os.path.join(E_ROOT, "aliquotos_master.db"))
        shutil.copy2(source_db_path, os.path.join(e_bkp_dir, f"aliquotos_E_{ts}.db"))
        e_files = sorted([f for f in os.listdir(e_bkp_dir) if f.endswith(".db")])
        for old_f in e_files[:-30]:
            try:
                os.remove(os.path.join(e_bkp_dir, old_f))
            except Exception:
                pass

    if not f_connected:
        mismatch_msg = _detect_drive_letter_mismatch()
        if mismatch_msg:
            try:
                st.warning(mismatch_msg)
            except Exception:
                pass
        return True, f"Verified {total_rows} rows ({digest[:8]}) | Saved to temporary E:\\ vault (F:\\ not detected)."

    return True, f"Verified {total_rows} rows ({digest[:8]}) | Primary saved on F:\\ & mirrored to E:\\"


def write_local_json_record(category: str, filename: str, payload: dict) -> str:
    """Writes immutable JSON record to F:\\ first, then mirrors to E:\\ (never C:\\)."""
    sub = category.lower().strip()
    primary_root = F_ROOT if os.path.exists("F:\\") else E_ROOT
    p_dir = os.path.join(primary_root, "journals", sub)
    os.makedirs(p_dir, exist_ok=True)
    p_path = os.path.join(p_dir, filename)
    with open(p_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, default=str)

    if primary_root == F_ROOT and os.path.exists("E:\\"):
        e_dir = os.path.join(E_ROOT, "journals", sub)
        os.makedirs(e_dir, exist_ok=True)
        shutil.copy2(p_path, os.path.join(e_dir, filename))

    return f"local://{p_path}"


def save_uploaded_file_local(category: str, local_temp_path: str) -> str:
    """Saves uploaded images/PDFs to F:\\ first, with E:\\ mirror (never C:\\)."""
    dest_dir = get_attachment_dir(category)
    dest_path = os.path.join(dest_dir, os.path.basename(local_temp_path))
    if os.path.abspath(local_temp_path) != os.path.abspath(dest_path):
        shutil.copy2(local_temp_path, dest_path)

    if dest_dir.startswith("F:\\") and os.path.exists("E:\\"):
        e_att = os.path.join(E_ROOT, "attachments", "clinical" if category.lower() == "clinical" else "eln")
        os.makedirs(e_att, exist_ok=True)
        shutil.copy2(local_temp_path, os.path.join(e_att, os.path.basename(local_temp_path)))

    return dest_path


def get_local_storage_status() -> dict:
    f_ok = os.path.exists("F:\\")
    e_ok = os.path.exists("E:\\")
    ok, counts, _ = inspect_local_sqlite(LOCAL_MASTER_DB)
    mismatch = _detect_drive_letter_mismatch()
    return {
        "F_Drive_Primary_422GB": {
            "connected": f_ok,
            "path": F_ROOT,
            "email": "Primary: F:\\AliquotOS_Vault",
            "mode": f"PRIMARY ACTIVE ({sum(counts.values()) if ok else 0} rows)" if f_ok else (mismatch or "DISCONNECTED"),
        },
        "E_Drive_Temp_Fallback": {
            "connected": e_ok,
            "path": E_ROOT,
            "email": "Temp Fallback: E:\\AliquotOS_Temp_Vault",
            "mode": "Secondary Mirror (Active Fallback if F:\\ Unplugged)" if e_ok else "Unavailable",
        },
    }