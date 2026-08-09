"""
Provider catalog and non-secret defaults for Luna personal cloud APIs.
"""

from __future__ import annotations

from typing import Literal

# Active chat routing targets (local is always available without a key).
BACKEND_LOCAL = "local"
ProviderId = Literal["grok", "claude", "openai"]
BackendId = Literal["local", "grok", "claude", "openai"]

PROVIDERS: dict[str, dict[str, str]] = {
    "grok": {
        "id": "grok",
        "label": "Grok (xAI)",
        "short": "Grok",
        "vendor": "xAI",
        "base_url": "https://api.x.ai/v1",
        "default_model": "grok-3-mini",
        "key_hint": "xai-…",
        "docs_url": "https://console.x.ai/",
    },
    "claude": {
        "id": "claude",
        "label": "Claude (Anthropic)",
        "short": "Claude",
        "vendor": "Anthropic",
        "base_url": "https://api.anthropic.com",
        "default_model": "claude-sonnet-4-20250514",
        "key_hint": "sk-ant-…",
        "docs_url": "https://console.anthropic.com/",
    },
    "openai": {
        "id": "openai",
        "label": "ChatGPT (OpenAI)",
        "short": "ChatGPT",
        "vendor": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "key_hint": "sk-…",
        "docs_url": "https://platform.openai.com/api-keys",
    },
}

# Display labels for Gradio dropdowns
PROVIDER_CHOICES: list[tuple[str, str]] = [
    (meta["label"], pid) for pid, meta in PROVIDERS.items()
]

BACKEND_CHOICES: list[tuple[str, str]] = [
    ("Local (Ollama — default)", BACKEND_LOCAL),
    ("Grok (xAI)", "grok"),
    ("Claude (Anthropic)", "claude"),
    ("ChatGPT (OpenAI)", "openai"),
]

# keyring service name (visible in Windows Credential Manager / Keychain)
KEYRING_SERVICE = "luna-companion"
KEYRING_MASTER = "luna-master-key-v1"
KEYRING_MASTER_WRAPPED = "luna-master-key-wrapped-v1"
KEYRING_API_PREFIX = "luna-api-key-v1"

# Anthropic API version header
ANTHROPIC_VERSION = "2023-06-01"

# Non-secret prefs only (never API keys)
PREFS_FILENAME = "cloud_api_prefs.json"


def normalize_provider_id(value: str | None) -> str | None:
    """Map UI labels / aliases → provider id, or None if invalid."""
    if value is None:
        return None
    raw = str(value).strip().lower()
    if not raw:
        return None
    aliases = {
        "grok": "grok",
        "xai": "grok",
        "x.ai": "grok",
        "grok (xai)": "grok",
        "claude": "claude",
        "anthropic": "claude",
        "claude (anthropic)": "claude",
        "openai": "openai",
        "chatgpt": "openai",
        "gpt": "openai",
        "chatgpt (openai)": "openai",
    }
    if raw in aliases:
        return aliases[raw]
    # Partial match on labels
    for pid, meta in PROVIDERS.items():
        if raw == meta["label"].lower() or raw == meta["short"].lower():
            return pid
    return raw if raw in PROVIDERS else None


def normalize_backend_id(value: str | None) -> str:
    """Map UI value → local | grok | claude | openai."""
    if value is None:
        return BACKEND_LOCAL
    raw = str(value).strip().lower()
    if not raw or raw in ("local", "ollama", "local (ollama — default)", "local (ollama)"):
        return BACKEND_LOCAL
    pid = normalize_provider_id(raw)
    return pid if pid else BACKEND_LOCAL


def default_model_for(provider_id: str) -> str:
    meta = PROVIDERS.get(provider_id) or {}
    return str(meta.get("default_model") or "gpt-4o-mini")
