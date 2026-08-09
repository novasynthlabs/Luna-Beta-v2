# Luna — modular vector memory (LanceDB)

Long-term **searchable** conversational memory using **local LanceDB** (on-disk).

This layer sits **beside** the existing systems:

| Layer | Role | Still owns |
|--------|------|------------|
| JSON files (`luna_user_memory.json`, `luna_self_memory.json`) | Facts + self-growth notes | Personality logic, control state |
| Main-model reflection (`app.py`) | After turns → light JSON updates | Never talks to the user |
| **This package (`memory/`)** | Embed + store turns; retrieve older context when needed | Scalable recall only |
| Main chat LLM | Final reply | **Untouched** |

## Why LanceDB (not Postgres/pgvector)

- **Zero Docker** — pure local files under `data/lancedb`
- **Simple ops** for a single-user companion
- **Trustworthy full wipe** — delete the directory (`shutil.rmtree`) and recreate empty; no orphan Docker volumes or vacuum leftovers
- Same public API (`store_message` / `retrieve_relevant` / `wipe_messages`) so `app.py` barely changes

## Recommended turn order

```
1. JSON state + main-model reflection notes   (always first — existing Luna)
2. Vector retrieval                           (only if deeper long-term context is needed)
3. Final prompt assembly                      (main LLM — personality unchanged)
```

See `orchestrate.py` → `example_build_final_messages()` for a runnable reference.

## Embedding model

**`nomic-embed-text`** via Ollama (768-d).

```bat
ollama pull nomic-embed-text
```

## Quick start (Windows)

```bat
setup_memory.bat
START_MEMORY.bat
START_LUNA.bat
```

`START_MEMORY.bat` no longer starts Docker — it installs deps if needed, pulls the embed model, and ensures the LanceDB table exists.

Without `LUNA_VECTOR_MEMORY=1`, Luna runs with vector hooks disabled (JSON + main-model reflection still run).

## Core API

```python
from memory import store_message, retrieve_relevant, wipe_messages

store_message("luna-default", "user", "I work night shifts at a hospital.")
store_message("luna-default", "assistant", "Night shifts are hard — I'm glad you told me.")

chunks = retrieve_relevant("luna-default", "what do I do for work?", limit=8)

# Full wipe — file-level delete of data/lancedb + recreate empty
wipe_messages(None)
```

## Table shape (LanceDB)

| Column | Type |
|--------|------|
| id | string (UUID) |
| conversation_id | string |
| role | string (`user` / `assistant` / `system`) |
| content | string |
| vector | fixed-size list float32[768] |
| created_at | ISO string |
| metadata_json | string (JSON) |

## Environment variables

| Variable | Default | Meaning |
|----------|---------|---------|
| `LUNA_VECTOR_MEMORY` | `1` | `1` enables hooks in `app.py` |
| `LUNA_LANCEDB_PATH` | `<project>/data/lancedb` | On-disk LanceDB directory |
| `LUNA_LANCEDB_TABLE` | `memory_messages` | Table name |
| `LUNA_EMBED_MODEL` | `nomic-embed-text` | Ollama embedding model |
| `LUNA_EMBED_DIM` | `768` | Must match model |
| `LUNA_CONVERSATION_ID` | `luna-default` | Default thread id |
| `LUNA_MEMORY_RETRIEVE_LIMIT` | `8` | Max chunks per query |
| `LUNA_MEMORY_MAX_DISTANCE` | `0.85` | Cosine distance cutoff |
| `LUNA_MEMORY_ALWAYS_RETRIEVE` | `1` | `1` = search every turn |
| `LUNA_MEMORY_DATABASE_URL` | (legacy) | **Only** for `migrate_pg_to_lancedb` |

## Wipe semantics

`wipe_messages(None)`:

1. Counts rows (best-effort)
2. Closes LanceDB handles
3. **`shutil.rmtree` on `LUNA_LANCEDB_PATH`**
4. Recreates a fresh empty table

Conversation-scoped `wipe_messages("some-id")` deletes matching rows via the LanceDB API only.

## Migrate from old Postgres

If you still have the old `luna-memory-db` container with data:

```bat
START_MEMORY.bat
REM (only if you still have the old docker-compose — optional)
.venv\Scripts\python.exe -m pip install "psycopg[binary]>=3.2.0"
.venv\Scripts\python.exe -m memory.migrate_pg_to_lancedb --fresh
```

If you do not have old data, skip migration and start clean.

## Optional setup check

```bat
set LUNA_VECTOR_MEMORY=1
.venv\Scripts\python.exe -m memory.smoke_test
```

## Design rules

1. **Never break chat** if the store or embed model is down — soft-skip.
2. **JSON + main-model reflection always run first** — vector is additive.
3. **Do not put personality rules in the vector DB** — keep those in `app.py` / JSON.
4. **Store after a successful reply** so TTS is never blocked (assistant row).
5. **Clear chat** only empties the live conversation window.
6. **Wipe all memory** (UI button) clears JSON user/self files **and** file-level LanceDB wipe.
