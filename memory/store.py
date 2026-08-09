"""
store_message(conversation_id, role, content) — embed + insert into LanceDB.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from . import config
from .db import (
    _sql_quote,
    count_messages,
    get_table,
    wipe_store_files,
)
from .embeddings import embed_text


def store_message(
    conversation_id: str,
    role: str,
    content: str,
    *,
    metadata: Optional[dict[str, Any]] = None,
    embedding: Optional[list[float]] = None,
) -> Optional[str]:
    """
    Embed `content` and store a row in the LanceDB memory table.

    Args:
        conversation_id: Logical thread id (e.g. "luna-default").
        role: "user" | "assistant" | "system"
        content: Message text
        metadata: Optional JSON-serializable dict (source, emotion, etc.)
        embedding: Optional precomputed vector (skips Ollama if provided)

    Returns:
        UUID string of the new row, or None if content empty / skipped.

    Raises:
        ValueError for invalid role
        RuntimeError / EmbeddingError if store or embedder fails
    """
    cid = (conversation_id or config.DEFAULT_CONVERSATION_ID).strip()
    r = (role or "").strip().lower()
    text = (content or "").strip()

    if r not in ("user", "assistant", "system"):
        raise ValueError(f"role must be user|assistant|system, got {role!r}")
    if not text:
        return None
    # Skip UI placeholders
    if text in ("Luna is typing…", "…"):
        return None

    vec = embedding if embedding is not None else embed_text(text)
    if len(vec) != config.EMBED_DIM:
        raise RuntimeError(
            f"Embedding dim {len(vec)} != expected {config.EMBED_DIM}"
        )
    # LanceDB fixed-size list wants float32-compatible values
    vec_f = [float(x) for x in vec]

    rid = str(uuid.uuid4())
    meta = metadata or {}
    try:
        meta_json = json.dumps(meta, ensure_ascii=False, default=str)
    except Exception:
        meta_json = "{}"
    created = datetime.now(timezone.utc).isoformat()

    row = {
        "id": rid,
        "conversation_id": cid,
        "role": r,
        "content": text,
        "vector": vec_f,
        "created_at": created,
        "metadata_json": meta_json,
    }

    tbl = get_table()
    tbl.add([row])

    preview = text if len(text) <= 80 else text[:77] + "…"
    print(f"[Luna memory] STORE role={r} id={rid} conv={cid!r} text={preview!r}")
    return rid


def wipe_messages(conversation_id: Optional[str] = None) -> int:
    """
    Delete vector-store rows.

    - conversation_id is None → **file-level full wipe** of the LanceDB directory
      (rmtree + recreate empty). Leaves no recoverable on-disk table files.
    - conversation_id set → delete only that conversation's rows via LanceDB API.

    Returns:
        Number of rows removed (best-effort count before delete).
    """
    if conversation_id is None:
        prior = count_messages(None)
        result = wipe_store_files()
        n = int(result.get("deleted") or prior or 0)
        if result.get("error"):
            print(f"[Luna memory] WIPE full had error: {result['error']}")
        else:
            print(f"[Luna memory] WIPE deleted={n} scope='all' (file-level)")
        return n

    cid_raw = conversation_id.strip() or config.DEFAULT_CONVERSATION_ID
    cid = _sql_quote(cid_raw)
    try:
        prior = count_messages(cid_raw)
        tbl = get_table()
        tbl.delete(f"conversation_id = '{cid}'")
        print(f"[Luna memory] WIPE deleted={prior} scope={cid_raw!r}")
        return prior
    except Exception as e:
        print(f"[Luna memory] WIPE conversation failed: {e}")
        raise
