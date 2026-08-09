"""
Orchestration helpers — vector memory sits beside JSON + main-model reflection.

Recommended order for every user turn:
  1) JSON state + main-model reflection notes
  2) Vector retrieval (when deeper long-term context helps)
  3) Final prompt assembly (main LLM — personality untouched)

Embeddings never use the main chat model. Store: local LanceDB (data/lancedb).
"""

from __future__ import annotations

import re
import threading
from typing import Any, Callable, Optional

from . import config
from .db import is_reachable, store_path
from .embeddings import embedding_model_available
from .retrieve import format_memory_block, retrieve_relevant
from .store import store_message

# Phrases that usually mean the user is reaching for older context
_LONG_TERM_HINTS = re.compile(
    r"\b("
    r"remember|recall|last time|last week|last month|yesterday|"
    r"you said|we talked|we discussed|you told me|as I (?:said|told|mentioned)|"
    r"earlier|before|previously|a while ago|do you know (?:my|about)|"
    r"what(?:'s| is) my|my name|I (?:told|mentioned|said) you"
    r")\b",
    re.IGNORECASE,
)


def needs_long_term_context(user_text: str, *, force: bool = False) -> bool:
    """
    Heuristic: should we query the vector store for this turn?

    JSON short-term memory + recent Gradio history handle the active window.
    Vector search is for deeper / older recall only (unless ALWAYS_RETRIEVE).
    """
    if force or config.ALWAYS_RETRIEVE:
        return True
    text = (user_text or "").strip()
    if not text:
        return False
    if _LONG_TERM_HINTS.search(text):
        return True
    # Longer personal monologues often benefit from prior context
    if len(text) >= 220:
        return True
    return False


def memory_ready() -> bool:
    """True when feature is enabled and LanceDB + embed model look available."""
    if not config.ENABLED:
        return False
    return is_reachable() and embedding_model_available()


def status_dict() -> dict[str, Any]:
    """Status snapshot for logs and setup scripts."""
    return {
        "enabled": config.ENABLED,
        "backend": "lancedb",
        "lancedb_path": str(store_path()),
        "table": config.table_name(),
        "db_reachable": is_reachable() if config.ENABLED else False,
        "embed_model": config.EMBED_MODEL,
        "embed_ready": embedding_model_available() if config.ENABLED else False,
        "conversation_id": config.DEFAULT_CONVERSATION_ID,
        "always_retrieve": config.ALWAYS_RETRIEVE,
    }


def gather_long_term_context(
    user_text: str,
    *,
    conversation_id: Optional[str] = None,
    limit: Optional[int] = None,
    force: bool = False,
    exclude_ids: Optional[list[str]] = None,
    exclude_texts: Optional[list[str]] = None,
) -> str:
    """
    Vector retrieval → prompt block string (via format_memory_block).

    By default ALWAYS_RETRIEVE is on, so every turn queries the store when
    memory is enabled. Returns "" when disabled, gated-off, or on soft failure.
    Never raises into the chat path.
    """
    if not config.ENABLED:
        print("[Luna memory] RETRIEVE skipped: LUNA_VECTOR_MEMORY disabled")
        return ""
    if not needs_long_term_context(user_text, force=force):
        print("[Luna memory] RETRIEVE skipped: heuristic says not needed")
        return ""
    try:
        if not is_reachable():
            print("[Luna memory] RETRIEVE skipped: LanceDB store not reachable")
            return ""
        cid = conversation_id or config.DEFAULT_CONVERSATION_ID
        chunks = retrieve_relevant(
            cid,
            user_text,
            limit=limit or config.RETRIEVE_LIMIT,
            exclude_ids=exclude_ids,
            exclude_texts=exclude_texts,
        )
        block = format_memory_block(chunks)
        if block:
            print(
                f"[Luna memory] RETRIEVE block ready "
                f"({len(chunks)} chunks, {len(block)} chars)"
            )
        else:
            print("[Luna memory] RETRIEVE block empty (no past hits above threshold)")
        return block
    except Exception as e:
        print(f"[Luna memory] retrieve skipped: {e}")
        return ""


def append_vector_block_to_system(
    messages: list[dict[str, str]],
    vector_block: str,
) -> list[dict[str, str]]:
    """
    Step 3 helper: inject retrieved long-term memory into the system message
    without rewriting personality / safety / JSON memory sections.

    `messages` is the list from Luna's build_messages() — first item is system.
    Returns a shallow-copied list; original is not mutated.
    """
    block = (vector_block or "").strip()
    if not block or not messages:
        return list(messages)
    out = [dict(m) for m in messages]
    if out[0].get("role") == "system":
        out[0]["content"] = (out[0].get("content") or "").rstrip() + "\n\n" + block
    else:
        out.insert(0, {"role": "system", "content": block})
    return out


def store_turn_async(
    user_text: str,
    assistant_text: str,
    *,
    conversation_id: Optional[str] = None,
    user_metadata: Optional[dict[str, Any]] = None,
    assistant_metadata: Optional[dict[str, Any]] = None,
) -> None:
    """
    Background-store both sides of a successful turn.
    Never blocks TTS/chat; failures are logged only.
    """
    if not config.ENABLED:
        return
    cid = conversation_id or config.DEFAULT_CONVERSATION_ID
    u = (user_text or "").strip()
    a = (assistant_text or "").strip()
    if not u and not a:
        return

    def _run() -> None:
        try:
            if not is_reachable():
                return
            if u:
                store_message(
                    cid,
                    "user",
                    u,
                    metadata=user_metadata or {"source": "chat"},
                )
            if a and not a.startswith("I can't reach") and not a.startswith("Sorry —"):
                store_message(
                    cid,
                    "assistant",
                    a,
                    metadata=assistant_metadata or {"source": "chat"},
                )
        except Exception as e:
            print(f"[Luna memory] store_turn failed: {e}")

    threading.Thread(target=_run, name="luna-vector-store", daemon=True).start()


def example_build_final_messages(
    *,
    user_text: str,
    # Callables supplied by app.py so this module never imports Gradio/Ollama chat
    load_user_memory: Callable[[], dict],
    load_self_memory: Callable[[], dict],
    build_messages: Callable[..., list[dict[str, str]]],
    history: list,
    character_mode: str,
    custom_prompt: str = "",
    style_addition: str = "",
    conversation_id: Optional[str] = None,
) -> list[dict[str, str]]:
    """
    Reference orchestration (does not call the main LLM).

        # 1) JSON state + main-model reflection notes (self/user JSON files)
        user_memory = load_user_memory()
        self_memory = load_self_memory()
        messages = build_messages(... user_memory, self_memory ...)

        # 2) Vector retrieval only when deeper context is needed
        vector_block = gather_long_term_context(user_text)

        # 3) Final prompt assembly for the main LLM
        messages = append_vector_block_to_system(messages, vector_block)
        # → ollama_chat(messages, model=MAIN_MODEL, ...)  # unchanged main LLM
    """
    # --- 1) JSON layer first ---
    user_memory = load_user_memory()
    self_memory = load_self_memory()
    messages = build_messages(
        history,
        character_mode=character_mode,
        custom_prompt=custom_prompt,
        user_memory=user_memory,
        self_memory=self_memory,
        style_addition=style_addition,
    )

    # --- 2) Vector memory only if needed ---
    vector_block = gather_long_term_context(
        user_text,
        conversation_id=conversation_id,
    )

    # --- 3) Assemble final messages for main LLM ---
    return append_vector_block_to_system(messages, vector_block)
