"""
LanceDB connection helpers + schema bootstrap for vector memory.

Local on-disk store under data/lancedb (no Docker / Postgres).
Graceful: if the store cannot open, callers should treat memory as
unavailable rather than crashing the chat loop.
"""

from __future__ import annotations

import gc
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Optional

from . import config

_lock = threading.Lock()
_db: Any = None
_table: Any = None
_schema_ready = False
_lancedb = None
_pa = None
_import_error: Optional[str] = None


def _load_lancedb():
    """Lazy-import lancedb + pyarrow."""
    global _lancedb, _pa, _import_error
    if _lancedb is not None and _pa is not None:
        return _lancedb, _pa
    if _import_error is not None:
        return None, None
    try:
        import lancedb
        import pyarrow as pa

        _lancedb = lancedb
        _pa = pa
        return _lancedb, _pa
    except ImportError as e:
        _import_error = (
            f"lancedb/pyarrow not installed ({e}). "
            "Run: .venv\\Scripts\\python.exe -m pip install -r requirements.txt"
        )
        return None, None


def store_path() -> Path:
    """Absolute path to the LanceDB data directory."""
    return config.lancedb_path()


def table_name() -> str:
    return config.table_name()


def arrow_schema():
    """PyArrow schema for memory_messages."""
    _, pa = _load_lancedb()
    if pa is None:
        raise RuntimeError(_import_error or "pyarrow unavailable")
    dim = int(config.EMBED_DIM)
    return pa.schema(
        [
            pa.field("id", pa.string()),
            pa.field("conversation_id", pa.string()),
            pa.field("role", pa.string()),
            pa.field("content", pa.string()),
            # Fixed-size list — required for vector search
            pa.field("vector", pa.list_(pa.float32(), dim)),
            pa.field("created_at", pa.string()),
            pa.field("metadata_json", pa.string()),
        ]
    )


def reset_connection() -> None:
    """Drop in-process handles so the data directory can be deleted on Windows."""
    global _db, _table, _schema_ready
    with _lock:
        _table = None
        _db = None
        _schema_ready = False
    gc.collect()


def _connect_db():
    ldb, _ = _load_lancedb()
    if ldb is None:
        raise RuntimeError(_import_error or "lancedb unavailable")
    path = store_path()
    path.mkdir(parents=True, exist_ok=True)
    return ldb.connect(str(path))


def _table_names(db) -> list[str]:
    """Best-effort list of table names across LanceDB versions."""
    try:
        names = db.table_names()
        if isinstance(names, list):
            return [str(n) for n in names]
    except Exception:
        pass
    try:
        resp = db.list_tables()
        tables = getattr(resp, "tables", None)
        if tables is not None:
            return [str(n) for n in tables]
    except Exception:
        pass
    return []


def ensure_schema() -> None:
    """Create empty table if missing (thread-safe, idempotent)."""
    global _schema_ready, _db, _table
    if _schema_ready and _table is not None:
        return
    with _lock:
        if _schema_ready and _table is not None:
            return
        db = _connect_db()
        name = table_name()
        names = _table_names(db)
        if name in names:
            tbl = db.open_table(name)
        else:
            # Empty table from schema only
            tbl = db.create_table(name, schema=arrow_schema())
        _db = db
        _table = tbl
        _schema_ready = True


def get_table():
    """
    Return the open LanceDB table, creating schema/directory as needed.
    """
    ensure_schema()
    if _table is None:
        raise RuntimeError("LanceDB table not available after ensure_schema()")
    return _table


def is_reachable(timeout_sec: float = 2.0) -> bool:
    """
    Cheap readiness check: lancedb importable + store path writable/openable.
    timeout_sec kept for call-site compatibility (unused for local files).
    """
    _ = timeout_sec
    ldb, pa = _load_lancedb()
    if ldb is None or pa is None:
        return False
    try:
        ensure_schema()
        # Touch the table so a corrupt dir fails here
        get_table().count_rows()
        return True
    except Exception:
        return False


def count_messages(conversation_id: Optional[str] = None) -> int:
    """Row count (optionally filtered by conversation)."""
    try:
        tbl = get_table()
        if conversation_id is None:
            return int(tbl.count_rows())
        cid = _sql_quote(conversation_id.strip() or config.DEFAULT_CONVERSATION_ID)
        return int(tbl.count_rows(filter=f"conversation_id = '{cid}'"))
    except Exception:
        return 0


def _sql_quote(value: str) -> str:
    """Escape a string for LanceDB SQL-like where clauses."""
    return (value or "").replace("\\", "\\\\").replace("'", "''")


def wipe_store_files() -> dict[str, Any]:
    """
    File-level full wipe of the LanceDB directory.

    1) Count rows (best-effort)
    2) Close connections
    3) Delete the entire data directory (shutil.rmtree)
    4) Recreate a fresh empty store

    Returns a result dict: {deleted, path, recreated, error?}
    """
    path = store_path()
    result: dict[str, Any] = {
        "deleted": 0,
        "path": str(path),
        "recreated": False,
        "error": "",
    }
    try:
        result["deleted"] = count_messages(None)
    except Exception:
        result["deleted"] = 0

    # Release handles so Windows can remove open files
    reset_connection()
    time.sleep(0.05)

    try:
        if path.exists():
            # Retry a few times for transient file locks
            last_err: Optional[Exception] = None
            for attempt in range(5):
                try:
                    shutil.rmtree(path)
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    reset_connection()
                    time.sleep(0.15 * (attempt + 1))
            if last_err is not None and path.exists():
                result["error"] = f"rmtree failed: {last_err}"
                print(f"[Luna memory] WIPE file-level failed: {last_err}")
                return result
        # Ensure gone
        if path.exists():
            result["error"] = f"path still exists after rmtree: {path}"
            return result

        # Fresh empty store
        ensure_schema()
        result["recreated"] = True
        print(
            f"[Luna memory] WIPE file-level OK path={path} "
            f"prior_rows={result['deleted']} recreated=True"
        )
        return result
    except Exception as e:
        result["error"] = str(e)
        print(f"[Luna memory] WIPE file-level failed: {e}")
        # Best effort: still try to recreate so store_message works again
        try:
            reset_connection()
            ensure_schema()
            result["recreated"] = True
        except Exception as e2:
            result["error"] = f"{result['error']}; recreate also failed: {e2}"
        return result
