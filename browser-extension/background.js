import {
  canDirectDownload,
  mergeCandidates,
  normalizeCandidate,
  publicCandidate,
  requiresGalaxyHandoff,
  suggestedFilename,
} from "./media-core.js";
import { autoHandoffKey, pendingAutoHandoffs } from "./handoff-policy.js";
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
const activeCandidateSubmissions = new Set();
const staleCandidateMessage = "候选来源已失效，请刷新当前页面的候选后重试。";
const busyCandidateMessage = "正在提交下载任务，请等待本次回执。";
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
  state.autoHandoffRecovered.clear();
}

function requestAutoHandoffs(tabId, state) {
  for (const item of pendingAutoHandoffs(
    state.byId,
    settings,
    new Set([...state.autoHandoffCompleted, ...state.autoHandoffRecovered]),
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
      pageGeneration: 0,
      candidates: [],
      byId: new Map(),
      autoHandoffCompleted: new Set(),
      autoHandoffPending: new Set(),
      autoHandoffRecovered: new Set(),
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
    const id = previousByKey.get(key) || crypto.randomUUID();
    next.set(id, candidate);
  }
  state.byId = next;
}

function addCandidates(tabId, rawCandidates, pageUrl = "", { recovery = false } = {}) {
  if (!Number.isInteger(tabId) || tabId < 0) return 0;
  const state = stateFor(tabId);
  if (pageUrl && state.pageUrl && pageUrl !== state.pageUrl) {
    state.pageGeneration++;
    state.candidates = [];
    state.byId.clear();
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
  if (recovery) {
    const known = new Set(state.candidates.map(autoHandoffKey).filter(Boolean));
    for (const candidate of accepted) {
      const key = autoHandoffKey(candidate);
      // A prior worker may have already handed this stream off. Inventory
      // recovery is not a new automatic desktop request.
      if (key && !known.has(key)) state.autoHandoffRecovered.add(key);
    }
  }
  state.candidates = mergeCandidates(state.candidates, accepted, { limit: MAX_CANDIDATES_PER_TAB });
  // Recovery-only suppression is bounded to the current candidate inventory.
  const currentStreamKeys = new Set(state.candidates.map(autoHandoffKey).filter(Boolean));
  for (const key of state.autoHandoffRecovered) if (!currentStreamKeys.has(key)) state.autoHandoffRecovered.delete(key);
  rebuildIds(state);
  void updateBadge(tabId, state.candidates.length);
  if (!recovery) requestAutoHandoffs(tabId, state);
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

// Candidate IDs are opaque, unique across page resets and worker restarts.
// Each occurrence must still belong to the active page when submitted.
async function currentCandidate(tabId, id, state, pageUrl) {
  if (!state || !pageUrl || !state.byId.has(id)) return null;
  const current = await chrome.tabs.get(tabId).catch(() => null);
  if (!current || current.url !== pageUrl || tabs.get(tabId) !== state || state.pageUrl !== pageUrl) return null;
  const candidate = state.byId.get(id);
  return candidate && filterCandidatesForSettings([candidate], pageUrl, settings).length ? candidate : null;
}

async function withCandidateSubmission(tabId, action) {
  if (activeCandidateSubmissions.has(tabId)) throw Error(busyCandidateMessage);
  activeCandidateSubmissions.add(tabId);
  try { return await action(); }
  finally { activeCandidateSubmissions.delete(tabId); }
}

async function batchDownloadCandidates(tabId, ids) {
  const state = tabs.get(tabId);
  const pageUrl = state?.pageUrl;
  const uniqueIds = [...new Set((Array.isArray(ids) ? ids : []).map((value) => String(value || "")).filter(Boolean))].slice(0, MAX_BATCH_DOWNLOADS);
  const startedIds = [], failedIds = [], rejected = [];

  for (const id of uniqueIds) {
    const candidate = await currentCandidate(tabId, id, state, pageUrl);
    if (!candidate || !canDirectDownload(candidate)) {
      rejected.push(id);
      continue;
    }
    try {
      await downloadCandidate(candidate);
      startedIds.push(id);
    } catch {
      failedIds.push(id);
    }
  }
  return { started: startedIds.length, failed: failedIds.length, startedIds, failedIds, rejected, requested: uniqueIds.length, limit: MAX_BATCH_DOWNLOADS };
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
    state.pageGeneration++;
    state.pageUrl = String(message.pageUrl || "");
    state.candidates = [];
    state.byId.clear();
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

  if (message?.type === "galaxy:rediscover-current-dom") {
    const pageUrl = String(message.pageUrl || "");
    const candidates = message.candidates;
    // Inventory-only recovery, not a download or a replay of cached URLs.
    // Require today's top-level document and check the actual live tab before
    // accepting any current DOM/JSON-LD entries under existing saved rules.
    if (!/^https?:/i.test(pageUrl) || sender.frameId !== 0 || sender.url !== pageUrl ||
        sender.tab?.url !== pageUrl || !Array.isArray(candidates) || candidates.length > 120 ||
        candidates.some(c => c?.pageUrl !== pageUrl || !["dom-current-src","dom-source","dom-srcset","meta-media"].includes(c?.source))) {
      sendResponse({ok:false,error:staleCandidateMessage});return false;
    }
    const state = stateFor(tabId), generation = state.pageGeneration;
    chrome.tabs.get(tabId).then(tab => {
      if (!tab || tab.url !== pageUrl || tabs.get(tabId) !== state || state.pageGeneration !== generation) {
        sendResponse({ok:false,error:staleCandidateMessage});return;
      }
      const count = addCandidates(tabId,candidates,pageUrl,{recovery:true});
      if (domainIsIgnored(pageUrl,settings)) sendResponse({ok:false,error:"当前页面已被排除，未重新发现候选。"});
      else sendResponse({ok:true,count});
    }).catch(() => sendResponse({ok:false,error:staleCandidateMessage}));
    return true;
  }

  if (message?.type === "galaxy:get-candidates") {
    sendResponse({ ok: true, ...snapshot(tabId) });
    return false;
  }

  if (message?.type === "galaxy:download-observed") {
    const pageUrl = String(message.pageUrl || sender.tab?.url || "");
    const candidate = normalizeCandidate(message.candidate, { baseUrl: pageUrl });
    if (!candidate || !canDirectDownload(candidate) || !pageUrl) {
      sendResponse({ ok: false, error: "This observed element is not an allowed direct-download source." });
      return false;
    }
    // Hover/structured galleries must use the same admission lock as the
    // candidate panel. The originating page and captured element's page
    // must agree with the live top-level tab; never silently rebase an
    // old element or old gallery on a new SPA route.
    if ((sender.frameId !== undefined && sender.frameId !== 0) ||
        (sender.url && sender.url !== pageUrl) ||
        (message.candidate?.pageUrl && message.candidate.pageUrl !== pageUrl)) {
      sendResponse({ ok: false, error: staleCandidateMessage });
      return false;
    }
    const product = message.pageProductId !== undefined;
    if (product && !isProductGalleryMessage(message, sender, pageUrl, candidate)) {
      sendResponse({ok:false,error:"The current product page could not be verified."});
      return false;
    }
    withCandidateSubmission(tabId, async () => {
      const current = await chrome.tabs.get(tabId).catch(() => null);
      if (!current || current.url !== pageUrl ||
          (product && productPageIdentity(current.url) !== String(message.pageProductId)) ||
          !filterCandidatesForSettings([candidate], current.url, settings).length) {
        throw Error(staleCandidateMessage);
      }
      addCandidates(tabId, [candidate], pageUrl);
      return downloadCandidate(candidate, { saveAs: message.saveAs });
    }).then((downloadId) => sendResponse({ ok: true, downloadId }))
      .catch((error) => sendResponse({ ok: false, error: String(error?.message || error) }));
    return true;
  }

  if (message?.type === "galaxy:download-candidate") {
    const state = tabs.get(tabId), pageUrl = state?.pageUrl;
    withCandidateSubmission(tabId, async () => {
      const candidate = await currentCandidate(tabId, String(message.id || ""), state, pageUrl);
      if (!candidate || !canDirectDownload(candidate)) throw Error(staleCandidateMessage);
      return downloadCandidate(candidate, { saveAs: message.saveAs });
    }).then((downloadId) => sendResponse({ ok: true, downloadId }))
      .catch((error) => sendResponse({ ok: false, error: String(error?.message || error) }));
    return true;
  }

  if (message?.type === "galaxy:download-candidates") {
    withCandidateSubmission(tabId, () => batchDownloadCandidates(tabId, message.ids))
      .then((result) => sendResponse({ ok: true, ...result }))
      .catch((error) => sendResponse({ ok: false, error: String(error?.message || error) }));
    return true;
  }

  if (message?.type === "galaxy:get-handoff-source") {
    const state = tabs.get(tabId), pageUrl = state?.pageUrl;
    currentCandidate(tabId, String(message.id || ""), state, pageUrl).then(candidate => {
      if (!candidate) {
        sendResponse({ ok: false, error: staleCandidateMessage });
        return;
      }
      sendResponse({
        ok: true,
        url: candidate.url,
        mediaKind: candidate.mediaKind,
        usePageUrl: !requiresGalaxyHandoff(candidate) && !canDirectDownload(candidate),
      });
    }).catch(() => sendResponse({ok:false,error:staleCandidateMessage}));
    return true;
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
