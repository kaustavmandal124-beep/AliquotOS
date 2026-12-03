import io
import os
import json
from datetime import datetime
import streamlit as st
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
from storage_router.vault_protection import is_safe_to_overwrite_drive

MASTER_DB_FILENAME = "aliquotos_master_state.db"
SCOPES = [
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/spreadsheets",
]


def get_vault_credentials(vault_name: str):
    """Loads Service Account credentials from Streamlit Cloud Secrets first, then local .env path."""
    secret_key = f"GDRIVE_{vault_name}_JSON"
    try:
        if secret_key in st.secrets:
            raw_secret = st.secrets[secret_key]
            info = json.loads(raw_secret) if isinstance(raw_secret, str) else dict(raw_secret)
            return service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    except Exception:
        pass

    env_path = os.getenv(f"GDRIVE_{vault_name}_KEY_PATH", "")
    if env_path and os.path.exists(env_path):
        return service_account.Credentials.from_service_account_file(env_path, scopes=SCOPES)

    return None


def _get_vault_drive_and_folder(vault_name: str):
    creds = get_vault_credentials(vault_name)
    folder_id = ""
    try:
        folder_id = str(st.secrets.get(f"{vault_name}_FOLDER_ID", "")).strip()
    except Exception:
        pass
    if not folder_id:
        folder_id = os.getenv(f"{vault_name}_FOLDER_ID", "").strip()

    if not creds or not folder_id:
        return None, None
    return build("drive", "v3", credentials=creds), folder_id


def _download_drive_file_bytes(service, file_id: str) -> bytes:
    request = service.files().get_media(fileId=file_id)
    fh = io.BytesIO()
    downloader = MediaIoBaseDownload(fh, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    return fh.getvalue()


def restore_db_from_drive(local_db_path: str) -> bool:
    """Downloads the latest SQLite database from OPS Google Drive into local storage on startup."""
    service, folder_id = _get_vault_drive_and_folder("OPS")
    if not service:
        st.session_state["_last_drive_sync_error"] = "OPS Drive credentials or OPS_FOLDER_ID missing."
        return False

    try:
        query = f"name = '{MASTER_DB_FILENAME}' and '{folder_id}' in parents and trashed = false"
        res = service.files().list(
            q=query,
            fields="files(id, name, size, modifiedTime)",
            orderBy="modifiedTime desc",
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        files = res.get("files", [])
        if not files:
            st.session_state["_last_drive_sync_error"] = "No aliquotos_master_state.db found in OPS Drive folder yet."
            return False

        raw_bytes = _download_drive_file_bytes(service, files[0]["id"])
        if len(raw_bytes) > 0:
            with open(local_db_path, "wb") as f:
                f.write(raw_bytes)
            st.session_state.pop("_last_drive_sync_error", None)
            return True
        return False
    except Exception as e:
        st.session_state["_last_drive_sync_error"] = f"OPS Restore Error: {e}"
        return False


def backup_db_to_drive(local_db_path: str) -> bool:
    """Uploads/updates the live SQLite database onto OPS Google Drive ONLY after verifying
    it will not wipe or shrink existing Drive records without Architect/Admin clearance.
    """
    if not os.path.exists(local_db_path):
        return False

    service, folder_id = _get_vault_drive_and_folder("OPS")
    if not service:
        st.session_state["_last_drive_sync_error"] = "OPS Drive credentials or OPS_FOLDER_ID missing."
        return False

    try:
        query = f"name = '{MASTER_DB_FILENAME}' and '{folder_id}' in parents and trashed = false"
        res = service.files().list(
            q=query,
            fields="files(id)",
            orderBy="modifiedTime desc",
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        files = res.get("files", [])

        remote_bytes = _download_drive_file_bytes(service, files[0]["id"]) if files else None
        safe, reason = is_safe_to_overwrite_drive(local_db_path, remote_bytes)
        if not safe:
            st.error(f"Drive Wipe Protection Triggered: {reason}")
            return False

        media = MediaFileUpload(local_db_path, mimetype="application/x-sqlite3", resumable=False)
        if files:
            service.files().update(
                fileId=files[0]["id"],
                media_body=media,
                supportsAllDrives=True,
            ).execute()
        else:
            meta = {"name": MASTER_DB_FILENAME, "parents": [folder_id]}
            service.files().create(
                body=meta,
                media_body=media,
                fields="id",
                supportsAllDrives=True,
            ).execute()
        st.session_state.pop("_last_drive_sync_error", None)
        return True
    except Exception as e:
        st.session_state["_last_drive_sync_error"] = f"OPS Backup Error: {e}"
        return False


def recover_clinical_jsons_from_drive() -> tuple[int, str]:
    """Scans the CLINICAL Google Drive folder for saved patient JSON snapshots and restores any missing rows into SQLite."""
    service, folder_id = _get_vault_drive_and_folder("CLINICAL")
    if not service:
        return 0, "CLINICAL Drive credentials or CLINICAL_FOLDER_ID missing."

    try:
        query = f"'{folder_id}' in parents and mimeType = 'application/json' and trashed = false"
        res = service.files().list(
            q=query,
            fields="files(id, name, createdTime)",
            orderBy="createdTime asc",
            pageSize=200,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        files = res.get("files", [])
        if not files:
            return 0, "No patient JSON snapshots found in CLINICAL Drive folder."

        from database.models import SessionLocal, ClinicalIntakeRecord, default_20_slot_grid
        db = SessionLocal()
        recovered = 0
        for f_meta in files:
            raw = _download_drive_file_bytes(service, f_meta["id"])
            data = json.loads(raw.decode("utf-8"))
            anon_id = str(data.get("patient_anon_id", "")).strip()
            if not anon_id:
                continue
            if db.query(ClinicalIntakeRecord).filter_by(patient_anon_id=anon_id).first():
                continue

            col_dt = datetime.utcnow()
            try:
                col_dt = datetime.fromisoformat(str(data.get("collection_datetime")))
            except Exception:
                pass

            rec = ClinicalIntakeRecord(
                patient_anon_id=anon_id,
                patient_name=data.get("patient_name") or f"Recovered ({anon_id})",
                age=data.get("age"),
                sex=data.get("sex"),
                cohort=data.get("cohort", "Colorectal"),
                collection_datetime=col_dt,
                blood_volume_ml=float(data.get("blood_volume_ml") or 10.0),
                tube_type=data.get("tube_type", "Streck cfDNA BCT"),
                collected_by=data.get("collected_by", "Recovered"),
                logged_by_email=data.get("logged_by_email", "dtectplasma@gmail.com"),
                cold_chain_transit_mins=data.get("cold_chain_transit_mins"),
                protocol_used=data.get("protocol_used", "SOP-PLASMA-2SPIN-v1"),
                freezer_location=data.get("freezer_location", ""),
                chk_cbc=bool(data.get("chk_cbc")),
                chk_lft=bool(data.get("chk_lft")),
                chk_hiv=bool(data.get("chk_hiv")),
                chk_hcv=bool(data.get("chk_hcv")),
                chk_hbv=bool(data.get("chk_hbv")),
                chk_cea=bool(data.get("chk_cea")),
                chk_ca19_9=bool(data.get("chk_ca19_9")),
                chk_biopsy=bool(data.get("chk_biopsy")),
                exclusion_triggered=bool(data.get("exclusion_triggered")),
                exclusion_notes=data.get("exclusion_notes", ""),
                aliquot_grid=data.get("aliquot_grid") or default_20_slot_grid(),
                qc_status=data.get("qc_status", "Incomplete_Flagged"),
                missing_fields_summary=data.get("missing_fields_summary", "Recovered from Clinical Drive JSON"),
                gdrive_clinical_file_id=f"gdrive://clinical/{f_meta['id']}",
            )
            db.add(rec)
            recovered += 1

        if recovered > 0:
            db.commit()
            backup_db_to_drive(os.getenv("SQLITE_PATH", "biosync_local.db"))
        db.close()
        return recovered, f"Scanned {len(files)} Drive JSON(s); recovered {recovered} missing patient record(s)."
    except Exception as e:
        return 0, f"Recovery error: {e}"
