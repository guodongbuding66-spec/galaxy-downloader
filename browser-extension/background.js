import {
  canDirectDownload,
  mergeCandidates,
  normalizeCandidate,
  publicCandidate,
  requiresGalaxyHandoff,
  suggestedFilename,
} from "./media-core.js";
import { pendingAutoHandoffs } from "./handoff-policy.js";
import {
  defaultExtensionSettings,
  domainIsIgnored,
  filterCandidatesForSettings,
  normalizeExtensionSettings,
} from "./settings-core.js";

const MAX_CANDIDATES_PER_TAB = 200;
const MAX_BATCH_DOWNLOADS = 20;
const SETTINGS_KEY = "galaxyMediaCaptureSettings";
const tabs = new Map();
let settings = defaultExtensionSettings();

let settingsReady = false;
let settingsRead;
function loadSettings() {
  if (settingsReady) return Promise.resolve();
  // Listen immediately (MV3 requirement), but do not briefly use defaults
  // when the service worker wakes before stored exclusions have arrived.
  return settingsRead ??= chrome.storage.local.get(SETTINGS_KEY).then(stored => {
    if (!settingsReady) settings = normalizeExtensionSettings(stored?.[SETTINGS_KEY]);
    settingsReady = true;
  }).finally(() => { settingsRead = null; });
}

function clearAutoHandoffState(state) {
  state.autoHandoffCompleted.clear();
  state.autoHandoffPending.clear();
}

function requestAutoHandoffs(tabId, state) {
  for (const item of pendingAutoHandoffs(
    state.byId,
    settings,
    state.autoHandoffCompleted,
    state.autoHandoffPending,
  )) {
    state.autoHandoffPending.add(item.key);
    chrome.tabs.sendMessage(tabId, { type: "galaxy:auto-handoff", id: item.id })
      .then((response) => {
        if (response?.ok) state.autoHandoffCompleted.add(item.key);
      })
      .catch(() => {
        // The isolated content script may not be ready yet; a later discovery can retry.
      })
      .finally(() => state.autoHandoffPending.delete(item.key));
  }
}

async function saveSettings(value) {
  const normalized = normalizeExtensionSettings(value);
  await chrome.storage.local.set({ [SETTINGS_KEY]: normalized });
  settings = normalized;
  for (const [tabId, state] of tabs.entries()) {
    if (domainIsIgnored(state.pageUrl, settings)) {
      state.candidates = [];
      state.byId.clear();
      state.nextId = 1;
      clearAutoHandoffState(state);
      void updateBadge(tabId, 0);
      continue;
    }
    const filtered = filterCandidatesForSettings(state.candidates, state.pageUrl, settings);
    if (filtered.length !== state.candidates.length) {
      state.candidates = filtered;
      rebuildIds(state);
      void updateBadge(tabId, filtered.length);
    }
    requestAutoHandoffs(tabId, state);
  }
  return settings;
}

void loadSettings().catch(() => {}); // A later message retries a failed read.

chrome.storage.onChanged.addListener((changes, areaName) => {
  if (areaName !== "local" || !changes?.[SETTINGS_KEY]) return;
  settings = normalizeExtensionSettings(changes[SETTINGS_KEY].newValue);
  settingsReady = true;
});

function stateFor(tabId) {
  let state = tabs.get(tabId);
  if (!state) {
    state = {
      pageUrl: "",
      candidates: [],
      nextId: 1,
      byId: new Map(),
      autoHandoffCompleted: new Set(),
      autoHandoffPending: new Set(),
    };
    tabs.set(tabId, state);
  }
  return state;
}

async function updateBadge(tabId, count) {
  try {
    await chrome.action.setBadgeBackgroundColor({ tabId, color: "#0ea5e9" });
    await chrome.action.setBadgeText({ tabId, text: count > 0 ? String(Math.min(count, 99)) : "" });
  } catch {
    // Tabs can disappear between a network event and the async badge update.
  }
}

function rebuildIds(state) {
  const previousByKey = new Map();
  for (const [id, candidate] of state.byId.entries()) {
    previousByKey.set(`${candidate.mediaKind}:${candidate.url}`, id);
  }
  const next = new Map();
  for (const candidate of state.candidates) {
    const key = `${candidate.mediaKind}:${candidate.url}`;
    const id = previousByKey.get(key) || String(state.nextId++);
    next.set(id, candidate);
  }
  state.byId = next;
}

function addCandidates(tabId, rawCandidates, pageUrl = "") {
  if (!Number.isInteger(tabId) || tabId < 0) return 0;
  const state = stateFor(tabId);
  if (pageUrl && state.pageUrl && pageUrl !== state.pageUrl) {
    state.candidates = [];
    state.byId.clear();
    state.nextId = 1;
    clearAutoHandoffState(state);
  }
  if (pageUrl) state.pageUrl = pageUrl;
  if (domainIsIgnored(state.pageUrl, settings)) {
    state.candidates = [];
    state.byId.clear();
    clearAutoHandoffState(state);
    void updateBadge(tabId, 0);
    return 0;
  }

  const normalized = [];
  for (const raw of Array.isArray(rawCandidates) ? rawCandidates : []) {
    const candidate = normalizeCandidate(raw, { baseUrl: pageUrl || state.pageUrl });
    if (candidate) normalized.push(candidate);
  }
  const accepted = filterCandidatesForSettings(normalized, state.pageUrl, settings);
  if (!accepted.length) return state.candidates.length;
  state.candidates = mergeCandidates(state.candidates, accepted, { limit: MAX_CANDIDATES_PER_TAB });
  rebuildIds(state);
  void updateBadge(tabId, state.candidates.length);
  requestAutoHandoffs(tabId, state);
  return state.candidates.length;
}

function snapshot(tabId) {
  const state = stateFor(tabId);
  const candidateToId = new Map([...state.byId.entries()].map(([id, candidate]) => [candidate, id]));
  return {
    count: state.candidates.length,
    candidates: state.candidates.map((candidate) => publicCandidate(candidate, candidateToId.get(candidate) || "")),
  };
}

function responseHeader(headers, name) {
  const target = String(name).toLowerCase();
  const item = (headers || []).find((header) => String(header.name || "").toLowerCase() === target);
  return String(item?.value || "");
}

const HISTORY = "galaxyDownloadCenterIds";
let historyWrites = Promise.resolve();
function rememberDownload(id) {
  if (!Number.isSafeInteger(id) || id < 0) return Promise.reject(Error("Invalid download ID."));
  // A single background writer serializes concurrent tabs, batches, and
  // options pages. Never store media URLs, paths or other browsing data.
  const write = historyWrites.then(async () => {
    const previous = (await chrome.storage.local.get(HISTORY))[HISTORY];
    const others = Array.isArray(previous) ? previous.filter(x => Number.isSafeInteger(x) && x >= 0) : [];
    await chrome.storage.local.set({ [HISTORY]: [...new Set([id, ...others])].slice(0, 50) });
  });
  historyWrites = write.catch(() => {});
  return write;
}

async function downloadCandidate(candidate, { saveAs = false } = {}) {
  const id = await chrome.downloads.download({
    url: candidate.url,
    filename: suggestedFilename(candidate),
    saveAs: Boolean(saveAs),
  });
  // Once accepted by the browser, a history-storage failure is not a
  // transfer failure. Never prompt the user to start the same download again.
  await rememberDownload(id).catch(() => {});
  return id;
}

async function batchDownloadCandidates(tabId, ids) {
  const state = stateFor(tabId);
  const uniqueIds = [...new Set((Array.isArray(ids) ? ids : []).map((value) => String(value || "")).filter(Boolean))].slice(0, MAX_BATCH_DOWNLOADS);
  let started = 0;
  let failed = 0;
  const rejected = [];

  for (const id of uniqueIds) {
    const candidate = state.byId.get(id);
    if (!candidate || !canDirectDownload(candidate)) {
      rejected.push(id);
      continue;
    }
    try {
      await downloadCandidate(candidate);
      started += 1;
    } catch {
      failed += 1;
    }
  }
  return { started, failed, rejected, requested: uniqueIds.length, limit: MAX_BATCH_DOWNLOADS };
}

function productPageIdentity(value) {
  try {
    const u = new URL(value);
    if (u.protocol !== "https:" || u.username || u.password || u.port ||
        !(u.hostname === "homedepot.com" || u.hostname.endsWith(".homedepot.com"))) return "";
    return u.pathname.match(/^\/(?:p|pep)\/(?:[^/]+\/)?(\d{6,16})\/?$/)?.[1] || "";
  } catch { return ""; }
}

function isProductGalleryMessage(message, sender, pageUrl, candidate) {
  const id=String(message.pageProductId||"");
  if (!id || sender.frameId !== 0 || productPageIdentity(pageUrl) !== id ||
      productPageIdentity(sender.url) !== id || productPageIdentity(sender.tab?.url) !== id ||
      candidate?.mediaKind !== "image") return false;
  try {
    const u=new URL(candidate.url);
    return u.protocol === "https:" && u.hostname === "images.thdstatic.com" &&
      !u.username && !u.password && !u.port &&
      /^\/productImages\/[a-z0-9-]+\/[a-z0-9_-]+\/[a-z0-9_.-]+\.(?:jpe?g|png|webp|avif|gif)$/i.test(u.pathname);
  } catch { return false; }
}

function handleMessage(message, sender, sendResponse) {
  if (message?.type === "galaxy:remember-download") {
    // Only the extension's own options document may register blob/direct
    // download IDs. Content scripts on ordinary webpages cannot add them.
    if (sender.url?.split(/[?#]/, 1)[0] !== chrome.runtime.getURL("options.html")) {
      sendResponse({ ok: false }); return false;
    }
    rememberDownload(message.id).then(() => sendResponse({ ok: true }),
      () => sendResponse({ ok: false }));
    return true;
  }
  if (message?.type === "galaxy:get-settings") {
    sendResponse({ ok: true, settings });
    return false;
  }

  if (message?.type === "galaxy:save-settings") {
    saveSettings(message.settings)
      .then((saved) => sendResponse({ ok: true, settings: saved }))
      .catch(() => sendResponse({ ok: false, error: "Unable to save extension settings." }));
    return true;
  }

  if (message?.type === "galaxy:open-download-center") {
    chrome.runtime.openOptionsPage().then(() => sendResponse({ok:true})).catch(() => sendResponse({ok:false,error:"Cannot open download center."}));
    return true;
  }

  const tabId = sender.tab?.id;
  if (!Number.isInteger(tabId)) {
    sendResponse({ ok: false, error: "A tab context is required." });
    return false;
  }

  if (message?.type === "galaxy:page-reset") {
    const state = stateFor(tabId);
    state.pageUrl = String(message.pageUrl || "");
    state.candidates = [];
    state.byId.clear();
    state.nextId = 1;
    clearAutoHandoffState(state);
    void updateBadge(tabId, 0);
    sendResponse({ ok: true, count: 0, ignored: domainIsIgnored(state.pageUrl, settings) });
    return false;
  }

  if (message?.type === "galaxy:candidate-batch") {
    const count = addCandidates(tabId, message.candidates, String(message.pageUrl || sender.tab?.url || ""));
    sendResponse({ ok: true, count });
    return false;
  }

  if (message?.type === "galaxy:get-candidates") {
    sendResponse({ ok: true, ...snapshot(tabId) });
    return false;
  }

  if (message?.type === "galaxy:download-observed") {
    const pageUrl = String(message.pageUrl || sender.tab?.url || "");
    const candidate = normalizeCandidate(message.candidate, { baseUrl: pageUrl });
    if (!candidate || !filterCandidatesForSettings([candidate], pageUrl, settings).length || !canDirectDownload(candidate)) {
      sendResponse({ ok: false, error: "This observed element is not an allowed direct-download source." });
      return false;
    }
    // For a user-triggered structured product batch, bind every submission
    // to the top-level current SKU, not a stale SPA page or another origin.
    if (message.pageProductId !== undefined) {
      if (!isProductGalleryMessage(message, sender, pageUrl, candidate)) {
        sendResponse({ok:false,error:"The current product page could not be verified."});return false;
      }
      chrome.tabs.get(tabId).then(current=>{
        if (productPageIdentity(current?.url)!==String(message.pageProductId) ||
            !filterCandidatesForSettings([candidate], current.url, settings).length) {
          throw Error("The product page changed or capture is disabled.");
        }
        addCandidates(tabId, [candidate], pageUrl);
        return downloadCandidate(candidate,{saveAs:message.saveAs});
      }).then(downloadId=>sendResponse({ok:true,downloadId}),
        error=>sendResponse({ok:false,error:String(error?.message||error)}));
      return true;
    }
    addCandidates(tabId, [candidate], pageUrl);
    downloadCandidate(candidate, { saveAs: message.saveAs })
      .then((downloadId) => sendResponse({ ok: true, downloadId }))
      .catch((error) => sendResponse({ ok: false, error: String(error?.message || error) }));
    return true;
  }

  if (message?.type === "galaxy:download-candidate") {
    const candidate = stateFor(tabId).byId.get(String(message.id || ""));
    if (!candidate || !canDirectDownload(candidate)) {
      sendResponse({ ok: false, error: "This source must be handled by Galaxy Local Engine." });
      return false;
    }
    downloadCandidate(candidate, { saveAs: message.saveAs })
      .then((downloadId) => sendResponse({ ok: true, downloadId }))
      .catch((error) => sendResponse({ ok: false, error: String(error?.message || error) }));
    return true;
  }

  if (message?.type === "galaxy:download-candidates") {
    batchDownloadCandidates(tabId, message.ids)
      .then((result) => sendResponse({ ok: true, ...result }))
      .catch((error) => sendResponse({ ok: false, error: String(error?.message || error) }));
    return true;
  }

  if (message?.type === "galaxy:get-handoff-source") {
    const candidate = stateFor(tabId).byId.get(String(message.id || ""));
    if (!candidate) {
      sendResponse({ ok: false, error: "Media source not found." });
      return false;
    }
    sendResponse({
      ok: true,
      url: candidate.url,
      mediaKind: candidate.mediaKind,
      usePageUrl: !requiresGalaxyHandoff(candidate) && !canDirectDownload(candidate),
    });
    return false;
  }

  sendResponse({ ok: false, error: "Unknown Galaxy extension message." });
  return false;
}
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (settingsReady) return handleMessage(message, sender, sendResponse);
  loadSettings().then(() => handleMessage(message, sender, sendResponse))
    .catch(() => sendResponse({ ok: false, error: "Unable to read extension settings." }));
  return true;
});

chrome.action.onClicked.addListener((tab) => {
  if (!Number.isInteger(tab?.id)) return;
  chrome.tabs.sendMessage(tab.id, { type: "galaxy:toggle-candidate-browser" }).catch(() => chrome.runtime.openOptionsPage().catch(() => {}));
});

chrome.webRequest.onHeadersReceived.addListener(
  (details) => {
    if (!Number.isInteger(details.tabId) || details.tabId < 0) return;
    const {tabId} = details;
    const raw = {
      url: details.url,
      mimeType: responseHeader(details.responseHeaders, "content-type"),
      mediaKind: "unknown",
      source: "web-request",
      label: "Network media",
    };
    // An existing page may wake a suspended MV3 worker without a new
    // content-script page-reset. Recover its top-level URL before applying
    // saved exclusions, never assume that the CDN's hostname is the page.
    if (!normalizeCandidate(raw)) return;
    const observed = tabs.get(tabId);
    if (settingsReady && observed?.pageUrl) {
      addCandidates(tabId, [raw], observed.pageUrl);
      return;
    }
    Promise.all([loadSettings(), chrome.tabs.get(tabId)]).then(([,tab]) => {
      if (!tab?.url || !/^https?:/i.test(tab.url)) return;
      const current = tabs.get(tabId);
      if (current?.pageUrl && current.pageUrl !== tab.url) return;
      addCandidates(tabId, [raw], tab.url);
    }).catch(() => {}); // Closed tab or policy unavailable: ignore this observation.
  },
  { urls: ["<all_urls>"] },
  ["responseHeaders"],
);

chrome.tabs.onRemoved.addListener((tabId) => {
  tabs.delete(tabId);
});
