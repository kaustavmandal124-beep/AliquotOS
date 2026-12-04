import base64
import hashlib
import os
import streamlit as st
from cryptography.fernet import Fernet, InvalidToken

ENC_PREFIX = "enc::"


def _get_fernet() -> Fernet:
    """Derives a valid 32-byte URL-safe Fernet key from PATIENT_PII_ENCRYPTION_KEY
    (or falls back deterministically to LAB_ACCESS_PASSCODE so encryption works immediately).
    """
    raw_key = ""
    try:
        raw_key = str(st.secrets.get("PATIENT_PII_ENCRYPTION_KEY", "")).strip()
    except Exception:
        pass
    if not raw_key:
        raw_key = os.getenv("PATIENT_PII_ENCRYPTION_KEY", "").strip()

    if not raw_key:
        try:
            raw_key = str(st.secrets.get("LAB_ACCESS_PASSCODE", "")).strip()
        except Exception:
            pass
    if not raw_key:
        raw_key = os.getenv("LAB_ACCESS_PASSCODE", "AliquotOS_Default_Fallback_Key_2026").strip()

    # If user supplied a raw 44-char Fernet key directly, use it; otherwise derive via SHA-256
    try:
        if len(raw_key) == 44 and raw_key.endswith("="):
            return Fernet(raw_key.encode("utf-8"))
    except Exception:
        pass

    derived = base64.urlsafe_b64encode(hashlib.sha256(raw_key.encode("utf-8")).digest())
    return Fernet(derived)


def encrypt_pii(plaintext: str) -> str:
    """Encrypts sensitive patient PII into 'enc::<ciphertext>' before SQLite/Drive storage."""
    if not plaintext:
        return ""
    val = str(plaintext).strip()
    if val.startswith(ENC_PREFIX):
        return val
    token = _get_fernet().encrypt(val.encode("utf-8")).decode("utf-8")
    return f"{ENC_PREFIX}{token}"


def is_visitor_session(user: dict | None = None) -> bool:
    """Returns True if the active session is in Visitor / External Observer mode."""
    active = user or st.session_state.get("authenticated_user") or {}
    return active.get("role") in ("Visitor_Observer", "Viewer") or bool(
        st.session_state.get("_visitor_privacy_shield", False)
    )


def render_pii(stored_value: str, sample_code: str = "", user: dict | None = None) -> str:
    """Returns redacted code in Visitor Mode; decrypts 'enc::...' only for authorized Lab Staff."""
    if is_visitor_session(user):
        return f"[ANONYMIZED: {sample_code}]" if sample_code else "[ANONYMIZED]"

    if not stored_value:
        return ""
    val = str(stored_value).strip()
    if not val.startswith(ENC_PREFIX):
        return val

    try:
        raw_token = val[len(ENC_PREFIX):].encode("utf-8")
        return _get_fernet().decrypt(raw_token).decode("utf-8")
    except (InvalidToken, Exception):
        return "[ENCRYPTED_KEY_MISMATCH]"