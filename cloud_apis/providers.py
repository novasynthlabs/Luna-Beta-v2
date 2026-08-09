"""
Cloud chat clients for Grok (xAI), Claude (Anthropic), and ChatGPT (OpenAI).

Uses the stdlib HTTP stack only (same style as app.ollama_chat). Keys are
passed per-call from secure_store — never logged.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional

from .config import ANTHROPIC_VERSION, PROVIDERS, default_model_for, normalize_provider_id


class CloudChatError(RuntimeError):
    """User-facing cloud provider error (safe message, no secrets)."""


def _http_json(
    url: str,
    *,
    method: str = "POST",
    headers: dict[str, str],
    payload: Optional[dict[str, Any]] = None,
    timeout: float = 120.0,
) -> dict[str, Any]:
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
        if not raw.strip():
            return {}
        return json.loads(raw)
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        # Scrub anything that looks like a key remnant
        safe = body.replace("\n", " ")
        for token in ("sk-", "xai-", "Bearer ", "x-api-key"):
            if token in safe:
                safe = safe.split(token)[0] + "[redacted]"
        raise CloudChatError(_friendly_http_error(e.code, safe)) from e
    except urllib.error.URLError as e:
        raise CloudChatError(
            f"Network error reaching cloud API: {getattr(e, 'reason', e)}"
        ) from e
    except TimeoutError as e:
        raise CloudChatError("Cloud API request timed out.") from e
    except json.JSONDecodeError as e:
        raise CloudChatError("Cloud API returned invalid JSON.") from e


def _friendly_http_error(code: int, body: str) -> str:
    if code == 401:
        return "API key rejected (unauthorized). Check the key and try Connect again."
    if code == 403:
        return "API key forbidden for this model/endpoint. Check billing and permissions."
    if code == 404:
        return "Cloud model or endpoint not found. Try another model name in settings."
    if code == 429:
        return "Cloud rate limit hit. Wait a moment and try again."
    if code >= 500:
        return f"Cloud provider server error ({code}). Try again later."
    snippet = (body or "").strip()
    if len(snippet) > 180:
        snippet = snippet[:177] + "…"
    return f"Cloud API error HTTP {code}" + (f": {snippet}" if snippet else "")


def _split_system(messages: list[dict[str, str]]) -> tuple[str, list[dict[str, str]]]:
    """Extract concatenated system text; return (system, non-system messages)."""
    systems: list[str] = []
    rest: list[dict[str, str]] = []
    for m in messages or []:
        role = (m.get("role") or "").strip()
        content = (m.get("content") or "").strip()
        if not content:
            continue
        if role == "system":
            systems.append(content)
        elif role in ("user", "assistant"):
            rest.append({"role": role, "content": content})
    return "\n\n".join(systems).strip(), rest


def _openai_compatible_chat(
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, str]],
    temperature: float,
    max_tokens: int,
    top_p: float,
    timeout: float = 180.0,
) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "temperature": float(temperature),
        "top_p": float(top_p),
        "max_tokens": int(max_tokens),
        "stream": False,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    data = _http_json(url, headers=headers, payload=payload, timeout=timeout)
    choices = data.get("choices") or []
    if not choices:
        raise CloudChatError("Cloud API returned no choices.")
    msg = choices[0].get("message") or {}
    content = (msg.get("content") or "").strip()
    if not content:
        raise CloudChatError("Cloud API returned an empty reply.")
    return content


def _anthropic_chat(
    *,
    api_key: str,
    model: str,
    messages: list[dict[str, str]],
    temperature: float,
    max_tokens: int,
    top_p: float,
    timeout: float = 180.0,
) -> str:
    system, rest = _split_system(messages)
    # Anthropic requires alternating user/assistant starting with user.
    # Collapse consecutive same-role messages.
    normalized: list[dict[str, str]] = []
    for m in rest:
        if normalized and normalized[-1]["role"] == m["role"]:
            normalized[-1]["content"] += "\n\n" + m["content"]
        else:
            normalized.append(dict(m))
    if not normalized:
        raise CloudChatError("No user messages to send to Claude.")
    if normalized[0]["role"] != "user":
        # Prepend a quiet user turn so the API accepts history-only edge cases
        normalized.insert(0, {"role": "user", "content": "(continue)"})

    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": int(max_tokens),
        "temperature": float(temperature),
        "top_p": float(top_p),
        "messages": normalized,
    }
    if system:
        payload["system"] = system

    headers = {
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "anthropic-version": ANTHROPIC_VERSION,
    }
    base = PROVIDERS["claude"]["base_url"].rstrip("/")
    data = _http_json(
        f"{base}/v1/messages",
        headers=headers,
        payload=payload,
        timeout=timeout,
    )
    blocks = data.get("content") or []
    parts: list[str] = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text") or ""))
    content = "".join(parts).strip()
    if not content:
        raise CloudChatError("Claude returned an empty reply.")
    return content


def chat_with_provider(
    provider_id: str,
    api_key: str,
    messages: list[dict[str, str]],
    *,
    model: Optional[str] = None,
    temperature: float = 0.72,
    max_tokens: int = 750,
    top_p: float = 0.9,
) -> str:
    """
    Send chat messages to a connected cloud provider.
    Returns assistant text. Raises CloudChatError on failure.
    """
    pid = normalize_provider_id(provider_id)
    if not pid or pid not in PROVIDERS:
        raise CloudChatError(f"Unknown provider: {provider_id}")
    key = (api_key or "").strip()
    if not key:
        raise CloudChatError("No API key available for this provider.")

    model_name = (model or "").strip() or default_model_for(pid)
    meta = PROVIDERS[pid]

    if pid == "claude":
        return _anthropic_chat(
            api_key=key,
            model=model_name,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            top_p=top_p,
        )

    # Grok (xAI) and OpenAI share the OpenAI chat-completions shape
    return _openai_compatible_chat(
        base_url=meta["base_url"],
        api_key=key,
        model=model_name,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        top_p=top_p,
    )


def validate_api_key(provider_id: str, api_key: str) -> tuple[bool, str]:
    """
    Lightweight live check that a key is accepted.
    Returns (ok, message). Never echoes the key.
    """
    pid = normalize_provider_id(provider_id)
    if not pid or pid not in PROVIDERS:
        return False, "Unknown provider."
    key = (api_key or "").strip()
    if len(key) < 8:
        return False, "API key looks too short."

    # Tiny completion — proves auth without spending much
    probe_messages = [
        {
            "role": "system",
            "content": "Reply with exactly: ok",
        },
        {"role": "user", "content": "ping"},
    ]
    try:
        chat_with_provider(
            pid,
            key,
            probe_messages,
            model=default_model_for(pid),
            temperature=0.0,
            max_tokens=8,
            top_p=1.0,
        )
        return True, f"{PROVIDERS[pid]['short']} key accepted."
    except CloudChatError as e:
        return False, str(e)
    except Exception as e:
        return False, f"Validation failed: {e}"
