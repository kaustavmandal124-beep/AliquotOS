import os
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


def mirror_cloud_to_local_vault(cloud_url: str | None = None) -> tuple[bool, str]:
    """Pulls all tables & rows from Cloud PostgreSQL into F:\\AliquotOS_Vault\\aliquotos_master.db (and E:\\)."""
    url = (cloud_url or resolve_cloud_db_url()).strip()
    if not url or not url.startswith("postgresql://"):
        return False, "No Cloud DATABASE_URL configured; running in local vault mode."

    local_db_path = _target_local_db()
    if not local_db_path:
        return False, "Neither F:\\ nor E:\\ drive is currently mounted."

    try:
        pg_engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 6})
        with pg_engine.connect() as conn:
            insp = inspect(conn)
            tables = insp.get_table_names()
            if not tables:
                return True, "Cloud database connected (0 tables initialized yet)."

            # Build fresh staging SQLite file on same drive, then atomically replace master
            staging_db = local_db_path + ".sync_tmp"
            if os.path.exists(staging_db):
                os.remove(staging_db)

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
                    import json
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

            # Verify SQLite integrity before replacing F:\ master
            chk = sqlite3.connect(staging_db)
            res = chk.execute("PRAGMA integrity_check;").fetchone()
            chk.close()
            if not res or res[0].lower() != "ok":
                os.remove(staging_db)
                return False, "Staging SQLite integrity check failed; preserved existing F:\\ vault."

            os.replace(staging_db, local_db_path)

            from storage_router.local_vault_engine import local_firewall_backup
            local_firewall_backup(local_db_path)

            stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            return True, f"Synced {total_rows} records across {len(tables)} tables from Cloud Hub to {local_db_path} at {stamp}."
    except Exception as exc:
        return False, f"Cloud sync skipped (offline or unreachable): {exc}"


if __name__ == "__main__":
    ok, msg = mirror_cloud_to_local_vault()
    print(f"[{'OK' if ok else 'INFO'}] {msg}")