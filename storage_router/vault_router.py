from storage_router.local_vault_engine import (
    write_local_json_record,
    save_uploaded_file_local,
    get_local_storage_status,
)


class MultiAccountVaultRouter:
    """100% Local E:\ + F:\ Vault Router (Zero Gmail / Zero Service Account dependencies)."""

    @classmethod
    def check_vault_status(cls) -> dict:
        return get_local_storage_status()

    @classmethod
    def sync_payload(cls, vault_name: str, filename: str, payload: dict) -> str:
        return write_local_json_record(vault_name, filename, payload)

    @classmethod
    def upload_file(cls, vault_name: str, local_path: str) -> str:
        return save_uploaded_file_local(vault_name, local_path)

    @classmethod
    def send_reminder_email(cls, to_email: str, subject: str, body: str) -> tuple[bool, str]:
        from app.automated_email_alerts import send_team_email, DEFAULT_RECIPIENTS
        targets = list(dict.fromkeys(([to_email] if to_email and "@" in to_email else []) + DEFAULT_RECIPIENTS))
        return send_team_email(subject, body, targets)
