import { VrmViewer } from "./vrm-viewer.js";

const $ = (id) => document.getElementById(id);

const chatLog = $("chat-log");
const messageInput = $("message-input");
const sendBtn = $("send-btn");
const voiceToggle = $("voice-toggle");
const statusDot = $("status-dot");
const statusText = $("status-text");
const settingsPanel = $("settings");
const settingsBackdrop = $("settings-backdrop");
const settingsStatus = $("settings-status");
const vrmStatus = $("vrm-status");
const dropHint = $("drop-hint");

/**
 * LOCKED DEFAULT AVATAR
 * Only the official Luna.vrm is loaded. Random user VRMs are not accepted
 * in the default experience. Custom characters can be added later as a
 * separate feature.
 */
const OFFICIAL_VRM_URL = "/luna-static/models/Luna.vrm";

let busy = false;
let viewer = null;

const LUNA_PROFILE_URL = "/luna-static/bg/luna_bg.jpg";

function appendMessage(role, content, extraClass = "") {
  const wrap = document.createElement("div");
  wrap.className = `msg ${role} ${extraClass}`.trim();
  if (role === "meta") {
    wrap.textContent = content;
  } else if (role === "assistant") {
    const row = document.createElement("div");
    row.className = "msg-row";
    const avatar = document.createElement("img");
    avatar.className = "profile-pic";
    avatar.src = LUNA_PROFILE_URL;
    avatar.alt = "Luna";
    avatar.width = 36;
    avatar.height = 36;
    const body = document.createElement("div");
    body.className = "msg-body";
    const who = document.createElement("div");
    who.className = "who";
    who.textContent = "Luna";
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = content;
    body.appendChild(who);
    body.appendChild(bubble);
    row.appendChild(avatar);
    row.appendChild(body);
    wrap.appendChild(row);
  } else {
    const who = document.createElement("div");
    who.className = "who";
    who.textContent = "You";
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = content;
    wrap.appendChild(who);
    wrap.appendChild(bubble);
  }
  chatLog.appendChild(wrap);
  chatLog.scrollTop = chatLog.scrollHeight;
  return wrap;
}

function setConnStatus(ok, text) {
  statusDot.classList.toggle("ok", !!ok);
  statusDot.classList.toggle("err", ok === false);
  statusText.textContent = text || "";
}

function openSettings() {
  settingsPanel.classList.add("open");
  settingsPanel.setAttribute("aria-hidden", "false");
  if (settingsBackdrop) settingsBackdrop.hidden = false;
}

function closeSettings() {
  settingsPanel.classList.remove("open");
  settingsPanel.setAttribute("aria-hidden", "true");
  if (settingsBackdrop) settingsBackdrop.hidden = true;
}

function toggleSettings() {
  if (settingsPanel.classList.contains("open")) closeSettings();
  else openSettings();
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText || "Request failed");
  return data;
}

async function refreshStatus() {
  try {
    const s = await api("/api/status");
    setConnStatus(s.ok, s.message);
    if (s.vrm_loaded) {
      dropHint.classList.add("hidden");
      vrmStatus.textContent = s.vrm_name ? `Avatar: ${s.vrm_name}` : "Avatar loaded";
    }
    // Fill settings defaults once
    if (s.settings) {
      const st = s.settings;
      if (!$("ollama-model").dataset.filled) {
        $("ollama-model").value = st.ollama_model || "mistral-nemo:12b-instruct-2407-q4_K_M";
        $("temperature").value = st.temperature;
        $("max-tokens").value = st.max_tokens;
        $("top-p").value = st.top_p;
        $("system-prompt").value = st.system_prompt || "";
        $("ollama-model").dataset.filled = "1";
      }
    }
    // Subconscious / avatar activity (if backend exposes it)
    if (s.activity === "reflecting" || (s.status && /reflect/i.test(s.status))) {
      setAvatarStatus(s.status || "Reflecting…", true);
    }
  } catch (e) {
    setConnStatus(false, "Backend offline (use Gradio UI at /)");
  }
}

/** Mood / reflecting line under the avatar */
function setAvatarStatus(text, reflecting = false) {
  if (!vrmStatus) return;
  vrmStatus.textContent = text;
  vrmStatus.classList.toggle("reflecting", !!reflecting);
}

/**
 * Poll the same signal.json the Gradio VRM iframe uses, so Reflecting…
 * and Speaking… show under the avatar in this shell too.
 */
async function pollAvatarSignal() {
  try {
    const res = await fetch("/luna-static/tts/signal.json?t=" + Date.now(), {
      cache: "no-store",
    });
    if (!res.ok) return;
    const data = await res.json();
    if (!data) return;
    const activity = String(data.activity || "").toLowerCase();
    const status = (data.status && String(data.status).trim()) || "";
    if (activity === "reflecting") {
      setAvatarStatus(status || "Reflecting…", true);
    } else if (status) {
      setAvatarStatus(status, false);
    }
  } catch (_) {
    /* ignore */
  }
}

async function connectOllama() {
  const body = {
    ollama_model: $("ollama-model").value.trim() || "mistral-nemo:12b-instruct-2407-q4_K_M",
    temperature: parseFloat($("temperature").value),
    max_tokens: parseInt($("max-tokens").value, 10),
    top_p: parseFloat($("top-p").value),
    system_prompt: $("system-prompt").value,
  };
  settingsStatus.textContent = "Connecting…";
  try {
    const r = await api("/api/settings", { method: "POST", body: JSON.stringify(body) });
    settingsStatus.textContent = r.message || "Saved";
    setConnStatus(r.ok, r.message);
  } catch (e) {
    settingsStatus.textContent = e.message;
    setConnStatus(false, e.message);
  }
}

async function sendMessage() {
  if (busy) return;
  const text = messageInput.value.trim();
  if (!text) return;

  messageInput.value = "";
  appendMessage("user", text);
  const typing = appendMessage("assistant", "Luna is typing…", "typing");
  busy = true;
  sendBtn.disabled = true;
  sendBtn.textContent = "…";
  setConnStatus(null, "Luna is typing…");
  setAvatarStatus("Luna is typing…", false);

  try {
    const data = await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({
        message: text,
        voice: voiceToggle.checked,
      }),
    });

    typing.remove();
    appendMessage("assistant", data.reply || "…");

    if (data.audio_url) {
      viewer.setTalking(true);
      const audio = new Audio(data.audio_url);
      audio.onended = () => viewer.setTalking(false);
      audio.onerror = () => viewer.setTalking(false);
      try {
        await audio.play();
      } catch {
        viewer.setTalking(false);
      }
    }

    setConnStatus(true, data.status || "Ready");
  } catch (e) {
    typing.remove();
    appendMessage("assistant", `Sorry — ${e.message}`);
    setConnStatus(false, e.message);
  } finally {
    busy = false;
    sendBtn.disabled = false;
    sendBtn.textContent = "Send";
  }
}

function clearChat() {
  if (busy) return;
  api("/api/clear", { method: "POST", body: "{}" }).catch(() => {});
  chatLog.innerHTML = "";
  appendMessage(
    "meta",
    "Chat cleared. Long-term memory (user facts, growth notes, vector history) is still kept — use Wipe all memory to erase those."
  );
}

async function wipeAllMemory() {
  if (busy) return;
  const ok = window.confirm(
    "Wipe ALL long-term memory?\n\n" +
      "This erases user facts, Luna growth notes, and the vector store.\n" +
      "Clear chat alone does NOT do this.\n\n" +
      "This cannot be undone."
  );
  if (!ok) return;
  try {
    const data = await api("/api/wipe-memory", { method: "POST", body: "{}" });
    chatLog.innerHTML = "";
    const detail = data.summary || "all durable stores";
    appendMessage("meta", `Memory wiped: ${detail}. Chat cleared.`);
  } catch (e) {
    appendMessage("meta", `Wipe failed: ${e.message}`);
  }
}

async function loadOfficialAvatar() {
  if (!viewer) return;
  vrmStatus.textContent = "Loading official Luna avatar…";
  try {
    const ok = await viewer.loadUrl(OFFICIAL_VRM_URL + "?t=" + Date.now());
    if (ok) {
      dropHint.classList.add("hidden");
      vrmStatus.textContent = "Avatar: Luna (official, locked)";
    } else {
      vrmStatus.textContent = "Missing static/models/Luna.vrm";
    }
  } catch (e) {
    vrmStatus.textContent = e.message || "Failed to load Luna.vrm";
  }
}

function initViewer() {
  const canvas = $("vrm-canvas");
  viewer = new VrmViewer(canvas);
  viewer.onStatus((msg) => {
    vrmStatus.textContent = msg;
  });
  loadOfficialAvatar();
}

function bindUi() {
  sendBtn.addEventListener("click", sendMessage);
  messageInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  $("btn-settings").addEventListener("click", toggleSettings);
  $("btn-settings-close")?.addEventListener("click", closeSettings);
  settingsBackdrop?.addEventListener("click", closeSettings);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeSettings();
  });

  $("btn-clear").addEventListener("click", clearChat);
  $("btn-wipe")?.addEventListener("click", wipeAllMemory);
  $("btn-connect").addEventListener("click", connectOllama);
}

window.addEventListener("DOMContentLoaded", () => {
  initViewer();
  bindUi();
  appendMessage(
    "meta",
    "Welcome to Luna. Official avatar and personality are locked. Open ⚙ Settings to connect Ollama, then say hi."
  );
  refreshStatus();
  connectOllama();
  setInterval(pollAvatarSignal, 400);
});
