"""
Local embeddings via Ollama — never uses Luna's main chat model.

Recommended model: nomic-embed-text (768 dimensions)
  ollama pull nomic-embed-text

Why this model:
  - Open-source, strong retrieval quality for chat-sized text
  - Small enough for consumer GPUs/CPUs
  - Already fits the project's local Ollama stack (no torch/sentence-transformers required)
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Optional

from . import config


class EmbeddingError(RuntimeError):
    """Raised when the embedder cannot produce a vector."""


def embed_text(text: str, *, model: Optional[str] = None) -> list[float]:
    """
    Embed a single string with the configured Ollama embedding model.

    Returns a list of floats of length config.EMBED_DIM (default 768).
    """
    content = (text or "").strip()
    if not content:
        raise EmbeddingError("Cannot embed empty text")

    use_model = (model or config.EMBED_MODEL).strip() or config.EMBED_MODEL
    payload = {"model": use_model, "prompt": content}
    req = urllib.request.Request(
        f"{config.OLLAMA_URL}/api/embeddings",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        raise EmbeddingError(
            f"Ollama embed HTTP {e.code} for model '{use_model}': {body[:200]}"
        ) from e
    except urllib.error.URLError as e:
        raise EmbeddingError(
            f"Cannot reach Ollama at {config.OLLAMA_URL} for embeddings: {e}"
        ) from e
    except Exception as e:
        raise EmbeddingError(f"Embedding failed: {e}") from e

    vector = data.get("embedding")
    if not isinstance(vector, list) or not vector:
        raise EmbeddingError(f"Ollama returned no embedding for model '{use_model}'")

    if len(vector) != config.EMBED_DIM:
        # Soft warn via exception message if dim drifts (schema expects 768)
        raise EmbeddingError(
            f"Expected {config.EMBED_DIM}-d embedding, got {len(vector)}. "
            f"Set LUNA_EMBED_DIM or use a matching model (nomic-embed-text → 768)."
        )

    return [float(x) for x in vector]


def embedding_model_available() -> bool:
    """True if Ollama is up and the embed model is listed locally."""
    try:
        req = urllib.request.Request(
            f"{config.OLLAMA_URL}/api/tags",
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        names = {
            (m.get("name") or "").split(":")[0]
            for m in (data.get("models") or [])
            if isinstance(m, dict)
        }
        # tags may be "nomic-embed-text" or "nomic-embed-text:latest"
        target = config.EMBED_MODEL.split(":")[0]
        full_names = {(m.get("name") or "") for m in (data.get("models") or [])}
        return target in names or config.EMBED_MODEL in full_names or any(
            n.startswith(target) for n in full_names
        )
    except Exception:
        return False
