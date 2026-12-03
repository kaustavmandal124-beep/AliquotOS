import io
import os
import json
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


def _get_ops_drive_and_folder():
    creds = get_vault_credentials("OPS")
    folder_id = ""
    try:
        folder_id = st.secrets.get("OPS_FOLDER_ID", "")
    except Exception:
        pass
    if not folder_id:
        folder_id = os.getenv("OPS_FOLDER_ID", "")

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
    """Downloads the latest SQLite database from OPS Google Drive into local storage on app startup."""
    service, folder_id = _get_ops_drive_and_folder()
    if not service:
        return False

    try:
        query = f"name = '{MASTER_DB_FILENAME}' and '{folder_id}' in parents and trashed = false"
        res = service.files().list(q=query, fields="files(id, modifiedTime)", orderBy="modifiedTime desc").execute()
        files = res.get("files", [])
        if not files:
            return False

        raw_bytes = _download_drive_file_bytes(service, files[0]["id"])
        with open(local_db_path, "wb") as f:
            f.write(raw_bytes)
        return True
    except Exception:
        return False


def backup_db_to_drive(local_db_path: str) -> bool:
    """Uploads/updates the live SQLite database onto OPS Google Drive ONLY after verifying
    it will not wipe or shrink existing Drive records without Architect/Admin clearance.
    """
    if not os.path.exists(local_db_path):
        return False

    service, folder_id = _get_ops_drive_and_folder()
    if not service:
        return False

    try:
        query = f"name = '{MASTER_DB_FILENAME}' and '{folder_id}' in parents and trashed = false"
        res = service.files().list(q=query, fields="files(id)", orderBy="modifiedTime desc").execute()
        files = res.get("files", [])

        remote_bytes = _download_drive_file_bytes(service, files[0]["id"]) if files else None
        safe, reason = is_safe_to_overwrite_drive(local_db_path, remote_bytes)
        if not safe:
            try:
                st.error(f"Drive Wipe Protection Triggered: {reason}")
            except Exception:
                pass
            return False

        media = MediaFileUpload(local_db_path, mimetype="application/x-sqlite3", resumable=False)
        if files:
            service.files().update(fileId=files[0]["id"], media_body=media).execute()
        else:
            meta = {"name": MASTER_DB_FILENAME, "parents": [folder_id]}
            service.files().create(body=meta, media_body=media, fields="id").execute()
        return True
    except Exception:
        return False
