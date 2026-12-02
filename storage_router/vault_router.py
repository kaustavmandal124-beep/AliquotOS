import os
import json
import smtplib
from email.message import EmailMessage
import streamlit as st
from dotenv import load_dotenv
from storage_router.drive_db_sync import get_vault_credentials, backup_db_to_drive

load_dotenv()


def _get_cfg(key: str, default: str = "") -> str:
    try:
        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return os.getenv(key, default).strip()


class MultiAccountVaultRouter:
    """Routes JSON snapshots, Google Sheet rows, DB backups, and SMTP alerts across 3 Gmail vaults."""

    @classmethod
    def _vault_map(cls):
        return {
            "ELN": {
                "email": _get_cfg("ELN_VAULT_EMAIL", "pdtect@gmail.com"),
                "folder_id": _get_cfg("ELN_FOLDER_ID"),
                "local_fallback": ".temp/vault_eln",
            },
            "CLINICAL": {
                "email": _get_cfg("CLINICAL_VAULT_EMAIL", "dtectplasma@gmail.com"),
                "folder_id": _get_cfg("CLINICAL_FOLDER_ID"),
                "sheet_id": _get_cfg("CLINICAL_MASTER_SHEET_ID"),
                "local_fallback": ".temp/vault_clinical",
            },
            "OPS": {
                "email": _get_cfg("OPS_VAULT_EMAIL", "grantsplasmadtect@gmail.com"),
                "folder_id": _get_cfg("OPS_FOLDER_ID"),
                "local_fallback": ".temp/vault_ops",
            },
        }

    @classmethod
    def check_vault_status(cls):
        status = {}
        for vault_name, cfg in cls._vault_map().items():
            creds = get_vault_credentials(vault_name)
            folder_set = bool(cfg["folder_id"])
            sheet_note = ""
            if vault_name == "CLINICAL":
                sheet_note = " + Master Sheet" if cfg.get("sheet_id") else " (No Sheet ID)"
            status[vault_name] = {
                "email": cfg["email"],
                "connected": bool(creds and folder_set),
                "mode": f"Google Drive Connected{sheet_note}" if (creds and folder_set) else "Local Staging Only",
            }
        return status

    @classmethod
    def sync_payload(cls, vault_name: str, filename: str, payload_dict: dict) -> str:
        cfg = cls._vault_map()[vault_name]
        os.makedirs(cfg["local_fallback"], exist_ok=True)
        local_path = os.path.join(cfg["local_fallback"], filename)

        with open(local_path, "w", encoding="utf-8") as f:
            json.dump(payload_dict, f, indent=2, default=str)

        creds = get_vault_credentials(vault_name)
        if creds and cfg["folder_id"]:
            try:
                from googleapiclient.discovery import build
                from googleapiclient.http import MediaFileUpload

                service = build("drive", "v3", credentials=creds)
                file_metadata = {"name": filename, "parents": [cfg["folder_id"]]}
                media = MediaFileUpload(local_path, mimetype="application/json")
                uploaded = service.files().create(body=file_metadata, media_body=media, fields="id").execute()

                if vault_name == "CLINICAL" and cfg.get("sheet_id"):
                    cls._append_to_clinical_sheet(creds, cfg["sheet_id"], payload_dict)

                return f"gdrive://{cfg['email']}/{uploaded.get('id')}"
            except Exception as e:
                return f"local_staged_error:{e}"

        return f"local_staged://{cfg['email']}/{filename}"

    @classmethod
    def upload_file(cls, vault_name: str, local_path: str) -> str:
        """Uploads a binary evidence file (consent scan, report, gel image) to the vault folder."""
        import mimetypes
        cfg = cls._vault_map()[vault_name]
        creds = get_vault_credentials(vault_name)
        if not (creds and cfg["folder_id"]):
            return f"local_only://{local_path}"
        try:
            from googleapiclient.discovery import build
            from googleapiclient.http import MediaFileUpload
            service = build("drive", "v3", credentials=creds)
            mime = mimetypes.guess_type(local_path)[0] or "application/octet-stream"
            meta = {"name": os.path.basename(local_path), "parents": [cfg["folder_id"]]}
            up = service.files().create(body=meta, media_body=MediaFileUpload(local_path, mimetype=mime), fields="id").execute()
            return f"gdrive://{cfg['email']}/{up.get('id')}"
        except Exception as e:
            return f"upload_error:{e}"

    @staticmethod
    def _append_to_clinical_sheet(creds, sheet_id: str, p: dict):
        import gspread
        gc = gspread.authorize(creds)
        ws = gc.open_by_key(sheet_id).sheet1
        headers = [
            "Patient_Anon_ID", "Cohort", "Age", "Sex",
            "Collection_DateTime", "Blood_Vol_mL", "Tube_Type", "Collected_By",
            "Associate_Email", "Transit_Mins", "Protocol", "Freezer_Location",
            "CBC", "LFT", "HIV", "HCV", "HBV", "CEA", "CA_19_9", "Biopsy",
            "Exclusion_Triggered", "QC_Status", "Missing_Criteria",
        ]
        if not ws.row_values(1):
            ws.append_row(headers)

        row = [
            p.get("patient_anon_id", ""), p.get("cohort", ""),
            p.get("age", ""), p.get("sex", ""), str(p.get("collection_datetime", "")),
            p.get("blood_volume_ml", ""), p.get("tube_type", ""), p.get("collected_by", ""),
            p.get("logged_by_email", ""), p.get("cold_chain_transit_mins", ""),
            p.get("protocol_used", ""), p.get("freezer_location", ""),
            "Yes" if p.get("chk_cbc") else "No", "Yes" if p.get("chk_lft") else "No",
            "Yes" if p.get("chk_hiv") else "No", "Yes" if p.get("chk_hcv") else "No",
            "Yes" if p.get("chk_hbv") else "No", "Yes" if p.get("chk_cea") else "No",
            "Yes" if p.get("chk_ca19_9") else "No", "Yes" if p.get("chk_biopsy") else "No",
            "Yes" if p.get("exclusion_triggered") else "No",
            p.get("qc_status", ""), p.get("missing_fields_summary", ""),
        ]
        ws.append_row(row)

    @staticmethod
    def send_reminder_email(to_email: str, subject: str, body_text: str) -> tuple[bool, str]:
        sender = _get_cfg("SMTP_SENDER_EMAIL", "grantsplasmadtect@gmail.com")
        app_pwd = _get_cfg("SMTP_APP_PASSWORD", "")
        if not app_pwd:
            return False, "SMTP_APP_PASSWORD not configured."
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = f"AliquotOS Lab Ops <{sender}>"
            msg["To"] = to_email
            msg.set_content(body_text)
            with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
                smtp.login(sender, app_pwd)
                smtp.send_message(msg)
            return True, f"Email sent to {to_email}"
        except Exception as e:
            return False, f"SMTP error: {e}"