import json
import os
import shutil
import sqlite3
from datetime import datetime
from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text

load_dotenv()

F_VAULT_DB = r"F:\AliquotOS_Vault\aliquotos_master.db"
E_VAULT_DB = r"E:\AliquotOS_Temp_Vault\aliquotos_master.db"


def resolve_cloud_db_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        try:
            import streamlit as st
            url = str(st.secrets.get("DATABASE_URL", "")).strip()
        except Exception:
            pass
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


def _target_local_db() -> str | None:
    if os.name != "nt":
        return None
    if os.path.exists("F:\\"):
        os.makedirs(os.path.dirname(F_VAULT_DB), exist_ok=True)
        return F_VAULT_DB
    if os.path.exists("E:\\"):
        os.makedirs(os.path.dirname(E_VAULT_DB), exist_ok=True)
        return E_VAULT_DB
    return None


def push_local_f_to_cloud(pg_engine, local_db_path: str) -> int:
    """Uploads any local F:\\ rows not yet present in Cloud PostgreSQL (never deletes anything)."""
    if not os.path.exists(local_db_path):
        return 0
    from database.models import Base
    Base.metadata.create_all(bind=pg_engine)

    sq_conn = sqlite3.connect(f"file:{local_db_path}?mode=ro", uri=True)
    sq_conn.row_factory = sqlite3.Row
    pushed = 0
    with pg_engine.begin() as pg_conn:
        insp = inspect(pg_conn)
        cloud_tables = set(insp.get_table_names())
        for tbl in ("users", "clinical_intake_records", "bio_entities", "storage_slots", "project_workspaces", "eln_entries", "eln_version_logs", "calendar_goal_events"):
            if tbl not in cloud_tables:
                continue
            try:
                local_rows = [dict(r) for r in sq_conn.execute(f'SELECT * FROM "{tbl}"').fetchall()]
            except sqlite3.OperationalError:
                continue
            if not local_rows:
                continue

            # Determine natural unique key so we never duplicate existing records
            if tbl == "clinical_intake_records":
                existing_keys = {r[0] for r in pg_conn.execute(text('SELECT patient_anon_id FROM clinical_intake_records')).fetchall()}
                key_col = "patient_anon_id"
            elif tbl == "bio_entities":
                existing_keys = {r[0] for r in pg_conn.execute(text('SELECT registry_id FROM bio_entities')).fetchall()}
                key_col = "registry_id"
            elif tbl == "eln_entries":
                existing_keys = {r[0] for r in pg_conn.execute(text('SELECT experiment_code FROM eln_entries')).fetchall()}
                key_col = "experiment_code"
            elif tbl == "users":
                existing_keys = {r[0] for r in pg_conn.execute(text('SELECT email FROM users')).fetchall()}
                key_col = "email"
            else:
                existing_keys = {r[0] for r in pg_conn.execute(text(f'SELECT id FROM "{tbl}"')).fetchall()}
                key_col = "id"

            for row in local_rows:
                if row.get(key_col) in existing_keys:
                    continue
                insert_row = {k: v for k, v in row.items() if k != "id"}
                for k, v in list(insert_row.items()):
                    if isinstance(v, str) and (v.startswith("{") or v.startswith("[")):
                        try:
                            insert_row[k] = json.loads(v)
                        except Exception:
                            pass
                cols = list(insert_row.keys())
                col_sql = ", ".join(f'"{c}"' for c in cols)
                val_sql = ", ".join(f":{c}" for c in cols)
                pg_conn.execute(text(f'INSERT INTO "{tbl}" ({col_sql}) VALUES ({val_sql})'), insert_row)
                pushed += 1
    sq_conn.close()
    return pushed


def mirror_cloud_to_local_vault(cloud_url: str | None = None) -> tuple[bool, str]:
    """Two-way safe sync:
    1. Always reads F:\\AliquotOS_Vault first and pushes any un-synced local F:\\ records to Cloud.
    2. Merges Cloud records into F:\\AliquotOS_Vault without ever shrinking or wiping F:\\ patient count.
    """
    url = (cloud_url or resolve_cloud_db_url()).strip()
    if not url or not url.startswith("postgresql://"):
        return False, "No Cloud DATABASE_URL configured; reading directly from F:\\AliquotOS_Vault."

    local_db_path = _target_local_db()
    if not local_db_path:
        return False, "Neither F:\\ nor E:\\ drive is currently mounted."

    try:
        pg_engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 6})
        pushed_cnt = push_local_f_to_cloud(pg_engine, local_db_path)

        # Count current patients on F:\ before touching anything
        f_patients_before = 0
        if os.path.exists(local_db_path):
            c_chk = sqlite3.connect(f"file:{local_db_path}?mode=ro", uri=True)
            try:
                f_patients_before = int(c_chk.execute("SELECT COUNT(*) FROM clinical_intake_records").fetchone()[0])
            except Exception:
                f_patients_before = 0
            c_chk.close()

        with pg_engine.connect() as conn:
            insp = inspect(conn)
            tables = insp.get_table_names()
            if not tables:
                return True, f"Cloud connected (pushed {pushed_cnt} local records)."

            staging_db = local_db_path + ".sync_tmp"
            if os.path.exists(staging_db):
                os.remove(staging_db)
            if os.path.exists(local_db_path):
                shutil.copy2(local_db_path, staging_db)

            sq_engine = create_engine(f"sqlite:///{staging_db}")
            from database.models import Base
            Base.metadata.create_all(bind=sq_engine)

            total_rows = 0
            with sq_engine.begin() as sq_conn:
                for tbl in tables:
                    rows = conn.execute(text(f'SELECT * FROM "{tbl}"')).mappings().all()
                    if not rows:
                        continue
                    cols = list(rows[0].keys())
                    col_list = ", ".join(f'"{c}"' for c in cols)
                    param_list = ", ".join(f":{c}" for c in cols)
                    cleaned_rows = []
                    for r in rows:
                        row_dict = {}
                        for k, v in dict(r).items():
                            if isinstance(v, (dict, list)):
                                row_dict[k] = json.dumps(v, ensure_ascii=False)
                            else:
                                row_dict[k] = v
                        cleaned_rows.append(row_dict)
                    sq_conn.execute(text(f'INSERT OR REPLACE INTO "{tbl}" ({col_list}) VALUES ({param_list})'), cleaned_rows)
                    total_rows += len(cleaned_rows)
            sq_engine.dispose()

            # Safety Gate: refuse to overwrite F:\ if staging has fewer patients or fails integrity
            chk = sqlite3.connect(staging_db)
            res = chk.execute("PRAGMA integrity_check;").fetchone()
            try:
                f_patients_after = int(chk.execute("SELECT COUNT(*) FROM clinical_intake_records").fetchone()[0])
            except Exception:
                f_patients_after = 0
            chk.close()

            if not res or res[0].lower() != "ok" or f_patients_after < f_patients_before:
                os.remove(staging_db)
                return False, f"SYNC GUARD BLOCKED OVERWRITE: F:\\ has {f_patients_before} patients vs {f_patients_after} in sync."

            os.replace(staging_db, local_db_path)

            # Extract all embedded clinical pictures/PDFs into F:\AliquotOS_Vault\Web_App_Downloads\pictures\
            import base64 as _b64
            dl_root = r"F:\AliquotOS_Vault\Web_App_Downloads" if os.path.exists("F:\\") else r"E:\AliquotOS_Temp_Vault\Web_App_Downloads"
            pic_dir = os.path.join(dl_root, "pictures")
            db_dir = os.path.join(dl_root, "database")
            os.makedirs(pic_dir, exist_ok=True)
            os.makedirs(db_dir, exist_ok=True)
            shutil.copy2(local_db_path, os.path.join(db_dir, "aliquotos_synced_master.db"))

            c_img = sqlite3.connect(f"file:{local_db_path}?mode=ro", uri=True)
            try:
                for (hist_raw,) in c_img.execute("SELECT clinical_history_json FROM clinical_intake_records").fetchall():
                    if not hist_raw:
                        continue
                    hist_obj = json.loads(hist_raw) if isinstance(hist_raw, str) else hist_raw
                    for item in (hist_obj or {}).get("_embedded_attachments", []):
                        fn = os.path.basename(item.get("filename", ""))
                        b64_data = item.get("b64", "")
                        if fn and b64_data:
                            out_p = os.path.join(pic_dir, fn)
                            if not os.path.exists(out_p):
                                with open(out_p, "wb") as _out:
                                    _out.write(_b64.b64decode(b64_data))
            except Exception:
                pass
            finally:
                c_img.close()

            from storage_router.local_vault_engine import local_firewall_backup
            local_firewall_backup(local_db_path)

            stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            return True, f"Safe two-way sync complete ({pushed_cnt} pushed, {f_patients_after} patients verified on F:\\) at {stamp}."
    except Exception as exc:
        return False, f"Offline/Cloud unreachable — preserving F:\\AliquotOS_Vault intact: {exc}"


if __name__ == "__main__":
    ok, msg = mirror_cloud_to_local_vault()
    print(f"[{'OK' if ok else 'INFO'}] {msg}")