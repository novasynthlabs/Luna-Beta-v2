"""
Configuration for Luna's modular vector memory layer (LanceDB).

All settings are env-overridable so personality/logic work can ignore this
module entirely. Defaults keep the store on local disk under data/lancedb.
"""

from __future__ import annotations

import os
from pathlib import Path

# Package directory and project root
PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent

# ---------------------------------------------------------------------------
# Feature switch — ON by default; soft-fails if store/embedder are down
# ---------------------------------------------------------------------------
# Set LUNA_VECTOR_MEMORY=0 to disable store + retrieve hooks entirely.
ENABLED = os.environ.get("LUNA_VECTOR_MEMORY", "1").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# ---------------------------------------------------------------------------
# LanceDB (local on-disk; no Docker / Postgres)
# ---------------------------------------------------------------------------
# Default: <project>/data/lancedb  (already gitignored via data/*)
# Resolved at call time so tests can set LUNA_LANCEDB_PATH after import
# (python -m memory.* imports this package before main() runs).
_DEFAULT_LANCEDB_PATH = PROJECT_ROOT / "data" / "lancedb"


def lancedb_path() -> Path:
    """Absolute path to the LanceDB data directory (env-overridable)."""
    raw = os.environ.get("LUNA_LANCEDB_PATH", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return _DEFAULT_LANCEDB_PATH.resolve()


# Static default snapshot for simple attribute access; runtime code should call
# lancedb_path() / table_name() so env overrides (tests, launchers) apply.
LANCEDB_PATH = _DEFAULT_LANCEDB_PATH


def table_name() -> str:
    return os.environ.get("LUNA_LANCEDB_TABLE", "memory_messages").strip() or "memory_messages"


TABLE_NAME = "memory_messages"

# Optional legacy Postgres URL — only used by migrate_pg_to_lancedb.py
LEGACY_DATABASE_URL = os.environ.get(
    "LUNA_MEMORY_DATABASE_URL",
    "postgresql://luna:luna@127.0.0.1:5432/luna_memory",
)

# ---------------------------------------------------------------------------
# Embeddings — Ollama nomic-embed-text (768-d, local, solid open-source)
# Main chat model is never used for embeddings.
# ---------------------------------------------------------------------------
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
EMBED_MODEL = os.environ.get("LUNA_EMBED_MODEL", "nomic-embed-text")
EMBED_DIM = int(os.environ.get("LUNA_EMBED_DIM", "768"))

# ---------------------------------------------------------------------------
# Conversation / retrieval defaults
# ---------------------------------------------------------------------------
DEFAULT_CONVERSATION_ID = os.environ.get("LUNA_CONVERSATION_ID", "luna-default")
RETRIEVE_LIMIT = int(os.environ.get("LUNA_MEMORY_RETRIEVE_LIMIT", "8"))
# Max cosine distance (0 = identical, 2 = opposite). Higher = looser match.
# With nomic + cosine ops, ~0.55–0.85 is a reasonable “related” band for chat.
MAX_DISTANCE = float(os.environ.get("LUNA_MEMORY_MAX_DISTANCE", "0.85"))

# When True (default), always run vector retrieval every turn (if ENABLED + store up).
# When False, only retrieve when needs_long_term_context() says so.
ALWAYS_RETRIEVE = os.environ.get("LUNA_MEMORY_ALWAYS_RETRIEVE", "1").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
