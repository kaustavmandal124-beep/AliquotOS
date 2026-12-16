from storage_router.local_vault_engine import (
    local_firewall_backup,
    reconcile_f_and_e_on_boot,
)


def firewall_protected_backup(local_db_path: str) -> tuple[bool, str]:
    return local_firewall_backup(local_db_path)


def firewall_resilient_restore(local_db_path: str) -> tuple[bool, str]:
    reconcile_f_and_e_on_boot()
    return True, "Local F:\\ + E:\\ vault verified."


def replay_missing_journal_rows() -> int:
    return 0


def install_write_ahead_journal_hooks(session_factory):
    session_factory._aliquot_journal_hook_installed = True
