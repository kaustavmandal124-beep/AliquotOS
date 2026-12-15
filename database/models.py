import os
from datetime import datetime
from dotenv import load_dotenv
from sqlalchemy import (
    create_engine, Column, Integer, String, Float, Boolean,
    DateTime, Text, ForeignKey, JSON
)
from sqlalchemy.orm import declarative_base, sessionmaker

load_dotenv()

from storage_router.local_vault_engine import LOCAL_MASTER_DB as SQLITE_PATH, local_firewall_backup
from sync_cloud_to_f import resolve_cloud_db_url

_CLOUD_URL = resolve_cloud_db_url()
if _CLOUD_URL.startswith("postgresql://"):
    try:
        engine = create_engine(_CLOUD_URL, pool_pre_ping=True, connect_args={"connect_timeout": 6})
        with engine.connect() as _test_conn:
            pass
        DATABASE_URL = _CLOUD_URL
        DB_MODE = "cloud-postgres-with-f-vault-mirror"
    except Exception:
        DATABASE_URL = f"sqlite:///{SQLITE_PATH}"
        DB_MODE = "local-sqlite-offline-fallback"
        engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:
    DATABASE_URL = f"sqlite:///{SQLITE_PATH}"
    DB_MODE = "local-sqlite-vault"
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
from storage_router.vault_protection import install_deletion_guard
install_deletion_guard(SessionLocal)
Base = declarative_base()


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(120), nullable=False)
    email = Column(String(150), unique=True, nullable=False)
    phone = Column(String(25), nullable=True)
    role = Column(String(50), default="Researcher")
    quiet_hours_start = Column(String(10), default="22:00")
    quiet_hours_end = Column(String(10), default="07:00")
    preferred_channel = Column(String(30), default="Email")
    is_active = Column(Boolean, default=True)


class ClinicalIntakeRecord(Base):
    __tablename__ = "clinical_intake_records"
    id = Column(Integer, primary_key=True, index=True)
    patient_anon_id = Column(String(80), unique=True, nullable=False, index=True)
    patient_name = Column(String(150), nullable=False)
    age = Column(Integer, nullable=True)
    sex = Column(String(20), nullable=True)
    cohort = Column(String(50), nullable=False)

    collection_datetime = Column(DateTime, nullable=True)
    blood_volume_ml = Column(Float, nullable=True, default=0.0)
    tube_type = Column(String(50), nullable=True, default='Undocumented')
    collected_by = Column(String(120), nullable=True, default='Undocumented')
    logged_by_email = Column(String(150), nullable=True, default='local@plasmadtect.in')

    cold_chain_transit_mins = Column(Integer, nullable=True)
    protocol_used = Column(String(120), nullable=True)
    first_spin_datetime = Column(DateTime, nullable=True)
    second_spin_datetime = Column(DateTime, nullable=True)
    cold_storage_datetime = Column(DateTime, nullable=True)
    freezer_location = Column(String(120), nullable=True)

    chk_cbc = Column(Boolean, default=False)
    chk_lft = Column(Boolean, default=False)
    chk_hiv = Column(Boolean, default=False)
    chk_hcv = Column(Boolean, default=False)
    chk_hbv = Column(Boolean, default=False)
    chk_cea = Column(Boolean, default=False)
    chk_ca19_9 = Column(Boolean, default=False)
    chk_biopsy = Column(Boolean, default=False)
    exclusion_triggered = Column(Boolean, default=False)
    exclusion_notes = Column(Text, nullable=True)

    aliquot_grid = Column(JSON, nullable=False)
    total_aliquots_used = Column(Integer, default=0)
    thaw_cycles = Column(Integer, default=0)

    qc_status = Column(String(40), default="Pending Review")
    missing_fields_summary = Column(Text, nullable=True)
    last_reminder_sent_at = Column(DateTime, nullable=True)
    reminder_count = Column(Integer, default=0)

    gdrive_clinical_file_id = Column(String(200), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BioEntity(Base):
    __tablename__ = "bio_entities"
    id = Column(Integer, primary_key=True, index=True)
    registry_id = Column(String(80), unique=True, nullable=False)
    name = Column(String(150), nullable=False)
    entity_type = Column(String(60), nullable=False)
    project_name = Column(String(120), default="CRC_Liquid_Biopsy")
    parent_id = Column(Integer, ForeignKey("bio_entities.id"), nullable=True)
    sequence_data = Column(Text, nullable=True)
    metadata_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class StorageSlot(Base):
    __tablename__ = "storage_slots"
    id = Column(Integer, primary_key=True, index=True)
    freezer_name = Column(String(80), nullable=False)
    rack_box_name = Column(String(80), nullable=False)
    well_coordinate = Column(String(20), nullable=False)
    entity_registry_id = Column(String(80), nullable=True)
    volume_ul = Column(Float, default=0.0)
    thaw_count = Column(Integer, default=0)


class ProjectWorkspace(Base):
    __tablename__ = "project_workspaces"
    id = Column(Integer, primary_key=True, index=True)
    project_name = Column(String(120), unique=True, nullable=False)
    description = Column(Text, nullable=True)
    lead_email = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class ELNEntry(Base):
    __tablename__ = "eln_entries"
    id = Column(Integer, primary_key=True, index=True)
    project_name = Column(String(120), default="CRC_Liquid_Biopsy")
    experiment_code = Column(String(80), unique=True, nullable=False)
    title = Column(String(200), nullable=False)
    author_email = Column(String(150), nullable=False)
    linked_sample_id = Column(String(80), nullable=True)
    template_type = Column(String(80), default="General Protocol")
    protocol_text = Column(Text, nullable=True)
    content_markdown = Column(Text, nullable=True)
    results_table_json = Column(JSON, nullable=True)
    well_plate_json = Column(JSON, nullable=True)
    attachments_json = Column(JSON, nullable=True)
    comments_json = Column(JSON, nullable=True)
    version_number = Column(Integer, default=1)
    gdrive_eln_file_id = Column(String(200), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ELNVersionLog(Base):
    __tablename__ = "eln_version_logs"
    id = Column(Integer, primary_key=True, index=True)
    experiment_code = Column(String(80), nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    edited_by = Column(String(150), nullable=False)
    change_summary = Column(Text, nullable=False)
    protocol_snapshot = Column(Text, nullable=True)
    notes_snapshot = Column(Text, nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow)


class CalendarGoalEvent(Base):
    __tablename__ = "calendar_goal_events"
    id = Column(Integer, primary_key=True, index=True)
    owner_email = Column(String(150), nullable=False)
    title = Column(String(200), nullable=False)
    event_category = Column(String(50), default="Meeting")
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    is_private = Column(Boolean, default=False)
    is_flexible = Column(Boolean, default=False)
    status = Column(String(40), default="In Progress")
    urgency = Column(String(30), default="Normal")
    escalation_acknowledged = Column(Boolean, default=False)


def default_20_slot_grid():
    grid = {
        "Slot_1": {"label": "1: Tissue", "status": "Empty", "volume_ul": 0, "used": False, "thaw_cycles": 0},
        "Slot_2": {"label": "2: Buffy Coat", "status": "Empty", "volume_ul": 0, "used": False, "thaw_cycles": 0},
    }
    for i in range(3, 21):
        grid[f"Slot_{i}"] = {
            "label": f"{i}: Plasma Aliquot {i - 2}",
            "status": "Empty",
            "volume_ul": 0,
            "used": False,
            "thaw_cycles": 0,
        }
    return grid


def init_db():
    _restore_once()
    Base.metadata.create_all(bind=engine)
    if DB_MODE == "cloud-postgres-with-f-vault-mirror":
        from sync_cloud_to_f import mirror_cloud_to_local_vault
        mirror_cloud_to_local_vault(DATABASE_URL)


def _restore_once():
    from storage_router.local_vault_engine import reconcile_f_and_e_on_boot
    reconcile_f_and_e_on_boot()


def backup_after_commit():
    """Mirrors Cloud PostgreSQL to F:\\ (if active) and verifies SQLite integrity + E:\\ backup."""
    if DB_MODE == "cloud-postgres-with-f-vault-mirror":
        from sync_cloud_to_f import mirror_cloud_to_local_vault
        ok, _ = mirror_cloud_to_local_vault(DATABASE_URL)
        return ok
    from storage_router.local_vault_engine import local_firewall_backup
    ok, _ = local_firewall_backup(SQLITE_PATH)
    return ok
