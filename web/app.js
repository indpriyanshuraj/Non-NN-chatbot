import { renderMarkdown, validateSafeUrl } from "/static/markdown.js";

const STORAGE_KEYS = {
  sessionId: "nna.session_id",
  transport: "nna.transport",
  backendUrl: "nna.backend_url",
  colorScheme: "color-scheme",
};

const TRANSPORT_LABELS = {
  "fetch-stream": "POST /stream (fetch)",
  eventsource: "GET /events/{task_id} (EventSource)",
  json: "POST /answer (JSON)",
};

// Elements
const appShell = document.getElementById("app-shell");
const healthPill = document.getElementById("health-pill");
const healthLabel = document.getElementById("health-label");
const offlineBanner = document.getElementById("offline-banner");
const retryHealthBtn = document.getElementById("retry-health-btn");
const messagesEl = document.getElementById("messages");
const emptyState = document.getElementById("empty-state");
const chatViewport = document.getElementById("chat-viewport");
const chatForm = document.getElementById("chat-form");
const chatInput = document.getElementById("chat-input");
const sendBtn = document.getElementById("send-btn");
const stopBtn = document.getElementById("stop-btn");
const transportBadge = document.getElementById("transport-badge");
const sessionBadge = document.getElementById("session-badge");
const srStatus = document.getElementById("sr-status");
const newSessionBtn = document.getElementById("new-session-btn");
const starterPrompts = document.getElementById("starter-prompts");

// Trace panel / drawer elements
const traceDrawer = document.getElementById("trace-drawer");
const traceScroller = document.getElementById("trace-scroller");
const traceSheet = document.getElementById("trace-sheet");
const traceToggle = document.getElementById("trace-toggle");
const traceClose = document.getElementById("trace-close");
const traceLangEl = document.getElementById("trace-lang");
const traceRouteEl = document.getElementById("trace-route");
const traceConfEl = document.getElementById("trace-confidence");
const traceElapsedEl = document.getElementById("trace-elapsed");
const traceListEl = document.getElementById("trace-list");

// Settings dialog elements
const settingsDialog = document.getElementById("settings-dialog");
const settingsOpenBtn = document.getElementById("settings-open");
const themeRadios = document.querySelectorAll('input[name="theme"]');
const themeSystemLabel = document.getElementById("theme-system-label");
const transportSelect = document.getElementById("transport-select");
const backendUrlInput = document.getElementById("backend-url");
const backendUrlError = document.getElementById("backend-url-error");
const saveSettingsBtn = document.getElementById("save-settings-btn");
const refreshSessionBtn = document.getElementById("refresh-session-btn");
const newSessionModalBtn = document.getElementById("new-session-modal-btn");
const clearSessionBtn = document.getElementById("clear-session-btn");
const settingsSessionId = document.getElementById("settings-session-id");
const settingsTurnCount = document.getElementById("settings-turn-count");
const settingsProfile = document.getElementById("settings-profile");
const statVersion = document.getElementById("stat-version");
const statUptime = document.getElementById("stat-uptime");
const statRss = document.getElementById("stat-rss");
const statCache = document.getElementById("stat-cache");
const statFts = document.getElementById("stat-fts");

const state = {
  sessionId: loadSessionId(),
  transport: readStorage(STORAGE_KEYS.transport) || "fetch-stream",
  backendUrl: readStorage(STORAGE_KEYS.backendUrl) || "",
  activeAbort: null,
  activeEventSource: null,
  turnsByTrace: new Map(),
  latestTraceId: null,
  desktopTraceOpen: true,
};

function readStorage(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStorage(key, value) {
  try {
    if (value === null || value === "") {
      localStorage.removeItem(key);
    } else {
      localStorage.setItem(key, value);
    }
  } catch {
    // Ignore storage denial (private mode / blocked site data)
  }
}

function makeSessionId() {
  const random =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID().slice(0, 8)
      : Math.random().toString(36).slice(2, 10);
  return `s-${random}`;
}

function loadSessionId() {
  const existing = readStorage(STORAGE_KEYS.sessionId);
  if (existing && /^[A-Za-z0-9_.:-]{1,80}$/.test(existing)) return existing;
  const created = makeSessionId();
  writeStorage(STORAGE_KEYS.sessionId, created);
  return created;
}

function apiUrl(path) {
  if (!state.backendUrl) return path;
  return `${state.backendUrl.replace(/\/+$/, "")}${path}`;
}

function announce(text) {
  srStatus.textContent = text;
}

function syncMetaBadges() {
  transportBadge.textContent = TRANSPORT_LABELS[state.transport] || state.transport;
  sessionBadge.textContent = `session: ${state.sessionId}`;
  settingsSessionId.textContent = state.sessionId;
}

/* ---------- Theme handling (matches dark-mode-toggle guidance) ---------- */
const darkMedia = window.matchMedia("(prefers-color-scheme: dark)");

function updateSystemThemeLabel() {
  themeSystemLabel.textContent = darkMedia.matches
    ? "System (currently dark)"
    : "System (currently light)";
}

function applyThemeOverride(mode) {
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (mode === "light" || mode === "dark") {
    writeStorage(STORAGE_KEYS.colorScheme, mode);
    if (meta) meta.content = mode;
  } else {
    writeStorage(STORAGE_KEYS.colorScheme, null);
    if (meta) meta.content = "light dark";
  }
  for (const radio of themeRadios) {
    radio.checked = radio.value === (mode || "system");
  }
}

darkMedia.addEventListener("change", updateSystemThemeLabel);
window.addEventListener("storage", (event) => {
  if (event.key === STORAGE_KEYS.colorScheme) {
    const val = event.newValue;
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.content = val === "light" || val === "dark" ? val : "light dark";
    for (const radio of themeRadios) {
      radio.checked = radio.value === (val === "light" || val === "dark" ? val : "system");
    }
  }
});

/* ---------- Dialog progressive enhancement ---------- */
if (!("commandForElement" in HTMLButtonElement.prototype)) {
  settingsOpenBtn.addEventListener("click", () => {
    settingsDialog.showModal();
  });
}

if (!("closedBy" in HTMLDialogElement.prototype)) {
  const isOutside = (e, dialog) => {
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  let pressedOutside = false;
  settingsDialog.addEventListener("pointerdown", (e) => {
    pressedOutside = isOutside(e, settingsDialog);
  });
  settingsDialog.addEventListener("pointerup", (e) => {
    if (pressedOutside && isOutside(e, settingsDialog)) settingsDialog.close();
  });
}

settingsDialog.addEventListener("close", () => {
  settingsDialog.returnValue = "";
});

settingsDialog.addEventListener("toggle", () => {
  if (settingsDialog.open) {
    void refreshSessionInfo();
    void checkHealth();
  }
});
settingsOpenBtn.addEventListener("click", () => {
  void refreshSessionInfo();
  void checkHealth();
});

/* ---------- Responsive Trace Drawer / Sidebar ---------- */
const desktopQuery = window.matchMedia("(min-width: 960px)");

function syncTraceMode() {
  const isDesktop = desktopQuery.matches;
  if (isDesktop) {
    if (traceDrawer.hasAttribute("popover")) {
      try {
        if (traceDrawer.matches(":popover-open")) traceDrawer.hidePopover();
      } catch {
        // Ignore if unsupported
      }
      traceDrawer.removeAttribute("popover");
    }
    traceDrawer.removeAttribute("role");
    traceDrawer.removeAttribute("aria-modal");
    document.querySelector(".main-column").inert = false;
    appShell.classList.toggle("trace-collapsed", !state.desktopTraceOpen);
    traceToggle.setAttribute("aria-expanded", String(state.desktopTraceOpen));
  } else {
    appShell.classList.remove("trace-collapsed");
    traceDrawer.setAttribute("popover", "manual");
    traceDrawer.setAttribute("role", "dialog");
    const isOpen = traceDrawer.hasAttribute("aria-modal");
    traceToggle.setAttribute("aria-expanded", String(isOpen));
  }
}

async function openTraceDrawer() {
  if (desktopQuery.matches) {
    state.desktopTraceOpen = true;
    syncTraceMode();
    return;
  }
  if (!Object.hasOwn(HTMLElement.prototype, "showPopover")) {
    traceDrawer.setAttribute("open", "");
    traceDrawer.setAttribute("aria-modal", "true");
    traceToggle.setAttribute("aria-expanded", "true");
    traceClose.focus({ preventScroll: true });
    return;
  }
  traceDrawer.showPopover();
  document.querySelector(".main-column").inert = true;
  traceDrawer.setAttribute("aria-modal", "true");
  traceToggle.setAttribute("aria-expanded", "true");

  if (!CSS.supports("scroll-initial-target", "nearest")) {
    traceScroller.scrollTo({ left: 0, behavior: "instant" });
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  }
  traceScroller.scrollTo({ left: traceSheet.offsetWidth, behavior: "auto" });
}

function closeTraceDrawer() {
  if (desktopQuery.matches) {
    state.desktopTraceOpen = false;
    syncTraceMode();
    return;
  }
  if (!Object.hasOwn(HTMLElement.prototype, "hidePopover")) {
    traceDrawer.removeAttribute("open");
    traceDrawer.removeAttribute("aria-modal");
    traceToggle.setAttribute("aria-expanded", "false");
    traceToggle.focus();
    return;
  }
  traceScroller.scrollTo({ left: 0, behavior: "auto" });
}

function onMobileDrawerClosed() {
  if (desktopQuery.matches || !traceDrawer.hasAttribute("aria-modal")) return;
  try {
    traceDrawer.hidePopover();
  } catch {
    // Already closed
  }
  document.querySelector(".main-column").inert = false;
  traceDrawer.removeAttribute("aria-modal");
  traceToggle.setAttribute("aria-expanded", "false");
  traceToggle.focus();
}

const visibleThreshold = 1 / Math.max(window.innerWidth, 1);
const drawerObserver = new IntersectionObserver(
  (entries) => {
    if (desktopQuery.matches) return;
    const entry = entries.at(-1);
    if (!entry) return;
    if (entry.intersectionRatio < visibleThreshold) onMobileDrawerClosed();
    if (entry.intersectionRatio === 1) traceToggle.setAttribute("aria-expanded", "true");
  },
  { root: traceDrawer, threshold: [visibleThreshold, 1] },
);
drawerObserver.observe(traceSheet);

if (!CSS.supports("animation-timeline: scroll()")) {
  traceScroller.addEventListener("scroll", () => {
    if (desktopQuery.matches || !traceSheet.offsetWidth) return;
    const ratio = Math.min(1, Math.max(0, traceScroller.scrollLeft / traceSheet.offsetWidth));
    traceDrawer.style.setProperty("--drawer-backdrop", String(ratio));
  });
}

traceToggle.addEventListener("click", () => {
  if (desktopQuery.matches) {
    state.desktopTraceOpen = !state.desktopTraceOpen;
    syncTraceMode();
  } else if (traceDrawer.hasAttribute("aria-modal")) {
    closeTraceDrawer();
  } else {
    void openTraceDrawer();
  }
});

traceClose.addEventListener("click", closeTraceDrawer);
traceDrawer.addEventListener("click", (event) => {
  if (!desktopQuery.matches && !traceSheet.contains(event.target)) {
    closeTraceDrawer();
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !desktopQuery.matches && traceDrawer.hasAttribute("aria-modal")) {
    closeTraceDrawer();
  }
});
desktopQuery.addEventListener("change", syncTraceMode);

/* ---------- Health polling ---------- */
function formatBytes(bytes) {
  if (typeof bytes !== "number" || Number.isNaN(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

async function checkHealth() {
  try {
    const resp = await fetch(apiUrl("/health"), { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    healthPill.classList.add("is-online");
    healthPill.classList.remove("is-offline");
    healthLabel.textContent = data.rss_mb != null ? `Online · ${data.rss_mb} MB` : "Online";
    offlineBanner.hidden = true;

    statVersion.textContent = data.version || "—";
    statUptime.textContent = `${data.uptime_seconds ?? 0}s`;
    statRss.textContent =
      data.rss_mb != null
        ? `${data.rss_mb} MB (target <= ${data.budgets?.ram_peak_target_mb ?? 300} MB)`
        : "n/a";
    statCache.textContent = `${formatBytes(data.cache?.payload_bytes)} / ${formatBytes(data.budgets?.cache_max_bytes)} (${data.cache?.entries ?? 0} keys)`;
    statFts.textContent = data.tiers_loaded?.fts5_index
      ? `loaded (${data.cache?.fts_articles ?? 0} docs)`
      : "lazy (unloaded)";
  } catch {
    healthPill.classList.remove("is-online");
    healthPill.classList.add("is-offline");
    healthLabel.textContent = "Offline";
    offlineBanner.hidden = false;
  }
}

healthPill.addEventListener("click", () => void checkHealth());
retryHealthBtn.addEventListener("click", () => void checkHealth());

/* ---------- Trace rendering ---------- */
function renderTrace(record) {
  if (!record) {
    traceLangEl.textContent = "—";
    traceRouteEl.textContent = "—";
    traceConfEl.textContent = "—";
    traceElapsedEl.textContent = "—";
    const li = document.createElement("li");
    li.className = "trace-empty";
    li.textContent = "Send a message to watch all 9 stages emit live decisions.";
    traceListEl.replaceChildren(li);
    return;
  }

  const lang = record.language;
  if (lang) {
    const suffix = lang.romanized ? " (romanized)" : lang.mixed ? " (mixed)" : "";
    traceLangEl.textContent = lang.abstained
      ? `abstain · ${lang.script}`
      : `${lang.language} · ${lang.script}${suffix}`;
  } else {
    traceLangEl.textContent = "…";
  }
  traceRouteEl.textContent = record.route_class || "…";
  traceConfEl.textContent =
    typeof record.confidence === "number" ? record.confidence.toFixed(2) : "…";
  traceElapsedEl.textContent =
    typeof record.elapsed_ms === "number" ? `${record.elapsed_ms.toFixed(1)} ms` : "…";

  const frag = document.createDocumentFragment();
  for (const ev of record.trace || []) {
    const li = document.createElement("li");
    li.className = "trace-item";

    const details = document.createElement("details");
    if (ev.stage === "identify_language_and_script" || ev.stage === "verify" || ev.stage === "route") {
      details.open = true;
    }

    const summary = document.createElement("summary");
    const stageSpan = document.createElement("span");
    stageSpan.className = "trace-stage";
    stageSpan.textContent = ev.stage;

    const msSpan = document.createElement("span");
    msSpan.className = "trace-ms";
    msSpan.textContent = `${Number(ev.elapsed_ms || 0).toFixed(2)} ms`;

    const decisionDiv = document.createElement("div");
    decisionDiv.className = "trace-decision";
    const decSpan = document.createElement("span");
    decSpan.textContent = ev.decision;
    const scoreSpan = document.createElement("span");
    scoreSpan.textContent = `score ${Number(ev.score || 0).toFixed(2)}`;
    decisionDiv.append(decSpan, scoreSpan);

    summary.append(stageSpan, msSpan, decisionDiv);

    const pre = document.createElement("pre");
    pre.className = "trace-evidence";
    pre.textContent = JSON.stringify(ev.evidence ?? {}, null, 2);

    details.append(summary, pre);
    li.appendChild(details);
    frag.appendChild(li);
  }
  traceListEl.replaceChildren(frag);
}

/* ---------- Chat UI helpers ---------- */
function scrollToBottom() {
  chatViewport.scrollTop = chatViewport.scrollHeight;
}

function appendUserMessage(text) {
  emptyState.hidden = true;
  const article = document.createElement("article");
  article.className = "msg msg-user";

  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  bubble.textContent = text;

  article.appendChild(bubble);
  messagesEl.appendChild(article);
  scrollToBottom();
}

function createAssistantMessageShell(traceId) {
  const article = document.createElement("article");
  article.className = "msg msg-assistant";

  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";

  const body = document.createElement("div");
  body.className = "msg-body";
  body.textContent = "Running pipeline…";

  const citationsEl = document.createElement("ul");
  citationsEl.className = "citations";
  citationsEl.hidden = true;

  bubble.append(body, citationsEl);

  const meta = document.createElement("div");
  meta.className = "msg-meta";
  const inspectBtn = document.createElement("button");
  inspectBtn.type = "button";
  inspectBtn.className = "meta-btn";
  inspectBtn.textContent = "Inspect trace";
  inspectBtn.addEventListener("click", () => {
    renderTrace(state.turnsByTrace.get(traceId));
    if (!desktopQuery.matches || !state.desktopTraceOpen) {
      void openTraceDrawer();
    }
  });
  meta.appendChild(inspectBtn);

  article.append(bubble, meta);
  messagesEl.appendChild(article);
  scrollToBottom();
  return { body, meta, citationsEl };
}

function makePill(text, variant = "") {
  const span = document.createElement("span");
  span.className = variant ? `pill pill-${variant}` : "pill";
  span.textContent = text;
  return span;
}

function finalizeAssistantMeta(shell, payload, traceId) {
  const inspectBtn = document.createElement("button");
  inspectBtn.type = "button";
  inspectBtn.className = "meta-btn";
  inspectBtn.textContent = "Inspect trace";
  inspectBtn.addEventListener("click", () => {
    renderTrace(state.turnsByTrace.get(traceId));
    if (!desktopQuery.matches || !state.desktopTraceOpen) {
      void openTraceDrawer();
    }
  });

  const nodes = [];
  if (payload.route_class) nodes.push(makePill(payload.route_class));
  if (payload.language) {
    const l = payload.language;
    const text = l.abstained
      ? `lang: abstain (${l.script})`
      : `${l.language} · ${l.script}${l.romanized ? " · romanized" : l.mixed ? " · mixed" : ""}`;
    nodes.push(makePill(text));
  }
  if (typeof payload.confidence === "number") {
    const variant = payload.confidence >= 0.7 ? "ok" : payload.confidence >= 0.4 ? "warn" : "fail";
    nodes.push(makePill(`conf ${payload.confidence.toFixed(2)}`, variant));
  }
  if (typeof payload.elapsed_ms === "number") {
    nodes.push(makePill(`${payload.elapsed_ms.toFixed(1)} ms`));
  }
  nodes.push(inspectBtn);
  shell.meta.replaceChildren(...nodes);

  const cites = Array.isArray(payload.citations) ? payload.citations : [];
  if (cites.length > 0) {
    const frag = document.createDocumentFragment();
    for (const c of cites) {
      const li = document.createElement("li");
      const safe = validateSafeUrl(c.url);
      if (safe) {
        const a = document.createElement("a");
        a.href = safe;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = c.title || c.source;
        li.appendChild(a);
      } else {
        li.textContent = c.title || c.source;
      }
      if (c.stale) li.appendChild(document.createTextNode(" (stale cache)"));
      frag.appendChild(li);
    }
    shell.citationsEl.replaceChildren(frag);
    shell.citationsEl.hidden = false;
  }
}

/* ---------- Streaming & network requests ---------- */
function setBusy(busy) {
  sendBtn.disabled = busy;
  stopBtn.hidden = !busy;
}

function stopActiveRequest() {
  if (state.activeAbort) {
    state.activeAbort.abort();
    state.activeAbort = null;
  }
  if (state.activeEventSource) {
    state.activeEventSource.close();
    state.activeEventSource = null;
  }
  setBusy(false);
}

function parseSseBuffer(buffer, onEvent) {
  let remaining = buffer;
  let sepIdx;
  while ((sepIdx = remaining.indexOf("\n\n")) !== -1) {
    const block = remaining.slice(0, sepIdx);
    remaining = remaining.slice(sepIdx + 2);
    let eventName = "message";
    const dataLines = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) eventName = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
    }
    if (!dataLines.length) continue;
    try {
      onEvent(eventName, JSON.parse(dataLines.join("\n")));
    } catch {
      // Ignore malformed SSE chunk
    }
  }
  return remaining;
}

async function sendMessage(rawText) {
  stopActiveRequest();
  appendUserMessage(rawText);

  const traceId = `t-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
  const liveRecord = {
    trace: [],
    language: null,
    route_class: null,
    confidence: null,
    elapsed_ms: null,
  };
  state.turnsByTrace.set(traceId, liveRecord);
  state.latestTraceId = traceId;
  renderTrace(liveRecord);

  const shell = createAssistantMessageShell(traceId);
  let streamedAnswer = "";
  setBusy(true);
  announce("Sending message to assistant daemon.");

  const handleTrace = (ev) => {
    liveRecord.trace.push(ev);
    if (ev.stage === "identify_language_and_script") {
      liveRecord.language = ev.evidence;
    } else if (ev.stage === "route") {
      liveRecord.route_class = ev.decision;
    }
    if (state.latestTraceId === traceId) renderTrace(liveRecord);
  };

  const handleToken = (payload) => {
    streamedAnswer += payload.text || "";
    renderMarkdown(shell.body, streamedAnswer);
    scrollToBottom();
  };

  const handleDone = (payload) => {
    liveRecord.trace = payload.trace || liveRecord.trace;
    liveRecord.language = payload.language || liveRecord.language;
    liveRecord.route_class = payload.route_class || liveRecord.route_class;
    liveRecord.confidence = payload.confidence;
    liveRecord.elapsed_ms = payload.elapsed_ms;
    renderMarkdown(shell.body, payload.answer || streamedAnswer);
    finalizeAssistantMeta(shell, payload, traceId);
    if (state.latestTraceId === traceId) renderTrace(liveRecord);
    announce("Assistant reply complete.");
    scrollToBottom();
    void checkHealth();
  };

  const bodyJson = JSON.stringify({
    session_id: state.sessionId,
    text: rawText,
    options: {},
  });

  try {
    if (state.transport === "json") {
      const ctrl = new AbortController();
      state.activeAbort = ctrl;
      const resp = await fetch(apiUrl("/answer"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: bodyJson,
        signal: ctrl.signal,
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      handleDone(await resp.json());
    } else if (state.transport === "eventsource") {
      const ctrl = new AbortController();
      state.activeAbort = ctrl;
      const createResp = await fetch(apiUrl("/tasks"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: bodyJson,
        signal: ctrl.signal,
      });
      if (!createResp.ok) throw new Error(`HTTP ${createResp.status}`);
      const { task_id } = await createResp.json();
      await new Promise((resolve, reject) => {
        const es = new EventSource(apiUrl(`/events/${encodeURIComponent(task_id)}`));
        state.activeEventSource = es;
        es.addEventListener("trace", (e) => handleTrace(JSON.parse(e.data)));
        es.addEventListener("token", (e) => handleToken(JSON.parse(e.data)));
        es.addEventListener("done", (e) => {
          handleDone(JSON.parse(e.data));
          es.close();
          state.activeEventSource = null;
          resolve();
        });
        es.addEventListener("error", () => {
          es.close();
          state.activeEventSource = null;
          reject(new Error("EventSource connection closed before completion"));
        });
      });
    } else {
      const ctrl = new AbortController();
      state.activeAbort = ctrl;
      const resp = await fetch(apiUrl("/stream"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: bodyJson,
        signal: ctrl.signal,
      });
      if (!resp.ok || !resp.body) throw new Error(`HTTP ${resp.status}`);
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
        buffer = parseSseBuffer(buffer, (eventName, data) => {
          if (eventName === "trace") handleTrace(data);
          else if (eventName === "token") handleToken(data);
          else if (eventName === "done") handleDone(data);
        });
      }
    }
  } catch (err) {
    if (err && err.name === "AbortError") {
      renderMarkdown(shell.body, streamedAnswer ? `${streamedAnswer}\n\n*(stopped)*` : "*(stopped)*");
    } else {
      const msg = err instanceof Error ? err.message : "Request failed";
      renderMarkdown(
        shell.body,
        `Could not reach the backend (\`${msg}\`). Check that \`python3 -m assistant --port 8080\` is running.`,
      );
      shell.meta.replaceChildren(makePill("error", "fail"));
      void checkHealth();
    }
  } finally {
    state.activeAbort = null;
    state.activeEventSource = null;
    setBusy(false);
  }
}

/* ---------- IME-safe Enter-to-submit ---------- */
chatInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    if (event.isComposing || event.keyCode === 229) {
      return;
    }
    chatForm.requestSubmit();
  }
});

chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = chatInput.value;
  chatInput.value = "";
  void sendMessage(text);
  chatInput.focus();
});

stopBtn.addEventListener("click", stopActiveRequest);

starterPrompts.addEventListener("click", (event) => {
  const btn = event.target.closest("button[data-prompt]");
  if (!btn) return;
  void sendMessage(btn.dataset.prompt || "");
});

/* ---------- Session & Settings ---------- */
function startNewSession() {
  stopActiveRequest();
  state.sessionId = makeSessionId();
  writeStorage(STORAGE_KEYS.sessionId, state.sessionId);
  state.turnsByTrace.clear();
  state.latestTraceId = null;
  messagesEl.replaceChildren(emptyState);
  emptyState.hidden = false;
  renderTrace(null);
  syncMetaBadges();
  announce("Started a new session.");
}

async function refreshSessionInfo() {
  settingsSessionId.textContent = state.sessionId;
  try {
    const resp = await fetch(apiUrl(`/api/session/${encodeURIComponent(state.sessionId)}`), {
      cache: "no-store",
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    settingsTurnCount.textContent = String((data.turns || []).length);
    const entries = Object.entries(data.profile || {});
    settingsProfile.textContent = entries.length
      ? entries.map(([k, v]) => `${k}=${v}`).join(", ")
      : "none";
  } catch {
    settingsTurnCount.textContent = "unavailable";
    settingsProfile.textContent = "unavailable";
  }
}

newSessionBtn.addEventListener("click", startNewSession);
newSessionModalBtn.addEventListener("click", () => {
  startNewSession();
  void refreshSessionInfo();
});
refreshSessionBtn.addEventListener("click", () => void refreshSessionInfo());

clearSessionBtn.addEventListener("click", async () => {
  try {
    await fetch(apiUrl(`/api/session/${encodeURIComponent(state.sessionId)}`), {
      method: "DELETE",
    });
  } catch {
    // Ignore when offline; still reset local view
  }
  startNewSession();
  void refreshSessionInfo();
});

saveSettingsBtn.addEventListener("click", () => {
  const rawUrl = backendUrlInput.value.trim();
  if (rawUrl) {
    try {
      const parsed = new URL(rawUrl);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
        throw new Error("Only http:// or https:// URLs are allowed.");
      }
      state.backendUrl = parsed.origin;
      backendUrlError.hidden = true;
    } catch (err) {
      backendUrlError.textContent = err instanceof Error ? err.message : "Invalid URL";
      backendUrlError.hidden = false;
      return;
    }
  } else {
    state.backendUrl = "";
    backendUrlError.hidden = true;
  }

  state.transport = transportSelect.value;
  writeStorage(STORAGE_KEYS.backendUrl, state.backendUrl);
  writeStorage(STORAGE_KEYS.transport, state.transport);

  const selectedTheme = document.querySelector('input[name="theme"]:checked')?.value || "system";
  applyThemeOverride(selectedTheme);
  syncMetaBadges();
  settingsDialog.close("save");
  void checkHealth();
});

/* ---------- Boot ---------- */
const initialTheme = readStorage(STORAGE_KEYS.colorScheme);
updateSystemThemeLabel();
applyThemeOverride(initialTheme === "light" || initialTheme === "dark" ? initialTheme : "system");
transportSelect.value = state.transport;
backendUrlInput.value = state.backendUrl;
syncMetaBadges();
syncTraceMode();
void checkHealth();
setInterval(() => {
  if (!document.hidden) void checkHealth();
}, 30_000);
