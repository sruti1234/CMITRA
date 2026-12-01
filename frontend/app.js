const resolveServiceBases = () => {
  const cfg = window.__CMITRA_CONFIG__ || {};
  const host = window.location.hostname || "localhost";
  const isLocal = host === "localhost" || host === "127.0.0.1";
  const trimSlash = (value) => String(value || "").trim().replace(/\/+$/, "");
  const bot = trimSlash(cfg.botBaseUrl);
  const docs = trimSlash(cfg.documentGatewayBase);

  if (bot && docs) {
    return { botBaseUrl: bot, documentGatewayBase: docs, mode: "configured" };
  }
  if (isLocal) {
    return {
      botBaseUrl: `http://${host}:5005`,
      documentGatewayBase: `http://${host}:5056`,
      mode: "local",
    };
  }
  // Deployed frontend without an authorized backend URL — do not guess hosts/ports.
  return { botBaseUrl: "", documentGatewayBase: "", mode: "unconfigured" };
};

const SERVICE_BASES = resolveServiceBases();
const BOT_BASE_URL = SERVICE_BASES.botBaseUrl;
const DOCUMENT_GATEWAY_BASE = SERVICE_BASES.documentGatewayBase;
const API_URL = BOT_BASE_URL ? `${BOT_BASE_URL}/webhooks/rest/webhook` : "";
let senderId = `mock-ui-user-${Date.now()}`;

const messagesEl = document.getElementById("messages");
const typingEl = document.getElementById("typing");
const composer = document.getElementById("composer");
const inputEl = document.getElementById("messageInput");
const statusDot = document.getElementById("statusDot");
const statusText = document.getElementById("statusText");
const timerValueEl = document.getElementById("timerValue");
const sessionGateEl = document.getElementById("sessionGate");
const sessionGateMessageEl = document.getElementById("sessionGateMessage");
const sessionGateActionsEl = document.getElementById("sessionGateActions");

const SESSION_DURATION_MS = 10 * 60 * 1000;
const WARNING_AFTER_MS = 8 * 60 * 1000;
const SESSION_WARNING_MESSAGE =
  "Your session will expire in 2 minutes due to inactivity limits. Click Continue Session to keep chatting.";
const SESSION_EXPIRED_MESSAGE =
  "Your session has expired. Click Start New Session to begin again.";

let flowStarted = false;
let composerIntentEnabled = false;
let sessionStartedAt = 0;
let sessionPhase = "active"; // active | warning | expired
let warningLogged = false;
let expiryLogged = false;
let tickTimerId = null;
let mockNowMs = null;
const sessionEvents = [];

const INITIAL_BOT_MESSAGE =
  "Hello Sir/Madam,\nWe are reaching out from the C-Mitra Official Helpdesk, Hyderabad City Police regarding your cybercrime complaint registered on the NCRP portal.\n\nPlease be assured this is a genuine service, and we are here to assist you with the next steps.\n\nThank you.";

const nowMs = () => (mockNowMs == null ? Date.now() : mockNowMs);

const formatTime = (seconds) => {
  const safe = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(safe / 60)
    .toString()
    .padStart(2, "0");
  const secs = (safe % 60).toString().padStart(2, "0");
  return `${mins}:${secs}`;
};

const logSessionEvent = (event) => {
  const entry = {
    event,
    at: new Date(nowMs()).toISOString(),
    senderPrefix: String(senderId || "").slice(0, 12),
  };
  sessionEvents.push(entry);
  console.info("[C-Mitra session]", entry.event, { at: entry.at });
};

const updateTimerUi = (remainingMs) => {
  if (!timerValueEl) return;
  timerValueEl.textContent = formatTime(Math.ceil(remainingMs / 1000));
};

const isSessionInteractive = () => sessionPhase === "active";

const setComposerEnabled = (enabled) => {
  composerIntentEnabled = Boolean(enabled);
  const allow = isSessionInteractive() && composerIntentEnabled;
  inputEl.disabled = !allow;
  const sendButton = composer.querySelector("button[type='submit']");
  if (sendButton) {
    sendButton.disabled = !allow;
  }
  if (!isSessionInteractive()) {
    inputEl.placeholder =
      sessionPhase === "warning"
        ? "Session warning — use Continue Session..."
        : "Session expired — start a new session...";
    return;
  }
  inputEl.placeholder = allow
    ? "Type a complaint ID or verification detail..."
    : "Select an option or wait for the next prompt...";
};

const setQuickButtonsEnabled = (enabled) => {
  messagesEl.querySelectorAll("button.quick-btn").forEach((button) => {
    button.disabled = !enabled;
  });
};

const clearSessionGate = () => {
  if (!sessionGateEl) return;
  sessionGateEl.hidden = true;
  sessionGateEl.setAttribute("aria-hidden", "true");
  if (sessionGateMessageEl) sessionGateMessageEl.textContent = "";
  if (sessionGateActionsEl) sessionGateActionsEl.innerHTML = "";
};

const showSessionGate = (message, actionLabel, onAction) => {
  if (!sessionGateEl || !sessionGateActionsEl || !sessionGateMessageEl) return;
  sessionGateMessageEl.textContent = message;
  sessionGateActionsEl.innerHTML = "";
  const button = document.createElement("button");
  button.type = "button";
  button.className = "quick-btn session-gate__action";
  button.textContent = actionLabel;
  button.addEventListener("click", onAction);
  sessionGateActionsEl.appendChild(button);
  sessionGateEl.hidden = false;
  sessionGateEl.setAttribute("aria-hidden", "false");
};

const enterWarningState = () => {
  if (sessionPhase !== "active") return;
  sessionPhase = "warning";
  if (!warningLogged) {
    warningLogged = true;
    logSessionEvent("session_warning");
  }
  setComposerEnabled(false);
  setQuickButtonsEnabled(false);
  showSessionGate(SESSION_WARNING_MESSAGE, "Continue Session", continueSession);
};

const enterExpiredState = () => {
  if (sessionPhase === "expired") return;
  sessionPhase = "expired";
  if (!expiryLogged) {
    expiryLogged = true;
    logSessionEvent("session_expired");
  }
  setComposerEnabled(false);
  setQuickButtonsEnabled(false);
  showSessionGate(SESSION_EXPIRED_MESSAGE, "Start New Session", startNewSession);
};

const continueSession = () => {
  if (sessionPhase !== "warning") return;
  logSessionEvent("session_continued");
  clearSessionGate();
  sessionStartedAt = nowMs();
  sessionPhase = "active";
  warningLogged = false;
  expiryLogged = false;
  setQuickButtonsEnabled(true);
  setComposerEnabled(composerIntentEnabled);
  tickSessionClock();
};

const startNewSession = () => {
  logSessionEvent("session_restart");
  const previousSender = senderId;
  clearSessionGate();
  revokeDocumentSession(previousSender);
  startFreshChatSession();
  startSessionClock();
};

const getRemainingMs = () => {
  if (!sessionStartedAt) return SESSION_DURATION_MS;
  const elapsed = Math.max(0, nowMs() - sessionStartedAt);
  return Math.max(0, SESSION_DURATION_MS - elapsed);
};

const tickSessionClock = () => {
  if (!sessionStartedAt) return;
  const elapsed = Math.max(0, nowMs() - sessionStartedAt);
  const remainingMs = Math.max(0, SESSION_DURATION_MS - elapsed);
  updateTimerUi(remainingMs);

  if (elapsed >= SESSION_DURATION_MS) {
    enterExpiredState();
    return;
  }
  if (elapsed >= WARNING_AFTER_MS) {
    enterWarningState();
  }
};

const stopSessionClock = () => {
  if (tickTimerId) {
    clearInterval(tickTimerId);
    tickTimerId = null;
  }
};

const startSessionClock = () => {
  stopSessionClock();
  sessionStartedAt = nowMs();
  sessionPhase = "active";
  warningLogged = false;
  expiryLogged = false;
  sessionEvents.length = 0;
  clearSessionGate();
  updateTimerUi(SESSION_DURATION_MS);
  tickSessionClock();
  tickTimerId = setInterval(tickSessionClock, 1000);
  logSessionEvent("session_started");
};

const addMessage = (text, role) => {
  const bubble = document.createElement("div");
  bubble.className = `bubble ${role}`;
  bubble.appendChild(renderTextWithLinks(text));
  messagesEl.appendChild(bubble);
  messagesEl.scrollTop = messagesEl.scrollHeight;
};

const resolveSecureDocumentUrl = (ref) => {
  const token = String(ref || "").replace(/^secure_document\//, "").trim();
  if (!DOCUMENT_GATEWAY_BASE || !token || token.includes("/") || token.includes("..")) return null;
  const sid = encodeURIComponent(senderId || "");
  return `${DOCUMENT_GATEWAY_BASE}/documents/${encodeURIComponent(token)}?sid=${sid}`;
};

const findLastSecureDocumentRef = () => {
  const bubbles = messagesEl.querySelectorAll(".bubble.bot, .bubble.bot *");
  let found = null;
  messagesEl.querySelectorAll("a").forEach((anchor) => {
    const href = anchor.getAttribute("href") || "";
    const text = anchor.textContent || "";
    if (href.includes("/documents/") || href.includes("secure_document/")) {
      found = href;
    }
  });
  // Prefer raw secure_document refs from bot text if still present in DOM text nodes.
  const fullText = messagesEl.innerText || "";
  const match = fullText.match(/secure_document\/[A-Za-z0-9_\-]+/);
  if (match) return match[0];
  return found;
};

const revokeDocumentSession = async (oldSenderId) => {
  if (!oldSenderId) return;
  try {
    await fetch(`${DOCUMENT_GATEWAY_BASE}/revoke`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sid: oldSenderId }),
      cache: "no-store",
    });
  } catch (error) {
    console.info("[C-Mitra session] document revoke skipped", error && error.message);
  }
};

const downloadFile = async (url, filename) => {
  const resolvedUrl = new URL(url, window.location.href).href;
  try {
    const response = await fetch(resolvedUrl, { cache: "no-store", redirect: "follow" });
    if (!response.ok) {
      throw new Error(`Download failed: ${response.status}`);
    }

    const contentType = (response.headers.get("content-type") || "").toLowerCase();
    if (contentType.includes("text/html")) {
      window.open(resolvedUrl, "_blank", "noopener,noreferrer");
      return;
    }

    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename || resolvedUrl.split("/").pop() || "draft.pdf";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(objectUrl);
  } catch (error) {
    const anchor = document.createElement("a");
    anchor.href = resolvedUrl;
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  }
};

const renderTextWithLinks = (text) => {
  const container = document.createElement("span");
  const source = String(text || "");
  const urlPattern = /(https?:\/\/[^\s]+|secure_document\/[^\s]+|draft_archive\/[^\s]+|generated_pdfs\/[^\s]+)/g;
  let lastIndex = 0;

  for (const match of source.matchAll(urlPattern)) {
    const url = match[0];
    const index = match.index || 0;
    if (index > lastIndex) {
      container.appendChild(document.createTextNode(source.slice(lastIndex, index)));
    }

    const link = document.createElement("a");
    const isSecureDoc = url.startsWith("secure_document/");
    const isLegacyArchive =
      url.startsWith("draft_archive/") || url.startsWith("generated_pdfs/");
    link.href = isSecureDoc ? resolveSecureDocumentUrl(url) || "#" : url;
    link.textContent =
      isSecureDoc || isLegacyArchive ? "Click here to download document" : url;
    if (isSecureDoc || isLegacyArchive) {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        if (!isSessionInteractive()) return;
        if (isSecureDoc) {
          const gatewayUrl = resolveSecureDocumentUrl(url);
          if (!gatewayUrl) return;
          downloadFile(gatewayUrl, "officer_draft");
          return;
        }
        downloadFile(url, url.split("/").pop() || "draft.pdf");
      });
    } else {
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
    container.appendChild(link);
    lastIndex = index + url.length;
  }

  if (lastIndex < source.length) {
    container.appendChild(document.createTextNode(source.slice(lastIndex)));
  }

  return container;
};

const addButtonRow = (buttons, contextText = "") => {
  if (!buttons || buttons.length === 0) return;
  // Render every button returned by Rasa. Do not hide Yes/No options.
  const row = document.createElement("div");
  row.className = "button-row";
  buttons.forEach((btn) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "quick-btn";
    button.textContent = btn.title || "Select";
    button.disabled = !isSessionInteractive();
    button.addEventListener("click", () => {
      if (!isSessionInteractive()) return;
      const payload = btn.payload || "";
      if (!payload) return;
      flowStarted = true;
      addMessage(button.textContent, "user");
      // External form / document URLs (e.g. RFAI JotForm) — open directly; do not send to Rasa.
      if (/^https?:\/\//i.test(payload)) {
        window.open(payload, "_blank", "noopener,noreferrer");
        return;
      }
      // After Yes – Download Draft, open an already-issued secure_document link if present.
      const chatText = messagesEl.innerText || "";
      if (
        payload === "/download_officer_draft" ||
        (payload === "/speak_yes" &&
          (button.textContent.includes("Download Draft") ||
            chatText.includes("Would you like to download your complaint draft?") ||
            chatText.includes("Download Draft Again") ||
            chatText.includes("download your complaint draft again")))
      ) {
        const ref = findLastSecureDocumentRef();
        if (ref) {
          const gatewayUrl = ref.startsWith("http")
            ? ref
            : resolveSecureDocumentUrl(ref);
          if (gatewayUrl) {
            downloadFile(gatewayUrl, "officer_draft");
          }
        }
      }
      sendMessage(payload);
    });
    row.appendChild(button);
  });
  messagesEl.appendChild(row);
  messagesEl.scrollTop = messagesEl.scrollHeight;
};

const setTyping = (isTyping) => {
  typingEl.classList.toggle("active", isTyping);
};

const setStatus = (ok) => {
  statusDot.classList.toggle("connected", ok);
  statusText.textContent = ok ? "Connected" : "Disconnected";
};

const shouldEnableTextInputFromText = (text) => {
  const normalized = (text || "").toLowerCase();
  return (
    normalized.includes("please enter the complaint identifier") ||
    normalized.includes("please enter your 14-digit complaint reference number") ||
    normalized.includes("please enter your 14-digit ncrp complaint reference number") ||
    normalized.includes("14-digit ncrp") ||
    normalized.includes("such as crn or ncrp id") ||
    normalized.includes("please enter the 10-digit mobile") ||
    normalized.includes("please enter your phone number") ||
    normalized.includes("please enter your phone") ||
    normalized.includes("please enter a valid phone number") ||
    normalized.includes("please enter a valid 10-digit mobile") ||
    normalized.includes("phone number must be exactly 10 digits") ||
    normalized.includes("please enter a valid number") ||
    normalized.includes("does not match our records") ||
    normalized.includes("attempts remaining")
  );
};

const shouldDisableInputOnClose = (text) => {
  const normalized = (text || "").toLowerCase();
  return (
    normalized.includes("closing") ||
    normalized.includes("ending this conversation") ||
    normalized.includes("thank you for connecting with c-mitra") ||
    normalized.includes("regards c-mitra")
  );
};

const syncComposerWithBotResponse = (items) => {
  const hasChoiceButtons = items.some(
    (item) => Array.isArray(item.buttons) && item.buttons.length > 0
  );
  const asksForNcrpOrPhone = items.some((item) => item.text && shouldEnableTextInputFromText(item.text));
  const isClosingMessage = items.some((item) => item.text && shouldDisableInputOnClose(item.text));

  if (isClosingMessage) {
    setComposerEnabled(false);
    return;
  }

  if (asksForNcrpOrPhone) {
    setComposerEnabled(true);
    return;
  }

  if (hasChoiceButtons) {
    setComposerEnabled(false);
    return;
  }

  setComposerEnabled(true);
};

const backendUnconfiguredMessage = () =>
  "The C-Mitra self-service portal UI is loaded, but the authorized backend API address has not been configured for this deployment. Please contact the C-Mitra Helpdesk.";

const startFreshChatSession = () => {
  senderId = `mock-ui-user-${Date.now()}`;
  flowStarted = true;
  messagesEl.innerHTML = "";
  inputEl.value = "";
  setTyping(false);
  setComposerEnabled(false);
  addMessage(INITIAL_BOT_MESSAGE, "bot");
  if (SERVICE_BASES.mode === "unconfigured" || !API_URL) {
    setStatus(false);
    addMessage(backendUnconfiguredMessage(), "bot");
    setComposerEnabled(false);
    return;
  }
  // Automatic greeting — citizen must not type Hello manually.
  sendMessage("/greet");
};

const checkServer = async () => {
  if (!BOT_BASE_URL) {
    setStatus(false);
    return;
  }
  try {
    const response = await fetch(`${BOT_BASE_URL}/`, {
      method: "GET",
      cache: "no-store",
    });
    setStatus(response.ok);
  } catch (error) {
    setStatus(false);
  }
};

const sendMessage = async (message) => {
  if (!isSessionInteractive()) return;
  if (!API_URL) {
    setStatus(false);
    addMessage(backendUnconfiguredMessage(), "bot");
    setComposerEnabled(false);
    return;
  }
  setTyping(true);
  try {
    const response = await fetch(API_URL, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        sender: senderId,
        message,
      }),
    });

    if (!response.ok) {
      throw new Error(`Server error: ${response.status}`);
    }

    const data = await response.json();
    setStatus(true);

    if (!Array.isArray(data) || data.length === 0) {
      addMessage("I did not receive a response from the bot yet.", "bot");
      return;
    }

    data.forEach((item) => {
      if (item.text) {
        addMessage(item.text, "bot");
      }
      if (item.image) {
        addMessage("[Image response received]", "bot");
      }
      if (item.buttons) {
        addButtonRow(item.buttons, item.text || "");
      }
    });
    syncComposerWithBotResponse(data);
  } catch (error) {
    setStatus(false);
    addMessage(
      "Couldn't reach the bot server. Make sure `rasa run --enable-api --cors \"*\"` is running.",
      "bot"
    );
  } finally {
    setTyping(false);
  }
};

composer.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!isSessionInteractive()) return;
  if (!flowStarted) {
    addMessage("Please wait for the greeting options, then continue.", "bot");
    return;
  }
  const text = inputEl.value.trim();
  if (!text) return;
  addMessage(text, "user");
  inputEl.value = "";
  sendMessage(text);
});

document.addEventListener("visibilitychange", () => {
  // Recalculate from wall-clock/mocked now; do not reset the session start.
  tickSessionClock();
});

window.addEventListener("focus", () => {
  tickSessionClock();
});

window.__cmitraSessionTest = {
  SESSION_DURATION_MS,
  WARNING_AFTER_MS,
  getState: () => ({
    phase: sessionPhase,
    remainingMs: getRemainingMs(),
    startedAt: sessionStartedAt,
    warningLogged,
    expiryLogged,
    flowStarted,
    senderId,
    interactive: isSessionInteractive(),
    timerText: timerValueEl ? timerValueEl.textContent : null,
    gateVisible: sessionGateEl ? !sessionGateEl.hidden : null,
    gateMessage: sessionGateMessageEl ? sessionGateMessageEl.textContent : null,
    gateButton: sessionGateActionsEl
      ? (sessionGateActionsEl.querySelector("button") || {}).textContent || null
      : null,
    messageCount: messagesEl ? messagesEl.querySelectorAll(".bubble").length : 0,
  }),
  getEvents: () => sessionEvents.slice(),
  setNow: (timestamp) => {
    mockNowMs = Number(timestamp);
    tickSessionClock();
  },
  advanceMs: (ms) => {
    mockNowMs = nowMs() + Number(ms);
    tickSessionClock();
  },
  useRealTime: () => {
    mockNowMs = null;
    tickSessionClock();
  },
  tick: () => tickSessionClock(),
  continueSession,
  startNewSession,
};

startFreshChatSession();
checkServer();
startSessionClock();
