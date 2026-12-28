import { renderMarkdown, validateSafeUrl } from "./markdown.js";
import { parseSseBuffer } from "./sse.js";
import { readSession, readStorage, writeSession, writeStorage } from "./storage.js";

const STORAGE_KEYS = {
  sessionId: "nna.session_id",
  transport: "nna.transport",
  backendUrl: "nna.backend_url",
  enterBehavior: "nna.enter_behavior",
  autoRetry: "nna.auto_retry",
  model: "nna.model",
  colorScheme: "color-scheme",
};

const TRANSPORT_LABELS = {
  "fetch-stream": "POST /stream (fetch)",
  eventsource: "GET /events/{task_id} (EventSource)",
  json: "POST /answer (JSON)",
};

const MAX_ATTACHMENTS = 10;
const MAX_ATTACHMENT_BYTES = 200 * 1024; // 200 KB per-file cap (matches persistent session store)

// Elements
const appShell = document.getElementById("app-shell");
const healthPill = document.getElementById("health-pill");
const healthLabel = document.getElementById("health-label");
const offlineBanner = document.getElementById("offline-banner");
const retryHealthBtn = document.getElementById("retry-health-btn");
const messagesEl = document.getElementById("messages");
const emptyState = document.getElementById("empty-state");
const chatViewport = document.getElementById("chat-viewport");
const composerWrap = document.getElementById("composer-wrap");
const chatForm = document.getElementById("chat-form");
const chatInput = document.getElementById("chat-input");
const sendBtn = document.getElementById("send-btn");
const stopBtn = document.getElementById("stop-btn");
const attachBtn = document.getElementById("attach-btn");
const newlineBtn = document.getElementById("newline-btn");
const fileInput = document.getElementById("file-input");
const attachmentTray = document.getElementById("attachment-tray");
const attachmentError = document.getElementById("attachment-error");
const mentionMenu = document.getElementById("mention-menu");
const transportBadge = document.getElementById("transport-badge");
const enterModeBadge = document.getElementById("enter-mode-badge");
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
const enterBehaviorSelect = document.getElementById("enter-behavior-select");
const retrySelect = document.getElementById("retry-select");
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
  enterBehavior: readStorage(STORAGE_KEYS.enterBehavior) || "send",
  autoRetry: Number(readStorage(STORAGE_KEYS.autoRetry) ?? 2),
  model: readStorage(STORAGE_KEYS.model) || "auto",
  attachments: [], // [{ name, mime, size, text }]
  mentionMatches: [],
  mentionIndex: 0,
  mentionRange: null, // { start, end }
  activeAbort: null,
  activeEventSource: null,
  turnsByTrace: new Map(),
  latestTraceId: null,
  desktopTraceOpen: true,
  lastTitle: "",
};

/* ---------- Composer drafts live in sessionStorage (per tab, per chat) ---------- */
function draftKey(sessionId) {
  return `nna.draft.${sessionId}`;
}

function saveDraft() {
  writeSession(draftKey(state.sessionId), chatInput.value);
}

function restoreDraft() {
  const saved = readSession(draftKey(state.sessionId));
  chatInput.value = saved || "";
  autoGrowComposer();
}

function clearDraft() {
  writeSession(draftKey(state.sessionId), "");
}

/* ---------- One refresh after a reply instead of three requests ---------- */
async function refreshAfterTurn() {
  try {
    const resp = await fetch(apiUrl(`/api/session/${encodeURIComponent(state.sessionId)}`), {
      cache: "no-store",
    });
    if (!resp.ok) return;
    const data = await resp.json();
    const turns = data.turns || [];
    const articles = [...messagesEl.querySelectorAll("article.msg")];
    const n = Math.min(turns.length, articles.length);
    for (let i = 0; i < n; i += 1) {
      const turn = turns[turns.length - n + i];
      const article = articles[articles.length - n + i];
      if (turn && turn.turn_id) article.dataset.turnId = turn.turn_id;
    }
    const title = data.title || "";
    if (title !== state.lastTitle) {
      state.lastTitle = title;
      void loadSessionList();
    }
  } catch {
    /* offline — the sidebar keeps its previous state */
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

function formatBytes(bytes) {
  if (typeof bytes !== "number" || Number.isNaN(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function syncMetaBadges() {
  transportBadge.textContent = TRANSPORT_LABELS[state.transport] || state.transport;
  enterModeBadge.textContent =
    state.enterBehavior === "newline" ? "Enter: newline" : "Enter: send";
  sessionBadge.textContent = `session: ${state.sessionId}`;
  settingsSessionId.textContent = state.sessionId;
  chatInput.placeholder =
    state.enterBehavior === "newline"
      ? "Multiline message… (Enter for newline, tap Send; @ to reference attached files)"
      : "Message Non-NN Assistant… (Shift+Enter for newline; @ to reference attached files)";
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
settingsOpenBtn.addEventListener("click", () => {
  void refreshSessionInfo();
  void loadSkillsPanel();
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
        // Ignore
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
    traceToggle.setAttribute("aria-expanded", String(traceDrawer.hasAttribute("aria-modal")));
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
  if (!desktopQuery.matches && !traceSheet.contains(event.target)) closeTraceDrawer();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !mentionMenu.hidden) {
    hideMentionMenu();
    return;
  }
  if (event.key === "Escape" && !desktopQuery.matches && traceDrawer.hasAttribute("aria-modal")) {
    closeTraceDrawer();
  }
});
desktopQuery.addEventListener("change", syncTraceMode);

/* ---------- Multi-file upload & @filename autocomplete ---------- */
function showAttachmentError(msg) {
  if (!msg) {
    attachmentError.textContent = "";
    attachmentError.hidden = true;
  } else {
    attachmentError.textContent = msg;
    attachmentError.hidden = false;
  }
}

function renderAttachments() {
  if (!state.attachments.length) {
    attachmentTray.replaceChildren();
    attachmentTray.hidden = true;
    return;
  }
  const frag = document.createDocumentFragment();
  state.attachments.forEach((att, idx) => {
    const chip = document.createElement("span");
    chip.className = "att-chip";

    const insertBtn = document.createElement("button");
    insertBtn.type = "button";
    insertBtn.className = "att-insert";
    insertBtn.textContent = `@${att.name}`;
    insertBtn.title = `Insert @${att.name} into message`;
    insertBtn.addEventListener("click", () => insertAtCursor(`@${att.name} `));

    const sizeSpan = document.createElement("span");
    sizeSpan.className = "att-size";
    sizeSpan.textContent = formatBytes(att.size);

    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "att-remove";
    removeBtn.textContent = "×";
    removeBtn.setAttribute("aria-label", `Remove ${att.name}`);
    removeBtn.addEventListener("click", () => {
      const target = state.attachments[idx];
      state.attachments.splice(idx, 1);
      if (target && target.persisted) {
        void fetch(
          apiUrl(`/api/session/${encodeURIComponent(state.sessionId)}/files/${encodeURIComponent(target.name)}`),
          { method: "DELETE" },
        ).catch(() => {});
      }
      showAttachmentError("");
      renderAttachments();
      hideMentionMenu();
    });

    if (att.persisted) {
      chip.title = `Saved in session (${att.chunk_count ?? 0} FTS5 chunks · ${att.extractor || "utf8"})`;
    }
    chip.append(insertBtn, sizeSpan, removeBtn);
    frag.appendChild(chip);
  });
  attachmentTray.replaceChildren(frag);
  attachmentTray.hidden = false;
}

function insertAtCursor(text) {
  const start = chatInput.selectionStart ?? chatInput.value.length;
  const end = chatInput.selectionEnd ?? chatInput.value.length;
  const before = chatInput.value.slice(0, start);
  const after = chatInput.value.slice(end);
  chatInput.value = before + text + after;
  const pos = start + text.length;
  chatInput.setSelectionRange(pos, pos);
  chatInput.focus();
}

function sanitizeFileName(rawName) {
  return String(rawName || "file.txt")
    .replace(/\\/g, "/")
    .split("/")
    .pop()
    .replace(/[^A-Za-z0-9._\-]/g, "_")
    .slice(0, 120) || "file.txt";
}

async function loadPersistedFiles() {
  try {
    const resp = await fetch(apiUrl(`/api/session/${encodeURIComponent(state.sessionId)}/files`), {
      cache: "no-store",
    });
    if (!resp.ok) return;
    const data = await resp.json();
    const saved = Array.isArray(data.files) ? data.files : [];
    const unsaved = state.attachments.filter((a) => !a.persisted);
    state.attachments = [
      ...saved.map((f) => ({
        name: f.name,
        mime: f.mime || "text/plain",
        size: f.size || 0,
        chunk_count: f.chunk_count || 0,
        extractor: f.extractor || "utf8_stdlib",
        persisted: true,
      })),
      ...unsaved.filter((u) => !saved.some((s) => s.name === u.name)),
    ];
    renderAttachments();
  } catch {
    // Offline: keep current local tray
  }
}

function arrayBufferToBase64(buf) {
  const bytes = new Uint8Array(buf);
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

async function addFiles(fileList) {
  showAttachmentError("");
  const incoming = Array.from(fileList || []);
  if (!incoming.length) return;

  const uploadBatch = [];
  const localFallback = [];
  const errors = [];

  for (const file of incoming) {
    if (state.attachments.length + uploadBatch.length >= MAX_ATTACHMENTS) {
      errors.push(`Maximum ${MAX_ATTACHMENTS} files per session.`);
      break;
    }
    const cleanName = sanitizeFileName(file.name);
    if (file.size > MAX_ATTACHMENT_BYTES) {
      errors.push(`${cleanName} exceeds 200 KB per-file limit.`);
      continue;
    }
    const isDocx = /\.docx$/i.test(cleanName);
    const isPdf = /\.pdf$/i.test(cleanName);
    const looksText =
      !file.type ||
      file.type.startsWith("text/") ||
      /\.(txt|md|markdown|csv|json|log|py|js|ts|html|css|xml|yaml|yml|toml|ini|cfg)$/i.test(cleanName);

    if (isDocx || isPdf) {
      const b64 = arrayBufferToBase64(await file.arrayBuffer());
      uploadBatch.push({
        name: cleanName,
        mime: file.type || (isDocx ? "application/vnd.openxmlformats-officedocument.wordprocessingml.document" : "application/pdf"),
        size: file.size,
        content_b64: b64,
      });
      continue;
    }
    if (!looksText) {
      errors.push(`${cleanName}: unsupported binary format (text/code and .docx supported).`);
      continue;
    }
    const text = await file.text();
    if (text.includes("\0")) {
      errors.push(`${cleanName}: appears to be binary.`);
      continue;
    }
    const entry = {
      name: cleanName,
      mime: file.type || "text/plain",
      size: file.size,
      text,
      persisted: false,
    };
    uploadBatch.push({ name: entry.name, mime: entry.mime, size: entry.size, text });
    localFallback.push(entry);
  }

  if (uploadBatch.length) {
    try {
      const resp = await fetch(
        apiUrl(`/api/session/${encodeURIComponent(state.sessionId)}/files`),
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ files: uploadBatch }),
        },
      );
      const data = await resp.json();
      if (Array.isArray(data.errors) && data.errors.length) errors.push(...data.errors);
      if (Array.isArray(data.files)) {
        state.attachments = data.files.map((f) => ({
          name: f.name,
          mime: f.mime || "text/plain",
          size: f.size || 0,
          chunk_count: f.chunk_count || 0,
          extractor: f.extractor || "utf8_stdlib",
          persisted: true,
        }));
      }
    } catch {
      // Offline fallback: keep text attachments client-side until next send
      for (const entry of localFallback) {
        if (!state.attachments.some((a) => a.name === entry.name)) {
          state.attachments.push(entry);
        }
      }
      errors.push("Offline — text files kept in browser memory for this turn.");
    }
  }

  renderAttachments();
  if (errors.length) showAttachmentError(errors.join(" "));
}

attachBtn.addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => {
  void addFiles(fileInput.files);
  fileInput.value = "";
});

newlineBtn.addEventListener("click", () => insertAtCursor("\n"));

// Drag-and-drop file attachment onto composer area
for (const evName of ["dragenter", "dragover"]) {
  composerWrap.addEventListener(evName, (e) => {
    e.preventDefault();
    composerWrap.classList.add("is-dragover");
  });
}
for (const evName of ["dragleave", "drop"]) {
  composerWrap.addEventListener(evName, (e) => {
    e.preventDefault();
    composerWrap.classList.remove("is-dragover");
  });
}
composerWrap.addEventListener("drop", (e) => {
  if (e.dataTransfer?.files?.length) void addFiles(e.dataTransfer.files);
});

function hideMentionMenu() {
  state.mentionMatches = [];
  state.mentionRange = null;
  mentionMenu.replaceChildren();
  mentionMenu.hidden = true;
}

function applyMentionChoice(name) {
  if (!state.mentionRange) return;
  const { start, end } = state.mentionRange;
  const before = chatInput.value.slice(0, start);
  const after = chatInput.value.slice(end);
  const insert = `@${name} `;
  chatInput.value = before + insert + after;
  const pos = start + insert.length;
  chatInput.setSelectionRange(pos, pos);
  hideMentionMenu();
  chatInput.focus();
}

function renderMentionMenu() {
  if (!state.mentionMatches.length) {
    hideMentionMenu();
    return;
  }
  const frag = document.createDocumentFragment();
  state.mentionMatches.forEach((att, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "mention-item";
    btn.setAttribute("role", "option");
    btn.setAttribute("aria-selected", String(idx === state.mentionIndex));

    const nameSpan = document.createElement("span");
    nameSpan.textContent = `@${att.name}`;
    const sizeSpan = document.createElement("span");
    sizeSpan.className = "att-size";
    sizeSpan.textContent = formatBytes(att.size);
    btn.append(nameSpan, sizeSpan);
    btn.addEventListener("click", () => applyMentionChoice(att.name));
    frag.appendChild(btn);
  });
  mentionMenu.replaceChildren(frag);
  mentionMenu.hidden = false;
}

function updateMentionSuggestions() {
  if (!state.attachments.length) {
    hideMentionMenu();
    return;
  }
  const cursor = chatInput.selectionStart ?? chatInput.value.length;
  const before = chatInput.value.slice(0, cursor);
  const match = /(^|\s)@([A-Za-z0-9._\-]*)$/.exec(before);
  if (!match) {
    hideMentionMenu();
    return;
  }
  const query = match[2].toLowerCase();
  const matches = state.attachments.filter((a) => a.name.toLowerCase().includes(query));
  if (!matches.length) {
    hideMentionMenu();
    return;
  }
  state.mentionMatches = matches;
  state.mentionIndex = Math.min(state.mentionIndex, matches.length - 1);
  state.mentionRange = { start: cursor - query.length - 1, end: cursor };
  renderMentionMenu();
}

chatInput.addEventListener("input", updateMentionSuggestions);
chatInput.addEventListener("click", updateMentionSuggestions);

/* ---------- Health polling ---------- */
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
    if (
      ev.stage === "identify_language_and_script" ||
      ev.stage === "verify" ||
      ev.stage === "route" ||
      ev.stage === "realise"
    ) {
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

function makePill(text, variant = "") {
  const span = document.createElement("span");
  span.className = variant ? `pill pill-${variant}` : "pill";
  span.textContent = text;
  return span;
}

function appendUserMessage(text, sentAttachments) {
  emptyState.hidden = true;
  const article = document.createElement("article");
  article.className = "msg msg-user";

  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  bubble.textContent = text;
  article.appendChild(bubble);

  if (sentAttachments && sentAttachments.length) {
    const meta = document.createElement("div");
    meta.className = "msg-meta";
    for (const att of sentAttachments) {
      meta.appendChild(makePill(`@${att.name}`));
    }
    article.appendChild(meta);
  }
  messagesEl.appendChild(article);
  scrollToBottom();
}

function createAssistantMessageShell(traceId) {
  const article = document.createElement("article");
  article.className = "msg msg-assistant";

  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";

  const thinkingEl = document.createElement("details");
  thinkingEl.className = "thinking";
  thinkingEl.hidden = true;
  const thinkingSummary = document.createElement("summary");
  thinkingSummary.textContent = "Thinking";
  const thinkingList = document.createElement("ol");
  thinkingList.className = "thinking-list";
  thinkingEl.append(thinkingSummary, thinkingList);

  const body = document.createElement("div");
  body.className = "msg-body";
  body.textContent = "Running pipeline…";

  const citationsEl = document.createElement("ul");
  citationsEl.className = "citations";
  citationsEl.hidden = true;

  bubble.append(thinkingEl, body, citationsEl);

  const meta = document.createElement("div");
  meta.className = "msg-meta";
  const inspectBtn = document.createElement("button");
  inspectBtn.type = "button";
  inspectBtn.className = "meta-btn";
  inspectBtn.textContent = "Trace";
  inspectBtn.addEventListener("click", () => {
    renderTrace(state.turnsByTrace.get(traceId));
    if (!desktopQuery.matches || !state.desktopTraceOpen) void openTraceDrawer();
  });
  meta.appendChild(inspectBtn);

  article.append(bubble, meta);
  messagesEl.appendChild(article);
  scrollToBottom();
  return { article, body, meta, citationsEl, thinkingEl, thinkingList };
}

async function syncTurnIds() {
  try {
    const resp = await fetch(apiUrl(`/api/session/${encodeURIComponent(state.sessionId)}`), { cache: "no-store" });
    if (!resp.ok) return;
    const data = await resp.json();
    const turns = data.turns || [];
    const articles = [...messagesEl.querySelectorAll("article.msg")];
    const n = Math.min(turns.length, articles.length);
    for (let i = 0; i < n; i += 1) {
      const turn = turns[turns.length - n + i];
      const article = articles[articles.length - n + i];
      if (turn && turn.turn_id) article.dataset.turnId = turn.turn_id;
    }
  } catch {
    /* offline — fork and edit stay unavailable */
  }
}

async function forkFrom(article) {
  let turnId = article?.dataset?.turnId || "";
  if (!turnId) {
    await syncTurnIds();
    turnId = article?.dataset?.turnId || "";
  }
  try {
    const resp = await fetch(apiUrl(`/api/session/${encodeURIComponent(state.sessionId)}/fork`), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(turnId ? { turn_id: turnId } : {}),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    await switchSession(data.session_id);
    void loadSessionList();
    announce("Forked into a new chat.");
  } catch {
    announce("Could not fork the chat.");
  }
}

async function editAndResend(article) {
  let turnId = article?.dataset?.turnId || "";
  if (!turnId) {
    await syncTurnIds();
    turnId = article?.dataset?.turnId || "";
  }
  if (!turnId) return;
  const text = (article.querySelector(".msg-bubble")?.textContent || "").trim();
  if (!text) return;
  try {
    const resp = await fetch(apiUrl(`/api/session/${encodeURIComponent(state.sessionId)}/truncate`), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ turn_id: turnId }),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  } catch {
    announce("Could not edit that message.");
    return;
  }
  let node = article;
  while (node) {
    const next = node.nextElementSibling;
    node.remove();
    node = next;
  }
  void sendMessage(text, []);
}

function makeForkButton(article) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "meta-btn";
  btn.textContent = "Fork";
  btn.title = "Branch a new chat from this message";
  btn.addEventListener("click", () => void forkFrom(article));
  return btn;
}

function renderThinking(shell, statements) {
  if (!shell.thinkingEl || !Array.isArray(statements) || statements.length === 0) return;
  const frag = document.createDocumentFragment();
  for (const line of statements) {
    const li = document.createElement("li");
    li.textContent = String(line);
    frag.appendChild(li);
  }
  shell.thinkingList.replaceChildren(frag);
  shell.thinkingEl.hidden = false;
  shell.thinkingEl.open = false;
}

function fallbackCopy(text, done) {
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  area.select();
  try {
    document.execCommand("copy");
    done();
  } catch {
    /* ignore */
  }
  document.body.removeChild(area);
}

function makeCopyButton(text) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "meta-btn";
  btn.textContent = "Copy";
  btn.addEventListener("click", () => {
    const done = () => {
      btn.textContent = "Copied";
      setTimeout(() => (btn.textContent = "Copy"), 1200);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
    } else {
      fallbackCopy(text, done);
    }
  });
  return btn;
}

function makeSpeakButton(text) {
  if (!("speechSynthesis" in window)) return null;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "meta-btn";
  btn.textContent = "Read";
  btn.addEventListener("click", () => {
    if (btn.dataset.speaking === "1") {
      window.speechSynthesis.cancel();
      btn.dataset.speaking = "";
      btn.textContent = "Read";
      btn.classList.remove("active");
      return;
    }
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text.slice(0, 4000));
    utterance.lang = document.documentElement.lang || "en-IN";
    utterance.onend = () => {
      btn.dataset.speaking = "";
      btn.textContent = "Read";
      btn.classList.remove("active");
    };
    btn.dataset.speaking = "1";
    btn.textContent = "Stop";
    btn.classList.add("active");
    window.speechSynthesis.speak(utterance);
  });
  return btn;
}

function finalizeAssistantMeta(shell, payload, traceId) {
  const inspectBtn = document.createElement("button");
  inspectBtn.type = "button";
  inspectBtn.className = "meta-btn";
  inspectBtn.textContent = "Trace";
  inspectBtn.addEventListener("click", () => {
    renderTrace(state.turnsByTrace.get(traceId));
    if (!desktopQuery.matches || !state.desktopTraceOpen) void openTraceDrawer();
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
  const answerText = String(payload.answer || "");
  if (answerText) {
    nodes.push(makeCopyButton(answerText));
    const speakBtn = makeSpeakButton(answerText);
    if (speakBtn) nodes.push(speakBtn);
  }
  if (shell.article) nodes.push(makeForkButton(shell.article));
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

function showSendFailure(shell, err, ctx) {
  const msg = err instanceof Error ? err.message : "Request failed";
  const attempt = Number(ctx.attempt) || 0;
  const willRetry = state.autoRetry > attempt;
  renderMarkdown(
    shell.body,
    `Could not reach the backend (\`${msg}\`).\n\n` +
      `If you are on GitHub Pages there is no backend on this origin — open **Settings → Backend URL** and set it to your daemon, for example \`http://127.0.0.1:8080\`.`,
  );
  const meta = document.createElement("div");
  meta.className = "msg-meta";
  meta.appendChild(makePill("error", "fail"));
  if (willRetry) meta.appendChild(makePill(`retrying ${attempt + 1}/${state.autoRetry}`));
  const retryBtn = document.createElement("button");
  retryBtn.type = "button";
  retryBtn.className = "meta-btn";
  retryBtn.textContent = "Retry";
  retryBtn.addEventListener("click", () => retrySend(shell, { ...ctx, attempt: 0 }));
  meta.appendChild(retryBtn);
  shell.meta.replaceChildren(meta);
  if (willRetry) {
    const delay = 800 * 2 ** attempt;
    setTimeout(() => {
      if (shell.article && shell.article.isConnected) {
        retrySend(shell, { ...ctx, attempt: attempt + 1 });
      }
    }, delay);
  }
}

function retrySend(shell, ctx) {
  if (!shell.article || !shell.article.isConnected) return;
  const userArticle = shell.article.previousElementSibling;
  shell.article.remove();
  if (userArticle && userArticle.classList.contains("msg-user")) userArticle.remove();
  state.turnsByTrace.delete(ctx.traceId);
  void sendMessage(ctx.rawText, ctx.sentAttachments);
}

async function sendMessage(rawText, sentAttachments, badgeRefs) {
  stopActiveRequest();
  clearDraft();
  appendUserMessage(rawText, (badgeRefs && badgeRefs.length) ? badgeRefs : sentAttachments);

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
    if (ev.stage === "identify_language_and_script") liveRecord.language = ev.evidence;
    else if (ev.stage === "route") liveRecord.route_class = ev.decision;
    if (state.latestTraceId === traceId) renderTrace(liveRecord);
  };

  const handleDag = (dag) => {
    if (!streamedAnswer) {
      shell.body.textContent = `Task ${dag.task_id} (${dag.source}) done…`;
    }
  };

  const handleGate = (gate) => {
    if (!streamedAnswer) {
      shell.body.textContent = `Verification gate: ${gate.passed ? "pass" : "fail"}…`;
    }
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
    liveRecord.thinking = payload.thinking || [];
    renderThinking(shell, payload.thinking);
    renderMarkdown(shell.body, payload.answer || streamedAnswer);
    finalizeAssistantMeta(shell, payload, traceId);
    if (state.latestTraceId === traceId) renderTrace(liveRecord);
    announce("Assistant reply complete.");
    scrollToBottom();
    void checkHealth();
    void refreshAfterTurn();
  };

  const bodyJson = JSON.stringify({
    session_id: state.sessionId,
    text: rawText,
    options: { model: state.model || "auto" },
    attachments: sentAttachments || [],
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
        es.addEventListener("dag", (e) => handleDag(JSON.parse(e.data)));
        es.addEventListener("gate", (e) => handleGate(JSON.parse(e.data)));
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
          else if (eventName === "dag") handleDag(data);
          else if (eventName === "gate") handleGate(data);
          else if (eventName === "token") handleToken(data);
          else if (eventName === "done") handleDone(data);
        });
      }
    }
  } catch (err) {
    if (err && err.name === "AbortError") {
      renderMarkdown(shell.body, streamedAnswer ? `${streamedAnswer}\n\n*(stopped)*` : "*(stopped)*");
    } else {
      showSendFailure(shell, err, {
        rawText,
        sentAttachments,
        traceId,
        attempt: 0,
      });
      void checkHealth();
    }
  } finally {
    state.activeAbort = null;
    state.activeEventSource = null;
    setBusy(false);
  }
}

/* ---------- IME-safe Enter handling + @mention navigation ---------- */
chatInput.addEventListener("keydown", (event) => {
  if (event.key === "/" && chatInput.value === "" && !event.ctrlKey && !event.metaKey) {
    event.preventDefault();
    void openPalette();
    return;
  }
  if (!mentionMenu.hidden && state.mentionMatches.length) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      state.mentionIndex = (state.mentionIndex + 1) % state.mentionMatches.length;
      renderMentionMenu();
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      state.mentionIndex =
        (state.mentionIndex - 1 + state.mentionMatches.length) % state.mentionMatches.length;
      renderMentionMenu();
      return;
    }
    if (event.key === "Tab" || (event.key === "Enter" && !event.isComposing && event.keyCode !== 229)) {
      event.preventDefault();
      applyMentionChoice(state.mentionMatches[state.mentionIndex].name);
      return;
    }
  }

  if (state.enterBehavior === "newline") {
    return; // Native Enter inserts newline; explicit Send button or Ctrl/Cmd+Enter submits
  }

  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    chatForm.requestSubmit();
    return;
  }

  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    if (event.isComposing || event.keyCode === 229) return;
    chatForm.requestSubmit();
  }
});

chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  hideMentionMenu();
  const text = chatInput.value;
  // Send only unsaved inline attachments; persisted session files stay in the tray across turns!
  const unsavedAttachments = state.attachments.filter((a) => !a.persisted && typeof a.text === "string");
  const mentionedNames = state.attachments
    .filter((a) => text.toLowerCase().includes(`@${a.name.toLowerCase()}`))
    .map((a) => ({ name: a.name }));
  chatInput.value = "";
  state.attachments = state.attachments.filter((a) => a.persisted);
  renderAttachments();
  showAttachmentError("");
  void sendMessage(text, unsavedAttachments, mentionedNames);
  chatInput.focus();
});

stopBtn.addEventListener("click", stopActiveRequest);

starterPrompts.addEventListener("click", (event) => {
  const btn = event.target.closest("button[data-prompt]");
  if (!btn) return;
  void sendMessage(btn.dataset.prompt || "", []);
});

/* ---------- Session & Settings ---------- */
function startNewSession() {
  stopActiveRequest();
  state.sessionId = makeSessionId();
  writeStorage(STORAGE_KEYS.sessionId, state.sessionId);
  state.turnsByTrace.clear();
  state.latestTraceId = null;
  state.attachments = [];
  renderAttachments();
  hideMentionMenu();
  messagesEl.replaceChildren(emptyState);
  emptyState.hidden = false;
  renderTrace(null);
  syncMetaBadges();
  restoreDraft();
  announce("Started a new session.");
}

async function loadSkillsPanel() {
  const list = document.getElementById("skills-list");
  if (!list) return;
  try {
    const resp = await fetch(apiUrl("/api/skills"), { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    const frag = document.createDocumentFragment();
    for (const skill of data.skills || []) {
      const li = document.createElement("li");
      li.className = "skill-row";
      const title = document.createElement("strong");
      title.textContent = skill.title || skill.name;
      const desc = document.createElement("span");
      desc.className = "skill-desc";
      desc.textContent = ` — ${skill.description}`;
      const example = document.createElement("code");
      example.className = "skill-example";
      example.textContent = skill.example || "";
      example.title = "Try this";
      example.addEventListener("click", () => {
        chatInput.value = String(skill.example || "");
        chatInput.focus();
      });
      li.append(title, desc, document.createElement("br"), example);
      frag.appendChild(li);
    }
    list.replaceChildren(frag);
  } catch {
    list.textContent = "Skills unavailable.";
  }
}

async function refreshMemoryPanel() {
  const list = document.getElementById("memory-list");
  if (!list) return;
  try {
    const resp = await fetch(apiUrl(`/api/session/${encodeURIComponent(state.sessionId)}/memory`), {
      cache: "no-store",
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    const entries = Object.entries(data.profile || {});
    if (entries.length === 0) {
      list.textContent = "No explicit profile facts yet.";
      return;
    }
    const frag = document.createDocumentFragment();
    for (const [key, value] of entries) {
      const li = document.createElement("li");
      li.className = "memory-row";
      const label = document.createElement("span");
      label.textContent = `${key}: ${value}`;
      const del = document.createElement("button");
      del.type = "button";
      del.className = "btn btn-subtle";
      del.textContent = "Forget";
      del.addEventListener("click", async () => {
        try {
          await fetch(
            apiUrl(`/api/session/${encodeURIComponent(state.sessionId)}/memory/${encodeURIComponent(key)}`),
            { method: "DELETE" },
          );
          void refreshMemoryPanel();
          void refreshSessionInfo();
        } catch {
          /* ignore */
        }
      });
      li.append(label, del);
      frag.appendChild(li);
    }
    list.replaceChildren(frag);
  } catch {
    list.textContent = "Memory unavailable.";
  }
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
    void refreshMemoryPanel();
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
    // Ignore when offline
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
  state.enterBehavior = enterBehaviorSelect.value;
  state.autoRetry = Number(retrySelect?.value || 0);
  writeStorage(STORAGE_KEYS.backendUrl, state.backendUrl);
  writeStorage(STORAGE_KEYS.transport, state.transport);
  writeStorage(STORAGE_KEYS.enterBehavior, state.enterBehavior);
  writeStorage(STORAGE_KEYS.autoRetry, String(state.autoRetry));

  const selectedTheme = document.querySelector('input[name="theme"]:checked')?.value || "system";
  applyThemeOverride(selectedTheme);
  syncMetaBadges();
  settingsDialog.close("save");
  void checkHealth();
  void loadPersistedFiles();
});

/* ---------- Chats sidebar, transcript restore, command palette ---------- */
const sessionListEl = document.getElementById("session-list");
const sidebarNewChatBtn = document.getElementById("sidebar-new-chat");
const paletteDialog = document.getElementById("palette-dialog");
const paletteInput = document.getElementById("palette-input");
const paletteResults = document.getElementById("palette-results");
let skillsCache = [];

async function fetchSkills() {
  if (skillsCache.length) return skillsCache;
  try {
    const resp = await fetch(apiUrl("/api/skills"), { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    skillsCache = data.skills || [];
  } catch {
    skillsCache = [];
  }
  return skillsCache;
}

async function loadSessionList(search) {
  if (!sessionListEl) return;
  const query = typeof search === "string" ? search.trim() : "";
  try {
    const url = query
      ? `/api/sessions?limit=50&q=${encodeURIComponent(query)}`
      : "/api/sessions?limit=50";
    const resp = await fetch(apiUrl(url), { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    const sessions = data.sessions || [];
    if (sessions.length === 0) {
      const li = document.createElement("li");
      li.className = "session-empty";
      li.textContent = query ? "No chats match that search." : "No chats yet.";
      sessionListEl.replaceChildren(li);
      return;
    }
    const frag = document.createDocumentFragment();
    for (const s of sessions) {
      const li = document.createElement("li");
      li.className = "session-item" + (s.session_id === state.sessionId ? " active" : "");

      const main = document.createElement("button");
      main.type = "button";
      main.className = "session-main";
      main.title = s.preview || s.title || s.session_id;
      const title = document.createElement("span");
      title.className = "session-title";
      title.textContent = s.title || s.session_id;
      const meta = document.createElement("span");
      meta.className = "session-meta";
      const turns = Number(s.turn_count) || 0;
      meta.textContent = `${turns} turn${turns === 1 ? "" : "s"}`;
      main.append(title, meta);
      main.addEventListener("click", () => void switchSession(s.session_id));

      const actions = document.createElement("div");
      actions.className = "session-actions";
      const renameBtn = document.createElement("button");
      renameBtn.type = "button";
      renameBtn.className = "btn btn-subtle";
      renameBtn.textContent = "Rename";
      renameBtn.addEventListener("click", async (event) => {
        event.stopPropagation();
        const next = window.prompt("Chat title", s.title || "");
        if (!next || !next.trim()) return;
        try {
          await fetch(apiUrl(`/api/sessions/${encodeURIComponent(s.session_id)}`), {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title: next.trim() }),
          });
          void loadSessionList();
        } catch {
          /* ignore */
        }
      });
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn btn-subtle";
      delBtn.textContent = "Delete";
      delBtn.addEventListener("click", async (event) => {
        event.stopPropagation();
        if (!window.confirm("Delete this chat and its stored turns?")) return;
        try {
          await fetch(apiUrl(`/api/session/${encodeURIComponent(s.session_id)}`), { method: "DELETE" });
          if (s.session_id === state.sessionId) startNewSession();
          void loadSessionList();
        } catch {
          /* ignore */
        }
      });
      actions.append(renameBtn, delBtn);

      li.append(main, actions);
      frag.appendChild(li);
    }
    sessionListEl.replaceChildren(frag);
  } catch {
    const li = document.createElement("li");
    li.className = "session-empty";
    li.textContent = "Chats unavailable.";
    sessionListEl.replaceChildren(li);
  }
}

function buildRestoredTurn(turn) {
  const article = document.createElement("article");
  article.className = "msg " + (turn.role === "user" ? "msg-user" : "msg-assistant");
  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  if (turn.role === "user") {
    bubble.textContent = turn.text;
  } else {
    const body = document.createElement("div");
    body.className = "msg-body";
    renderMarkdown(body, turn.text);
    bubble.appendChild(body);
    const meta = document.createElement("div");
    meta.className = "msg-meta";
    meta.appendChild(makeCopyButton(turn.text));
    const speakBtn = makeSpeakButton(turn.text);
    if (speakBtn) meta.appendChild(speakBtn);
    meta.appendChild(makeForkButton(article));
    article.append(bubble, meta);
    return article;
  }
  article.appendChild(bubble);
  const userMeta = document.createElement("div");
  userMeta.className = "msg-meta";
  const editBtn = document.createElement("button");
  editBtn.type = "button";
  editBtn.className = "meta-btn";
  editBtn.textContent = "Edit";
  editBtn.title = "Edit this message and resend it";
  editBtn.addEventListener("click", () => void editAndResend(article));
  userMeta.append(editBtn, makeForkButton(article));
  article.appendChild(userMeta);
  return article;
}

async function restoreTranscript(sessionId) {
  try {
    const resp = await fetch(apiUrl(`/api/session/${encodeURIComponent(sessionId)}`), {
      cache: "no-store",
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    const turns = Array.isArray(data.turns) ? data.turns : [];
    if (turns.length === 0) {
      messagesEl.replaceChildren(emptyState);
      emptyState.hidden = false;
      return;
    }
    emptyState.hidden = true;
    const frag = document.createDocumentFragment();
    for (const turn of turns) frag.appendChild(buildRestoredTurn(turn));
    messagesEl.replaceChildren(frag);
    scrollToBottom();
  } catch {
    /* offline or no backend — keep the empty state */
  }
}

async function switchSession(sessionId) {
  if (!sessionId || sessionId === state.sessionId) return;
  stopActiveRequest();
  state.sessionId = sessionId;
  writeStorage(STORAGE_KEYS.sessionId, sessionId);
  state.turnsByTrace.clear();
  state.latestTraceId = null;
  state.attachments = [];
  renderAttachments();
  hideMentionMenu();
  renderTrace(null);
  syncMetaBadges();
  restoreDraft();
  await restoreTranscript(sessionId);
  void loadSessionList();
  void refreshSessionInfo();
  announce("Switched chat.");
}

/* ---------- Command palette (Ctrl/⌘ + K) ---------- */
let paletteItems = [];
let paletteIndex = 0;

function renderPaletteResults(query) {
  const q = query.trim().toLowerCase();
  const rows = paletteItems.filter((item) => {
    if (!q) return true;
    return item.label.toLowerCase().includes(q) || item.hint.toLowerCase().includes(q);
  });
  paletteIndex = 0;
  const frag = document.createDocumentFragment();
  rows.forEach((item, i) => {
    const li = document.createElement("li");
    li.className = "palette-row" + (i === 0 ? " active" : "");
    const label = document.createElement("span");
    label.textContent = item.label;
    const hint = document.createElement("span");
    hint.className = "palette-hint";
    hint.textContent = item.hint;
    li.append(label, hint);
    li.addEventListener("click", () => item.run());
    frag.appendChild(li);
  });
  if (rows.length === 0) {
    const li = document.createElement("li");
    li.className = "palette-row";
    li.textContent = "Nothing matches.";
    frag.appendChild(li);
  }
  paletteResults.replaceChildren(frag);
  paletteResults.dataset.count = String(rows.length);
  paletteResults._rows = rows;
}

async function openPalette() {
  if (!paletteDialog) return;
  const [skills] = await Promise.all([fetchSkills(), loadSessionList()]);
  let sessions = [];
  try {
    const resp = await fetch(apiUrl("/api/sessions?limit=50"), { cache: "no-store" });
    if (resp.ok) sessions = (await resp.json()).sessions || [];
  } catch {
    /* ignore */
  }
  paletteItems = [];
  paletteItems.push({
    label: "New chat",
    hint: "action",
    run: () => {
      paletteDialog.close();
      startNewSession();
    },
  });
  for (const s of sessions) {
    paletteItems.push({
      label: s.title || s.session_id,
      hint: "chat",
      run: () => {
        paletteDialog.close();
        void switchSession(s.session_id);
      },
    });
  }
  for (const skill of skills) {
    paletteItems.push({
      label: skill.title || skill.name,
      hint: `skill · ${skill.example || ""}`,
      run: () => {
        paletteDialog.close();
        chatInput.value = String(skill.example || "");
        chatInput.focus();
      },
    });
  }
  paletteInput.value = "";
  renderPaletteResults("");
  paletteDialog.showModal();
  paletteInput.focus();
}

paletteInput?.addEventListener("input", () => renderPaletteResults(paletteInput.value));
paletteInput?.addEventListener("keydown", (event) => {
  const rows = paletteResults._rows || [];
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    if (!rows.length) return;
    paletteIndex = (paletteIndex + (event.key === "ArrowDown" ? 1 : -1) + rows.length) % rows.length;
    [...paletteResults.children].forEach((el, i) => el.classList.toggle("active", i === paletteIndex));
  } else if (event.key === "Enter") {
    event.preventDefault();
    const pick = rows[paletteIndex];
    if (pick) pick.run();
  }
});
document.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    void openPalette();
  }
});
let sessionSearchTimer = null;
document.getElementById("session-search")?.addEventListener("input", (event) => {
  const value = event.target.value || "";
  clearTimeout(sessionSearchTimer);
  sessionSearchTimer = setTimeout(() => void loadSessionList(value), 200);
});
sidebarNewChatBtn?.addEventListener("click", () => {
  startNewSession();
  void loadSessionList();
});


/* ---------- Client-only tools: dictation, export, auto-grow ---------- */
const dictateBtn = document.getElementById("dictate-btn");
const exportBtn = document.getElementById("export-btn");
const SpeechRecognitionCtor = window.SpeechRecognition || window.webkitSpeechRecognition;
let recognizer = null;

if (SpeechRecognitionCtor && dictateBtn) {
  dictateBtn.hidden = false;
  dictateBtn.addEventListener("click", () => {
    if (recognizer) {
      recognizer.stop();
      recognizer = null;
      dictateBtn.classList.remove("listening");
      dictateBtn.textContent = "Voice";
      return;
    }
    const rec = new SpeechRecognitionCtor();
    rec.lang = document.documentElement.lang || "en-IN";
    rec.interimResults = true;
    rec.continuous = false;
    rec.maxAlternatives = 1;
    const base = chatInput.value;
    rec.onresult = (event) => {
      let heard = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        heard += event.results[i][0].transcript;
      }
      chatInput.value = `${base}${base && !base.endsWith(" ") ? " " : ""}${heard.trim()}`;
      autoGrowComposer();
    };
    rec.onerror = () => {
      announce("Speech recognition is not available right now.");
    };
    rec.onend = () => {
      recognizer = null;
      dictateBtn.classList.remove("listening");
      dictateBtn.textContent = "Voice";
    };
    recognizer = rec;
    dictateBtn.classList.add("listening");
    dictateBtn.textContent = "Listening";
    try {
      rec.start();
    } catch {
      recognizer = null;
      dictateBtn.classList.remove("listening");
      dictateBtn.textContent = "Voice";
    }
  });
}

function autoGrowComposer() {
  chatInput.style.height = "auto";
  chatInput.style.height = `${Math.min(chatInput.scrollHeight, 240)}px`;
}
chatInput.addEventListener("input", () => {
  autoGrowComposer();
  saveDraft();
});

function exportTranscript() {
  const lines = [`# Chat ${state.sessionId}`, ""];
  for (const article of messagesEl.querySelectorAll("article.msg")) {
    const isUser = article.classList.contains("msg-user");
    const bubble = article.querySelector(".msg-bubble");
    const text = (bubble ? bubble.innerText : "").trim();
    if (!text) continue;
    lines.push(`**${isUser ? "You" : "Assistant"}:**`, "", text, "");
  }
  if (lines.length <= 2) {
    announce("Nothing to export yet.");
    return;
  }
  const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `chat-${state.sessionId}.md`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}
exportBtn?.addEventListener("click", exportTranscript);

/* ---------- Service worker (PWA shell cache) ---------- */
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("sw.js").catch(() => {
      /* registration fails on file:// and some private modes — the app still works */
    });
  });
}

const modelSelect = document.getElementById("model-select");
async function loadServerModels() {
  try {
    const resp = await fetch(apiUrl("/api/models"));
    if (!resp.ok || !modelSelect) return;
    const data = await resp.json();
    if (!data || !Array.isArray(data.models) || !data.models.length) return;
    modelSelect.replaceChildren();
    for (const m of data.models) {
      const opt = document.createElement("option");
      opt.value = m.id;
      opt.textContent = m.short || m.name;
      opt.title = m.description || m.name;
      modelSelect.appendChild(opt);
    }
    modelSelect.value = state.model || data.default || "auto";
  } catch {
    // Keep built-in fallback list when daemon is unreachable.
  }
}
if (modelSelect) {
  modelSelect.value = state.model || "auto";
  modelSelect.addEventListener("change", () => {
    state.model = modelSelect.value || "auto";
    writeStorage(STORAGE_KEYS.model, state.model);
    announce(`Model profile set to ${state.model}`);
  });
}

/* ---------- Boot ---------- */
const initialTheme = readStorage(STORAGE_KEYS.colorScheme);
updateSystemThemeLabel();
applyThemeOverride(initialTheme === "light" || initialTheme === "dark" ? initialTheme : "system");
transportSelect.value = state.transport;
enterBehaviorSelect.value = state.enterBehavior;
if (retrySelect) retrySelect.value = String(state.autoRetry);
backendUrlInput.value = state.backendUrl;
syncMetaBadges();
syncTraceMode();
void checkHealth();
void loadServerModels();
void loadPersistedFiles();
void loadSessionList();
void restoreTranscript(state.sessionId);
setInterval(() => {
  if (!document.hidden) void checkHealth();
}, 30_000);
