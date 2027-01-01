const BRIDGE_BASE = "http://127.0.0.1:18765";
const SITE_ID = "qwen";
const SITE_PATTERNS = ["https://chat.qwen.ai/*"];
const EXT_VERSION = "1.4.1";

let pollRunning = false;
let swHeartbeatTimer = null;

function isQwenUrl(url = "") {
  return String(url).toLowerCase().includes("qwen.ai");
}

function protectTabFromDiscard(tabId) {
  if (!tabId) return;
  try {
    chrome.tabs.update(tabId, { autoDiscardable: false }, () => {
      void chrome.runtime.lastError;
    });
  } catch (_e) {}
}

function protectAllMatchingTabs() {
  try {
    chrome.tabs.query({ url: SITE_PATTERNS }, (tabs) => {
      if (chrome.runtime.lastError || !Array.isArray(tabs)) return;
      for (const tab of tabs) {
        if (tab && tab.id) protectTabFromDiscard(tab.id);
      }
    });
  } catch (_e) {}
}

async function bridgeFetch(path, options = {}) {
  const res = await fetch(`${BRIDGE_BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  return res.json();
}

function dispatchCommands(commands) {
  if (!Array.isArray(commands) || commands.length === 0) return;
  chrome.tabs.query({ url: SITE_PATTERNS }, (tabs) => {
    if (chrome.runtime.lastError || !Array.isArray(tabs) || tabs.length === 0) return;
    const target = tabs.find((t) => t.active) || tabs[tabs.length - 1];
    if (!target || !target.id) return;
    protectTabFromDiscard(target.id);
    for (const command of commands) {
      try {
        chrome.tabs.sendMessage(target.id, { type: "EXT_EXEC_COMMAND", command }, () => {
          void chrome.runtime.lastError;
        });
      } catch (_e) {}
    }
  });
}

async function sendServiceWorkerHeartbeat() {
  chrome.tabs.query({ url: SITE_PATTERNS }, (tabs) => {
    // 關鍵：即使沒有開啟千問分頁，仍持續回報 ext_alive=true 讓主程式能精準分辨「未安裝擴充」vs「已安裝但未開網頁」！
    if (chrome.runtime.lastError || !Array.isArray(tabs) || tabs.length === 0) {
      bridgeFetch("/api/heartbeat", {
        method: "POST",
        body: JSON.stringify({
          site: SITE_ID,
          ext_alive: true,
          tab_open: false,
          content_ready: false,
          logged_in: null,
          url: "",
          title: "",
          voice_active: false,
          recording_ui: false,
          version: EXT_VERSION,
          last_error: "",
        }),
      }).catch(() => {});
      return;
    }
    const tab = tabs.find((t) => t.active) || tabs[tabs.length - 1];
    if (!tab || !tab.id) return;
    protectTabFromDiscard(tab.id);
    startPollLoop();

    let answered = false;
    const fallbackTimer = setTimeout(() => {
      if (answered) return;
      answered = true;
      // 有開分頁但 content script 沒回應 → 主程式可精準提示「按 F5 重新整理」
      bridgeFetch("/api/heartbeat", {
        method: "POST",
        body: JSON.stringify({
          site: SITE_ID,
          ext_alive: true,
          tab_open: true,
          content_ready: false,
          logged_in: null,
          url: tab.url || "",
          title: tab.title || "",
          voice_active: false,
          recording_ui: false,
          version: EXT_VERSION,
          last_error: "",
        }),
      }).catch(() => {});
    }, 450);

    try {
      chrome.tabs.sendMessage(tab.id, { type: "EXT_PING" }, (info) => {
        if (answered) return;
        answered = true;
        clearTimeout(fallbackTimer);
        const contentOk = !chrome.runtime.lastError && info && info.ok;
        const payload = contentOk
          ? { ...info.payload, site: SITE_ID, ext_alive: true, tab_open: true, content_ready: true }
          : {
              site: SITE_ID,
              ext_alive: true,
              tab_open: true,
              content_ready: false,
              logged_in: null,
              url: tab.url || "",
              title: tab.title || "",
              voice_active: false,
              recording_ui: false,
              version: EXT_VERSION,
              last_error: "",
            };
        bridgeFetch("/api/heartbeat", {
          method: "POST",
          body: JSON.stringify(payload),
        })
          .then((data) => {
            if (data && data.ok && Array.isArray(data.commands) && data.commands.length > 0) {
              dispatchCommands(data.commands);
            }
          })
          .catch(() => {});
      });
    } catch (_e) {
      clearTimeout(fallbackTimer);
    }
  });
}

async function startPollLoop() {
  if (pollRunning) return;
  pollRunning = true;
  try {
    while (pollRunning) {
      try {
        const data = await bridgeFetch(`/api/poll?site=${SITE_ID}&wait=1500`, { method: "GET" });
        if (data && data.ok && Array.isArray(data.commands) && data.commands.length > 0) {
          dispatchCommands(data.commands);
        }
      } catch (_e) {
        await new Promise((r) => setTimeout(r, 1000));
      }
    }
  } finally {
    pollRunning = false;
  }
}

function ensureKeepAlive() {
  protectAllMatchingTabs();
  try {
    chrome.alarms.create("lt_keepalive", { periodInMinutes: 0.5 });
  } catch (_e) {}
  if (!swHeartbeatTimer) {
    swHeartbeatTimer = setInterval(sendServiceWorkerHeartbeat, 2000);
  }
  sendServiceWorkerHeartbeat();
  chrome.tabs.query({ url: SITE_PATTERNS }, (tabs) => {
    if (!chrome.runtime.lastError && Array.isArray(tabs) && tabs.length > 0) {
      startPollLoop();
    }
  });
}

chrome.runtime.onInstalled.addListener(ensureKeepAlive);
chrome.runtime.onStartup.addListener(ensureKeepAlive);
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm && alarm.name === "lt_keepalive") ensureKeepAlive();
});
chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (isQwenUrl(changeInfo.url || tab?.url || "")) {
    protectTabFromDiscard(tabId);
    startPollLoop();
  }
});

ensureKeepAlive();

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || !msg.type) return false;

  if (sender?.tab?.id && isQwenUrl(sender.tab.url || "")) {
    protectTabFromDiscard(sender.tab.id);
    startPollLoop();
  }

  if (msg.type === "BRIDGE_HEARTBEAT") {
    bridgeFetch("/api/heartbeat", {
      method: "POST",
      body: JSON.stringify({ ...(msg.payload || {}), site: SITE_ID }),
    })
      .then((data) => {
        if (data && data.ok && Array.isArray(data.commands) && data.commands.length > 0) {
          dispatchCommands(data.commands);
        }
        sendResponse({ ok: true, data: { ok: true, commands: [] } });
      })
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (msg.type === "BRIDGE_INTERIM") {
    bridgeFetch("/api/interim", {
      method: "POST",
      body: JSON.stringify({ ...(msg.payload || {}), site: SITE_ID }),
    })
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (msg.type === "BRIDGE_POLL") {
    const waitMs = Number(msg.payload?.wait_ms || 1500);
    bridgeFetch(`/api/poll?site=${SITE_ID}&wait=${encodeURIComponent(waitMs)}`, { method: "GET" })
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (msg.type === "BRIDGE_RESULT") {
    bridgeFetch("/api/result", {
      method: "POST",
      body: JSON.stringify({ ...(msg.payload || {}), site: SITE_ID }),
    })
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (msg.type === "BRIDGE_ACK") {
    bridgeFetch("/api/ack", {
      method: "POST",
      body: JSON.stringify({ ...(msg.payload || {}), site: SITE_ID }),
    })
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  if (msg.type === "BRIDGE_STATUS") {
    bridgeFetch("/api/status", { method: "GET" })
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }

  return false;
});
