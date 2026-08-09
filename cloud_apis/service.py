"""
High-level personal API service: connect/disconnect, prefs, status.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from .config import (
    BACKEND_CHOICES,
    BACKEND_LOCAL,
    PREFS_FILENAME,
    PROVIDER_CHOICES,
    PROVIDERS,
    default_model_for,
    normalize_backend_id,
    normalize_provider_id,
)
from .providers import CloudChatError, chat_with_provider, validate_api_key
from .secure_store import (
    SecureStoreError,
    delete_api_key,
    disable_password_lock,
    enable_password_lock,
    get_api_key,
    has_api_key,
    is_password_lock_enabled,
    load_store_meta,
    lock_session,
    save_store_meta,
    security_status,
    session_unlocked,
    storage_backend_label,
    store_api_key,
    unlock_session,
)


def _prefs_path() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / PREFS_FILENAME


def _default_prefs() -> dict[str, Any]:
    return {
        "active_backend": BACKEND_LOCAL,
        "allow_cloud_identity": False,
        "models": {pid: default_model_for(pid) for pid in PROVIDERS},
        # password_lock_* fields live via secure_store meta merge
    }


def get_prefs() -> dict[str, Any]:
    """Load non-secret preferences (merged with secure_store meta)."""
    base = _default_prefs()
    meta = load_store_meta()
    # Prefer explicit prefs keys; secure_store may also write password flags into same file
    path = _prefs_path()
    file_data: dict[str, Any] = {}
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                file_data = raw
        except Exception:
            file_data = {}
    merged = {**base, **file_data, **meta}
    # Normalize
    merged["active_backend"] = normalize_backend_id(merged.get("active_backend"))
    merged["allow_cloud_identity"] = bool(merged.get("allow_cloud_identity"))
    models = dict(base["models"])
    if isinstance(merged.get("models"), dict):
        for k, v in merged["models"].items():
            pid = normalize_provider_id(str(k))
            if pid and v:
                models[pid] = str(v).strip()
    merged["models"] = models
    return merged


def save_prefs(prefs: dict[str, Any]) -> None:
    """Persist non-secret prefs. Strips anything that looks like a secret."""
    banned = {
        "api_key",
        "api_keys",
        "secret",
        "token",
        "password",
        "master_key",
        "key",
    }
    clean = {k: v for k, v in prefs.items() if k.lower() not in banned}
    # Keep password-lock meta fields that secure_store owns
    existing = load_store_meta()
    for k in (
        "password_lock_enabled",
        "password_salt",
        "password_kdf",
        "connected",
    ):
        if k in existing and k not in clean:
            clean[k] = existing[k]
    save_store_meta(clean)


def get_active_backend() -> str:
    return normalize_backend_id(get_prefs().get("active_backend"))


def set_active_backend(backend: str) -> str:
    prefs = get_prefs()
    bid = normalize_backend_id(backend)
    if bid != BACKEND_LOCAL and not has_api_key(bid):
        # Allow selecting only if connected — otherwise force local
        bid = BACKEND_LOCAL
    prefs["active_backend"] = bid
    save_prefs(prefs)
    return bid


def set_allow_cloud_identity(allow: bool) -> bool:
    prefs = get_prefs()
    prefs["allow_cloud_identity"] = bool(allow)
    save_prefs(prefs)
    return bool(allow)


def set_provider_model(provider_id: str, model: str) -> None:
    pid = normalize_provider_id(provider_id)
    if not pid:
        raise ValueError(f"Unknown provider: {provider_id}")
    prefs = get_prefs()
    models = dict(prefs.get("models") or {})
    models[pid] = (model or "").strip() or default_model_for(pid)
    prefs["models"] = models
    save_prefs(prefs)


def set_password_lock(enabled: bool, password: str = "") -> str:
    """
    Enable or disable optional password lock.
    Returns a short status message.
    """
    try:
        if enabled:
            enable_password_lock(password)
            return "Password lock enabled. Keys stay encrypted; unlock each session."
        disable_password_lock(password)
        return "Password lock disabled. Master key is OS-keyring protected only."
    except SecureStoreError as e:
        return f"Password lock error: {e}"


def list_providers() -> list[dict[str, Any]]:
    prefs = get_prefs()
    out = []
    for pid, meta in PROVIDERS.items():
        out.append(
            {
                "id": pid,
                "label": meta["label"],
                "short": meta["short"],
                "connected": has_api_key(pid),
                "model": (prefs.get("models") or {}).get(pid) or default_model_for(pid),
                "key_hint": meta["key_hint"],
            }
        )
    return out


def provider_status(provider_id: str) -> dict[str, Any]:
    pid = normalize_provider_id(provider_id)
    if not pid:
        return {"id": provider_id, "connected": False, "error": "unknown provider"}
    prefs = get_prefs()
    return {
        "id": pid,
        "label": PROVIDERS[pid]["label"],
        "connected": has_api_key(pid),
        "model": (prefs.get("models") or {}).get(pid) or default_model_for(pid),
        "password_lock": is_password_lock_enabled(),
        "session_unlocked": session_unlocked(),
    }


def connect_provider(
    provider_id: str,
    api_key: str,
    *,
    password: Optional[str] = None,
    validate: bool = True,
) -> dict[str, Any]:
    """
    Validate (optional) + encrypt + store key.
    Returns {ok, message, provider, connected}.
    """
    pid = normalize_provider_id(provider_id)
    if not pid:
        raw = (provider_id or "").strip()
        if raw:
            msg = (
                f"Unrecognized provider {raw!r}. "
                "Select Grok (xAI), Claude (Anthropic), or ChatGPT (OpenAI) — "
                "not a model name."
            )
        else:
            msg = "Choose a provider first (Grok / Claude / ChatGPT)."
        return {
            "ok": False,
            "message": msg,
            "provider": None,
            "connected": False,
        }
    key = (api_key or "").strip()
    if not key:
        return {
            "ok": False,
            "message": "Paste your API key first.",
            "provider": pid,
            "connected": has_api_key(pid),
        }

    if is_password_lock_enabled() and not session_unlocked():
        if not password:
            return {
                "ok": False,
                "message": "Unlock API keys with your password first.",
                "provider": pid,
                "connected": has_api_key(pid),
            }
        try:
            unlock_session(password)
        except SecureStoreError as e:
            return {
                "ok": False,
                "message": str(e),
                "provider": pid,
                "connected": has_api_key(pid),
            }

    if validate:
        ok, msg = validate_api_key(pid, key)
        if not ok:
            return {
                "ok": False,
                "message": f"Connection failed: {msg}",
                "provider": pid,
                "connected": has_api_key(pid),
            }

    try:
        store_api_key(pid, key, password=password if is_password_lock_enabled() else None)
    except SecureStoreError as e:
        return {
            "ok": False,
            "message": f"Could not store key securely: {e}",
            "provider": pid,
            "connected": False,
        }

    short = PROVIDERS[pid]["short"]
    return {
        "ok": True,
        "message": f"✓ {short} connected. Key encrypted (AES-256-GCM) and stored in {storage_backend_label()}.",
        "provider": pid,
        "connected": True,
    }


def disconnect_provider(provider_id: str) -> dict[str, Any]:
    pid = normalize_provider_id(provider_id)
    if not pid:
        return {"ok": False, "message": "Choose a provider first.", "provider": None}
    try:
        existed = delete_api_key(pid)
    except SecureStoreError as e:
        return {"ok": False, "message": str(e), "provider": pid}

    # If this was the active backend, fall back to local
    prefs = get_prefs()
    if normalize_backend_id(prefs.get("active_backend")) == pid:
        prefs["active_backend"] = BACKEND_LOCAL
        save_prefs(prefs)

    short = PROVIDERS[pid]["short"]
    if existed:
        return {
            "ok": True,
            "message": f"✓ {short} disconnected. Key removed from secure storage.",
            "provider": pid,
            "connected": False,
        }
    return {
        "ok": True,
        "message": f"{short} was not connected.",
        "provider": pid,
        "connected": False,
    }


def resolve_chat_api_key(provider_id: str, *, password: Optional[str] = None) -> Optional[str]:
    """Fetch decrypted key for chat, or None."""
    pid = normalize_provider_id(provider_id)
    if not pid:
        return None
    if not has_api_key(pid):
        return None
    try:
        if is_password_lock_enabled() and not session_unlocked():
            if password:
                unlock_session(password)
            else:
                return None
        return get_api_key(pid, password=password if is_password_lock_enabled() else None)
    except SecureStoreError:
        return None


def run_cloud_chat(
    provider_id: str,
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.72,
    max_tokens: int = 750,
    top_p: float = 0.9,
    password: Optional[str] = None,
) -> str:
    """
    Full cloud chat path. Raises CloudChatError / SecureStoreError with safe text.
    """
    pid = normalize_provider_id(provider_id)
    if not pid:
        raise CloudChatError("Unknown cloud provider.")
    key = resolve_chat_api_key(pid, password=password)
    if not key:
        if is_password_lock_enabled() and not session_unlocked():
            raise CloudChatError(
                "API keys are password-locked. Unlock them in Personal AI APIs first."
            )
        raise CloudChatError(
            f"{PROVIDERS.get(pid, {}).get('short', pid)} is not connected. "
            "Add your API key under Personal AI APIs, or switch chat to Local."
        )
    prefs = get_prefs()
    model = (prefs.get("models") or {}).get(pid) or default_model_for(pid)
    return chat_with_provider(
        pid,
        key,
        messages,
        model=model,
        temperature=temperature,
        max_tokens=max_tokens,
        top_p=top_p,
    )


def status_summary() -> dict[str, Any]:
    prefs = get_prefs()
    providers = list_providers()
    connected = [p for p in providers if p["connected"]]
    return {
        "active_backend": get_active_backend(),
        "allow_cloud_identity": bool(prefs.get("allow_cloud_identity")),
        "connected_count": len(connected),
        "providers": providers,
        "security": security_status(),
        "backend_choices": BACKEND_CHOICES,
        "provider_choices": PROVIDER_CHOICES,
    }


# Re-export unlock helpers for UI
__all__ = [
    "CloudChatError",
    "SecureStoreError",
    "connect_provider",
    "disconnect_provider",
    "get_prefs",
    "save_prefs",
    "get_active_backend",
    "set_active_backend",
    "set_allow_cloud_identity",
    "set_provider_model",
    "set_password_lock",
    "list_providers",
    "provider_status",
    "status_summary",
    "run_cloud_chat",
    "resolve_chat_api_key",
    "unlock_session",
    "lock_session",
    "session_unlocked",
    "is_password_lock_enabled",
]
