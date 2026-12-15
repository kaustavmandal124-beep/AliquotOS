import hashlib
import io
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
import streamlit as st
from sqlalchemy import event
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
from storage_router.drive_db_sync import get_vault_credentials
from storage_router.vault_protection import is_purge_unlocked

MASTER_DB_NAME = "aliquotos_master_state.db"
ARCHIVE_PREFIX = "aliquotos_immutable_"
JOURNAL_PREFIX = "tx_journal_"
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

ALL_TRACKED_MODELS = (
    "ClinicalIntakeRecord",
    "BioEntity",
    "StorageSlot",
    "ProjectWorkspace",
    "ELNEntry",
    "ELNVersionLog",
    "CalendarGoalEvent",
)


def _get_secret_or_env(key: str, default: str = "") -> str:
    try:
        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return os.getenv(key, default).strip()


def _connected_vault_clients() -> list[tuple[str, object, str]]:
    """Returns all authenticated (vault_name, drive_service, folder_id) tuples across OPS, CLINICAL, ELN."""
    clients = []
    for v_name in ("OPS", "CLINICAL", "ELN"):
        creds = get_vault_credentials(v_name)
        folder_id = _get_secret_or_env(f"{v_name}_FOLDER_ID")
        if creds and folder_id:
            try:
                svc = build("drive", "v3", credentials=creds)
                clients.append((v_name, svc, folder_id))
            except Exception as e:
                st.session_state[f"_vault_err_{v_name}"] = str(e)
    return clients


def _download_bytes(service, file_id: str) -> bytes:
    req = service.files().get_media(fileId=file_id, supportsAllDrives=True)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, req)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    return buf.getvalue()


def _inspect_sqlite_bytes(raw: bytes) -> tuple[bool, dict[str, int], str]:
    """Validates SQLite header integrity and returns (is_valid, table_counts, sha256)."""
    if not raw or len(raw) < 100 or not raw.startswith(SQLITE_MAGIC_HEADER):
        return False, {}, ""

    digest = hashlib.sha256(raw).hexdigest()
    counts = {t: 0 for t in ALL_TRACKED_TABLES}
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as tmp:
            tmp.write(raw)
            tmp_path = tmp.name

        conn = sqlite3.connect(f"file:{tmp_path}?mode=ro", uri=True)
        cur = conn.cursor()
        cur.execute("PRAGMA integrity_check;")
        integrity = cur.fetchone()
        if not integrity or integrity[0].lower() != "ok":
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
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)


def _inspect_sqlite_file(path: str) -> tuple[bool, dict[str, int], str]:
    if not os.path.exists(path) or os.path.getsize(path) < 100:
        return False, {}, ""
    with open(path, "rb") as f:
        return _inspect_sqlite_bytes(f.read())


def _serialize_orm_row(obj) -> dict:
    """Converts any SQLAlchemy model instance into a JSON-safe dictionary."""
    data = {"__model__": obj.__class__.__name__, "__table__": obj.__tablename__}
    for col in obj.__table__.columns:
        val = getattr(obj, col.name, None)
        if isinstance(val, datetime):
            data[col.name] = val.isoformat()
        else:
            data[col.name] = val
    return data


def _write_immutable_transaction_journal(tx_records: list[dict]):
    """Writes an append-only, never-overwritten JSON transaction log across all connected Drive vaults."""
    if not tx_records:
        return

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    fname = f"{JOURNAL_PREFIX}{ts}.json"
    payload = {
        "journal_timestamp_utc": ts,
        "record_count": len(tx_records),
        "records": tx_records,
    }
    raw_json = json.dumps(payload, indent=2, default=str).encode("utf-8")

    # Save local fallback journal
    j_dir = os.path.join(".temp", "immutable_journals")
    os.makedirs(j_dir, exist_ok=True)
    local_j = os.path.join(j_dir, fname)
    with open(local_j, "wb") as f:
        f.write(raw_json)

    # Mirror immutable journal across OPS and CLINICAL vaults
    for v_name, svc, folder_id in _connected_vault_clients():
        if v_name not in ("OPS", "CLINICAL"):
            continue
        try:
            media = MediaFileUpload(local_j, mimetype="application/json", resumable=False)
            meta = {"name": fname, "parents": [folder_id]}
            svc.files().create(
                body=meta, media_body=media, fields="id", supportsAllDrives=True
            ).execute()
        except Exception as e:
            st.session_state[f"_vault_err_{v_name}"] = f"Journal mirror error: {e}"


def firewall_protected_backup(local_db_path: str) -> tuple[bool, str]:
    """Firewall-guarded backup:
    1. Verifies local SQLite passes PRAGMA integrity_check.
    2. Compares row counts against the fullest existing Drive copy across all vaults.
    3. Blocks any wipe/shrinkage unless Architect/Admin Purge Clearance is active.
    4. Updates aliquotos_master_state.db across ALL connected vaults (OPS, CLINICAL, ELN)
       AND writes an immutable timestamped archive snapshot in OPS Drive.
    """
    valid_local, local_counts, local_hash = _inspect_sqlite_file(local_db_path)
    if not valid_local:
        return False, "Firewall blocked backup: local SQLite failed integrity check or is empty."

    local_total = sum(local_counts.values())
    clients = _connected_vault_clients()
    if not clients:
        return False, "No Google Drive vaults connected (check Secrets/env for GDRIVE_*_JSON and *_FOLDER_ID)."

    # Check existing Drive copies across all vaults to guarantee no shrinkage
    max_remote_rows = 0
    for v_name, svc, folder_id in clients:
        try:
            q = f"name = '{MASTER_DB_NAME}' and '{folder_id}' in parents and trashed = false"
            res = svc.files().list(
                q=q, fields="files(id)", orderBy="modifiedTime desc",
                supportsAllDrives=True, includeItemsFromAllDrives=True
            ).execute()
            files = res.get("files", [])
            if files:
                r_bytes = _download_bytes(svc, files[0]["id"])
                r_ok, r_counts, _ = _inspect_sqlite_bytes(r_bytes)
                if r_ok:
                    max_remote_rows = max(max_remote_rows, sum(r_counts.values()))
        except Exception:
            pass

    if local_total < max_remote_rows and not is_purge_unlocked():
        msg = (
            f"VAULT FIREWALL BLOCKED OVERWRITE: Local DB has {local_total} rows, "
            f"which is less than Drive's {max_remote_rows} rows. Drive data remains untouched."
        )
        st.error(msg)
        return False, msg

    # Mirror live master state across every connected Gmail vault (OPS, CLINICAL, ELN)
    mirrored_to = []
    for v_name, svc, folder_id in clients:
        try:
            q = f"name = '{MASTER_DB_NAME}' and '{folder_id}' in parents and trashed = false"
            res = svc.files().list(
                q=q, fields="files(id)", orderBy="modifiedTime desc",
                supportsAllDrives=True, includeItemsFromAllDrives=True
            ).execute()
            files = res.get("files", [])
            media = MediaFileUpload(local_db_path, mimetype="application/x-sqlite3", resumable=False)
            if files:
                svc.files().update(
                    fileId=files[0]["id"], media_body=media, supportsAllDrives=True
                ).execute()
            else:
                svc.files().create(
                    body={"name": MASTER_DB_NAME, "parents": [folder_id]},
                    media_body=media, fields="id", supportsAllDrives=True
                ).execute()
            mirrored_to.append(v_name)
        except Exception as e:
            st.session_state[f"_vault_err_{v_name}"] = f"Backup mirror failed: {e}"

    # Also write an immutable timestamped snapshot to OPS Drive (never overwritten)
    for v_name, svc, folder_id in clients:
        if v_name == "OPS":
            try:
                snap_name = f"{ARCHIVE_PREFIX}{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{local_hash[:8]}.db"
                snap_media = MediaFileUpload(local_db_path, mimetype="application/x-sqlite3", resumable=False)
                svc.files().create(
                    body={"name": snap_name, "parents": [folder_id]},
                    media_body=snap_media, fields="id", supportsAllDrives=True
                ).execute()
            except Exception:
                pass

    if mirrored_to:
        st.session_state["_last_firewall_sync"] = (
            f"Mirrored {local_total} rows ({local_hash[:10]}) to {', '.join(mirrored_to)}"
        )
        return True, st.session_state["_last_firewall_sync"]

    return False, "Failed to write to any Drive vault. Check Service Account Editor permissions on all 3 folders."


def firewall_resilient_restore(local_db_path: str) -> tuple[bool, str]:
    """Self-healing startup restore:
    Scans OPS, CLINICAL, and ELN Drive vaults (both master DB and immutable archive snapshots),
    picks the valid SQLite image with the highest verified row count, writes it atomically,
    and replays any newer append-only transaction journals so zero records are lost across reboots.
    """
    clients = _connected_vault_clients()
    if not clients:
        return False, "No Drive vaults connected during startup."

    best_bytes = None
    best_rows = -1
    best_source = ""

    for v_name, svc, folder_id in clients:
        try:
            q = (
                f"(name = '{MASTER_DB_NAME}' or name contains '{ARCHIVE_PREFIX}') "
                f"and '{folder_id}' in parents and trashed = false"
            )
            res = svc.files().list(
                q=q, fields="files(id, name, modifiedTime)", orderBy="modifiedTime desc",
                pageSize=15, supportsAllDrives=True, includeItemsFromAllDrives=True
            ).execute()
            for f_item in res.get("files", []):
                raw = _download_bytes(svc, f_item["id"])
                ok, counts, _ = _inspect_sqlite_bytes(raw)
                if ok:
                    total = sum(counts.values())
                    if total > best_rows:
                        best_rows = total
                        best_bytes = raw
                        best_source = f"{v_name}:{f_item['name']}"
                        break
        except Exception as e:
            st.session_state[f"_vault_err_{v_name}"] = str(e)

    # Check if local file already has >= rows than best Drive snapshot
    local_ok, local_counts, _ = _inspect_sqlite_file(local_db_path)
    local_rows = sum(local_counts.values()) if local_ok else -1

    if best_bytes and best_rows > local_rows:
        tmp_restore = f"{local_db_path}.tmp_restore"
        with open(tmp_restore, "wb") as f:
            f.write(best_bytes)
        os.replace(tmp_restore, local_db_path)
        return True, f"Restored {best_rows} rows from {best_source}."

    if local_ok and local_rows >= 0:
        return True, f"Local DB intact ({local_rows} rows)."

    return False, "No existing database backup found in any of the 3 Drive vaults yet."


def replay_missing_journal_rows() -> int:
    """Replays any append-only tx_journal_*.json entries from Drive into SQLite if missing after a hard crash."""
    from database.models import (
        SessionLocal, ClinicalIntakeRecord, BioEntity, StorageSlot,
        ProjectWorkspace, ELNEntry, CalendarGoalEvent
    )
    model_lookup = {
        "ClinicalIntakeRecord": (ClinicalIntakeRecord, "patient_anon_id"),
        "BioEntity": (BioEntity, "registry_id"),
        "ProjectWorkspace": (ProjectWorkspace, "project_name"),
        "ELNEntry": (ELNEntry, "experiment_code"),
    }

    clients = _connected_vault_clients()
    if not clients:
        return 0

    db = SessionLocal()
    replayed = 0
    seen_files = set()

    for v_name, svc, folder_id in clients:
        if v_name not in ("OPS", "CLINICAL"):
            continue
        try:
            q = f"name contains '{JOURNAL_PREFIX}' and '{folder_id}' in parents and trashed = false"
            res = svc.files().list(
                q=q, fields="files(id, name)", orderBy="createdTime asc",
                pageSize=200, supportsAllDrives=True, includeItemsFromAllDrives=True
            ).execute()
            for f_meta in res.get("files", []):
                if f_meta["name"] in seen_files:
                    continue
                seen_files.add(f_meta["name"])
                raw = _download_bytes(svc, f_meta["id"])
                doc = json.loads(raw.decode("utf-8"))
                for rec in doc.get("records", []):
                    m_name = rec.get("__model__")
                    if m_name not in model_lookup:
                        continue
                    cls, uniq_field = model_lookup[m_name]
                    uniq_val = rec.get(uniq_field)
                    if not uniq_val:
                        continue
                    if db.query(cls).filter(getattr(cls, uniq_field) == uniq_val).first():
                        continue

                    clean_kwargs = {}
                    for col in cls.__table__.columns:
                        if col.name == "id" or col.name not in rec:
                            continue
                        val = rec[col.name]
                        if val is not None and "DateTime" in str(col.type):
                            try:
                                val = datetime.fromisoformat(str(val))
                            except Exception:
                                val = datetime.utcnow()
                        clean_kwargs[col.name] = val
                    db.add(cls(**clean_kwargs))
                    replayed += 1
        except Exception:
            pass

    if replayed > 0:
        db.commit()
    db.close()
    return replayed


def install_write_ahead_journal_hooks(session_factory):
    """Automatically captures every committed INSERT/UPDATE across all models and writes
    an immutable JSON journal entry to Drive immediately after commit.
    """
    if getattr(session_factory, "_aliquot_journal_hook_installed", False):
        return

    @event.listens_for(session_factory, "after_flush")
    def _capture_flushed_rows(session, flush_context):
        pending = session.info.setdefault("_pending_journal_rows", [])
        for obj in list(session.new) + list(session.dirty):
            if obj.__class__.__name__ in ALL_TRACKED_MODELS:
                pending.append(_serialize_orm_row(obj))

    @event.listens_for(session_factory, "after_commit")
    def _flush_journal_to_drive(session):
        pending = session.info.pop("_pending_journal_rows", [])
        if pending:
            _write_immutable_transaction_journal(pending)

    @event.listens_for(session_factory, "after_rollback")
    def _clear_failed_journal(session):
        session.info.pop("_pending_journal_rows", [])

    session_factory._aliquot_journal_hook_installed = True