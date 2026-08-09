"""
Luna personal cloud APIs (optional)
===================================

Optional Grok (xAI) / Claude (Anthropic) / ChatGPT (OpenAI) using the user's
own API keys. Local Ollama remains the default. Keys never live in plain JSON
or localStorage — they are AES-256-GCM encrypted and stored via OS keyring.

Public API
----------
  list_providers() / provider_status()
  connect_provider(provider_id, api_key, *, password=None, validate=True)
  disconnect_provider(provider_id)
  chat_with_provider(...)
  get_prefs() / set_active_backend(...) / set_password_lock(...)
  unlock_session(password) / lock_session() / session_unlocked()
"""

from .config import (
    BACKEND_LOCAL,
    PROVIDERS,
    ProviderId,
    default_model_for,
    normalize_provider_id,
)
from .providers import CloudChatError, chat_with_provider, validate_api_key
from .secure_store import (
    delete_api_key,
    get_api_key,
    has_api_key,
    is_password_lock_enabled,
    lock_session,
    session_unlocked,
    store_api_key,
    unlock_session,
)
from .service import (
    connect_provider,
    disconnect_provider,
    get_active_backend,
    get_prefs,
    list_providers,
    provider_status,
    set_active_backend,
    set_allow_cloud_identity,
    set_password_lock,
    set_provider_model,
    status_summary,
)

__all__ = [
    "BACKEND_LOCAL",
    "PROVIDERS",
    "ProviderId",
    "CloudChatError",
    "chat_with_provider",
    "validate_api_key",
    "store_api_key",
    "get_api_key",
    "has_api_key",
    "delete_api_key",
    "is_password_lock_enabled",
    "unlock_session",
    "lock_session",
    "session_unlocked",
    "connect_provider",
    "disconnect_provider",
    "get_prefs",
    "get_active_backend",
    "set_active_backend",
    "set_allow_cloud_identity",
    "set_password_lock",
    "set_provider_model",
    "list_providers",
    "provider_status",
    "status_summary",
    "default_model_for",
    "normalize_provider_id",
]
