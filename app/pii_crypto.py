import base64
import hashlib
import os
import streamlit as st
from cryptography.fernet import Fernet, InvalidToken

ENC_PREFIX = "enc::"


def _get_fernet() -> Fernet:
    """Derives a 32-byte Fernet encryption key from PATIENT_PII_ENCRYPTION_KEY
    or automatically from LAB_ACCESS_PASSCODE so zero extra configuration is required.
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
        raw_key = os.getenv("LAB_ACCESS_PASSCODE", "AliquotOS_InHouse_Key_2026").strip()

    try:
        if len(raw_key) == 44 and raw_key.endswith("="):
            return Fernet(raw_key.encode("utf-8"))
    except Exception:
        pass

    derived = base64.urlsafe_b64encode(hashlib.sha256(raw_key.encode("utf-8")).digest())
    return Fernet(derived)


def encrypt_pii(plaintext: str) -> str:
    """Encrypts real patient name into 'enc::<ciphertext>' before SQLite/Drive storage."""
    if not plaintext:
        return ""
    val = str(plaintext).strip()
    if val.startswith(ENC_PREFIX):
        return val
    token = _get_fernet().encrypt(val.encode("utf-8")).decode("utf-8")
    return f"{ENC_PREFIX}{token}"


def is_visitor_session(user: dict | None = None) -> bool:
    """Returns True when Visitor / External Observer mode is active."""
    active = user or st.session_state.get("authenticated_user") or {}
    return active.get("role") in ("Visitor_Observer", "Viewer") or bool(
        st.session_state.get("_visitor_privacy_shield", False)
    )


def render_pii(stored_value: str, sample_code: str = "", user: dict | None = None) -> str:
    """In Visitor Mode, replaces patient name purely with the in-house sample code (e.g., F001).
    In Authorized Lab Staff Mode, decrypts 'enc::...' back to the real patient name.
    """
    clean_code = str(sample_code or "").strip()
    if is_visitor_session(user):
        return clean_code if clean_code else "CODED-SAMPLE"

    if not stored_value:
        return clean_code
    val = str(stored_value).strip()
    if not val.startswith(ENC_PREFIX):
        return val

    try:
        raw_token = val[len(ENC_PREFIX):].encode("utf-8")
        return _get_fernet().decrypt(raw_token).decode("utf-8")
    except (InvalidToken, Exception):
        return clean_code or "[ENCRYPTED]"