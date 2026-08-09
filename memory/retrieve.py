"""
retrieve_relevant(conversation_id, query, limit=8) — nearest past messages (LanceDB).
"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from . import config
from .db import _sql_quote, get_table
from .embeddings import embed_text


def retrieve_relevant(
    conversation_id: str,
    query: str,
    limit: int = 8,
    *,
    max_distance: Optional[float] = None,
    roles: Optional[list[str]] = None,
    exclude_ids: Optional[Sequence[str]] = None,
    exclude_texts: Optional[Sequence[str]] = None,
) -> list[str]:
    """
    Return the most relevant past messages as text chunks for prompt injection.

    Each chunk is a short labeled line, e.g.:
      [user · 2026-08-01] I work night shifts...

    Ordered by relevance (best first), not time.

    Args:
        conversation_id: Thread to search within
        query: Current user message (or a synthetic search string)
        limit: Max chunks (default 8)
        max_distance: Cosine distance cutoff (default from config)
        roles: Optional role filter, e.g. ["user", "assistant"]
        exclude_ids: UUIDs to skip (e.g. the user message just stored this turn)
        exclude_texts: Exact content strings to skip (normalized strip/lower)
    """
    cid = (conversation_id or config.DEFAULT_CONVERSATION_ID).strip()
    q = (query or "").strip()
    if not q:
        print("[Luna memory] RETRIEVE skipped: empty query")
        return []

    lim = max(1, min(int(limit or config.RETRIEVE_LIMIT), 32))
    # Fetch a few extras so exclude filters still leave enough hits
    fetch_n = lim + 4
    dist_cap = (
        float(max_distance)
        if max_distance is not None
        else float(config.MAX_DISTANCE)
    )

    print(
        f"[Luna memory] RETRIEVE start conv={cid!r} limit={lim} "
        f"max_distance={dist_cap} query={q[:80]!r}{'…' if len(q) > 80 else ''}"
    )

    vec = embed_text(q)
    vec_f = [float(x) for x in vec]

    clean_roles: list[str] = []
    if roles:
        clean_roles = [r.strip().lower() for r in roles if r and r.strip()]

    skip_ids: set[str] = set()
    if exclude_ids:
        for x in exclude_ids:
            if x:
                skip_ids.add(str(x).strip().lower())

    skip_texts: set[str] = set()
    if exclude_texts:
        for t in exclude_texts:
            s = (t or "").strip().lower()
            if s:
                skip_texts.add(s)
    # Always drop an exact echo of the current query (just-stored user turn)
    skip_texts.add(q.lower())

    # Build where clause (conversation always filtered; optional roles)
    where_parts = [f"conversation_id = '{_sql_quote(cid)}'"]
    if clean_roles:
        role_list = ", ".join(f"'{_sql_quote(r)}'" for r in clean_roles)
        where_parts.append(f"role IN ({role_list})")
    where_sql = " AND ".join(where_parts)

    tbl = get_table()
    try:
        total = int(tbl.count_rows())
    except Exception:
        total = -1
    if total == 0:
        print("[Luna memory] RETRIEVE done hits=0 (empty store)")
        return []

    try:
        q_builder = (
            tbl.search(vec_f)
            .metric("cosine")
            .where(where_sql)
            .limit(fetch_n)
        )
        rows: list[dict[str, Any]] = q_builder.to_list()
    except Exception as e:
        # Older empty-table edge cases: search with zero rows
        print(f"[Luna memory] RETRIEVE search failed: {e}")
        return []

    chunks: list[str] = []
    for row in rows:
        dist = row.get("_distance")
        try:
            dist_f = float(dist) if dist is not None else 999.0
        except (TypeError, ValueError):
            dist_f = 999.0
        if dist_f > dist_cap:
            continue

        rid_s = str(row.get("id") or "").strip()
        if rid_s and rid_s.lower() in skip_ids:
            continue

        role = (row.get("role") or "?").strip()
        content = (row.get("content") or "").strip()
        if not content:
            continue
        if content.lower() in skip_texts:
            continue

        ts = (row.get("created_at") or "").strip()
        stamp = ""
        if ts:
            # ISO "2026-08-01T12:00:00+00:00" → date only
            stamp = ts[:10] if len(ts) >= 10 else ts

        if len(content) > 480:
            content = content[:477].rstrip() + "…"
        label = f"{role} · {stamp}" if stamp else role
        dist_s = f"{dist_f:.3f}"
        chunks.append(f"[{label}] {content}")
        print(f"[Luna memory]   hit dist={dist_s} {label}: {content[:70]!r}")
        if len(chunks) >= lim:
            break

    print(f"[Luna memory] RETRIEVE done hits={len(chunks)} (raw_rows={len(rows)})")
    return chunks


def format_memory_block(chunks: list[str]) -> str:
    """Turn retrieved chunks into a system-prompt section (empty if none)."""
    if not chunks:
        return ""
    lines = [
        "## Long-term conversation memory (retrieved from past chats — REAL, not invented)",
        "These are actual prior messages from this conversation history.",
        "Treat them as ground truth about what was said. Use them when relevant.",
        "Do not invent alternate facts that contradict these. Do not dump the whole list.",
        "Do not mention a database, vector store, or that you are reading memory blocks.",
        "",
    ]
    for c in chunks:
        lines.append(f"- {c}")
    return "\n".join(lines)
