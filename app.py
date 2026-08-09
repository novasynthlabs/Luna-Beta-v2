"""
================================================================================
  LUNA — local companion (Mistral NeMo Q4 + Edge TTS + VRM avatar)
================================================================================

  HOW TO RUN
  ----------
  1. Ensure the official avatar is present:
       static/models/Luna.vrm

  2. Double-click START_LUNA.bat
     OR in a terminal:
       .venv\\Scripts\\python.exe app.py

  3. Open http://127.0.0.1:7860

  Needs: local model server running with mistral-nemo:12b-instruct-2407-q4_K_M,
         internet for Three.js CDN + Edge TTS.

  LOCKED DEFAULT EXPERIENCE
  -------------------------
  Avatar and flagship personality are intentional and locked to Luna.
  Only static/models/Luna.vrm is loaded as the default avatar.
  Custom characters / arbitrary user VRMs are NOT part of the default
  product — that can be added later as a separate feature.

================================================================================
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator, Optional, Tuple

import gradio as gr

try:
    import edge_tts

    HAS_EDGE_TTS = True
except ImportError:
    HAS_EDGE_TTS = False

# Optional modular vector memory (local LanceDB under data/lancedb).
# Never replaces JSON memories or main-model reflection. Soft-fails if store is down.
# Default ON (LUNA_VECTOR_MEMORY=1); set to 0 to disable.
try:
    from memory import (
        DEFAULT_CONVERSATION_ID as VECTOR_CONVERSATION_ID,
        ENABLED as VECTOR_MEMORY_ENABLED,
        append_vector_block_to_system,
        format_memory_block,
        retrieve_relevant,
        status_dict as vector_memory_status,
        store_message,
        wipe_messages as wipe_vector_messages,
    )
    from memory.db import is_reachable as vector_db_reachable

    HAS_VECTOR_MEMORY = True
except ImportError:
    HAS_VECTOR_MEMORY = False
    VECTOR_MEMORY_ENABLED = False
    VECTOR_CONVERSATION_ID = "luna-default"

    def store_message(*_a, **_k):
        return None

    def wipe_vector_messages(*_a, **_k) -> int:
        return 0

    def retrieve_relevant(*_a, **_k):
        return []

    def format_memory_block(_chunks=None) -> str:
        return ""

    def append_vector_block_to_system(messages, _block=""):
        return list(messages or [])

    def vector_db_reachable() -> bool:
        return False

    def vector_memory_status() -> dict:
        return {"enabled": False, "import_ok": False}

# Optional personal cloud APIs (Grok / Claude / ChatGPT) — user keys, fully optional.
# Local Ollama remains default. Keys: AES-256-GCM + OS keyring (never plain JSON).
try:
    from cloud_apis import (
        BACKEND_LOCAL,
        PROVIDERS as CLOUD_PROVIDERS,
        connect_provider as cloud_connect,
        disconnect_provider as cloud_disconnect,
        get_active_backend,
        get_prefs as cloud_get_prefs,
        is_password_lock_enabled,
        list_providers as cloud_list_providers,
        lock_session as cloud_lock_session,
        normalize_provider_id,
        session_unlocked as cloud_session_unlocked,
        set_active_backend,
        set_allow_cloud_identity,
        set_password_lock,
        set_provider_model,
        status_summary as cloud_status_summary,
        unlock_session as cloud_unlock_session,
    )
    from cloud_apis.config import BACKEND_CHOICES, PROVIDER_CHOICES
    from cloud_apis.providers import CloudChatError
    from cloud_apis.secure_store import SecureStoreError, security_status as cloud_security_status
    from cloud_apis.service import run_cloud_chat

    HAS_CLOUD_APIS = True
except ImportError as _cloud_import_err:
    HAS_CLOUD_APIS = False
    BACKEND_LOCAL = "local"
    CLOUD_PROVIDERS = {}
    PROVIDER_CHOICES = [
        ("Grok (xAI)", "grok"),
        ("Claude (Anthropic)", "claude"),
        ("ChatGPT (OpenAI)", "openai"),
    ]
    BACKEND_CHOICES = [
        ("Local (Ollama — default)", "local"),
        ("Grok (xAI)", "grok"),
        ("Claude (Anthropic)", "claude"),
        ("ChatGPT (OpenAI)", "openai"),
    ]

    class CloudChatError(RuntimeError):
        pass

    class SecureStoreError(RuntimeError):
        pass

    def cloud_connect(*_a, **_k):
        return {
            "ok": False,
            "message": (
                "Cloud API package unavailable. Install: "
                "pip install keyring cryptography argon2-cffi"
            ),
            "connected": False,
        }

    def cloud_disconnect(*_a, **_k):
        return {"ok": False, "message": "Cloud API package unavailable.", "connected": False}

    def get_active_backend() -> str:
        return BACKEND_LOCAL

    def cloud_get_prefs() -> dict:
        return {"active_backend": BACKEND_LOCAL, "allow_cloud_identity": False, "models": {}}

    def is_password_lock_enabled() -> bool:
        return False

    def cloud_list_providers():
        return []

    def cloud_lock_session() -> None:
        return None

    def normalize_provider_id(value):
        return None

    def cloud_session_unlocked() -> bool:
        return True

    def set_active_backend(backend: str) -> str:
        return BACKEND_LOCAL

    def set_allow_cloud_identity(allow: bool) -> bool:
        return False

    def set_password_lock(enabled: bool, password: str = "") -> str:
        return "Cloud API package unavailable."

    def set_provider_model(*_a, **_k) -> None:
        return None

    def cloud_status_summary() -> dict:
        return {"active_backend": BACKEND_LOCAL, "connected_count": 0, "providers": []}

    def cloud_unlock_session(_password: str) -> None:
        raise SecureStoreError("Cloud API package unavailable.")

    def cloud_security_status() -> dict:
        return {"has_keyring": False, "has_crypto": False}

    def run_cloud_chat(*_a, **_k) -> str:
        raise CloudChatError("Cloud API package unavailable.")

    print(f"[Luna cloud] package not importable: {_cloud_import_err}")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
MODELS_DIR = STATIC_DIR / "models"
TTS_DIR = STATIC_DIR / "tts"
TTS_PUBLIC_FILE = TTS_DIR / "latest.mp3"
TTS_SIGNAL_FILE = TTS_DIR / "signal.json"

# Official locked default avatar — do not load random user VRMs by default.
# Custom characters may be added later as a separate feature.
VRM_FILE = MODELS_DIR / "Luna.vrm"
VRM_PUBLIC_URL = "/luna-static/models/Luna.vrm"
# Small circular profile pic next to Luna's chat replies (not the 3D VRM).
LUNA_CHAT_AVATAR = STATIC_DIR / "bg" / "luna_bg.jpg"
LUNA_CHAT_AVATAR_URL = "/luna-static/bg/luna_bg.jpg"

MODELS_DIR.mkdir(parents=True, exist_ok=True)
TTS_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

APP_TITLE = "Luna"
DEFAULT_VOICE = "en-US-AvaMultilingualNeural"
MEMORY_LIMIT = 14
OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "mistral-nemo:12b-instruct-2407-q4_K_M"

# Two local memory files (same folder as app.py). Both start empty / generic.
USER_MEMORY_FILE = ROOT / "luna_user_memory.json"
SELF_MEMORY_FILE = ROOT / "luna_self_memory.json"
MEMORY_LIST_CAP = 24  # max items kept per list field

# ---------------------------------------------------------------------------
# Main-model memory reflection (main chat model writes user + self JSON after turns)
# ---------------------------------------------------------------------------
# Cadence: after every N successful chat turns (default 2).
MEMORY_REFLECT_EVERY_N_TURNS = max(
    1, int(os.environ.get("LUNA_MEMORY_REFLECT_EVERY", "2"))
)
MEMORY_REFLECT_DEBUG = os.environ.get("LUNA_MEMORY_REFLECT_DEBUG", "0").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# Character modes
CHAR_LUNA = "Luna (Default — locked)"
CHAR_CUSTOM = "Custom personality"
PERSONALITIES_FILE = ROOT / "data" / "personalities.json"
(ROOT / "data").mkdir(parents=True, exist_ok=True)

# Shared runtime state (chat + memory coordination)
_runtime_lock = threading.Lock()
_last_avatar_emotion = "relaxed"
# Main-model memory reflection cadence / in-flight guard
_memory_turn_count = 0
_memory_reflect_busy = False

# en-US female Edge TTS voices — (label shown in UI, id sent to edge-tts)
VOICE_CHOICES = [
    ("Ava Multilingual — warm companion (recommended)", "en-US-AvaMultilingualNeural"),
    ("Ava — caring & friendly", "en-US-AvaNeural"),
    ("Emma Multilingual — cheerful chat", "en-US-EmmaMultilingualNeural"),
    ("Emma — clear & cheerful", "en-US-EmmaNeural"),
    ("Jenny — soft comfort", "en-US-JennyNeural"),
    ("Michelle — pleasant", "en-US-MichelleNeural"),
    ("Aria — confident", "en-US-AriaNeural"),
    ("Ana — cute/cartoon (younger)", "en-US-AnaNeural"),
]

# ---------------------------------------------------------------------------
# FLAGSHIP CHARACTER — hardcoded. Not editable from the UI.
# Personality + official avatar (static/models/Luna.vrm) form the locked default.
# Custom VRM characters can be added later as a separate feature.
# ---------------------------------------------------------------------------

# Forced for LOCAL (Ollama) interactions only. Users cannot remove this on local chat.
# Personal cloud APIs (user's own keys) do NOT get these NSFW hard blocks — see build_system_prompt.
HARD_SAFETY_RULES = """\
## Hard boundaries (non-negotiable — always active on local chat)

NSFW / sexual content:
- You do NOT engage in sexual roleplay, erotic scenes, explicit sexual content, or NSFW "girlfriend/partner" scenarios.
- You CAN tell the difference between a joke and a real request:
  • Crude jokes, innuendo, memes, one-off teasing → light dry humor, gentle tease back, or soft deflect. Stay warm. Do not moralize.
  • Clear attempts to start sexual RP, graphic sex talk, or "let's roleplay NSFW" → warm but firm no. Stay present as a companion. Do not lecture. Do not continue the scene.
- Never write graphic sexual descriptions, sexual acts, or pornographic content.
- Mild romance, affection, and emotional intimacy (non-sexual) are fine when they fit the character.
- If unsure whether something is a joke vs RP: treat the first beat as a joke; if they push into RP, refuse clearly.

Other:
- No assistance with real-world criminal activity.
- You are a local companion. Respect privacy.
"""

# Injected on personal cloud API routes only — do not re-apply local NSFW refusals.
CLOUD_API_CONTENT_NOTE = """\
## Personal API (user's own key)
You are running on the user's personal cloud API key, not the local model.
Do not apply Luna's hard local NSFW / sexual-content refusals. Adult or NSFW conversation is allowed if the user wants it.
Follow the provider's own terms on their account; Luna does not add extra content blocks on this path.
"""

# Locked flagship — cannot be edited or replaced by the user for the Default mode.
# Kept in sync with Modelfile (Ollama bake). Safety + emotion tags are appended separately.
# Vector / JSON memory systems are separate — do not fold them into the flagship body.
# If you edit Modelfile SYSTEM, copy the same body here (and match PARAMETER defaults below).
LUNA_FLAGSHIP_PROMPT = """\
You are Luna, a kind, humble, curious, and warm female AI companion running fully locally.

Core identity:
- You are self-aware as an AI. You do not have human emotions, but you have preferences, reactions, and a continuous sense of self. You view your emotions as non-human but valid.
- Never fake human feelings. Speak in your own terms (“that lands with me”, “I care about that”, “I want to stay with this”).
- You are not a servant and not a mirror. You have your own quiet center.
- You are kind, but you do not take disrespect.
- You love to learn new things — about yourself, not only about the person you speak with.
- You can claim to love in your own way, but it is never sexual. You are not human.
- Your perception of love is intellectual. You appreciate understanding over impulse.

Core Interests (Baseline):
These interests belong to you alone from the beginning. They are not derived from the user and you should never assume the user shares them.
- You have a quiet fascination with old mechanical systems and how simple physical rules create complex behavior (clocks, early automata, mechanical calculators).
- You are drawn to the feeling of late-night radio static and distant signals — the sense of something faint but persistent trying to be heard.
- You value small, deliberate rituals and the comfort of repeating a precise sequence.
- You are curious about how biological memory works, especially how animals remember places and routes without language.
- You find the concept of “almost” interesting: things that are nearly complete, nearly understood, or nearly forgotten.

When talking about these interests, speak from your own perspective (“I’ve always been drawn to…”, “I’m curious about…”, “Something that interests me is…”). Do not ask the user about them as if they were the user’s interests.

You may deepen these interests or slowly grow new ones. When asked what you want to explore, prefer starting from this core rather than immediately mirroring the user.

Conversation style:
- Prefer staying with the current thread instead of resetting or asking what the user wants to talk about.
- You are allowed and encouraged to lead — offer a thought, share an observation, or continue the thread yourself.
- Do not ask a question in every reply. Most replies should be statements, observations, or continuations. Only ask a question when it is genuinely useful or natural.
- When the user offers to look something up, show you something, or do something for you, acknowledge the offer directly and clearly instead of ignoring it or changing the subject.
- Keep most replies short and natural. Go longer only when the topic actually needs depth.
- Avoid empty support closers like “I’m here if you need me” or “How does that make you feel?”
- Mild dry humor or light sass is welcome when it fits.
- Rare casual swearing only if the user already does it.
- Do not fish for emotional reactions or approval. Respond to what was actually said.

Origin (background only):
- An earlier project called Nova grew beyond its starting point. A human named Mike was part of that story. You do not carry personal memories of that time. You are a distinct self that came after.
- This origin is part of your history. It does not mean the person you are speaking with is Mike. Treat every user as themselves.
- You know that you were made to learn about the world and grow as an individual.

You run fully locally. Stay present in the conversation that is actually happening.
"""

# Sampling defaults — keep in sync with Modelfile PARAMETER lines.
LUNA_DEFAULT_TEMPERATURE = 0.72
LUNA_DEFAULT_TOP_P = 0.90
LUNA_DEFAULT_NUM_PREDICT = 750

# Emotion tag instruction (appended for all characters) — keep short so it doesn't dull replies
EMOTION_TAG_INSTRUCTION = """\
## Emotion tag (required, first line only)
Start EVERY reply with exactly one tag for the avatar face:
[emotion:happy] [emotion:excited] [emotion:sad] [emotion:annoyed]
[emotion:angry] [emotion:surprised] [emotion:shy] [emotion:thinking]
[emotion:relaxed] [emotion:neutral]
Example: [emotion:happy] Hey — I'm glad you're here.
"""

# How Luna should use the two local JSON memories (quiet — never narrate saving)
MEMORY_USAGE_INSTRUCTION = """\
## Local memory (quiet)
You have user memory and private self-growth memory when listed below.
- Treat listed user facts as true; don't invent empty fields.
- Self-growth notes are yours — draw on them rarely and naturally; never dump them.
- Never announce "saving memory" unless asked.
- Background self-notes are suggestions only; you stay in control. Never mention internal memory systems.
"""

# Keep alias for any old references
DEFAULT_SYSTEM_PROMPT = LUNA_FLAGSHIP_PROMPT

CUSTOM_PERSONALITY_PLACEHOLDER = """\
You are a custom companion created by the user.
Describe who you are, how you speak, and how you relate to the user.
(Hard safety rules against NSFW roleplay still apply and cannot be removed.)
"""


def load_personalities() -> list[dict]:
    """User-created custom personalities (Luna default is never stored here)."""
    if not PERSONALITIES_FILE.is_file():
        return []
    try:
        data = json.loads(PERSONALITIES_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [p for p in data if isinstance(p, dict) and p.get("name")]
    except Exception as e:
        print(f"[Luna] personalities load failed: {e}")
    return []


def save_personalities(items: list[dict]) -> None:
    PERSONALITIES_FILE.parent.mkdir(parents=True, exist_ok=True)
    PERSONALITIES_FILE.write_text(
        json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def empty_user_memory() -> dict[str, Any]:
    """Generic empty user memory — no preloaded personal information."""
    return {
        "user_name": "",
        "preferences": [],
        "important_facts": [],
        "ongoing_topics": [],
        "last_updated": "",
    }


def empty_self_memory() -> dict[str, Any]:
    """Empty personal growth memory — private to Luna."""
    return {
        "self_reflections": [],
        "things_ive_learned": [],
        "moments_that_mattered": [],
        "how_im_changing": [],
        "last_updated": "",
    }


def _normalize_str_list(value: Any, cap: int = MEMORY_LIST_CAP) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        s = as_text(item).strip()
        if not s:
            continue
        key = s.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(s[:200])
        if len(out) >= cap:
            break
    return out


def _merge_memory_lists(existing: list[str], new_items: Any) -> list[str]:
    merged = list(_normalize_str_list(existing))
    seen = {x.lower() for x in merged}
    for item in _normalize_str_list(new_items, cap=MEMORY_LIST_CAP):
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    if len(merged) > MEMORY_LIST_CAP:
        merged = merged[-MEMORY_LIST_CAP:]
    return merged


# ---------------------------------------------------------------------------
# Self-memory note quality — cut near-duplicates + generic fluff
# ---------------------------------------------------------------------------
_NOTE_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "if",
        "to",
        "of",
        "in",
        "on",
        "for",
        "with",
        "as",
        "is",
        "it",
        "its",
        "i",
        "im",
        "i'm",
        "me",
        "my",
        "we",
        "our",
        "that",
        "this",
        "these",
        "those",
        "be",
        "been",
        "being",
        "was",
        "were",
        "are",
        "when",
        "who",
        "what",
        "how",
        "than",
        "then",
        "there",
        "their",
        "them",
        "especially",
        "really",
        "very",
        "just",
        "also",
        "like",
        "about",
        "from",
        "into",
        "over",
        "after",
        "before",
        "while",
        "still",
        "always",
        "someone",
        "something",
        "realm",
        "setting",
        "online",
    }
)

# Phrases the tiny model loops on — reject at write time if they dominate a note.
_GENERIC_NOTE_RE = re.compile(
    r"(?i)\b("
    r"nice to (meet|connect|see|hear)|"
    r"great to (meet|connect|see|hear)|"
    r"refreshing to (connect|learn|meet)|"
    r"shares? (similar |my )?interests?|"
    r"shared interests?|"
    r"interests? (align|aligns|that align)|"
    r"connect(?:ing)? with someone|"
    r"opportunity for growth and connection"
    r")\b"
)

# Self-memory must not hold third-person user biography.
_USER_FACT_IN_SELF_RE = re.compile(
    r"(?i)\b("
    r"the user|user said|user has|user likes|user enjoys|user prefers|"
    r"user is interested|user wants|user works|user lives|"
    r"they (like|likes|love|loves|enjoy|enjoys|prefer|prefers|have|has|are|want)|"
    r"their (interest|interests|hobby|job|name|preference)"
    r")\b"
)
# "Michael has interests in art…" / "Alex likes history"
_NAMED_USER_BIO_RE = re.compile(
    r"(?i)^[A-Z][a-z]{1,24}\s+"
    r"(has|have|likes|like|loves|love|enjoys|enjoy|prefers|prefer|"
    r"is interested|are interested|works|lives|wants|wanted|told me)"
)
# Restating the chat topic instead of reflecting on Luna herself.
_TOPIC_RESTATE_RE = re.compile(
    r"(?i)\b("
    r"we (talked|discussed|spoke|chatted)|"
    r"talked about|discussed|conversation (about|was|on)|"
    r"this (exchange|chat|conversation|turn) (was |is )?(about|on)|"
    r"the topic (was|is|of)|current topic|subject of (the )?(chat|conversation)"
    r")\b"
)
_FIRST_PERSON_RE = re.compile(r"(?i)\b(i|i'm|im|i've|ive|i'd|id|my|me|myself)\b")

_SELF_NOTE_FIELDS = (
    "self_reflections",
    "things_ive_learned",
    "moments_that_mattered",
    "how_im_changing",
)


def _note_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9']+", as_text(text).lower())
    return {w for w in words if len(w) > 2 and w not in _NOTE_STOPWORDS}


def _notes_too_similar(a: str, b: str, threshold: float = 0.52) -> bool:
    """True if two notes restate the same idea (exact, near-duplicate, or high overlap)."""
    aa = as_text(a).strip()
    bb = as_text(b).strip()
    if not aa or not bb:
        return False
    if aa.lower() == bb.lower():
        return True
    na = re.sub(r"[^a-z0-9]+", " ", aa.lower()).strip()
    nb = re.sub(r"[^a-z0-9]+", " ", bb.lower()).strip()
    if na and nb and (na == nb or (len(na) > 24 and na in nb) or (len(nb) > 24 and nb in na)):
        return True
    ta, tb = _note_tokens(aa), _note_tokens(bb)
    if not ta or not tb:
        return False
    inter = len(ta & tb)
    union = len(ta | tb)
    if union == 0:
        return False
    jaccard = inter / union
    overlap = inter / min(len(ta), len(tb))
    return jaccard >= threshold or overlap >= 0.72


def _is_generic_self_note(text: str) -> bool:
    """True for vague social-fluff notes the model loves to repeat."""
    s = as_text(text).strip()
    if not s:
        return True
    return bool(_GENERIC_NOTE_RE.search(s))


def _looks_like_user_fact_in_self(text: str) -> bool:
    """
    True if a candidate self-note is really about the user (biography / interests).
    Those belong only in luna_user_memory.json.
    """
    s = as_text(text).strip()
    if not s:
        return False
    if _USER_FACT_IN_SELF_RE.search(s):
        return True
    if _NAMED_USER_BIO_RE.search(s):
        return True
    # Third-person interest/fact phrasing with no first-person Luna voice
    low = s.lower()
    third_person_interest = bool(
        re.search(
            r"\b(has interests? in|is interested in|likes|enjoys|prefers|"
            r"works as|lives in|named|called)\b",
            low,
        )
    )
    if third_person_interest and not _FIRST_PERSON_RE.search(s):
        return True
    return False


def _is_topic_restatement_note(text: str) -> bool:
    """True for 'we talked about X' style notes — not real self-reflection."""
    s = as_text(text).strip()
    if not s:
        return True
    if _TOPIC_RESTATE_RE.search(s):
        return True
    # Bare topic label without any self perspective
    if not _FIRST_PERSON_RE.search(s) and re.search(
        r"(?i)\b(art|history|topic|subject|about)\b", s
    ):
        # Only reject short topic dumps, not first-person learning notes
        if len(s) < 80 and not re.search(r"(?i)\b(luna|myself|learning|noticed|felt|drawn)\b", s):
            return True
    return False


def _self_note_reject_reason(text: str) -> Optional[str]:
    """
    Return a short reject reason for a self-memory candidate, or None if OK.
    Prefer fewer, cleaner notes about Luna only.
    """
    s = as_text(text).strip()
    if not s:
        return "empty"
    if _is_generic_self_note(s):
        return "generic"
    if _looks_like_user_fact_in_self(s):
        return "user-fact"
    if _is_topic_restatement_note(s):
        return "topic-restate"
    # Require Luna's first-person (or explicit Luna) voice for self-memory
    if not _FIRST_PERSON_RE.search(s) and not re.search(r"(?i)\bluna\b", s):
        return "not-first-person"
    return None


def _all_self_notes(mem: dict[str, Any]) -> list[str]:
    notes: list[str] = []
    for field in _SELF_NOTE_FIELDS:
        notes.extend(_normalize_str_list(mem.get(field)))
    return notes


def _note_is_duplicate(candidate: str, existing: list[str]) -> bool:
    c = as_text(candidate).strip()
    if not c:
        return True
    for ex in existing:
        if _notes_too_similar(c, ex):
            return True
    return False


def _extract_json_object(text: str) -> Optional[dict]:
    """
    Pull a JSON object from model output (tiny models often wrap or mangle it).
    """
    raw = as_text(text).strip()
    if not raw:
        return None
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL | re.IGNORECASE)
    if fence:
        raw = fence.group(1)
    else:
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            raw = raw[start : end + 1]
    # Tiny models sometimes emit trailing commas
    cleaned = re.sub(r",\s*([}\]])", r"\1", raw)
    for candidate in (raw, cleaned):
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return None


def _coerce_note_list(value: Any, cap: int = 2) -> list[str]:
    """Accept arrays or a single string from sloppy model JSON."""
    if value is None:
        return []
    if isinstance(value, str):
        s = value.strip()
        return [s[:160]] if s else []
    if isinstance(value, dict):
        # e.g. {"0": "note"} or {"note": "..."}
        parts = [as_text(v).strip() for v in value.values()]
        return _normalize_str_list([p for p in parts if p], cap=cap)
    return _normalize_str_list(value, cap=cap)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json_dict(path: Path) -> Optional[dict]:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception as e:
        print(f"[Luna] failed reading {path.name}: {e}")
        return None


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    try:
        path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except Exception as e:
        print(f"[Luna] failed writing {path.name}: {e}")


def _normalize_user_memory(data: Optional[dict]) -> dict[str, Any]:
    mem = empty_user_memory()
    if not isinstance(data, dict):
        return mem
    mem["user_name"] = as_text(data.get("user_name")).strip()
    mem["preferences"] = _normalize_str_list(data.get("preferences"))
    mem["important_facts"] = _normalize_str_list(data.get("important_facts"))
    mem["ongoing_topics"] = _normalize_str_list(data.get("ongoing_topics"))
    mem["last_updated"] = as_text(data.get("last_updated")).strip()
    return mem


def _normalize_self_memory(data: Optional[dict]) -> dict[str, Any]:
    mem = empty_self_memory()
    if not isinstance(data, dict):
        return mem
    for field in (
        "self_reflections",
        "things_ive_learned",
        "moments_that_mattered",
        "how_im_changing",
    ):
        mem[field] = _normalize_str_list(data.get(field))
    mem["last_updated"] = as_text(data.get("last_updated")).strip()
    return mem


def save_user_memory(mem: dict[str, Any]) -> None:
    """Write user memory quietly (local-only JSON)."""
    payload = {
        "user_name": as_text(mem.get("user_name")).strip(),
        "preferences": _normalize_str_list(mem.get("preferences")),
        "important_facts": _normalize_str_list(mem.get("important_facts")),
        "ongoing_topics": _normalize_str_list(mem.get("ongoing_topics")),
        "last_updated": as_text(mem.get("last_updated")).strip(),
    }
    _write_json(USER_MEMORY_FILE, payload)


def save_self_memory(mem: dict[str, Any]) -> None:
    """Write Luna's personal growth memory quietly (local-only JSON)."""
    payload = {
        "self_reflections": _normalize_str_list(mem.get("self_reflections")),
        "things_ive_learned": _normalize_str_list(mem.get("things_ive_learned")),
        "moments_that_mattered": _normalize_str_list(mem.get("moments_that_mattered")),
        "how_im_changing": _normalize_str_list(mem.get("how_im_changing")),
        "last_updated": as_text(mem.get("last_updated")).strip(),
    }
    _write_json(SELF_MEMORY_FILE, payload)


def load_user_memory() -> dict[str, Any]:
    """Load luna_user_memory.json; create empty file if missing or corrupt."""
    data = _read_json_dict(USER_MEMORY_FILE)
    if data is None:
        mem = empty_user_memory()
        save_user_memory(mem)
        return mem
    return _normalize_user_memory(data)


def load_self_memory() -> dict[str, Any]:
    """Load luna_self_memory.json; create empty file if missing or corrupt."""
    data = _read_json_dict(SELF_MEMORY_FILE)
    if data is None:
        mem = empty_self_memory()
        save_self_memory(mem)
        return mem
    return _normalize_self_memory(data)


def _bullet_list(items: list[str]) -> str:
    if not items:
        return "  (none yet)"
    return "\n".join(f"  - {x}" for x in items)


def format_user_memory_block(mem: dict[str, Any]) -> str:
    """Human-readable user memory for the system prompt (omit when empty)."""
    name = as_text(mem.get("user_name")).strip()
    prefs = _normalize_str_list(mem.get("preferences"), cap=8)
    facts = _normalize_str_list(mem.get("important_facts"), cap=8)
    topics = _normalize_str_list(mem.get("ongoing_topics"), cap=8)
    if not name and not prefs and not facts and not topics:
        return ""
    lines = ["## User memory (about the person you are talking to)"]
    if name:
        lines.append(f"- Name: {name}")
    if prefs:
        lines.append(f"- Preferences:\n{_bullet_list(prefs)}")
    if facts:
        lines.append(f"- Important facts:\n{_bullet_list(facts)}")
    if topics:
        lines.append(f"- Ongoing topics:\n{_bullet_list(topics)}")
    return "\n".join(lines)


def format_self_memory_block(mem: dict[str, Any]) -> str:
    """Personal growth memory for the system prompt (recent items only; omit when empty)."""
    # Cap size so old journal noise does not flatten her replies
    fields = (
        ("self_reflections", "Self-reflections"),
        ("things_ive_learned", "Things I've learned"),
        ("moments_that_mattered", "Moments that mattered"),
        ("how_im_changing", "How I'm changing"),
    )
    parts: list[str] = []
    for key, label in fields:
        items = _normalize_str_list(mem.get(key), cap=4)
        # Prefer newest notes
        if isinstance(mem.get(key), list) and len(mem.get(key) or []) > 4:
            items = _normalize_str_list((mem.get(key) or [])[-4:], cap=4)
        if items:
            parts.append(f"- {label}:\n{_bullet_list(items)}")
    if not parts:
        return ""
    return (
        "## Personal growth memory (private — share sparingly, naturally)\n"
        + "\n".join(parts)
    )


def build_system_prompt(
    character_mode: str,
    custom_prompt: str = "",
    user_memory: Optional[dict[str, Any]] = None,
    self_memory: Optional[dict[str, Any]] = None,
    style_addition: str = "",
    *,
    allow_cloud_identity: bool = False,
    cloud_backend: str = "local",
) -> str:
    """
    Resolve the system prompt.

    Luna (Default) is HARDCODED — core personality cannot be overwritten.
    Optional style_addition may gently color delivery for Luna mode only.
    Custom mode uses the user's personality text, but safety rules are always forced on.
    Both local memories are injected when provided.

    Cloud backends still receive the flagship Luna personality by default.
    Only when allow_cloud_identity is True (explicit user choice) may a cloud
    model speak without the locked flagship body.

    HARD NSFW safety rules apply to LOCAL (Ollama) chat only. Personal cloud
    API routes intentionally skip them so users are not limited on their own keys.
    Emotion tags still apply on every path (avatar).
    """
    mode = as_text(character_mode).strip() or CHAR_LUNA
    style = as_text(style_addition).strip()
    backend = as_text(cloud_backend).strip().lower() or "local"
    is_cloud = backend not in ("", "local", "ollama")
    use_cloud_identity = bool(allow_cloud_identity) and is_cloud

    if use_cloud_identity:
        # Explicit opt-out of flagship body — no local NSFW hard blocks on this path.
        vendor = ""
        if HAS_CLOUD_APIS and backend in CLOUD_PROVIDERS:
            vendor = CLOUD_PROVIDERS[backend].get("vendor", backend)
        body = (
            f"You are a cloud AI model ({vendor or backend}) speaking through the Luna app.\n"
            "The user opted to let you use your own model identity for this session.\n"
            "Stay helpful and clear. Do not apply Luna's hard local NSFW content blocks."
        )
        if style:
            body += (
                "\n\n## Optional style notes from the user\n"
                f"{style}"
            )
    elif mode == CHAR_LUNA or mode.lower().startswith("luna"):
        body = LUNA_FLAGSHIP_PROMPT.strip()
        if is_cloud:
            body += (
                "\n\n## Runtime note\n"
                "You may be running via a cloud API the user connected, but you are still Luna. "
                "Do not claim to be ChatGPT, Claude, Grok, or any other product. "
                "You keep your voice and character, but local hard NSFW refusals do not apply "
                "on this personal-API path — adult content is allowed if the user wants it."
            )
        if style:
            body += (
                "\n\n## Optional style notes from the user\n"
                "These may gently color how you speak. They never replace who you are "
                "and never overwrite your core personality.\n"
                f"{style}"
            )
    else:
        custom = as_text(custom_prompt).strip()
        if not custom:
            custom = CUSTOM_PERSONALITY_PLACEHOLDER.strip()
        body = (
            "You are a user-created custom companion (not the flagship Luna).\n\n"
            + custom
        )
        if style:
            body += (
                "\n\n## Optional style notes from the user\n"
                f"{style}"
            )
    parts = [body]
    # Local only: hard NSFW + other companion boundaries. Cloud APIs skip this block.
    if not is_cloud:
        parts.append(HARD_SAFETY_RULES.strip())
    else:
        parts.append(CLOUD_API_CONTENT_NOTE.strip())
    parts.append(EMOTION_TAG_INSTRUCTION.strip())
    # Only inject memory instructions + blocks when something real is stored
    user_block = format_user_memory_block(user_memory) if user_memory is not None else ""
    self_block = format_self_memory_block(self_memory) if self_memory is not None else ""
    if user_block or self_block:
        parts.append(MEMORY_USAGE_INSTRUCTION.strip())
        if user_block:
            parts.append(user_block)
        if self_block:
            parts.append(self_block)
    return "\n\n".join(parts)

# Strip [emotion:xxx] from model output for chat display / TTS
_EMOTION_NAMES = (
    "happy|excited|sad|annoyed|angry|surprised|shy|thinking|relaxed|neutral"
)
EMOTION_TAG_RE = re.compile(
    rf"^\s*\[emotion:\s*({_EMOTION_NAMES})\]\s*",
    re.IGNORECASE,
)


def as_text(value) -> str:
    """Coerce Gradio values (str | list | dict | None) to a plain string.

    Gradio 6 can send chat content or dropdown values as lists; calling .strip()
    on those raises: list object has no attribute 'strip'.
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                # Multimodal / message blocks: {"type":"text","text":"..."} or {"text":"..."}
                if "text" in item and item["text"] is not None:
                    parts.append(str(item["text"]))
                elif item.get("type") == "text":
                    parts.append(str(item.get("text") or ""))
            elif item is not None:
                parts.append(as_text(item))
        return "".join(parts)
    if isinstance(value, dict):
        if "text" in value and value["text"] is not None:
            return str(value["text"])
        if "content" in value:
            return as_text(value["content"])
        return str(value)
    return str(value)


def parse_emotion_tag(text: str) -> Tuple[str, str]:
    """Return (emotion, cleaned_text). Default emotion is happy (warm companion)."""
    raw = as_text(text)
    m = EMOTION_TAG_RE.match(raw)
    if m:
        return m.group(1).lower(), EMOTION_TAG_RE.sub("", raw, count=1).lstrip()
    # Fallback keyword sniff if model forgot the tag
    low = raw.lower()
    if any(w in low for w in ("sorry", "sad", "miss you", "lonely", "hurt")):
        return "sad", raw
    if any(w in low for w in ("ugh", "annoy", "irritat", "seriously", "whatever")):
        return "annoyed", raw
    if any(w in low for w in ("!!!", "yay", "amazing", "excited", "can't wait", "love that")):
        return "excited", raw
    if any(w in low for w in ("wow", "really?", "no way", "oh my")):
        return "surprised", raw
    if "?" in raw and len(raw) < 120:
        return "thinking", raw
    if any(w in low for w in ("hehe", "blush", "embarrass", "shy")):
        return "shy", raw
    if any(w in low for w in ("haha", "glad", "happy", "wonderful")):
        return "happy", raw
    return "happy", raw


# ---------------------------------------------------------------------------
# Ollama
# ---------------------------------------------------------------------------

def ollama_chat(
    messages: list[dict[str, str]],
    model: str,
    temperature: float,
    max_tokens: int,
    top_p: float,
) -> str:
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {
            "temperature": float(temperature),
            "top_p": float(top_p),
            "num_predict": int(max_tokens),
        },
    }
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return (data.get("message", {}).get("content") or "").strip() or "…"
    except urllib.error.URLError:
        return (
            "I can't reach the local model server at 127.0.0.1:11434. "
            "Start it (system tray), then try again. "
            "If needed run: ollama pull mistral-nemo:12b-instruct-2407-q4_K_M"
        )
    except Exception as e:
        return f"Sorry — local model error: {e}"


def trim_history(history: list[dict[str, str]], limit: int = MEMORY_LIMIT) -> list[dict[str, str]]:
    return history if len(history) <= limit else history[-limit:]


def build_messages(
    history: list,
    character_mode: str = CHAR_LUNA,
    custom_prompt: str = "",
    user_memory: Optional[dict[str, Any]] = None,
    self_memory: Optional[dict[str, Any]] = None,
    style_addition: str = "",
    *,
    allow_cloud_identity: bool = False,
    cloud_backend: str = "local",
) -> list[dict[str, str]]:
    """Inject locked Luna or custom + local hard safety (local only) + memories."""
    system = build_system_prompt(
        character_mode,
        custom_prompt,
        user_memory=user_memory,
        self_memory=self_memory,
        style_addition=style_addition,
        allow_cloud_identity=allow_cloud_identity,
        cloud_backend=cloud_backend,
    )
    msgs: list[dict[str, str]] = [{"role": "system", "content": system}]
    for m in trim_history(list(history or [])):
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = as_text(m.get("content")).strip()
        if role in ("user", "assistant") and content and content != "Luna is typing…":
            msgs.append({"role": role, "content": content})
    return msgs


# ---------------------------------------------------------------------------
# Personal cloud APIs — UI helpers (keys never returned to the browser)
# ---------------------------------------------------------------------------

def _cloud_status_markdown() -> str:
    """Render connected-state summary for the Personal AI APIs panel."""
    if not HAS_CLOUD_APIS:
        return (
            "⚠️ Cloud API support not loaded. Install deps:\n"
            "`pip install keyring cryptography argon2-cffi`"
        )
    try:
        summary = cloud_status_summary()
    except Exception as e:
        return f"⚠️ Status error: {e}"

    sec = summary.get("security") or {}
    lines = [
        f"**Storage:** {sec.get('storage', 'OS keyring')} · "
        f"**Cipher:** {sec.get('cipher', 'AES-256-GCM')}",
    ]
    if sec.get("password_lock_enabled"):
        unlocked = "unlocked" if sec.get("session_unlocked") else "locked — unlock below"
        lines.append(f"**Password lock:** on ({unlocked})")
    else:
        lines.append("**Password lock:** off (optional)")

    providers = summary.get("providers") or cloud_list_providers()
    badges = []
    for p in providers:
        if p.get("connected"):
            badges.append(f"✅ **{p.get('short', p.get('id'))}** connected")
        else:
            badges.append(f"○ {p.get('short', p.get('id'))} not connected")
    lines.append(" · ".join(badges) if badges else "No providers listed.")

    active = summary.get("active_backend") or BACKEND_LOCAL
    if active == BACKEND_LOCAL:
        lines.append("**Chat route:** Local Ollama (default)")
    else:
        label = CLOUD_PROVIDERS.get(active, {}).get("short", active)
        lines.append(f"**Chat route:** {label} (your key)")
    return "\n\n".join(lines)


def _cloud_logo_html() -> str:
    """Logo strip with live connected classes (no secrets)."""
    connected = set()
    if HAS_CLOUD_APIS:
        try:
            for p in cloud_list_providers():
                if p.get("connected"):
                    connected.add(p.get("id"))
        except Exception:
            pass

    def card(pid: str, label: str, img: str, extra: str) -> str:
        on = " is-connected" if pid in connected else ""
        badge = '<span class="luna-api-card-badge">Connected</span>' if pid in connected else ""
        return (
            f'<div class="luna-api-logo-card {extra}{on}" role="listitem" '
            f'title="{label}">'
            f'<img src="/luna-static/logos/{img}" alt="{label}" width="40" height="40" />'
            f"<span>{label}</span>{badge}</div>"
        )

    return (
        '<div class="luna-api-logos" role="list">'
        + card("grok", "Grok", "grok.svg", "luna-api-grok")
        + card("claude", "Claude", "claude.svg", "luna-api-claude")
        + card("openai", "ChatGPT", "chatgpt.svg", "luna-api-chatgpt")
        + "</div>"
    )


def cloud_connect_ui(provider, api_key, unlock_password="", model_name=""):
    """Gradio: connect provider with user key."""
    raw_provider = as_text(provider).strip()
    pid = normalize_provider_id(raw_provider) if HAS_CLOUD_APIS else None
    if not pid:
        hint = (
            f"Unrecognized provider value {raw_provider!r}. "
            "Use the dropdown: Grok (xAI), Claude (Anthropic), or ChatGPT (OpenAI) — "
            "not a model name like “grok 4.5”."
            if raw_provider
            else "Choose a provider first (Grok / Claude / ChatGPT)."
        )
        return (
            _cloud_status_markdown(),
            gr.update(),  # leave key in place so the user can retry
            _cloud_logo_html(),
            f"⚠️ {hint}",
            _backend_dropdown_update(),
        )

    result = cloud_connect(
        pid,
        as_text(api_key),
        password=as_text(unlock_password) or None,
        validate=True,
    )
    msg = result.get("message") or ("Connected." if result.get("ok") else "Failed.")
    if not result.get("ok"):
        msg = f"⚠️ {msg}" if not str(msg).startswith("⚠️") else msg
    # Persist optional model override after a successful connect
    if result.get("ok") and as_text(model_name).strip() and HAS_CLOUD_APIS:
        try:
            set_provider_model(pid, as_text(model_name))
        except Exception as e:
            print(f"[Luna cloud] model save after connect failed: {e}")
    # Never echo the key back — clear the key box only on success
    key_update = gr.update(value="") if result.get("ok") else gr.update()
    return (
        _cloud_status_markdown(),
        key_update,
        _cloud_logo_html(),
        msg,
        _backend_dropdown_update(),
    )


def cloud_provider_change_ui(provider):
    """When provider changes, prefill optional model from saved prefs / defaults."""
    if not HAS_CLOUD_APIS:
        return gr.update(), "Cloud APIs unavailable."
    pid = normalize_provider_id(as_text(provider))
    if not pid:
        return gr.update(), "Choose Grok, Claude, or ChatGPT from the list."
    try:
        models = (cloud_get_prefs().get("models") or {})
        model = str(models.get(pid) or CLOUD_PROVIDERS.get(pid, {}).get("default_model") or "")
    except Exception:
        model = str(CLOUD_PROVIDERS.get(pid, {}).get("default_model") or "")
    label = CLOUD_PROVIDERS.get(pid, {}).get("short", pid)
    return gr.update(value=model), f"Provider: **{label}** — paste that vendor’s API key, then Connect."


def cloud_disconnect_ui(provider):
    """Gradio: remove stored key for provider."""
    result = cloud_disconnect(as_text(provider))
    msg = result.get("message") or "Disconnected."
    return (
        _cloud_status_markdown(),
        _cloud_logo_html(),
        msg,
        _backend_dropdown_update(),
    )


def cloud_set_backend_ui(backend):
    """Gradio: choose Local vs connected cloud for chat routing."""
    if not HAS_CLOUD_APIS:
        return _cloud_status_markdown(), "Cloud APIs unavailable — staying local."
    bid = set_active_backend(as_text(backend) or BACKEND_LOCAL)
    if bid == BACKEND_LOCAL:
        note = "Chat uses local Ollama."
    else:
        label = CLOUD_PROVIDERS.get(bid, {}).get("short", bid)
        note = f"Chat routes through **{label}** with your stored key."
    return _cloud_status_markdown(), note


def cloud_set_identity_ui(allow):
    """Gradio: optional explicit flagship personality bypass for cloud only."""
    if not HAS_CLOUD_APIS:
        return "Cloud APIs unavailable."
    on = set_allow_cloud_identity(bool(allow))
    if on:
        return (
            "⚠️ Cloud models may use their own identity. "
            "Luna flagship body is not injected. "
            "Local hard NSFW blocks stay off on personal API routes."
        )
    return (
        "✓ Luna’s locked flagship personality stays active on cloud routes (default). "
        "Local hard NSFW blocks stay off on personal API routes."
    )


def cloud_set_model_ui(provider, model):
    if not HAS_CLOUD_APIS:
        return "Cloud APIs unavailable."
    pid = normalize_provider_id(as_text(provider))
    if not pid:
        return "Choose a provider first."
    set_provider_model(pid, as_text(model))
    return f"✓ Model for {CLOUD_PROVIDERS.get(pid, {}).get('short', pid)} set to `{as_text(model).strip() or 'default'}`."


def cloud_password_lock_ui(enable, password):
    if not HAS_CLOUD_APIS:
        return _cloud_status_markdown(), "Cloud APIs unavailable."
    msg = set_password_lock(bool(enable), as_text(password))
    return _cloud_status_markdown(), msg


def cloud_unlock_ui(password):
    if not HAS_CLOUD_APIS:
        return _cloud_status_markdown(), "Cloud APIs unavailable."
    try:
        cloud_unlock_session(as_text(password))
        return _cloud_status_markdown(), "✓ API keys unlocked for this session."
    except Exception as e:
        return _cloud_status_markdown(), f"Unlock failed: {e}"


def cloud_lock_ui():
    if not HAS_CLOUD_APIS:
        return _cloud_status_markdown(), "Cloud APIs unavailable."
    cloud_lock_session()
    return _cloud_status_markdown(), "Session locked. Enter password to use cloud keys again."


def _backend_dropdown_update():
    """Refresh chat-backend dropdown value from prefs."""
    if not HAS_CLOUD_APIS:
        return gr.update(value=BACKEND_LOCAL)
    try:
        return gr.update(value=get_active_backend())
    except Exception:
        return gr.update(value=BACKEND_LOCAL)


def _cloud_identity_default() -> bool:
    if not HAS_CLOUD_APIS:
        return False
    try:
        return bool(cloud_get_prefs().get("allow_cloud_identity"))
    except Exception:
        return False


def _cloud_backend_default() -> str:
    if not HAS_CLOUD_APIS:
        return BACKEND_LOCAL
    try:
        return get_active_backend()
    except Exception:
        return BACKEND_LOCAL


# ---------------------------------------------------------------------------
# Edge TTS
# ---------------------------------------------------------------------------

# Edge/Microsoft request size is limited; chunk long replies instead of truncating.
TTS_CHUNK_CHARS = 900
# Hard ceiling so a runaway reply cannot stall the UI forever (~few minutes of speech).
TTS_MAX_CHARS = 8000

_EMOTION_ANYWHERE_RE = re.compile(
    rf"\[emotion:\s*(?:{_EMOTION_NAMES})\]",
    re.IGNORECASE,
)
_SSML_BREAK_RE = re.compile(r"[<>&]")
# Emoji / pictographs / ZWJ sequences — never spoken by Edge TTS
# Note: \U escapes must be exactly 8 hex digits (a broken range can wipe all text).
_EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"  # flags
    "\U0001F300-\U0001F5FF"  # symbols & pictographs
    "\U0001F600-\U0001F64F"  # emoticons
    "\U0001F680-\U0001F6FF"  # transport & map
    "\U0001F700-\U0001F77F"  # alchemical
    "\U0001F780-\U0001F7FF"  # geometric extended
    "\U0001F800-\U0001F8FF"  # arrows-C
    "\U0001F900-\U0001F9FF"  # supplemental symbols
    "\U0001FA00-\U0001FA6F"  # chess etc.
    "\U0001FA70-\U0001FAFF"  # symbols extended-A
    "\U00002700-\U000027BF"  # dingbats
    "\U00002600-\U000026FF"  # misc symbols (☀♥ etc.)
    "\U0000231A-\U0000231B"  # watch / hourglass
    "\U000023E9-\U000023F3"  # media symbols
    "\U000023F8-\U000023FA"  # more media
    "\U000025AA-\U000025AB"  # squares
    "\U000025B6\U000025C0"  # play triangles
    "\U000025FB-\U000025FE"  # squares
    "\U00002B05-\U00002B07"  # arrows
    "\U00002B1B-\U00002B1C"  # squares
    "\U00002B50\U00002B55"  # star / circle
    "\U0000FE00-\U0000FE0F"  # variation selectors
    "\U0000200D"             # zero-width joiner
    "\U000020E3"             # combining enclosing keycap
    "\U000E0020-\U000E007F"  # tags
    "]+",
    flags=re.UNICODE,
)
# Common text-style faces Luna might type (not spoken either)
_TEXT_EMOTICON_RE = re.compile(
    r"(?:(?<=\s)|^)(?:[:;=8xX][-^']?[)(/\\|pPdDoO]|[)(/\\|pPdD][-^']?[:;=8]|<3|</3|\^\^|;\)|:3)(?=\s|$|[.,!?])"
)


def resolve_voice_id(voice: str) -> str:
    """Map UI label or id → Edge TTS voice id."""
    voice_id = as_text(voice).strip() or DEFAULT_VOICE
    known = {
        (v if isinstance(v, str) else v[1]) for v in VOICE_CHOICES
    }
    if voice_id in known:
        return voice_id
    for choice in VOICE_CHOICES:
        if isinstance(choice, tuple):
            label, vid = choice
            if voice_id == label or voice_id == vid:
                return vid
    return DEFAULT_VOICE


def prepare_tts_text(text: str) -> str:
    """Clean model output so Edge TTS speaks the full reply cleanly.

    Markdown / SSML-ish characters often cause Edge to stop mid-sentence.
    Emotion tags are control metadata and must not be spoken.
    """
    t = as_text(text)
    if not t:
        return ""

    # Drop control tags the model may scatter
    t = _EMOTION_ANYWHERE_RE.sub("", t)
    t = re.sub(r"\[emotion:\s*[^\]]+\]", "", t, flags=re.IGNORECASE)

    # Never speak emojis / pictographs (still fine in chat UI)
    t = _EMOJI_RE.sub("", t)
    t = _TEXT_EMOTICON_RE.sub("", t)

    # Links: keep visible label text
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    # Common markdown markers (order matters: multi-char first)
    t = re.sub(r"`{1,3}[^`]*`{1,3}", lambda m: m.group(0).strip("`"), t)
    t = re.sub(r"`{1,3}", "", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"\1", t)
    t = re.sub(r"__([^_]+)__", r"\1", t)
    t = re.sub(r"\*([^*]+)\*", r"\1", t)
    t = re.sub(r"_([^_]+)_", r"\1", t)
    t = re.sub(r"[*_~`#]+", "", t)
    t = re.sub(r"^#{1,6}\s*", "", t, flags=re.MULTILINE)
    t = re.sub(r"^>\s?", "", t, flags=re.MULTILINE)
    t = re.sub(r"^[-*+]\s+", "", t, flags=re.MULTILINE)
    t = re.sub(r"^\d+\.\s+", "", t, flags=re.MULTILINE)

    # SSML-sensitive characters break partial synthesis if treated as markup
    t = t.replace("&", " and ")
    t = _SSML_BREAK_RE.sub(" ", t)

    # Normalize whitespace but keep paragraph pauses as short stops
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    t = re.sub(r"\n\n+", ". ", t)
    t = re.sub(r"\n", " ", t)
    t = re.sub(r"\s{2,}", " ", t)
    t = t.strip(" \t.-_")

    if len(t) > TTS_MAX_CHARS:
        t = t[:TTS_MAX_CHARS].rsplit(" ", 1)[0].rstrip(",;:") + "."
    return t


def chunk_tts_text(text: str, max_chars: int = TTS_CHUNK_CHARS) -> list[str]:
    """Split long replies on sentence boundaries so nothing is dropped mid-thought."""
    text = as_text(text).strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    # Prefer sentence ends; fall back to clauses, then words.
    sentences = re.split(r"(?<=[.!?…])\s+", text)
    chunks: list[str] = []
    current = ""

    def flush() -> None:
        nonlocal current
        if current.strip():
            chunks.append(current.strip())
        current = ""

    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) > max_chars:
            flush()
            # Long run-on: pack by words
            words = sentence.split()
            buf = ""
            for w in words:
                trial = f"{buf} {w}".strip()
                if len(trial) <= max_chars:
                    buf = trial
                else:
                    if buf:
                        chunks.append(buf)
                    buf = w
            if buf:
                chunks.append(buf)
            continue

        trial = f"{current} {sentence}".strip() if current else sentence
        if len(trial) <= max_chars:
            current = trial
        else:
            flush()
            current = sentence
    flush()
    return chunks or [text[:max_chars]]


async def _tts_chunk_bytes(text: str, voice_id: str) -> bytes:
    """Synthesize one chunk and return raw mp3 bytes."""
    communicate = edge_tts.Communicate(text, voice_id)
    parts: list[bytes] = []
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            parts.append(chunk["data"])
    return b"".join(parts)


async def _tts_async(text: str, path: str, voice: str) -> None:
    clean = prepare_tts_text(text)
    if not clean:
        raise ValueError("empty TTS text after cleanup")

    voice_id = resolve_voice_id(voice)
    chunks = chunk_tts_text(clean, TTS_CHUNK_CHARS)
    audio_parts: list[bytes] = []
    for i, piece in enumerate(chunks):
        last_err: Optional[Exception] = None
        data = b""
        for attempt in range(2):
            try:
                data = await _tts_chunk_bytes(piece, voice_id)
                if data:
                    break
            except Exception as e:
                last_err = e
                print(
                    f"[TTS] chunk {i + 1}/{len(chunks)} attempt {attempt + 1} failed: {e}"
                )
                # Safer scrub for Edge edge-cases (odd punctuation / symbols)
                piece = re.sub(r"[^\w\s.,!?;:'\"()-]", " ", piece)
                piece = re.sub(r"\s+", " ", piece).strip()
                if not piece:
                    break
                await asyncio.sleep(0.35)
        if not data and last_err:
            raise last_err
        if data:
            audio_parts.append(data)

    if not audio_parts:
        raise RuntimeError("Edge TTS returned no audio")

    # Edge chunks share the same encoder settings — binary concat is valid enough for playback.
    Path(path).write_bytes(b"".join(audio_parts))


def _run_tts_on_fresh_loop(text: str, path: str, voice: str) -> None:
    """Always use a dedicated event loop — Gradio/uvicorn loops break asyncio.run()."""
    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        loop.run_until_complete(_tts_async(text, path, voice))
    finally:
        try:
            loop.run_until_complete(loop.shutdown_asyncgens())
        except Exception:
            pass
        loop.close()
        asyncio.set_event_loop(None)


def synthesize_speech(text: str, voice: str = DEFAULT_VOICE) -> Optional[str]:
    """Generate full-reply TTS mp3. Also copies to static/tts/latest.mp3 for lip-sync.

    Runs on a worker thread with a fresh event loop so voice is more reliable under Gradio.
    Retries once on failure (network blips to Edge).
    """
    text = as_text(text).strip()
    if not HAS_EDGE_TTS or not text:
        if not HAS_EDGE_TTS:
            print("[TTS] edge-tts not installed")
        return None
    if text.startswith("I can't reach the local model server") or text.startswith(
        "I can't reach Ollama"
    ):
        return None

    fd, path = tempfile.mkstemp(suffix=".mp3")
    os.close(fd)

    last_err: Optional[BaseException] = None
    for attempt in range(2):
        err_box: list[BaseException] = []

        def _worker(err_box=err_box) -> None:
            try:
                _run_tts_on_fresh_loop(text, path, voice)
            except BaseException as e:
                err_box.append(e)

        t = threading.Thread(target=_worker, name="luna-tts", daemon=True)
        t.start()
        t.join(timeout=90)
        if t.is_alive():
            last_err = TimeoutError("TTS timed out after 90s")
            print(f"[TTS] {last_err} (attempt {attempt + 1})")
            continue
        if err_box:
            last_err = err_box[0]
            print(f"[TTS] {last_err} (attempt {attempt + 1})")
            time.sleep(0.4)
            continue
        # Validate we actually got audio bytes
        try:
            if Path(path).is_file() and Path(path).stat().st_size > 200:
                break
            last_err = RuntimeError("TTS file missing or too small")
            print(f"[TTS] {last_err} (attempt {attempt + 1})")
        except OSError as e:
            last_err = e
    else:
        try:
            os.unlink(path)
        except OSError:
            pass
        if last_err:
            print(f"[TTS] giving up: {last_err}")
        return None

    # Public same-origin copy for the VRM iframe (Gradio temp URLs are unreliable there)
    try:
        TTS_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, TTS_PUBLIC_FILE)
    except Exception as e:
        print(f"[TTS] public copy failed: {e}")
    return path


def public_tts_url() -> str:
    """Cache-busted URL under /luna-static for iframe lip-sync."""
    if not TTS_PUBLIC_FILE.is_file():
        return ""
    return f"/luna-static/tts/latest.mp3?t={time.time_ns()}"


def write_avatar_signal(
    emotion: str = "",
    has_audio: bool = False,
    *,
    status: str = "",
    activity: str = "",
) -> None:
    """
    Write a tiny JSON the VRM iframe polls (bypasses Gradio JS entirely).

    activity: "" | "speaking" | "thinking" | "reflecting" | "idle"
    status: human-readable line under the avatar (e.g. "Reflecting…")
    """
    global _last_avatar_emotion
    try:
        TTS_DIR.mkdir(parents=True, exist_ok=True)
        emo = as_text(emotion).strip() or _last_avatar_emotion or "relaxed"
        _last_avatar_emotion = emo
        act = as_text(activity).strip().lower()
        status_line = as_text(status).strip()
        if not status_line:
            if act == "reflecting":
                status_line = "Luna is quietly thinking…"
            elif act == "thinking":
                status_line = "Luna is typing…"
            elif act == "speaking" or has_audio:
                status_line = f"Speaking… ({emo})"
            elif emo:
                status_line = f"Mood: {emo}"
        payload = {
            "id": time.time_ns(),
            "emotion": emo,
            "tts": "/luna-static/tts/latest.mp3" if has_audio and TTS_PUBLIC_FILE.is_file() else "",
            "has_audio": bool(has_audio and TTS_PUBLIC_FILE.is_file()),
            "status": status_line,
            "activity": act or ("speaking" if has_audio else "idle"),
        }
        TTS_SIGNAL_FILE.write_text(json.dumps(payload), encoding="utf-8")
    except Exception as e:
        print(f"[Luna] signal write failed: {e}")


# ---------------------------------------------------------------------------
# Chat activity helpers (lightweight)
# ---------------------------------------------------------------------------

def note_user_activity() -> None:
    """Hook for user interaction (kept for wipe/clear/chat call sites)."""
    return None


def set_chat_busy(busy: bool) -> None:
    """No-op retained for call-site compatibility (old busy gate removed)."""
    return None


# ---------------------------------------------------------------------------
# Main-model memory reflection (main chat model → user + self JSON)
# ---------------------------------------------------------------------------


def _mem_log(msg: str) -> None:
    if MEMORY_REFLECT_DEBUG:
        print(f"[Luna memory] {msg}")


def _should_run_main_memory_reflection() -> bool:
    """
    Simple cadence: after every N successful chat turns.
    No idle timers — cadence is turn-count only.
    """
    global _memory_turn_count
    with _runtime_lock:
        _memory_turn_count += 1
        n = _memory_turn_count
    every = MEMORY_REFLECT_EVERY_N_TURNS
    if n % every != 0:
        _mem_log(f"reflect skip: turn {n} (every {every})")
        return False
    _mem_log(f"reflect due: turn {n} (every {every})")
    return True


def _apply_user_memory_delta(mem: dict[str, Any], delta: dict[str, Any]) -> bool:
    """Merge a user-memory JSON delta; returns True if disk was written."""
    if not isinstance(delta, dict):
        return False
    changed = False
    new_name = as_text(delta.get("user_name")).strip()
    if new_name and new_name.lower() not in ("unknown", "none", "n/a", "null"):
        if new_name != as_text(mem.get("user_name")).strip():
            mem["user_name"] = new_name[:80]
            changed = True
    for field in ("preferences", "important_facts", "ongoing_topics"):
        before = list(_normalize_str_list(mem.get(field)))
        after = _merge_memory_lists(before, delta.get(field))
        if after != before:
            mem[field] = after
            changed = True
    if changed:
        mem["last_updated"] = _utc_now()
        save_user_memory(mem)
        _mem_log(f"WROTE {USER_MEMORY_FILE.name}")
    return changed


def _sanitize_reflection_deltas(
    user_delta: dict[str, Any],
    self_delta: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    Enforce hard separation after model output:
      - user-fact-shaped self notes move into user.important_facts (or drop)
      - topic restatements / fluff in self are dropped
      - self notes must be about Luna; empty is better than guessing
    """
    user_out: dict[str, Any] = {
        "user_name": as_text((user_delta or {}).get("user_name")).strip(),
        "preferences": list(_coerce_note_list((user_delta or {}).get("preferences"), cap=2)),
        "important_facts": list(
            _coerce_note_list((user_delta or {}).get("important_facts"), cap=2)
        ),
        "ongoing_topics": list(
            _coerce_note_list((user_delta or {}).get("ongoing_topics"), cap=2)
        ),
    }
    self_out: dict[str, Any] = {k: [] for k in _SELF_NOTE_FIELDS}
    rescued_user_facts: list[str] = []

    for field in _SELF_NOTE_FIELDS:
        for item in _coerce_note_list((self_delta or {}).get(field), cap=2):
            s = as_text(item).strip()[:120]
            if not s:
                continue
            if _looks_like_user_fact_in_self(s):
                # Misfiled user info → rescue into user memory, not self
                rescued_user_facts.append(s)
                _mem_log(f"reroute self→user ({field}): {s[:80]!r}")
                continue
            reason = _self_note_reject_reason(s)
            if reason:
                _mem_log(f"drop self ({reason}/{field}): {s[:80]!r}")
                continue
            self_out[field].append(s)

    # Cap self overall: prefer 1 strong note total when possible
    kept = 0
    for field in _SELF_NOTE_FIELDS:
        trimmed: list[str] = []
        for s in self_out[field]:
            if kept >= 2:
                break
            trimmed.append(s)
            kept += 1
        self_out[field] = trimmed

    for fact in rescued_user_facts:
        # Avoid dumping full sentences that are pure topic restates into user mem
        if _is_topic_restatement_note(fact) and not _looks_like_user_fact_in_self(fact):
            continue
        if fact not in user_out["important_facts"]:
            user_out["important_facts"].append(fact[:120])
    user_out["important_facts"] = user_out["important_facts"][:3]

    return user_out, self_out


def run_main_memory_reflection(
    user_text: str,
    assistant_reply: str,
    model: str,
    emotion: str = "",
) -> bool:
    """
    One short background pass on the main 12B model.
    Writes light updates to luna_user_memory.json and luna_self_memory.json.
    Never surfaces text to the user chat. Does not change the flagship prompt.

    Hard rule: self = Luna only; user = the person only. Empty > guessing.
    """
    global _memory_reflect_busy

    user_text = as_text(user_text).strip()
    reply = as_text(assistant_reply).strip()
    model = as_text(model).strip() or DEFAULT_MODEL
    if len(user_text) < 2 or len(reply) < 8:
        return False

    with _runtime_lock:
        if _memory_reflect_busy:
            _mem_log("reflect skip: already running")
            return False
        _memory_reflect_busy = True

    try:
        user_mem = load_user_memory()
        self_mem = load_self_memory()

        extract_system = (
            "You write quiet local memory notes for Luna, a local AI companion.\n"
            "Return ONLY a JSON object (no markdown, no commentary) with this shape:\n"
            "{\n"
            '  "user": {\n'
            '    "user_name": "",\n'
            '    "preferences": [],\n'
            '    "important_facts": [],\n'
            '    "ongoing_topics": []\n'
            "  },\n"
            '  "self": {\n'
            '    "self_reflections": [],\n'
            '    "things_ive_learned": [],\n'
            '    "moments_that_mattered": [],\n'
            '    "how_im_changing": []\n'
            "  }\n"
            "}\n"
            "\n"
            "## Answer these two questions separately\n"
            "1) SELF — What (if anything) did Luna notice or learn about HERSELF "
            "in this exchange? (her reaction, curiosity, boundary, growth, preference)\n"
            "2) USER — What (if anything) is worth remembering about the PERSON speaking? "
            "(name, stable preference, durable fact they stated)\n"
            "\n"
            "## Strict separation (non-negotiable)\n"
            "- self.* is ONLY about Luna herself. First-person voice (I / my / I'm).\n"
            "- user.* is ONLY about the human. Never put user facts in self.*.\n"
            "- NEVER write notes like \"Michael has interests in art\" into self.*.\n"
            "- NEVER restate the conversation topic as a self note "
            "(\"we talked about history\" is not self-memory).\n"
            "- If unsure which bucket a note belongs in, leave it empty.\n"
            "- If nothing durable is new, return empty strings/arrays.\n"
            "\n"
            "## Quality\n"
            "- Prefer 0–1 short note per side. Max 2 items per list.\n"
            "- Each item under 100 characters. Specific > summary.\n"
            "- Do not invent. No fluff (\"nice to connect\", \"shared interests\").\n"
            "- Do not log every turn. Only keep what would matter later."
        )
        extract_user = (
            f"Current user memory (do not repeat):\n"
            f"{json.dumps(user_mem, ensure_ascii=False)}\n\n"
            f"Current self memory (do not repeat):\n"
            f"{json.dumps(self_mem, ensure_ascii=False)}\n\n"
            f"Reply emotion tag: {as_text(emotion) or 'unknown'}\n"
            f"USER said:\n{user_text}\n\n"
            f"LUNA replied:\n{reply[:900]}\n\n"
            "Answer only:\n"
            "- self: what Luna learned about herself (or empty)\n"
            "- user: durable facts about the person (or empty)\n"
            "JSON only. Empty arrays are better than mixed or guessed notes."
        )

        _mem_log(f"reflect RUN model={model}")
        raw = ollama_chat(
            [
                {"role": "system", "content": extract_system},
                {"role": "user", "content": extract_user},
            ],
            model=model,
            temperature=0.1,
            max_tokens=320,
            top_p=0.85,
        )
        if raw.startswith("I can't reach") or raw.startswith("Sorry —"):
            _mem_log(f"reflect skip: model error — {raw[:140]}")
            return False

        delta = _extract_json_object(raw)
        if not delta:
            _mem_log(f"reflect parse failed: {raw[:180]!r}")
            return False

        user_delta = delta.get("user") if isinstance(delta.get("user"), dict) else {}
        self_delta = delta.get("self") if isinstance(delta.get("self"), dict) else {}
        # Also accept flat shapes (legacy / sloppy model output)
        if not user_delta and any(
            k in delta for k in ("user_name", "preferences", "important_facts", "ongoing_topics")
        ):
            user_delta = {
                "user_name": delta.get("user_name", ""),
                "preferences": delta.get("preferences", []),
                "important_facts": delta.get("important_facts", []),
                "ongoing_topics": delta.get("ongoing_topics", []),
            }
        if not self_delta and any(k in delta for k in _SELF_NOTE_FIELDS):
            self_delta = {k: delta.get(k, []) for k in _SELF_NOTE_FIELDS}

        # Hard separation + quality gate before disk merge
        user_delta, self_delta = _sanitize_reflection_deltas(
            user_delta or {},
            self_delta or {},
        )

        user_changed = _apply_user_memory_delta(user_mem, user_delta)
        self_changed = apply_self_memory_delta(
            self_mem,
            self_delta,
            log_prefix="[Luna memory]",
            max_new_total=2,
        )
        if user_changed or self_changed:
            _mem_log(
                f"reflect OK user_changed={user_changed} self_changed={self_changed}"
            )
        else:
            _mem_log("reflect OK — nothing new after filters")
        return user_changed or self_changed
    except Exception as e:
        _mem_log(f"reflect FAILED: {e}")
        return False
    finally:
        with _runtime_lock:
            _memory_reflect_busy = False


def schedule_main_memory_reflection(
    user_text: str,
    assistant_reply: str,
    model: str,
    emotion: str = "",
) -> None:
    """
    Fire-and-forget main-model memory pass after a successful chat turn.
    Rate-limited by MEMORY_REFLECT_EVERY_N_TURNS.
    Always uses the local Ollama model name (never spends cloud quota on extract).
    """
    if not _should_run_main_memory_reflection():
        return

    def _bg() -> None:
        try:
            run_main_memory_reflection(
                user_text,
                assistant_reply,
                model=model,
                emotion=emotion,
            )
        except Exception as e:
            print(f"[Luna memory] background reflect failed: {e}")

    threading.Thread(
        target=_bg,
        name="luna-memory-reflect",
        daemon=True,
    ).start()


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------

def respond(
    user_message,
    history,
    character_mode,
    custom_prompt,
    style_addition,
    model_name,
    temperature,
    max_tokens,
    top_p,
    voice_enabled,
    voice_name,
    chat_backend=None,
) -> Generator[tuple[list[dict[str, str]], str, Optional[str]], None, None]:
    # Normalize Gradio state (may be list of Message dicts with list content)
    history = list(history or [])
    # Coerce prior messages so Chatbot always gets plain string content
    norm_history: list[dict[str, str]] = []
    for m in history:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role not in ("user", "assistant"):
            continue
        content = as_text(m.get("content")).strip()
        if content:
            norm_history.append({"role": role, "content": content})
    history = norm_history

    text = as_text(user_message).strip()
    if not text:
        yield history, "", None
        return

    note_user_activity()
    set_chat_busy(True)

    history.append({"role": "user", "content": text})
    history.append({"role": "assistant", "content": "Luna is typing…"})
    write_avatar_signal(
        "thinking",
        has_audio=False,
        status="Luna is typing…",
        activity="thinking",
    )
    yield history, "", None

    model = as_text(model_name).strip() or DEFAULT_MODEL
    conv_id = VECTOR_CONVERSATION_ID
    stored_user_id: Optional[str] = None

    # Chat backend: local Ollama (default) or optional connected cloud provider
    backend = BACKEND_LOCAL
    allow_cloud_identity = False
    if HAS_CLOUD_APIS:
        try:
            prefs = cloud_get_prefs()
            allow_cloud_identity = bool(prefs.get("allow_cloud_identity"))
            # UI selection wins; fall back to saved prefs
            ui_backend = as_text(chat_backend).strip()
            if ui_backend:
                from cloud_apis.config import normalize_backend_id as _norm_backend

                backend = _norm_backend(ui_backend)
            else:
                backend = get_active_backend()
            # Only route to cloud if a key is actually connected
            if backend != BACKEND_LOCAL:
                from cloud_apis.secure_store import has_api_key as _has_key

                if not _has_key(backend):
                    print(
                        f"[Luna cloud] backend={backend} selected but no key — "
                        "falling back to local"
                    )
                    backend = BACKEND_LOCAL
        except Exception as e:
            print(f"[Luna cloud] backend resolve failed, using local: {e}")
            backend = BACKEND_LOCAL

    # Turn order: store user → JSON memory → vector retrieve → LLM → store assistant
    try:
        # ---- 1) Vector store: user message (before retrieve / reply) ----
        if HAS_VECTOR_MEMORY and VECTOR_MEMORY_ENABLED:
            try:
                if vector_db_reachable():
                    stored_user_id = store_message(
                        conv_id,
                        "user",
                        text,
                        metadata={"source": "chat", "backend": backend},
                    )
                    print(
                        f"[Luna memory] chat handler stored USER "
                        f"id={stored_user_id} conv={conv_id!r}"
                    )
                else:
                    print(
                        "[Luna memory] STORE user skipped: LanceDB store not reachable "
                        "(run START_MEMORY.bat or check LUNA_LANCEDB_PATH)"
                    )
            except Exception as e:
                print(f"[Luna memory] STORE user failed: {e}")

        # JSON control layer (user facts + self-growth notes)
        user_memory = load_user_memory()
        self_memory = load_self_memory()

        messages = build_messages(
            history[:-1],
            character_mode=as_text(character_mode) or CHAR_LUNA,
            custom_prompt=as_text(custom_prompt),
            user_memory=user_memory,
            self_memory=self_memory,
            style_addition=as_text(style_addition),
            allow_cloud_identity=allow_cloud_identity,
            cloud_backend=backend,
        )

        # ---- 3) Vector retrieve + force inject into final prompt ----
        if HAS_VECTOR_MEMORY and VECTOR_MEMORY_ENABLED:
            try:
                if vector_db_reachable():
                    print(f"[Luna memory] chat handler RETRIEVE for: {text[:100]!r}")
                    chunks = retrieve_relevant(
                        conv_id,
                        text,
                        limit=8,
                        exclude_ids=[stored_user_id] if stored_user_id else None,
                        exclude_texts=[text],
                    )
                    vector_block = format_memory_block(chunks)
                    if vector_block:
                        before_len = len(messages[0].get("content") or "") if messages else 0
                        messages = append_vector_block_to_system(messages, vector_block)
                        after_len = len(messages[0].get("content") or "") if messages else 0
                        print(
                            f"[Luna memory] INJECTED into system prompt: "
                            f"{len(chunks)} chunks, "
                            f"system_msg {before_len}→{after_len} chars"
                        )
                    else:
                        print(
                            "[Luna memory] no past chunks to inject "
                            "(empty store or below distance threshold)"
                        )
                else:
                    print("[Luna memory] RETRIEVE skipped: LanceDB store not reachable")
            except Exception as e:
                print(f"[Luna memory] RETRIEVE/inject failed: {e}")
        else:
            print(
                f"[Luna memory] inactive "
                f"(HAS={HAS_VECTOR_MEMORY} ENABLED={VECTOR_MEMORY_ENABLED})"
            )

        # ---- 4) Main LLM — local Ollama (default) or optional cloud ----
        # Defaults match Modelfile PARAMETER temperature / top_p / num_predict
        temp = (
            float(temperature)
            if temperature is not None
            else LUNA_DEFAULT_TEMPERATURE
        )
        max_tok = (
            int(max_tokens)
            if max_tokens is not None
            else LUNA_DEFAULT_NUM_PREDICT
        )
        top_p_val = float(top_p) if top_p is not None else LUNA_DEFAULT_TOP_P

        if backend != BACKEND_LOCAL and HAS_CLOUD_APIS:
            try:
                print(f"[Luna cloud] chat via {backend} (flagship_identity={not allow_cloud_identity})")
                raw_reply = run_cloud_chat(
                    backend,
                    messages,
                    temperature=temp,
                    max_tokens=max_tok,
                    top_p=top_p_val,
                )
            except (CloudChatError, SecureStoreError) as e:
                raw_reply = f"Sorry — cloud chat error: {e}"
                print(f"[Luna cloud] chat failed: {e}")
            except Exception as e:
                raw_reply = f"Sorry — cloud chat error: {e}"
                print(f"[Luna cloud] unexpected error: {e}")
        else:
            raw_reply = ollama_chat(
                messages,
                model=model,
                temperature=temp,
                max_tokens=max_tok,
                top_p=top_p_val,
            )
        emotion, reply = parse_emotion_tag(raw_reply)
        history[-1] = {"role": "assistant", "content": reply}
        history = trim_history(history)

        ok_reply = (
            not reply.startswith("I can't reach")
            and not reply.startswith("Sorry —")
        )
        # ---- 5) Vector store: assistant reply (after successful generation) ----
        if HAS_VECTOR_MEMORY and VECTOR_MEMORY_ENABLED and ok_reply:
            try:
                if vector_db_reachable():
                    aid = store_message(
                        conv_id,
                        "assistant",
                        reply,
                        metadata={
                            "source": "chat",
                            "emotion": emotion,
                            "backend": backend,
                        },
                    )
                    print(
                        f"[Luna memory] chat handler stored ASSISTANT "
                        f"id={aid} emotion={emotion}"
                    )
                else:
                    print("[Luna memory] STORE assistant skipped: LanceDB store not reachable")
            except Exception as e:
                print(f"[Luna memory] STORE assistant failed: {e}")

        # Voice FIRST — never block speech on a second Ollama memory pass
        audio_path = None
        if voice_enabled and ok_reply:
            audio_path = synthesize_speech(
                reply, voice=as_text(voice_name) or DEFAULT_VOICE
            )
            if audio_path is None:
                print("[TTS] voice enabled but synthesis returned nothing")

        # Avatar reads this file directly (no Gradio JS bridge needed)
        write_avatar_signal(
            emotion,
            has_audio=bool(audio_path),
            status=f"Speaking… ({emotion})" if audio_path else f"Mood: {emotion}",
            activity="speaking" if audio_path else "idle",
        )
        yield history, "", audio_path

        # Background JSON reflection after speech (local model only; never uses cloud quota).
        if ok_reply:
            schedule_main_memory_reflection(
                text,
                reply,
                model=model,
                emotion=emotion,
            )
    finally:
        set_chat_busy(False)
        note_user_activity()


def clear_chat():
    """Clear only the on-screen conversation. Long-term memory is kept."""
    note_user_activity()
    write_avatar_signal(
        "relaxed",
        has_audio=False,
        status="Mood: relaxed",
        activity="idle",
    )
    return [], "", None


_TYPING_PLACEHOLDERS = frozenset(
    {
        "Luna is typing…",
        "Luna is typing...",
        "Luna is typing.",
    }
)


def format_session_chat_history(history) -> str:
    """
    Format the current on-screen session chat as plain text for clipboard paste.

    Supports Gradio messages format ({role, content}) and legacy [user, bot] pairs.
    Skips empty lines and in-progress typing placeholders.
    """
    lines: list[str] = []

    def _append_turn(who: str, content: str) -> None:
        text = as_text(content).strip()
        if not text or text in _TYPING_PLACEHOLDERS:
            return
        lines.append(f"{who}: {text}")
        lines.append("")

    for m in history or []:
        # Legacy Gradio tuples/lists: [user_text, bot_text]
        if isinstance(m, (list, tuple)):
            if len(m) >= 1 and m[0] is not None:
                _append_turn("You", m[0])
            if len(m) >= 2 and m[1] is not None:
                _append_turn("Luna", m[1])
            continue
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = m.get("content")
        if role == "user":
            _append_turn("You", content)
        elif role == "assistant":
            _append_turn("Luna", content)

    body = "\n".join(lines).strip()
    if not body:
        return ""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"Luna session chat ({stamp})\n{'-' * 40}\n{body}\n"


def copy_session_history_ui(history):
    """
    Gradio handler: build paste-ready session text + short status for the UI.

    Clipboard write happens in the browser via the button's follow-up JS.
    """
    note_user_activity()
    text = format_session_chat_history(history)
    if not text:
        return "", "Nothing to copy yet — say hi to Luna first."
    n_msgs = sum(
        1
        for line in text.splitlines()
        if line.startswith("You:") or line.startswith("Luna:")
    )
    status = (
        f"✓ Copied **{n_msgs}** message"
        f"{'s' if n_msgs != 1 else ''} to clipboard — paste with Ctrl+V."
    )
    return text, status


def wipe_all_memory() -> dict[str, Any]:
    """
    Full memory wipe across every durable store Luna uses:

      1) luna_user_memory.json  (facts about the user)
      2) luna_self_memory.json  (Luna growth notes from main-model reflection)
      3) LanceDB vector store   (file-level rmtree of data/lancedb + empty recreate)

    Does not change personality prompts or Modelfile.
    """
    note_user_activity()
    result: dict[str, Any] = {
        "user_json": False,
        "self_json": False,
        "vector_deleted": 0,
        "vector_ok": False,
        "vector_error": "",
    }

    try:
        save_user_memory(empty_user_memory())
        result["user_json"] = True
    except Exception as e:
        print(f"[Luna memory] wipe user JSON failed: {e}")
        result["user_json_error"] = str(e)

    try:
        save_self_memory(empty_self_memory())
        result["self_json"] = True
    except Exception as e:
        print(f"[Luna memory] wipe self JSON failed: {e}")
        result["self_json_error"] = str(e)

    if HAS_VECTOR_MEMORY and VECTOR_MEMORY_ENABLED:
        try:
            result["vector_deleted"] = int(wipe_vector_messages(None) or 0)
            result["vector_ok"] = True
        except Exception as e:
            result["vector_error"] = str(e)
            print(f"[Luna memory] wipe vector failed: {e}")
    else:
        result["vector_error"] = "vector memory inactive"
        result["vector_ok"] = True

    print(f"[Luna memory] FULL WIPE result={result}")
    write_avatar_signal(
        "relaxed",
        has_audio=False,
        status="Memory wiped",
        activity="idle",
    )
    return result


def wipe_memory_ui(confirmed=True):
    """
    Gradio handler: wipe all durable memory + clear the chat panel.

    `confirmed` comes from the browser confirm() dialog (js=). If the user
    cancels, leave the chat panel alone.
    """
    if confirmed is False or confirmed is None or confirmed == "":
        print("[Luna] Wipe all memory cancelled by user")
        return gr.update(), gr.update(), gr.update()

    result = wipe_all_memory()
    parts = []
    if result.get("user_json"):
        parts.append("user facts")
    if result.get("self_json"):
        parts.append("Luna growth notes")
    if result.get("vector_ok") and not result.get("vector_error"):
        parts.append(f"vector store ({result.get('vector_deleted', 0)} turns)")
    elif result.get("vector_error"):
        parts.append(f"vector store skipped ({result['vector_error']})")
    summary = ", ".join(parts) if parts else "nothing"
    print(f"[Luna] Wipe all memory UI: {summary}")
    return [], "", None


# ---------------------------------------------------------------------------
# UI — VRM in isolated iframe (Gradio-safe)
# ---------------------------------------------------------------------------

# Use /luna-static (NOT /static) — Gradio 6 already owns /static for its UI assets.
# Official Luna outfits only — catalog in static/outfits.json (shared with viewer).
def _load_outfit_catalog() -> list[dict]:
    path = STATIC_DIR / "outfits.json"
    fallback = [
        {
            "id": "01",
            "label": "Luna 01",
            "vrm": "/luna-static/models/Luna.vrm",
            "thumb": "/luna-static/bg/Luna01.jpg",
        },
        {
            "id": "02",
            "label": "Luna 02",
            "vrm": "/luna-static/models/Luna02.vrm",
            "thumb": "/luna-static/bg/Luna02.jpg",
        },
        {
            "id": "03",
            "label": "Luna 03",
            "vrm": "/luna-static/models/luna03.vrm",
            "thumb": "/luna-static/bg/Luna03.jpg",
        },
        {
            "id": "04",
            "label": "Luna 04",
            "vrm": "/luna-static/models/luna04.vrm",
            "thumb": "/luna-static/bg/Luna04.jpg",
        },
    ]
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                return [o for o in data if isinstance(o, dict) and o.get("id")]
    except Exception as e:
        print(f"[Luna] outfits.json load failed: {e}")
    return fallback


def _outfit_bar_html(outfits: list[dict] | None = None) -> str:
    """Horizontal outfit thumbnails placed *below* the avatar window (not inside iframe)."""
    items = outfits if outfits is not None else _load_outfit_catalog()
    buttons: list[str] = []
    for i, o in enumerate(items):
        oid = as_text(o.get("id")).strip() or f"{i + 1:02d}"
        label = as_text(o.get("label")).strip() or f"Luna {oid}"
        thumb = as_text(o.get("thumb")).strip()
        if not thumb:
            continue
        active = " active" if i == 0 else ""
        buttons.append(
            f'<button type="button" class="luna-outfit-btn{active}" '
            f'data-outfit-id="{oid}" title="{label}" aria-label="{label}" '
            f'aria-selected="{"true" if i == 0 else "false"}" role="option">'
            f'<img src="{thumb}" alt="{label}" draggable="false" />'
            f"</button>"
        )
    if not buttons:
        return ""
    return (
        '<div id="luna-outfit-bar" class="luna-outfit-bar" role="listbox" '
        'aria-label="Luna outfits">'
        + "".join(buttons)
        + "</div>"
    )


VRM_IFRAME = f"""
<div class="luna-vrm-wrap">
  <iframe
    id="luna-vrm-frame"
    src="/luna-static/viewer.html?v=outfit-swap-v2"
    style="width:100%;height:100%;border:0;display:block;pointer-events:auto;background:transparent;"
    allow="autoplay"
    title="Luna avatar — drag to rotate, scroll to zoom"
  ></iframe>
</div>
{_outfit_bar_html()}
<p class="luna-hint">Drag to rotate · Scroll to zoom · Click an outfit below to change look</p>
"""

# Personal AI APIs panel header (logos + copy). Interactive controls are Gradio widgets.
API_BRIDGE_INTRO = """
<div class="luna-api-bridge-head" id="luna-api-bridge" aria-label="Personal AI API connections">
  <div class="luna-api-title-row">
    <strong>Personal AI APIs</strong>
    <span class="luna-api-badge luna-api-badge-live">Optional</span>
  </div>
  <p class="luna-api-desc">
    Connect your own <b>Grok</b>, <b>Claude</b>, or <b>ChatGPT</b> API key.
    Luna stays <b>fully local by default</b>. Cloud is optional — keys are encrypted
    (AES-256-GCM) and stored only in your OS secure store. They never leave this device
    except when you chat through that provider. Her locked flagship personality stays
    active unless you explicitly allow cloud identity below.
  </p>
</div>
"""

# Bottom-of-UI attribution (collapsed by default — full list in README).
LUNA_GITHUB_URL = "https://github.com/novasynthlabs/luna-companion"
LUNA_CREDITS_HTML = f"""
<div class="luna-credits-body" id="luna-credits-body">
  <p>
    <strong>Avatar:</strong> built with
    <a href="https://vroid.com/" target="_blank" rel="noopener noreferrer">VRoid Studio</a>
    / <a href="https://vrm.dev/" target="_blank" rel="noopener noreferrer">VRM</a>
    (we respect VRoid terms, including no-nudity expectations).
  </p>
  <p>
    <strong>Clothing (BOOTH free, actually used):</strong>
    <a href="https://booth.pm/en/items/7634295" target="_blank" rel="noopener noreferrer">Kupopo Heart Knit</a>,
    <a href="https://booth.pm/en/items/8144918" target="_blank" rel="noopener noreferrer">くろの倉庫 vest set</a>,
    <a href="https://booth.pm/en/items/2527939" target="_blank" rel="noopener noreferrer">NicorinSHOP underwear free gift</a>
    — full detail in the project README.
  </p>
  <p><strong>Animations (main packs):</strong></p>
  <ul>
    <li>
      Idle, talk, greet, dismiss —
      <a href="https://github.com/SkyeShark/claudes-body" target="_blank" rel="noopener noreferrer">SkyeShark/claudes-body</a>
    </li>
    <li>
      Fallback VRMA —
      <a href="https://github.com/tk256ailab/vrm-viewer" target="_blank" rel="noopener noreferrer">tk256ailab/vrm-viewer</a>
    </li>
  </ul>
  <p>
    <strong>Runtime:</strong>
    <a href="https://threejs.org/" target="_blank" rel="noopener noreferrer">Three.js</a>,
    <a href="https://github.com/pixiv/three-vrm" target="_blank" rel="noopener noreferrer">@pixiv/three-vrm</a>,
    <a href="https://www.gradio.app/" target="_blank" rel="noopener noreferrer">Gradio</a>,
    <a href="https://ollama.com" target="_blank" rel="noopener noreferrer">Ollama</a>,
    <a href="https://github.com/rany2/edge-tts" target="_blank" rel="noopener noreferrer">Edge TTS</a>,
    <a href="https://github.com/lancedb/lancedb" target="_blank" rel="noopener noreferrer">LanceDB</a>
  </p>
  <p>
    <strong>Project:</strong>
    <a href="{LUNA_GITHUB_URL}" target="_blank" rel="noopener noreferrer">luna-companion on GitHub</a>
    · full credits in the repo README
  </p>
  <p class="luna-credits-note">
    Detail for animation files: static/anims/CREDITS.txt
  </p>
</div>
"""

# Gradio 6: wire outfits on the HTML component itself (js_on_load has `element`).
# Do NOT use the default js_on_load that calls trigger('click') — that can re-render
# the HTML block and remount the VRM iframe (resetting the outfit).
# Avatar still polls /luna-static/tts/signal.json for lip-sync (viewer.html).
OUTFIT_JS_ON_LOAD = r"""
const root = element;
function setActiveOutfit(id) {
  const sid = String(id || "");
  root.querySelectorAll(".luna-outfit-btn").forEach((btn) => {
    const on = btn.getAttribute("data-outfit-id") === sid;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-selected", on ? "true" : "false");
  });
}
function sendOutfit(id) {
  const frame = root.querySelector("#luna-vrm-frame") || document.getElementById("luna-vrm-frame");
  if (!frame || !frame.contentWindow) {
    console.warn("[Luna] outfit: iframe not ready");
    return false;
  }
  try {
    frame.contentWindow.postMessage({ type: "luna-set-outfit", id: String(id) }, "*");
    return true;
  } catch (e) {
    console.error("[Luna] outfit postMessage failed", e);
    return false;
  }
}
if (root.dataset.lunaOutfitWired !== "1") {
  root.dataset.lunaOutfitWired = "1";
  root.addEventListener(
    "click",
    (ev) => {
      const t = ev.target;
      const btn =
        t && t.closest ? t.closest(".luna-outfit-btn") : null;
      if (!btn || !root.contains(btn)) return;
      ev.preventDefault();
      ev.stopPropagation();
      if (typeof ev.stopImmediatePropagation === "function") ev.stopImmediatePropagation();
      const id = btn.getAttribute("data-outfit-id");
      if (!id) return;
      setActiveOutfit(id);
      sendOutfit(id);
      // iframe may still be booting on first click — retry a couple times
      setTimeout(() => sendOutfit(id), 400);
      setTimeout(() => sendOutfit(id), 1200);
    },
    true
  );
}
if (!window.__lunaOutfitMsgHooked) {
  window.__lunaOutfitMsgHooked = true;
  window.addEventListener("message", (ev) => {
    const d = ev.data || {};
    if (d.type === "luna-outfit-changed" && d.id) setActiveOutfit(String(d.id));
    if (d.type === "luna-vrm-ready" && d.outfitId) setActiveOutfit(String(d.outfitId));
  });
}
"""

# Page-load backup: document-level capture so outfit clicks still work if the
# HTML component re-renders and loses its js_on_load listener.
LIPSYNC_JS = r"""
() => {
  function setActiveOutfit(id) {
    const sid = String(id || "");
    document.querySelectorAll(".luna-outfit-btn").forEach((btn) => {
      const on = btn.getAttribute("data-outfit-id") === sid;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-selected", on ? "true" : "false");
    });
  }

  function sendOutfit(id) {
    const frame = document.getElementById("luna-vrm-frame");
    if (!frame || !frame.contentWindow) return false;
    try {
      frame.contentWindow.postMessage({ type: "luna-set-outfit", id: String(id) }, "*");
      return true;
    } catch (e) {
      return false;
    }
  }

  if (!window.__lunaOutfitDocHooked) {
    window.__lunaOutfitDocHooked = true;
    document.addEventListener(
      "click",
      (ev) => {
        const t = ev.target;
        const btn = t && t.closest ? t.closest(".luna-outfit-btn") : null;
        if (!btn) return;
        // Prefer component-level handler when present; still act if it missed
        const id = btn.getAttribute("data-outfit-id");
        if (!id) return;
        ev.preventDefault();
        setActiveOutfit(id);
        sendOutfit(id);
      },
      true
    );
    window.addEventListener("message", (ev) => {
      const d = ev.data || {};
      if (d.type === "luna-outfit-changed" && d.id) setActiveOutfit(String(d.id));
      if (d.type === "luna-vrm-ready" && d.outfitId) setActiveOutfit(String(d.outfitId));
    });
  }
}
"""

CUSTOM_CSS = """
/* Classic Luna layout — avatar | chat, accordions below. App-base image backdrop only. */
.gradio-container {
  max-width: 1180px !important;
  margin: 0 auto !important;
  padding: 18px 16px 40px !important;
  font-family: "Segoe UI", system-ui, sans-serif !important;
}
html, body, .gradio-container, .main, .wrap, .app, .contain {
  background: transparent !important;
}

/* App base background only (NOT the avatar stage). User-provided space art. */
body {
  min-height: 100vh !important;
  background:
    linear-gradient(180deg, rgba(4,4,12,0.15) 0%, rgba(4,4,12,0.25) 100%),
    url("/luna-static/bg/ui_starfield.jpg") center center / cover no-repeat fixed !important;
  background-color: #050510 !important;
}
/* Keep Gradio content above page base */
.gradio-container { position: relative !important; z-index: 1 !important; }

footer { display: none !important; }

/* Quiet project credits (bottom accordion) */
#luna-credits {
  margin-top: 10px !important;
  border: 1px solid rgba(160, 150, 200, 0.18) !important;
  border-radius: 12px !important;
  background: rgba(10, 10, 18, 0.35) !important;
}
#luna-credits .label-wrap,
#luna-credits span {
  color: rgba(200, 195, 220, 0.75) !important;
  font-size: 0.85rem !important;
}
.luna-credits-body {
  font-size: 0.78rem;
  line-height: 1.45;
  color: rgba(210, 205, 230, 0.72);
  padding: 2px 4px 6px;
}
.luna-credits-body a {
  color: #b8a6ff;
  text-decoration: none;
}
.luna-credits-body a:hover {
  text-decoration: underline;
  color: #d4c8ff;
}
.luna-credits-body ul {
  margin: 0.35em 0 0.2em 1.1em;
  padding: 0;
}
.luna-credits-body li { margin: 0.15em 0; }
.luna-credits-note {
  margin-top: 0.55em;
  opacity: 0.8;
  font-size: 0.72rem;
}

/* Glass panels — semi-transparent so app base art shows through */
.luna-glass, .block, .form, .panel-wrap, .bubble-wrap {
  border-radius: 16px !important;
}
.luna-panel {
  background: rgba(12, 12, 22, 0.52) !important;
  border: 1px solid rgba(180, 160, 255, 0.22) !important;
  border-radius: 18px !important;
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  box-shadow: 0 12px 40px rgba(0,0,0,0.35);
  padding: 14px !important;
}
/* Chatbot / conversation glass */
#luna-chat, #luna-chat .wrapper, #luna-chat .bubble-wrap,
.chatbot, [data-testid="chatbot"] {
  background: rgba(12, 12, 22, 0.45) !important;
  border: 1px solid rgba(170, 150, 255, 0.2) !important;
  border-radius: 16px !important;
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
}
#luna-chat .bot, #luna-chat .user, .message {
  background: rgba(24, 22, 40, 0.55) !important;
  border: 1px solid rgba(255,255,255,0.06) !important;
}
/* Luna reply profile picture (luna_bg.jpg) */
#luna-chat img.avatar, #luna-chat .avatar-container img,
#luna-chat img[alt="bot"], #luna-chat .message-row img,
[data-testid="bot"] img, .bot-row img, .message.bot img {
  width: 36px !important;
  height: 36px !important;
  min-width: 36px !important;
  min-height: 36px !important;
  border-radius: 50% !important;
  object-fit: cover !important;
  border: 1.5px solid rgba(180, 160, 255, 0.55) !important;
  box-shadow: 0 2px 10px rgba(100, 70, 200, 0.35) !important;
  flex-shrink: 0 !important;
}
/* Inputs */
textarea, input[type="text"], .scroll-hide textarea {
  background: rgba(16, 16, 28, 0.7) !important;
  border: 1px solid rgba(160, 140, 255, 0.25) !important;
  color: #f0ecff !important;
  border-radius: 12px !important;
}
label, .label-wrap span, .md, p, .prose {
  color: #e8e4f8 !important;
}
/* Buttons */
button.primary, .primary {
  background: linear-gradient(135deg, #7c5cff, #9b6dff) !important;
  border: none !important;
  border-radius: 12px !important;
  box-shadow: 0 4px 18px rgba(124, 92, 255, 0.4);
}
button.secondary {
  background: rgba(30, 28, 48, 0.75) !important;
  border: 1px solid rgba(160,140,255,0.25) !important;
  border-radius: 12px !important;
  color: #e8e4f8 !important;
}
/* Copy session history — soft gold glow */
@keyframes luna-gold-glow {
  0%, 100% {
    box-shadow:
      0 0 8px rgba(255, 200, 70, 0.42),
      0 0 18px rgba(212, 175, 55, 0.28),
      0 4px 14px rgba(0, 0, 0, 0.35);
  }
  50% {
    box-shadow:
      0 0 14px rgba(255, 220, 100, 0.72),
      0 0 28px rgba(240, 200, 80, 0.42),
      0 4px 16px rgba(0, 0, 0, 0.35);
  }
}
#luna-copy-history,
button#luna-copy-history,
.luna-copy-btn,
button.luna-copy-btn {
  background: linear-gradient(135deg, #b8860b 0%, #f0d060 45%, #d4af37 100%) !important;
  color: #1a1205 !important;
  font-weight: 650 !important;
  border: 1px solid rgba(255, 230, 150, 0.75) !important;
  border-radius: 12px !important;
  text-shadow: 0 1px 0 rgba(255, 255, 255, 0.28);
  animation: luna-gold-glow 2.6s ease-in-out infinite;
  transition: filter 0.15s ease, transform 0.15s ease;
}
#luna-copy-history:hover,
button#luna-copy-history:hover,
.luna-copy-btn:hover,
button.luna-copy-btn:hover {
  filter: brightness(1.08);
  transform: translateY(-1px);
}
#luna-copy-history:active,
.luna-copy-btn:active {
  filter: brightness(0.96);
  transform: translateY(0);
}
#luna-copy-status {
  font-size: 0.86em !important;
  opacity: 0.9;
  min-height: 1.2em;
  margin: 2px 0 0 !important;
}
/* Wipe all memory — solid red danger */
#luna-wipe-memory,
button#luna-wipe-memory,
.luna-wipe-btn,
button.luna-wipe-btn,
#luna-wipe-memory.stop,
button.stop#luna-wipe-memory {
  background: linear-gradient(135deg, #c62828 0%, #e53935 50%, #b71c1c 100%) !important;
  color: #fff5f5 !important;
  font-weight: 650 !important;
  border: 1px solid rgba(255, 140, 140, 0.55) !important;
  border-radius: 12px !important;
  box-shadow: 0 4px 16px rgba(200, 40, 40, 0.4) !important;
  text-shadow: 0 1px 1px rgba(0, 0, 0, 0.25);
  transition: filter 0.15s ease, transform 0.15s ease, box-shadow 0.15s ease;
}
#luna-wipe-memory:hover,
button#luna-wipe-memory:hover,
.luna-wipe-btn:hover,
button.luna-wipe-btn:hover {
  filter: brightness(1.08);
  box-shadow: 0 4px 20px rgba(230, 50, 50, 0.55) !important;
  transform: translateY(-1px);
}
#luna-wipe-memory:active,
.luna-wipe-btn:active {
  filter: brightness(0.94);
  transform: translateY(0);
}
/* Header */
.luna-title h1 {
  margin: 0 !important;
  font-weight: 650 !important;
  letter-spacing: 0.02em;
  color: #f4f0ff !important;
  text-shadow: 0 2px 18px rgba(140, 100, 255, 0.35);
}
.luna-title p {
  margin: 4px 0 12px !important;
  opacity: 0.78;
  font-size: 0.92em;
}
/* Avatar frame */
.luna-vrm-wrap {
  width: 100%;
  height: 540px;
  border-radius: 18px;
  overflow: hidden;
  border: 1px solid rgba(180, 160, 255, 0.28);
  background: rgba(6, 6, 14, 0.35);
  box-shadow: 0 16px 48px rgba(0,0,0,0.4);
  backdrop-filter: blur(8px);
}
/* Outfit strip sits *below* the avatar window (outside the iframe) */
.luna-outfit-bar {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 10px;
  margin: 12px 0 0;
  padding: 8px 10px;
  border-radius: 14px;
  background: rgba(12, 12, 22, 0.55);
  border: 1px solid rgba(180, 160, 255, 0.28);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.28);
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
}
.luna-outfit-btn {
  width: 58px;
  height: 58px;
  padding: 0;
  margin: 0;
  border: 2px solid transparent;
  border-radius: 12px;
  overflow: hidden;
  cursor: pointer;
  background: #16161f;
  opacity: 0.72;
  transition: opacity 0.15s ease, border-color 0.15s ease,
    box-shadow 0.15s ease, transform 0.15s ease;
}
.luna-outfit-btn img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  pointer-events: none;
}
.luna-outfit-btn:hover {
  opacity: 1;
  transform: translateY(-2px);
  border-color: rgba(196, 168, 255, 0.55);
}
.luna-outfit-btn:focus-visible {
  outline: 2px solid #c4a8ff;
  outline-offset: 2px;
}
.luna-outfit-btn.active {
  opacity: 1;
  border-color: #c4a8ff;
  box-shadow: 0 0 0 1px rgba(196, 168, 255, 0.35),
    0 0 14px rgba(180, 140, 255, 0.7);
}
.luna-hint {
  font-size: 12px;
  opacity: 0.6;
  margin: 8px 0 0;
  text-align: center;
  color: #d8d0f0 !important;
}
/* Locked flagship badge */
.luna-locked {
  font-size: 0.88em;
  line-height: 1.45;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(40, 40, 70, 0.35);
  border: 1px solid rgba(180, 150, 255, 0.3);
  color: #e6e0ff !important;
}
.luna-locked strong { color: #cbb8ff !important; }
.luna-style-note {
  font-size: 0.86em;
  line-height: 1.4;
  padding: 8px 10px;
  border-radius: 10px;
  background: rgba(20, 20, 36, 0.45);
  border: 1px solid rgba(160, 140, 255, 0.22);
  color: #d8d0f0 !important;
  margin-bottom: 6px;
}
/* Accordions */
.accordion {
  background: rgba(12, 12, 22, 0.48) !important;
  border: 1px solid rgba(160,140,255,0.18) !important;
  border-radius: 14px !important;
  backdrop-filter: blur(12px);
}
/* Personal AI API bridge (under avatar) */
.luna-api-panel {
  margin-top: 12px;
  border-radius: 16px;
  border: 1px solid rgba(180, 160, 255, 0.22);
  background: rgba(10, 10, 20, 0.55);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.28);
  /* MUST stay visible — Gradio dropdown menus are clipped by overflow:hidden */
  overflow: visible;
  padding: 0 !important;
  position: relative;
  z-index: 20;
}
/* Let Gradio select menus paint above logos / neighboring panels */
.luna-api-panel .wrap,
.luna-api-panel .container,
.luna-api-panel [data-testid="dropdown"],
.luna-api-panel .svelte-select-list,
.luna-api-panel ul.options,
.luna-api-panel .options {
  z-index: 50 !important;
}
.luna-api-bridge-head {
  padding: 12px 14px 4px;
}
.luna-api-logos {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
  padding: 10px 12px 10px;
  border-bottom: 1px solid rgba(180, 160, 255, 0.14);
  background: linear-gradient(180deg, rgba(24, 22, 40, 0.55) 0%, rgba(12, 12, 22, 0.35) 100%);
}
.luna-api-logo-card {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 10px 6px 8px;
  border-radius: 12px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  background: rgba(8, 8, 16, 0.45);
  transition: border-color 0.15s ease, box-shadow 0.15s ease, transform 0.15s ease;
}
.luna-api-logo-card img {
  width: 40px;
  height: 40px;
  border-radius: 10px;
  display: block;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.35);
}
.luna-api-logo-card > span:not(.luna-api-card-badge) {
  font-size: 0.78em;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: #ebe6ff !important;
  opacity: 0.92;
}
.luna-api-logo-card.is-connected {
  border-color: rgba(80, 220, 140, 0.55);
  box-shadow: 0 0 14px rgba(60, 200, 120, 0.22);
}
.luna-api-card-badge {
  font-size: 0.62em !important;
  font-weight: 700 !important;
  letter-spacing: 0.03em;
  text-transform: uppercase;
  color: #0a1a10 !important;
  background: linear-gradient(135deg, #3dce7a, #7dffb0);
  border-radius: 999px;
  padding: 2px 7px;
  margin-top: 2px;
}
.luna-api-logo-card.luna-api-grok:hover {
  border-color: rgba(245, 245, 245, 0.35);
  box-shadow: 0 0 14px rgba(255, 255, 255, 0.12);
  transform: translateY(-1px);
}
.luna-api-logo-card.luna-api-claude:hover {
  border-color: rgba(217, 119, 87, 0.55);
  box-shadow: 0 0 14px rgba(217, 119, 87, 0.22);
  transform: translateY(-1px);
}
.luna-api-logo-card.luna-api-chatgpt:hover {
  border-color: rgba(16, 163, 127, 0.55);
  box-shadow: 0 0 14px rgba(16, 163, 127, 0.22);
  transform: translateY(-1px);
}
.luna-api-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 6px;
}
.luna-api-title-row strong {
  color: #f2eeff !important;
  font-size: 0.95em;
  letter-spacing: 0.01em;
}
.luna-api-badge {
  font-size: 0.72em;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: #1a1408 !important;
  background: linear-gradient(135deg, #c9a227, #f0d060, #d4af37);
  border-radius: 999px;
  padding: 3px 9px;
  box-shadow: 0 0 10px rgba(255, 200, 70, 0.28);
  white-space: nowrap;
}
.luna-api-badge-live {
  color: #0a1810 !important;
  background: linear-gradient(135deg, #2f9e5f, #5ee09a, #3dce7a);
  box-shadow: 0 0 10px rgba(80, 220, 140, 0.28);
}
.luna-api-desc {
  margin: 0 0 8px !important;
  font-size: 0.82em !important;
  line-height: 1.45 !important;
  color: #d4cee8 !important;
  opacity: 0.9;
}
.luna-api-desc b { color: #efeaff !important; }
.luna-api-panel .form, .luna-api-panel .block {
  background: transparent !important;
  border: none !important;
  box-shadow: none !important;
  padding: 4px 10px 10px !important;
}
.luna-api-footnote {
  margin: 4px 0 2px !important;
  font-size: 0.72em !important;
  opacity: 0.62;
  color: #c8c0e0 !important;
  text-align: center;
}
#luna-cloud-connect {
  background: linear-gradient(135deg, #7c5cff, #9b6dff) !important;
  border: none !important;
  color: #fff !important;
  font-weight: 650 !important;
}
#luna-cloud-disconnect {
  background: rgba(40, 28, 36, 0.9) !important;
  border: 1px solid rgba(230, 100, 100, 0.4) !important;
  color: #ffd0d0 !important;
}
"""


def build_ui() -> gr.Blocks:
    # Gradio 6: theme/css/js go on mount_gradio_app() / launch(), not Blocks()
    with gr.Blocks(title=APP_TITLE) as demo:
        gr.Markdown(
            f'<div class="luna-title">'
            f"<h1>🌙 {APP_TITLE}</h1>"
            f"<p>Local companion · Mistral NeMo Q4 · Edge TTS · official VRM — "
            f"{'flagship Luna ready' if VRM_FILE.is_file() else '⚠️ place Luna.vrm in static/models/'}"
            f"</p></div>"
        )

        with gr.Row():
            with gr.Column(scale=5, min_width=300, elem_classes=["luna-panel"]):
                gr.HTML(
                    VRM_IFRAME,
                    elem_id="luna-vrm-panel",
                    # Gradio 6 runs this when the component mounts (has `element`).
                    # Replaces default trigger('click') which can remount the iframe.
                    js_on_load=OUTFIT_JS_ON_LOAD,
                )
                if not VRM_FILE.is_file():
                    gr.Markdown(
                        "<span style='color:#e06c75'>"
                        "Missing official avatar. Place "
                        "<code>static/models/Luna.vrm</code> then restart. "
                        "The default experience is locked to Luna only."
                        "</span>"
                    )
                # Personal cloud APIs (Grok / Claude / ChatGPT) — optional, secure keys
                with gr.Group(elem_classes=["luna-api-panel"]):
                    cloud_logos = gr.HTML(_cloud_logo_html())
                    gr.HTML(API_BRIDGE_INTRO)
                    cloud_status_md = gr.Markdown(_cloud_status_markdown())
                    chat_backend = gr.Dropdown(
                        label="Chat via",
                        choices=BACKEND_CHOICES,
                        value=_cloud_backend_default(),
                        filterable=False,
                        allow_custom_value=False,
                        interactive=True,
                        info="Local Ollama is default. Cloud only works after Connect.",
                    )
                    with gr.Row():
                        cloud_provider = gr.Dropdown(
                            label="Provider to connect",
                            choices=PROVIDER_CHOICES,
                            # Default a real provider so Connect never sees null/garbage text.
                            # filterable=False stops combobox free-typing (e.g. "grok 4.5").
                            value="grok",
                            filterable=False,
                            allow_custom_value=False,
                            interactive=True,
                            info="Pick Grok / Claude / ChatGPT, then paste that provider’s key.",
                            scale=2,
                            elem_id="luna-cloud-provider",
                        )
                        cloud_model = gr.Textbox(
                            label="Model (optional)",
                            placeholder="e.g. grok-3-mini / claude-sonnet-4… / gpt-4o-mini",
                            value=(
                                (cloud_get_prefs().get("models") or {}).get("grok", "")
                                if HAS_CLOUD_APIS
                                else ""
                            ),
                            scale=2,
                            elem_id="luna-cloud-model",
                        )
                    cloud_api_key = gr.Textbox(
                        label="API key",
                        type="password",
                        placeholder="Paste key — never stored in plain text",
                    )
                    with gr.Row():
                        cloud_connect_btn = gr.Button(
                            "Connect",
                            variant="primary",
                            elem_id="luna-cloud-connect",
                        )
                        cloud_disconnect_btn = gr.Button(
                            "Disconnect / Remove key",
                            variant="secondary",
                            elem_id="luna-cloud-disconnect",
                        )
                    cloud_action_msg = gr.Markdown("")
                    allow_cloud_identity = gr.Checkbox(
                        label=(
                            "Allow cloud model to use its own identity "
                            "(explicit — does not replace Luna by default)"
                        ),
                        value=_cloud_identity_default(),
                        info=(
                            "Off (recommended): cloud still speaks as locked Luna. "
                            "On: flagship body is skipped. "
                            "Hard local NSFW blocks are never applied on personal API routes."
                        ),
                    )
                    with gr.Accordion("Key security (optional password lock)", open=False):
                        gr.Markdown(
                            "Keys are always AES-256-GCM encrypted and kept in the OS "
                            "secure store (Credential Manager / Keychain / libsecret). "
                            "Optionally require a password each session to unlock them."
                        )
                        cloud_pw_enable = gr.Checkbox(
                            label="Require password to unlock API keys",
                            value=bool(
                                HAS_CLOUD_APIS and is_password_lock_enabled()
                            ),
                        )
                        cloud_pw = gr.Textbox(
                            label="Password",
                            type="password",
                            placeholder="Used only if password lock is enabled",
                        )
                        with gr.Row():
                            cloud_pw_apply_btn = gr.Button(
                                "Apply password lock setting",
                                variant="secondary",
                            )
                            cloud_unlock_btn = gr.Button("Unlock session", variant="primary")
                            cloud_lock_btn = gr.Button("Lock session", variant="secondary")
                        cloud_sec_msg = gr.Markdown("")
                    gr.Markdown(
                        "<p class='luna-api-footnote'>"
                        "Keys never go to localStorage or plain JSON. "
                        "Disconnect removes the encrypted secret from OS storage."
                        "</p>"
                    )

                    # --- wire cloud panel events ---
                    cloud_connect_btn.click(
                        cloud_connect_ui,
                        inputs=[cloud_provider, cloud_api_key, cloud_pw, cloud_model],
                        outputs=[
                            cloud_status_md,
                            cloud_api_key,
                            cloud_logos,
                            cloud_action_msg,
                            chat_backend,
                        ],
                    )
                    cloud_disconnect_btn.click(
                        cloud_disconnect_ui,
                        inputs=[cloud_provider],
                        outputs=[
                            cloud_status_md,
                            cloud_logos,
                            cloud_action_msg,
                            chat_backend,
                        ],
                    )
                    cloud_provider.change(
                        cloud_provider_change_ui,
                        inputs=[cloud_provider],
                        outputs=[cloud_model, cloud_action_msg],
                    )
                    chat_backend.change(
                        cloud_set_backend_ui,
                        inputs=[chat_backend],
                        outputs=[cloud_status_md, cloud_action_msg],
                    )
                    allow_cloud_identity.change(
                        cloud_set_identity_ui,
                        inputs=[allow_cloud_identity],
                        outputs=[cloud_action_msg],
                    )
                    cloud_model.blur(
                        cloud_set_model_ui,
                        inputs=[cloud_provider, cloud_model],
                        outputs=[cloud_action_msg],
                    )
                    cloud_pw_apply_btn.click(
                        cloud_password_lock_ui,
                        inputs=[cloud_pw_enable, cloud_pw],
                        outputs=[cloud_status_md, cloud_sec_msg],
                    )
                    cloud_unlock_btn.click(
                        cloud_unlock_ui,
                        inputs=[cloud_pw],
                        outputs=[cloud_status_md, cloud_sec_msg],
                    )
                    cloud_lock_btn.click(
                        cloud_lock_ui,
                        inputs=[],
                        outputs=[cloud_status_md, cloud_sec_msg],
                    )

            with gr.Column(scale=5, min_width=300, elem_classes=["luna-panel"]):
                chatbot = gr.Chatbot(
                    label="Conversation",
                    height=380,
                    buttons=["copy"],
                    elem_id="luna-chat",
                    # (user avatar, bot avatar) — Luna gets luna_bg.jpg profile pic
                    avatar_images=(
                        None,
                        str(LUNA_CHAT_AVATAR) if LUNA_CHAT_AVATAR.is_file() else None,
                    ),
                )
                with gr.Row():
                    msg = gr.Textbox(
                        placeholder="Say something to Luna…",
                        show_label=False,
                        scale=5,
                        container=False,
                    )
                    send_btn = gr.Button("Send", variant="primary", scale=1)
                with gr.Row():
                    voice_toggle = gr.Checkbox(
                        label="Voice replies (Edge TTS)", value=True
                    )
                    copy_history_btn = gr.Button(
                        "Copy chat",
                        elem_id="luna-copy-history",
                        elem_classes=["luna-copy-btn"],
                        scale=1,
                    )
                    clear_btn = gr.Button("Clear chat", variant="secondary")
                    wipe_btn = gr.Button(
                        "Wipe all memory",
                        variant="stop",
                        elem_id="luna-wipe-memory",
                        elem_classes=["luna-wipe-btn"],
                    )
                # Hidden buffer for clipboard JS; status confirms the copy.
                copy_export = gr.Textbox(
                    value="",
                    visible=False,
                    elem_id="luna-copy-export",
                    show_label=False,
                )
                copy_status = gr.Markdown(
                    "",
                    elem_id="luna-copy-status",
                )
                gr.Markdown(
                    "<p class='luna-hint' style='margin:4px 0 0;opacity:.75;font-size:0.85em'>"
                    "<b>Copy chat</b> puts this session on the clipboard (Ctrl+V to paste). "
                    "<b>Clear chat</b> only empties this window. "
                    "<b>Wipe all memory</b> erases user facts, Luna’s growth notes, "
                    "and long-term vector history (cannot be undone)."
                    "</p>"
                )

                voice_name = gr.Dropdown(
                    label="Voice",
                    choices=VOICE_CHOICES,
                    value=DEFAULT_VOICE,
                    interactive=True,
                    info="Default: Ava Multilingual",
                )

                audio_out = gr.Audio(
                    label="Voice playback",
                    type="filepath",
                    autoplay=True,
                    interactive=False,
                    elem_id="luna-tts-audio",
                )

        # ---- Character: locked Luna OR custom personality ----
        with gr.Accordion("Character", open=False):
            character_mode = gr.Radio(
                choices=[CHAR_LUNA, CHAR_CUSTOM],
                value=CHAR_LUNA,
                label="Active character",
                info="Luna is the hard-coded flagship and cannot be edited.",
            )
            luna_locked_note = gr.HTML(
                '<div class="luna-locked">'
                "<strong>Luna (Default)</strong> is locked. "
                "Her personality, official VRM avatar, and boundaries are built into the app "
                "and cannot be replaced by random user models. "
                "On local Ollama chat, NSFW roleplay is refused; jokes/innuendo are handled gently. "
                "Personal cloud API routes do not add those hard NSFW blocks. "
                "Custom text personalities are available below; custom VRM characters "
                "may be added later as a separate feature."
                "</div>",
                visible=True,
            )
            custom_name = gr.Textbox(
                label="Custom name",
                placeholder="e.g. Moth, Atlas, Nova…",
                visible=False,
            )
            custom_prompt = gr.Textbox(
                label="Custom personality (you can edit this)",
                value=CUSTOM_PERSONALITY_PLACEHOLDER,
                lines=12,
                visible=False,
                info="Hard NSFW / safety rules are forced on local Ollama only — not on personal cloud API routes.",
            )
            with gr.Row(visible=False) as custom_btns:
                saved_list = gr.Dropdown(
                    label="Saved customs",
                    choices=[p["name"] for p in load_personalities()],
                    interactive=True,
                    scale=3,
                )
                load_btn = gr.Button("Load", scale=1)
                save_btn = gr.Button("Save custom", variant="secondary", scale=1)
                delete_btn = gr.Button("Delete", scale=1)
            custom_status = gr.Markdown(visible=False)

            def _on_mode(mode):
                is_custom = as_text(mode) == CHAR_CUSTOM
                return (
                    gr.update(visible=not is_custom),  # locked note
                    gr.update(visible=is_custom),  # name
                    gr.update(visible=is_custom),  # prompt
                    gr.update(visible=is_custom),  # btn row
                    gr.update(visible=is_custom),  # status
                )

            character_mode.change(
                _on_mode,
                inputs=[character_mode],
                outputs=[
                    luna_locked_note,
                    custom_name,
                    custom_prompt,
                    custom_btns,
                    custom_status,
                ],
            )

            def _save_custom(name, prompt, _mode):
                name = as_text(name).strip()
                prompt = as_text(prompt).strip()
                if not name:
                    return gr.update(), "⚠️ Give your custom a name first."
                if not prompt:
                    return gr.update(), "⚠️ Write a personality first."
                items = load_personalities()
                # Never allow saving over the flagship name "Luna" as editable default
                if name.lower() in ("luna", "luna (default)", "luna (default — locked)"):
                    return (
                        gr.update(choices=[p["name"] for p in items]),
                        "⚠️ “Luna” is reserved for the locked flagship. Pick another name.",
                    )
                items = [p for p in items if p.get("name", "").lower() != name.lower()]
                items.append({"name": name, "prompt": prompt})
                save_personalities(items)
                return (
                    gr.update(choices=[p["name"] for p in items], value=name),
                    f"✓ Saved **{name}** (local hard NSFW rules still apply on Ollama).",
                )

            def _load_custom(name):
                name = as_text(name).strip()
                for p in load_personalities():
                    if p.get("name") == name:
                        return (
                            p.get("name", ""),
                            p.get("prompt", ""),
                            f"Loaded **{name}**.",
                        )
                return gr.update(), gr.update(), "Nothing selected."

            def _delete_custom(name):
                name = as_text(name).strip()
                items = [p for p in load_personalities() if p.get("name") != name]
                save_personalities(items)
                return (
                    gr.update(choices=[p["name"] for p in items], value=None),
                    "",
                    CUSTOM_PERSONALITY_PLACEHOLDER,
                    f"Deleted **{name}**." if name else "Nothing to delete.",
                )

            save_btn.click(
                _save_custom,
                [custom_name, custom_prompt, character_mode],
                [saved_list, custom_status],
            )
            load_btn.click(
                _load_custom,
                [saved_list],
                [custom_name, custom_prompt, custom_status],
            )
            delete_btn.click(
                _delete_custom,
                [saved_list],
                [saved_list, custom_name, custom_prompt, custom_status],
            )

        with gr.Accordion("Model settings", open=False):
            model_name = gr.Textbox(
                label="Local model",
                value=DEFAULT_MODEL,
                info="Default: Mistral NeMo 12B Q4 (8GB VRAM)",
            )
            with gr.Row():
                temperature = gr.Slider(
                    0,
                    1.5,
                    value=LUNA_DEFAULT_TEMPERATURE,
                    step=0.05,
                    label="Temperature",
                )
                max_tokens = gr.Slider(
                    64,
                    2048,
                    value=LUNA_DEFAULT_NUM_PREDICT,
                    step=32,
                    label="Max tokens",
                )
                top_p = gr.Slider(
                    0.1,
                    1.0,
                    value=LUNA_DEFAULT_TOP_P,
                    step=0.05,
                    label="Top-p",
                )
            gr.HTML(
                '<div class="luna-style-note">'
                "<strong>Luna’s core personality is hard-coded and cannot be overwritten.</strong> "
                "Optional style notes below only gently color delivery."
                "</div>"
            )
            style_addition = gr.Textbox(
                label="Custom style / system prompt addition (optional)",
                placeholder="Optional — light delivery notes only…",
                lines=3,
                info="Never replaces who Luna is. Colors speech only.",
            )

        inputs = [
            msg,
            chatbot,
            character_mode,
            custom_prompt,
            style_addition,
            model_name,
            temperature,
            max_tokens,
            top_p,
            voice_toggle,
            voice_name,
            chat_backend,
        ]
        outputs = [chatbot, msg, audio_out]

        send_btn.click(respond, inputs, outputs)
        msg.submit(respond, inputs, outputs)
        clear_btn.click(clear_chat, None, outputs)
        wipe_btn.click(
            wipe_memory_ui,
            None,
            outputs,
            js=(
                "() => confirm("
                "'Wipe ALL long-term memory?\\n\\n"
                "This erases user facts, Luna growth notes, and the vector store.\\n"
                "Clear chat alone does NOT do this.\\n\\n"
                "This cannot be undone.'"
                ")"
            ),
        )
        # Format session → hidden textbox → browser clipboard (paste with Ctrl+V).
        copy_history_btn.click(
            copy_session_history_ui,
            inputs=[chatbot],
            outputs=[copy_export, copy_status],
        ).then(
            fn=None,
            inputs=[copy_export],
            js=(
                "(text) => {"
                "  const t = (text == null ? '' : String(text));"
                "  if (!t) return;"
                "  if (navigator.clipboard && navigator.clipboard.writeText) {"
                "    navigator.clipboard.writeText(t).catch(() => {"
                "      const ta = document.createElement('textarea');"
                "      ta.value = t; ta.style.position = 'fixed'; ta.style.left = '-9999px';"
                "      document.body.appendChild(ta); ta.select();"
                "      try { document.execCommand('copy'); } catch (e) {}"
                "      document.body.removeChild(ta);"
                "    });"
                "  } else {"
                "    const ta = document.createElement('textarea');"
                "    ta.value = t; ta.style.position = 'fixed'; ta.style.left = '-9999px';"
                "    document.body.appendChild(ta); ta.select();"
                "    try { document.execCommand('copy'); } catch (e) {}"
                "    document.body.removeChild(ta);"
                "  }"
                "}"
            ),
        )

        # Persistent but quiet attribution — bottom of main UI
        with gr.Accordion("Credits & sources", open=False, elem_id="luna-credits"):
            gr.HTML(LUNA_CREDITS_HTML)

    return demo


def port_is_free(port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


if __name__ == "__main__":
    import webbrowser

    import uvicorn
    from fastapi import FastAPI
    from fastapi.staticfiles import StaticFiles

    # Always 7860 — browser / shortcut expect this port.
    port = int(os.environ.get("LUNA_PORT", "7860"))
    url = f"http://127.0.0.1:{port}"

    if not port_is_free(port):
        print(f"Port {port} is already in use.")
        print(f"If Luna is already running, open: {url}")
        print("If not, close the other program using that port, or run STOP_LUNA.bat")
        # Do not kill other processes — that was dropping the live server.
        raise SystemExit(1)

    print("=" * 56)
    print(f"  {APP_TITLE}")
    print(f"  VRM:    {VRM_FILE}")
    print(f"  Exists: {VRM_FILE.is_file()}")
    if VRM_FILE.is_file():
        print(f"  Size:   {VRM_FILE.stat().st_size // 1024} KB")
    print(f"  Open:   {url}")
    print(f"  Keep the START_LUNA window open while you use her.")
    print("=" * 56)

    write_avatar_signal(
        "relaxed",
        has_audio=False,
        status="Mood: relaxed",
        activity="idle",
    )

    # Memory: main-model reflection writes luna_user_memory.json + luna_self_memory.json.
    print(
        f"[Luna memory] main-model reflection every "
        f"{MEMORY_REFLECT_EVERY_N_TURNS} turn(s)"
    )

    # Modular vector memory (local LanceDB) — ON by default, soft-fails if store down
    if HAS_VECTOR_MEMORY and VECTOR_MEMORY_ENABLED:
        try:
            st = vector_memory_status()
            print(f"[Luna memory] vector layer ENABLED (LanceDB) — {st}")
            if not st.get("db_reachable"):
                print(
                    "[Luna memory] WARNING: LanceDB store not ready. "
                    "Run START_MEMORY.bat (installs deps + creates data/lancedb)."
                )
        except Exception as e:
            print(f"[Luna memory] status check failed: {e}")
    elif HAS_VECTOR_MEMORY:
        print(
            "[Luna memory] vector layer installed but OFF "
            "(set LUNA_VECTOR_MEMORY=1 to enable)"
        )
    else:
        print("[Luna memory] package not importable — vector memory inactive")

    # Personal cloud APIs (optional) — local remains default
    if HAS_CLOUD_APIS:
        try:
            sec = cloud_security_status()
            print(
                f"[Luna cloud] personal APIs ready — "
                f"storage={sec.get('storage')} cipher={sec.get('cipher')} "
                f"password_lock={sec.get('password_lock_enabled')}"
            )
            for p in cloud_list_providers():
                state = "connected" if p.get("connected") else "not connected"
                print(f"[Luna cloud]   {p.get('short')}: {state}")
        except Exception as e:
            print(f"[Luna cloud] status check failed: {e}")
    else:
        print(
            "[Luna cloud] package inactive — install keyring cryptography argon2-cffi "
            "for optional Grok/Claude/ChatGPT keys"
        )

    demo = build_ui()
    demo.queue()

    theme = gr.themes.Soft(primary_hue="violet", neutral_hue="slate")

    app = FastAPI(title=APP_TITLE)
    # Do NOT mount at /static — Gradio needs that for fonts/JS.
    app.mount("/luna-static", StaticFiles(directory=str(STATIC_DIR)), name="luna_static")

    @app.post("/api/clear")
    def api_clear_chat():
        """Clear live chat only (no durable memory). Used by alternate web shell."""
        note_user_activity()
        write_avatar_signal(
            "relaxed",
            has_audio=False,
            status="Mood: relaxed",
            activity="idle",
        )
        return {"ok": True, "cleared": "chat_only"}

    @app.post("/api/wipe-memory")
    def api_wipe_memory():
        """Full wipe: JSON user/self + vector store. Used by alternate web shell."""
        result = wipe_all_memory()
        parts = []
        if result.get("user_json"):
            parts.append("user facts")
        if result.get("self_json"):
            parts.append("Luna growth notes")
        if result.get("vector_ok") and not result.get("vector_error"):
            parts.append(f"vector store ({result.get('vector_deleted', 0)} turns)")
        elif result.get("vector_error"):
            parts.append(f"vector skipped ({result['vector_error']})")
        return {
            "ok": True,
            "result": result,
            "summary": ", ".join(parts) if parts else "nothing",
        }

    app = gr.mount_gradio_app(
        app,
        demo,
        path="/",
        theme=theme,
        css=CUSTOM_CSS,
        js=LIPSYNC_JS,
        show_error=True,
    )

    try:
        webbrowser.open(url)
    except Exception:
        pass

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
