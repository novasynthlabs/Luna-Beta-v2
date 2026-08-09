"""
Quick smoke test for the LanceDB vector memory stack.

  .venv\\Scripts\\python.exe -m memory.smoke_test

Requires: Ollama + nomic-embed-text (LanceDB is local on disk — no Docker).
"""

from __future__ import annotations

import sys
import uuid


def main() -> int:
    from memory import (
        retrieve_relevant,
        status_dict,
        store_message,
        wipe_messages,
    )
    from memory.db import ensure_schema, is_reachable, store_path
    from memory.embeddings import embedding_model_available, embed_text

    print("=== Luna vector memory smoke test (LanceDB) ===")
    print("status:", status_dict())
    print("path:", store_path())

    if not is_reachable():
        try:
            ensure_schema()
        except Exception as e:
            print(f"FAIL: LanceDB not reachable: {e}")
            return 1
    if not is_reachable():
        print("FAIL: LanceDB not reachable after ensure_schema.")
        return 1
    print("OK: LanceDB reachable")

    if not embedding_model_available():
        print("FAIL: embed model missing. Run: ollama pull nomic-embed-text")
        return 1
    print("OK: embed model available")

    try:
        ensure_schema()
        print("OK: schema ready")
    except Exception as e:
        print(f"FAIL: schema: {e}")
        return 1

    try:
        v = embed_text("hello luna memory")
        print(f"OK: embedding dim={len(v)}")
    except Exception as e:
        print(f"FAIL: embed: {e}")
        return 1

    cid = f"smoke-{uuid.uuid4().hex[:10]}"
    try:
        id1 = store_message(cid, "user", "I have a cat named Mochi who loves tuna.")
        id2 = store_message(
            cid,
            "assistant",
            "Mochi sounds adorable — tuna is a classic favorite.",
        )
        print(f"OK: stored ids={id1}, {id2}")
    except Exception as e:
        print(f"FAIL: store: {e}")
        return 1

    try:
        chunks = retrieve_relevant(cid, "What is my cat's name?", limit=4)
        print("OK: retrieve →")
        for c in chunks:
            print("  ", c)
        if not any("Mochi" in c for c in chunks):
            print("WARN: expected Mochi in results (distance threshold?)")
    except Exception as e:
        print(f"FAIL: retrieve: {e}")
        return 1

    # Conversation-scoped wipe (leave other data intact)
    try:
        n = wipe_messages(cid)
        print(f"OK: conversation wipe deleted={n}")
        chunks2 = retrieve_relevant(cid, "What is my cat's name?", limit=4)
        if any("Mochi" in c for c in chunks2):
            print("FAIL: Mochi still present after conversation wipe")
            return 1
        print("OK: conversation wipe clean")
    except Exception as e:
        print(f"FAIL: conversation wipe: {e}")
        return 1

    print("=== all checks passed ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
