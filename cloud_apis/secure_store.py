"""
Secure API-key storage for Luna.

Design (industry-standard, defense in depth)
--------------------------------------------
1. AES-256-GCM authenticated encryption of every API key at rest.
2. Ciphertext lives only in the OS secret store via the ``keyring`` library:
     • Windows → Credential Manager (DPAPI-backed)
     • macOS   → Keychain
     • Linux   → Secret Service / libsecret / gnome-keyring
3. Device master key (32 bytes) is also OS-keyring-backed by default.
4. Optional password lock: Argon2id derives a wrap key; master key is stored
   wrapped only. Session unlock keeps the master key in process memory.

Never writes raw API keys to JSON, .env, or browser storage.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import threading
from pathlib import Path
from typing import Any, Optional

from .config import (
    KEYRING_API_PREFIX,
    KEYRING_MASTER,
    KEYRING_MASTER_WRAPPED,
    KEYRING_SERVICE,
    PREFS_FILENAME,
    normalize_provider_id,
)

# ---------------------------------------------------------------------------
# Optional deps — soft messages if missing at import time
# ---------------------------------------------------------------------------
try:
    import keyring
    from keyring.errors import KeyringError, PasswordDeleteError

    HAS_KEYRING = True
except ImportError:  # pragma: no cover
    keyring = None  # type: ignore
    KeyringError = Exception  # type: ignore
    PasswordDeleteError = Exception  # type: ignore
    HAS_KEYRING = False

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    HAS_CRYPTO = True
except ImportError:  # pragma: no cover
    AESGCM = None  # type: ignore
    HAS_CRYPTO = False

try:
    from argon2.low_level import Type as Argon2Type
    from argon2.low_level import hash_secret_raw

    HAS_ARGON2 = True
except ImportError:  # pragma: no cover
    Argon2Type = None  # type: ignore
    hash_secret_raw = None  # type: ignore
    HAS_ARGON2 = False


_lock = threading.RLock()
# In-memory session master key after password unlock (never persisted plain).
_session_master: Optional[bytes] = None
_session_unlocked_flag = False

# Argon2id parameters (OWASP-ish interactive defaults)
_ARGON2_TIME = 3
_ARGON2_MEMORY_KIB = 64 * 1024  # 64 MiB
_ARGON2_PARALLELISM = 4
_ARGON2_HASH_LEN = 32
_ARGON2_SALT_LEN = 16

_NONCE_LEN = 12  # AES-GCM standard nonce


class SecureStoreError(RuntimeError):
    """Raised when crypto / keyring / password operations fail."""


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _prefs_path() -> Path:
    return _project_root() / "data" / PREFS_FILENAME


def _require_deps() -> None:
    missing = []
    if not HAS_KEYRING:
        missing.append("keyring")
    if not HAS_CRYPTO:
        missing.append("cryptography")
    if missing:
        raise SecureStoreError(
            "Missing packages for secure API key storage: "
            + ", ".join(missing)
            + ". Run: pip install keyring cryptography argon2-cffi"
        )


def load_store_meta() -> dict[str, Any]:
    """Non-secret metadata only (password-lock flags, salts — never keys)."""
    path = _prefs_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_store_meta(meta: dict[str, Any]) -> None:
    path = _prefs_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Never allow accidental key fields
    banned = ("api_key", "api_keys", "secret", "token", "password", "master_key")
    clean = {k: v for k, v in meta.items() if k.lower() not in banned}
    path.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def is_password_lock_enabled() -> bool:
    meta = load_store_meta()
    return bool(meta.get("password_lock_enabled"))


def session_unlocked() -> bool:
    """True if keys can be decrypted right now (no lock, or password unlocked)."""
    with _lock:
        if not is_password_lock_enabled():
            return True
        return _session_unlocked_flag and _session_master is not None


def lock_session() -> None:
    """Drop in-memory master key (password lock only)."""
    global _session_master, _session_unlocked_flag
    with _lock:
        _session_master = None
        _session_unlocked_flag = False


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text.encode("ascii"))


def _kr_get(username: str) -> Optional[str]:
    _require_deps()
    try:
        return keyring.get_password(KEYRING_SERVICE, username)
    except KeyringError as e:
        raise SecureStoreError(f"OS keyring read failed: {e}") from e


def _kr_set(username: str, value: str) -> None:
    _require_deps()
    try:
        keyring.set_password(KEYRING_SERVICE, username, value)
    except KeyringError as e:
        raise SecureStoreError(f"OS keyring write failed: {e}") from e


def _kr_delete(username: str) -> None:
    _require_deps()
    try:
        keyring.delete_password(KEYRING_SERVICE, username)
    except PasswordDeleteError:
        return
    except KeyringError as e:
        # Some backends raise generic errors when missing
        msg = str(e).lower()
        if "not found" in msg or "does not exist" in msg or "password not found" in msg:
            return
        raise SecureStoreError(f"OS keyring delete failed: {e}") from e


def _aes_encrypt(key: bytes, plaintext: bytes) -> str:
    if len(key) != 32:
        raise SecureStoreError("AES-256-GCM requires a 32-byte key")
    nonce = secrets.token_bytes(_NONCE_LEN)
    aes = AESGCM(key)
    ct = aes.encrypt(nonce, plaintext, associated_data=b"luna-api-key-v1")
    # nonce || ciphertext+tag
    return _b64e(nonce + ct)


def _aes_decrypt(key: bytes, blob: str) -> bytes:
    raw = _b64d(blob)
    if len(raw) < _NONCE_LEN + 16:
        raise SecureStoreError("Corrupt ciphertext")
    nonce, ct = raw[:_NONCE_LEN], raw[_NONCE_LEN:]
    aes = AESGCM(key)
    try:
        return aes.decrypt(nonce, ct, associated_data=b"luna-api-key-v1")
    except Exception as e:
        raise SecureStoreError("Decryption failed (wrong password or corrupt data)") from e


def _argon2_derive(password: str, salt: bytes) -> bytes:
    if not HAS_ARGON2:
        raise SecureStoreError(
            "argon2-cffi is required for password-locked keys. "
            "Run: pip install argon2-cffi"
        )
    if not password:
        raise SecureStoreError("Password cannot be empty")
    return hash_secret_raw(
        secret=password.encode("utf-8"),
        salt=salt,
        time_cost=_ARGON2_TIME,
        memory_cost=_ARGON2_MEMORY_KIB,
        parallelism=_ARGON2_PARALLELISM,
        hash_len=_ARGON2_HASH_LEN,
        type=Argon2Type.ID,
    )


def _create_raw_master() -> bytes:
    return secrets.token_bytes(32)


def _get_or_create_unprotected_master() -> bytes:
    """Master key stored directly in OS keyring (password lock OFF)."""
    existing = _kr_get(KEYRING_MASTER)
    if existing:
        try:
            key = _b64d(existing)
            if len(key) == 32:
                return key
        except Exception:
            pass
    key = _create_raw_master()
    _kr_set(KEYRING_MASTER, _b64e(key))
    return key


def _load_master_key(*, password: Optional[str] = None) -> bytes:
    """
    Resolve the AES master key for encrypt/decrypt.

    Password lock OFF → OS keyring device master.
    Password lock ON  → requires unlocked session or password argument.
    """
    global _session_master, _session_unlocked_flag

    with _lock:
        if is_password_lock_enabled():
            if _session_master is not None and _session_unlocked_flag:
                return _session_master
            if password is None:
                raise SecureStoreError(
                    "API keys are password-locked. Unlock with your password first."
                )
            meta = load_store_meta()
            salt_b64 = meta.get("password_salt")
            wrapped = _kr_get(KEYRING_MASTER_WRAPPED)
            if not salt_b64 or not wrapped:
                raise SecureStoreError(
                    "Password lock is enabled but no wrapped master key was found. "
                    "Disconnect keys or reset password lock."
                )
            salt = _b64d(str(salt_b64))
            wrap_key = _argon2_derive(password, salt)
            master = _aes_decrypt(wrap_key, wrapped)
            if len(master) != 32:
                raise SecureStoreError("Invalid master key after unlock")
            _session_master = master
            _session_unlocked_flag = True
            return master

        return _get_or_create_unprotected_master()


def unlock_session(password: str) -> None:
    """Unlock password-protected keys for this process session."""
    _require_deps()
    if not is_password_lock_enabled():
        return
    _load_master_key(password=password)


def enable_password_lock(password: str) -> None:
    """
    Turn on optional password lock.

    Re-wraps the device master key with Argon2id(password). Existing encrypted
    API keys remain valid because the master key bytes stay the same.
    """
    _require_deps()
    if not password or len(password) < 4:
        raise SecureStoreError("Password must be at least 4 characters")
    with _lock:
        # Get current master (may create one)
        if is_password_lock_enabled() and not session_unlocked():
            raise SecureStoreError("Unlock existing password lock before changing it")
        master = _load_master_key()
        salt = secrets.token_bytes(_ARGON2_SALT_LEN)
        wrap_key = _argon2_derive(password, salt)
        wrapped = _aes_encrypt(wrap_key, master)
        _kr_set(KEYRING_MASTER_WRAPPED, wrapped)
        # Remove unprotected master from keyring
        _kr_delete(KEYRING_MASTER)
        meta = load_store_meta()
        meta["password_lock_enabled"] = True
        meta["password_salt"] = _b64e(salt)
        meta["password_kdf"] = {
            "alg": "argon2id",
            "time_cost": _ARGON2_TIME,
            "memory_kib": _ARGON2_MEMORY_KIB,
            "parallelism": _ARGON2_PARALLELISM,
            "hash_len": _ARGON2_HASH_LEN,
        }
        save_store_meta(meta)
        global _session_master, _session_unlocked_flag
        _session_master = master
        _session_unlocked_flag = True


def disable_password_lock(password: str) -> None:
    """Turn off password lock after verifying password; store master in OS keyring."""
    _require_deps()
    with _lock:
        if not is_password_lock_enabled():
            return
        master = _load_master_key(password=password)
        _kr_set(KEYRING_MASTER, _b64e(master))
        _kr_delete(KEYRING_MASTER_WRAPPED)
        meta = load_store_meta()
        meta["password_lock_enabled"] = False
        meta.pop("password_salt", None)
        meta.pop("password_kdf", None)
        save_store_meta(meta)
        global _session_master, _session_unlocked_flag
        _session_master = None
        _session_unlocked_flag = False


def _api_keyring_user(provider_id: str) -> str:
    pid = normalize_provider_id(provider_id)
    if not pid:
        raise SecureStoreError(f"Unknown provider: {provider_id}")
    return f"{KEYRING_API_PREFIX}:{pid}"


def store_api_key(
    provider_id: str,
    api_key: str,
    *,
    password: Optional[str] = None,
) -> None:
    """Encrypt + store an API key in the OS keyring."""
    _require_deps()
    key = (api_key or "").strip()
    if not key:
        raise SecureStoreError("API key is empty")
    if len(key) < 8:
        raise SecureStoreError("API key looks too short")
    # Reject obvious placeholders
    low = key.lower()
    if low in ("sk-...", "xai-...", "your-api-key", "paste-key-here"):
        raise SecureStoreError("Please paste a real API key")

    master = _load_master_key(password=password)
    blob = _aes_encrypt(master, key.encode("utf-8"))
    _kr_set(_api_keyring_user(provider_id), blob)

    # Track non-secret connected flag for UI convenience (presence also via keyring)
    meta = load_store_meta()
    connected = dict(meta.get("connected") or {})
    pid = normalize_provider_id(provider_id)
    connected[pid] = True
    meta["connected"] = connected
    save_store_meta(meta)


def get_api_key(
    provider_id: str,
    *,
    password: Optional[str] = None,
) -> Optional[str]:
    """Decrypt and return the stored API key, or None if missing."""
    _require_deps()
    blob = _kr_get(_api_keyring_user(provider_id))
    if not blob:
        return None
    master = _load_master_key(password=password)
    try:
        return _aes_decrypt(master, blob).decode("utf-8")
    except SecureStoreError:
        raise
    except Exception as e:
        raise SecureStoreError(f"Failed to decrypt API key: {e}") from e


def has_api_key(provider_id: str) -> bool:
    """True if an encrypted key blob exists in the OS keyring (no decrypt)."""
    if not HAS_KEYRING:
        return False
    try:
        blob = _kr_get(_api_keyring_user(provider_id))
        return bool(blob)
    except SecureStoreError:
        return False
    except Exception:
        return False


def delete_api_key(provider_id: str) -> bool:
    """Securely remove the stored key for a provider. Returns True if removed."""
    _require_deps()
    user = _api_keyring_user(provider_id)
    existed = bool(_kr_get(user))
    _kr_delete(user)
    meta = load_store_meta()
    connected = dict(meta.get("connected") or {})
    pid = normalize_provider_id(provider_id)
    if pid in connected:
        connected[pid] = False
        meta["connected"] = connected
        save_store_meta(meta)
    return existed


def storage_backend_label() -> str:
    """Human-readable description of the OS secret store in use."""
    if not HAS_KEYRING:
        return "unavailable (install keyring)"
    name = (os.name or "").lower()
    try:
        backend = keyring.get_keyring()
        bname = type(backend).__name__
    except Exception:
        bname = "Keyring"
    if name == "nt":
        return f"Windows Credential Manager / DPAPI ({bname})"
    if name == "posix":
        # Distinguish macOS vs Linux roughly
        import sys

        if sys.platform == "darwin":
            return f"macOS Keychain ({bname})"
        return f"Linux Secret Service / libsecret ({bname})"
    return f"OS keyring ({bname})"


def security_status() -> dict[str, Any]:
    return {
        "has_keyring": HAS_KEYRING,
        "has_crypto": HAS_CRYPTO,
        "has_argon2": HAS_ARGON2,
        "password_lock_enabled": is_password_lock_enabled(),
        "session_unlocked": session_unlocked(),
        "storage": storage_backend_label(),
        "cipher": "AES-256-GCM",
        "kdf": "Argon2id (optional password lock)",
    }
