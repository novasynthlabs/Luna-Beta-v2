# Luna Companion

<img width="1056" height="594" alt="Luna-readme-header" src="https://github.com/user-attachments/assets/ba8c7d6f-893e-4f4c-9765-d2385a9a8550" />


**Luna** is a local AI companion you run on your own machine. She talks through [Ollama](https://ollama.com), speaks with [Edge TTS](https://github.com/rany2/edge-tts), and appears as a 3D [VRM](https://vrm.dev/) avatar in the browser.

This repository is the public home of the **luna-companion** app.

---

## What Luna is

Luna is designed as a **flagship character experience**, not a generic “load any model / any VRM” sandbox:

| Piece | What it does |
|--------|----------------|
| **Ollama** | Local LLM chat (default model: `mistral-nemo:12b-instruct-2407-q4_K_M`) |
| **Edge TTS** | Spoken replies (default voice: Ava Multilingual) |
| **VRM avatar** | Official `Luna.vrm` with idle motion and lip-sync |
| **Gradio UI** | Supported chat + avatar UI at `http://127.0.0.1:7860` |

Everything runs **locally** by default. Chat stays on your PC via Ollama; you only need internet for the Three.js / VRM viewer CDN and Edge TTS.

### User interface (beta)

The **Gradio interface** started by `START_LUNA.bat` / `app.py` is the **supported and fully working UI** for this beta. Use that path for chat, avatar, settings, memory, and optional personal API connections.

The `web/` folder is an **incomplete / experimental** alternate shell. It is not fully wired to the server and is **not** supported for normal use in this release.

### Optional: Personal AI APIs

You can optionally connect **your own** Grok (xAI), Claude (Anthropic), or ChatGPT (OpenAI) API key from the panel under the avatar:

- Local Ollama remains the default chat route
- Keys are **AES-256-GCM** encrypted and stored in the OS secure store (Windows Credential Manager / macOS Keychain / libsecret) — never plain JSON or `localStorage`
- Optional password lock (Argon2id) to unlock keys each session
- Luna’s locked flagship personality stays active on cloud routes unless you explicitly allow cloud identity
- Hard NSFW content blocks apply to **local Ollama only** — personal API routes do not add those limits
- See [`cloud_apis/README.md`](cloud_apis/README.md)

---

## Locked default (intentional)

The default experience is **locked to Luna**:

- **Avatar:** only `static/models/Luna.vrm` is loaded. Random user VRMs do **not** replace her by default.
- **Personality:** the flagship system prompt is hardcoded in the app and is not editable in “Luna (Default — locked)” mode.
- **Safety:** hard boundaries (including NSFW roleplay refusal) are enforced server-side.

Custom text personalities can be created in the Character panel for experimentation.  
**Custom VRM / multi-character avatars are not part of the default product** — that may be added later as a **separate feature**.

This is intentional: Luna is a companion with a fixed identity, not a blank VRM loader.

---

## Requirements

- **Windows** (batch launchers included; the Python app can run elsewhere with small path adjustments)
- **Python 3.10+** recommended
- **[Ollama](https://ollama.com)** installed and running
- Internet on first load (CDN for the 3D viewer + Edge TTS)

---

## Install and run

### 1. Clone

```bash
git clone https://github.com/novasynthlabs/luna-companion.git
cd luna-companion
```

### 2. Official avatar

The official avatar is already included at:
static/models/Luna.vrm

### 3. Pull an Ollama model

Default is **Mistral NeMo 12B** (Q4_K_M, ~7.5GB — fits 8GB VRAM):

```bash
ollama pull mistral-nemo:12b-instruct-2407-q4_K_M
```

Optional: bake a named model from `Modelfile`:

```bash
ollama create luna -f Modelfile
```

Then select `luna` in the app settings if you prefer that over `mistral-nemo:12b-instruct-2407-q4_K_M`.

### Memory reflection (built-in)

After chat turns, the **main local model** may write light notes into
`luna_user_memory.json` and `luna_self_memory.json` in the background
(cadence: `LUNA_MEMORY_REFLECT_EVERY`, default every 2 turns). This never
surfaces in chat and does not change the flagship personality.

### Long-term vector memory (optional, modular)

Searchable conversation memory via **local LanceDB** (on-disk under `data/lancedb`). Sits **beside** the JSON files and main-model reflection — does not replace them, and does not change the main chat model. No Docker required. Full wipe deletes the LanceDB directory.

```bat
setup_memory.bat
START_MEMORY.bat
START_LUNA.bat
```

Also:

```bash
ollama pull nomic-embed-text
```

Without `LUNA_VECTOR_MEMORY=1`, Luna runs with vector hooks off. Full details: [`memory/README.md`](memory/README.md).

### 4. Install dependencies

**Windows (easy path):**

```bat
setup.bat
```

**Or manually:**

```bash
python -m venv .venv
# Windows:
.venv\Scripts\python.exe -m pip install -r requirements.txt
# macOS / Linux:
.venv/bin/python -m pip install -r requirements.txt
```

### 5. Start Luna

**Windows:** double-click `START_LUNA.bat`  
(keep that window open while you use her)

**Or:**

```bash
# Windows
.venv\Scripts\python.exe app.py

# macOS / Linux
.venv/bin/python app.py
```

### 6. Open the UI

Open [http://127.0.0.1:7860](http://127.0.0.1:7860) in your browser.

To stop: close the server window, or run `STOP_LUNA.bat` on Windows.

---

## Project layout

```text
luna-companion/
├── app.py                      # Gradio app: chat, TTS, locked character, memory
├── requirements.txt
├── Modelfile                   # Optional main Ollama personality bake
├── luna_user_memory.json       # Facts about the user (local)
├── luna_self_memory.json       # Luna personal growth (main-model reflection)
├── memory/                     # Optional LanceDB long-term memory (modular)
├── cloud_apis/                 # Optional Grok/Claude/ChatGPT (secure user keys)
├── data/lancedb/               # Runtime LanceDB store (gitignored)
├── setup.bat / START_LUNA.bat / STOP_LUNA.bat
├── START_MEMORY.bat / STOP_MEMORY.bat
├── assets/luna_icon.ico        # Desktop shortcut icon
├── static/
│   ├── models/Luna.vrm         # Official locked default avatar
│   ├── anims/                  # Idle / standby VRMA clips
│   ├── bg/                     # UI and stage backgrounds
│   ├── logos/                  # Grok / Claude / ChatGPT panel icons
│   ├── tts/                    # Runtime speech + signal.json (status under avatar)
│   └── viewer.html             # Three.js + three-vrm viewer
├── web/                        # Experimental alternate shell (incomplete; not supported)
├── tools/                      # Small helpers (e.g. list Edge voices)
└── data/                       # Runtime data (gitignored)
```

---

## Configuration notes

- **Port:** always `7860` by default (`LUNA_PORT` env var if you must override).
- **Voice:** choose an Edge TTS voice in the UI (defaults to a warm companion voice).
- **Settings:** gear icon (top-right) opens a right-side slide-out panel (model, temperature, max tokens, optional style notes). Core Luna personality stays hard-coded.
- **Custom personality / style notes:** optional; style notes never overwrite the flagship character. Official VRM stays locked.
- **Ollama KV cache (VRAM):** `START_LUNA.bat` defaults to `OLLAMA_KV_CACHE_TYPE=q8_0` and `OLLAMA_FLASH_ATTENTION=1`, persists them to your Windows user environment, and restarts Ollama when those values change. That roughly halves long-context KV-cache VRAM with negligible quality loss. Override with `f16` to disable, or set values in `.env` (see `.env.example`).
- **Memory reflection env:** `LUNA_MEMORY_REFLECT_EVERY` (default 2), `LUNA_MEMORY_REFLECT_DEBUG` (default 0).
- **Vector memory env (optional):** `LUNA_VECTOR_MEMORY=1` to enable; store path `LUNA_LANCEDB_PATH` (default `data/lancedb`); see `memory/README.md` and `.env.example`.

---

## License

This project is released under the [MIT License](LICENSE). Avatar and art assets may have additional terms — see **Credits & Attribution** below.

---

## Credits & Attribution

Luna Companion is a beta project. The following credits are honest source notes for assets and software we rely on — not a formal legal opinion. Please respect each upstream project’s terms.

### VRoid (avatar foundation)

- The Luna character models (`static/models/*.vrm`) and outfit variants are built with **[VRoid Studio](https://vroid.com/)** / the **VRM** ecosystem ([vrm.dev](https://vrm.dev/)).
- We respect VRoid / VRoid Hub community expectations, including **no-nudity** use of VRoid-origin avatars and related branding guidelines for redistributed models.
- Official default avatar: `static/models/Luna.vrm` (plus outfit variants `Luna02.vrm`, `luna03.vrm`, `luna04.vrm`).

### Animations (VRMA / motion)

Primary body clips used at runtime come from public GitHub packs (vendored under `static/anims/`). Full path notes live in [`static/anims/CREDITS.txt`](static/anims/CREDITS.txt).

| Clip | Role | Source |
|------|------|--------|
| `standing_idle.vrma` | Default standby / waiting loop | [SkyeShark/claudes-body](https://github.com/SkyeShark/claudes-body) (`assets/animations/Standing Idle.vrma`) |
| `talking.vrma` | Body motion while speaking | [SkyeShark/claudes-body](https://github.com/SkyeShark/claudes-body) (`Talking.vrma`) |
| `standing_greeting.vrma` | One-shot greeting on open | [SkyeShark/claudes-body](https://github.com/SkyeShark/claudes-body) (`Standing Greeting.vrma`) |
| `dismissing_gesture.vrma` | Annoyed / dismiss gesture | [SkyeShark/claudes-body](https://github.com/SkyeShark/claudes-body) (`Dismissing Gesture.vrma`) |
| `Relax.vrma`, `LookAround.vrma` | Fallback / optional mood | [tk256ailab/vrm-viewer](https://github.com/tk256ailab/vrm-viewer) (`VRMA/*`) |
| `VRMA_01.vrma`, `sample_idle.vrma` | Reference only (not default standby) | Mirror: [arkavo-org/VRMMetalKit](https://github.com/arkavo-org/VRMMetalKit); original free VRMA lineage via VRoid Project / pixiv (BOOTH packs) |

- **Procedural rest pose** (arms-down fallback when idle VRMA fails): technique adapted from [kotetsuy/AIzunda](https://github.com/kotetsuy/AIzunda).
- **Lip-sync / facial expression** for speech and mood are driven in-app on the VRM (not a separate commercial animation pack).

### Outfits / additional models

- Outfit VRM variants and thumbnails (`Luna 01`–`04` in `static/outfits.json`) are **project Luna characters** assembled in **[VRoid Studio](https://vroid.com/)** and exported as VRM.
- **Clothing / outfit items** on those models include **free VRoid custom items** from creator shops on **[BOOTH](https://booth.pm/en)** (pixiv’s BOOTH marketplace). We respect each item’s BOOTH license / terms of use.
- Base body and overall character design remain Luna / VRoid Studio; BOOTH items supply additional clothing pieces used in some looks.

**BOOTH free clothing actually used on Luna outfits:**

| Local pack folder | Product (as listed) | Shop | Link |
|-------------------|---------------------|------|------|
| `064_kupopo_knit` | Heart Knit Set / ハートのニット セットアップ (free) | [Kupopo Shop](https://kupopo.booth.pm/) | [booth.pm/en/items/7634295](https://booth.pm/en/items/7634295) |
| `kuro_Vest` | 涼しげ動きやすそうなベストコーデ (free, `kuro_Vest.zip`) | [くろの倉庫](https://kurosakiworks.booth.pm/) | [booth.pm/en/items/8144918](https://booth.pm/en/items/8144918) |
| `NicorinSHOP_FreeGift_WomensUnderwearSet` | FREE GIFT Women’s Underwear Set (free) | [NicorinSHOP - VRoid](https://nicorin2525.booth.pm/) | [booth.pm/en/items/2527939](https://booth.pm/en/items/2527939) |

- Stage / UI backgrounds under `static/bg/` are project art for this companion (not third-party character models).
- Provider logos under `static/logos/` (`grok.svg`, `claude.svg`, `chatgpt.svg`) are simple brand marks used only to label optional personal API connections; trademarks belong to their respective owners (xAI, Anthropic, OpenAI).

### Libraries & tools

| Piece | Role | Link |
|-------|------|------|
| [Ollama](https://ollama.com) | Local LLM runtime | https://ollama.com |
| [edge-tts](https://github.com/rany2/edge-tts) | Speech (Microsoft Edge neural voices) | https://github.com/rany2/edge-tts |
| [Gradio](https://www.gradio.app/) | Main desktop UI | https://www.gradio.app/ |
| [Three.js](https://threejs.org/) | 3D viewer | https://threejs.org/ |
| [@pixiv/three-vrm](https://github.com/pixiv/three-vrm) | VRM loading & humanoid | https://github.com/pixiv/three-vrm |
| [@pixiv/three-vrm-animation](https://github.com/pixiv/three-vrm) | VRMA animation clips | (same org / companion package) |
| [LanceDB](https://lancedb.com/) | Optional local vector memory | https://github.com/lancedb/lancedb |
| [FastAPI](https://fastapi.tiangolo.com/) + [Uvicorn](https://www.uvicorn.org/) | App server shell | — |
| [keyring](https://github.com/jaraco/keyring) + [cryptography](https://cryptography.io/) + [argon2-cffi](https://github.com/hynek/argon2-cffi) | Optional personal API key storage | — |
| [jsDelivr](https://www.jsdelivr.com/) CDN | Delivers Three.js / three-vrm modules to the browser | — |

Optional personal cloud chat: [xAI Grok](https://x.ai/), [Anthropic Claude](https://www.anthropic.com/), [OpenAI](https://openai.com/) — **user’s own API keys only**.

### This project

- **luna-companion** — https://github.com/novasynthlabs/luna-companion  
- Animation credit file (detail): [`static/anims/CREDITS.txt`](static/anims/CREDITS.txt)

If you redistribute Luna, keep this section and `static/anims/CREDITS.txt` with the bundle.

---

**Luna is meant to feel like one companion — local, kind, and intentionally herself.**
<img width="1675" height="528" alt="luna-readme-bottom" src="https://github.com/user-attachments/assets/02586007-ccd6-4752-87c2-591d8a66f4ef" />
