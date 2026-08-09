"""
Luna modular long-term vector memory
====================================

Sits *beside* the existing JSON control layer and main-model reflection.
Does not replace them. Does not touch the main chat LLM.

Backend: local LanceDB (data/lancedb) — no Docker / Postgres.

Public API
----------
  store_message(conversation_id, role, content) -> optional UUID
  retrieve_relevant(conversation_id, query, limit=8) -> list[str]
  gather_long_term_context(user_text) -> prompt block str
  store_turn_async(user, assistant)
  memory_ready() / status_dict()
  needs_long_term_context(user_text)
  wipe_messages(conversation_id=None)  # full wipe = file-level rmtree

Enabled by default (LUNA_VECTOR_MEMORY=1). Set to 0 to disable.
Embeddings:   ollama pull nomic-embed-text

See memory/README.md for full setup.
"""

from .config import DEFAULT_CONVERSATION_ID, ENABLED, EMBED_MODEL
from .orchestrate import (
    append_vector_block_to_system,
    gather_long_term_context,
    memory_ready,
    needs_long_term_context,
    status_dict,
    store_turn_async,
)
from .retrieve import format_memory_block, retrieve_relevant
from .store import store_message, wipe_messages

__all__ = [
    "ENABLED",
    "DEFAULT_CONVERSATION_ID",
    "EMBED_MODEL",
    "store_message",
    "wipe_messages",
    "retrieve_relevant",
    "format_memory_block",
    "gather_long_term_context",
    "append_vector_block_to_system",
    "store_turn_async",
    "memory_ready",
    "needs_long_term_context",
    "status_dict",
]
