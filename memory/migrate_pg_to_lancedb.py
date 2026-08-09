"""
One-shot migration: Postgres/pgvector memory_messages → local LanceDB.

Usage (with old Postgres still running, if you have leftover data):

  set LUNA_MEMORY_DATABASE_URL=postgresql://luna:luna@127.0.0.1:5432/luna_memory
  .venv\\Scripts\\python.exe -m memory.migrate_pg_to_lancedb

  # optional: wipe LanceDB first, then copy
  .venv\\Scripts\\python.exe -m memory.migrate_pg_to_lancedb --fresh

  # dry run (count only)
  .venv\\Scripts\\python.exe -m memory.migrate_pg_to_lancedb --dry-run

Does not modify Postgres. Safe to re-run (new UUIDs are generated unless
--keep-ids is set). Embeddings are copied as-is (no re-embed).
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timezone
from typing import Any, Optional


def _parse_vector(value: Any) -> Optional[list[float]]:
    """Accept pgvector string, list, or memoryview-like."""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return [float(x) for x in value]
    if isinstance(value, memoryview):
        # unlikely for vector type
        return None
    s = str(value).strip()
    if not s:
        return None
    # pgvector text form: [0.1,0.2,...]
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    if not s:
        return None
    try:
        return [float(x.strip()) for x in s.split(",") if x.strip()]
    except ValueError:
        return None


def _fetch_pg_rows(database_url: str) -> list[dict[str, Any]]:
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as e:
        raise SystemExit(
            "psycopg is required only for migration. Install temporarily:\n"
            "  .venv\\Scripts\\python.exe -m pip install \"psycopg[binary]>=3.2.0\"\n"
            f"({e})"
        ) from e

    sql = """
        SELECT
            id::text AS id,
            conversation_id,
            role,
            content,
            embedding::text AS embedding,
            created_at,
            COALESCE(metadata::text, '{}') AS metadata
        FROM memory_messages
        ORDER BY created_at ASC NULLS LAST
    """
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            return list(cur.fetchall() or [])


def main(argv: Optional[list[str]] = None) -> int:
    from memory import config
    from memory.db import ensure_schema, get_table, is_reachable, store_path, wipe_store_files
    from memory.store import store_message

    parser = argparse.ArgumentParser(description="Migrate Postgres memory → LanceDB")
    parser.add_argument(
        "--database-url",
        default=config.LEGACY_DATABASE_URL,
        help="Postgres URL (default: LUNA_MEMORY_DATABASE_URL or local luna_memory)",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="File-level wipe LanceDB before inserting migrated rows",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Read Postgres only; do not write LanceDB",
    )
    parser.add_argument(
        "--keep-ids",
        action="store_true",
        help="Preserve original UUID strings from Postgres",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Max rows to migrate (0 = all)",
    )
    args = parser.parse_args(argv)

    print("=== Luna memory migration: Postgres → LanceDB ===")
    print(f"source: {args.database_url.split('@')[-1]}")
    print(f"target: {store_path()}")

    try:
        rows = _fetch_pg_rows(args.database_url)
    except SystemExit:
        raise
    except Exception as e:
        print(f"FAIL: cannot read Postgres: {e}")
        print("If you no longer have the old DB, skip migration — start fresh with LanceDB.")
        return 1

    if args.limit and args.limit > 0:
        rows = rows[: args.limit]

    print(f"rows found: {len(rows)}")
    if args.dry_run:
        for i, r in enumerate(rows[:5]):
            print(f"  sample[{i}] role={r.get('role')} content={(r.get('content') or '')[:60]!r}")
        if len(rows) > 5:
            print(f"  … {len(rows) - 5} more")
        print("dry-run complete (no writes)")
        return 0

    if not is_reachable():
        try:
            ensure_schema()
        except Exception as e:
            print(f"FAIL: LanceDB not ready: {e}")
            return 1

    if args.fresh:
        print("wiping LanceDB (file-level)…")
        wipe_store_files()

    ensure_schema()
    tbl = get_table()
    migrated = 0
    skipped = 0
    errors = 0

    for r in rows:
        role = (r.get("role") or "").strip().lower()
        content = (r.get("content") or "").strip()
        cid = (r.get("conversation_id") or config.DEFAULT_CONVERSATION_ID).strip()
        if role not in ("user", "assistant", "system") or not content:
            skipped += 1
            continue

        vec = _parse_vector(r.get("embedding"))
        if not vec or len(vec) != config.EMBED_DIM:
            # Fall back to re-embed if vector missing/wrong dim
            try:
                mid = store_message(
                    cid,
                    role,
                    content,
                    metadata=_meta_from_row(r),
                )
                if mid:
                    migrated += 1
                else:
                    skipped += 1
            except Exception as e:
                errors += 1
                print(f"  re-embed fail: {e}")
            continue

        rid = (r.get("id") or "").strip() if args.keep_ids else str(uuid.uuid4())
        if not rid:
            rid = str(uuid.uuid4())

        created = r.get("created_at")
        if created is not None and hasattr(created, "isoformat"):
            created_s = created.isoformat()
        elif created:
            created_s = str(created)
        else:
            created_s = datetime.now(timezone.utc).isoformat()

        meta = _meta_from_row(r)
        try:
            meta_json = json.dumps(meta, ensure_ascii=False, default=str)
        except Exception:
            meta_json = "{}"

        try:
            tbl.add(
                [
                    {
                        "id": rid,
                        "conversation_id": cid,
                        "role": role,
                        "content": content,
                        "vector": [float(x) for x in vec],
                        "created_at": created_s,
                        "metadata_json": meta_json,
                    }
                ]
            )
            migrated += 1
        except Exception as e:
            errors += 1
            print(f"  insert fail id={rid}: {e}")

    print(f"migrated={migrated} skipped={skipped} errors={errors}")
    print(f"LanceDB path: {store_path()}")
    print("=== migration complete ===")
    return 0 if errors == 0 else 2


def _meta_from_row(r: dict[str, Any]) -> dict[str, Any]:
    raw = r.get("metadata")
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"source": "pg_migration"}


if __name__ == "__main__":
    sys.exit(main())
