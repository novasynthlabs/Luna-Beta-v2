# Luna — Personal AI APIs (optional)

Connect **your own** API keys for:

| Provider | Vendor | Default model |
|----------|--------|----------------|
| Grok | xAI | `grok-3-mini` |
| Claude | Anthropic | `claude-sonnet-4-20250514` |
| ChatGPT | OpenAI | `gpt-4o-mini` |

Local Ollama remains the **default**. Cloud is never required.

## Security

1. **AES-256-GCM** encrypts every key at rest (authenticated encryption).
2. Ciphertext is stored only in the **OS secret store** via [`keyring`](https://pypi.org/project/keyring/):
   - Windows → Credential Manager (DPAPI)
   - macOS → Keychain
   - Linux → Secret Service / libsecret / gnome-keyring
3. Optional **password lock**: Argon2id derives a wrap key; unlock per session.
4. Keys are **never** written to plain JSON, `.env`, or browser `localStorage`.

Non-secret prefs only (`data/cloud_api_prefs.json`): active backend, model names, password-lock flags/salts.

## Chat routing

1. User connects a provider (validate + store).
2. User selects **Chat via** → Local / Grok / Claude / ChatGPT.
3. `app.py` → `respond()` routes to `run_cloud_chat()` when a cloud backend is selected **and** a key exists.
4. **Luna flagship personality stays injected** unless the user checks  
   *“Allow cloud model to use its own identity”*.
5. **Hard NSFW safety blocks apply to local Ollama only.** Personal API routes
   intentionally skip them so users are not limited on their own keys.

## Package layout

```
cloud_apis/
  __init__.py       # public exports
  config.py         # provider catalog
  secure_store.py   # AES-GCM + keyring + optional Argon2id
  providers.py      # HTTP clients (xAI / Anthropic / OpenAI)
  service.py        # connect / disconnect / prefs / chat
  README.md
```

## Install

```bat
.venv\Scripts\python.exe -m pip install keyring cryptography argon2-cffi
```

(Already listed in root `requirements.txt`.)
