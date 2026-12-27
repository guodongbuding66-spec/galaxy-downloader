(() => {
  "use strict";

  const HOST_ID = "galaxy-candidate-browser-host";
  const FILTERS = [
    ["all", "全部"],
    ["video", "视频"],
    ["audio", "音频"],
    ["image", "图片"],
    ["stream", "流媒体"],
  ];
  const SOURCE_LABELS = {
    "dom-current-src": "页面当前源",
    "dom-source": "页面 Source",
    "dom-srcset": "响应式图片",
    "meta-media": "页面元数据",
    performance: "页面资源",
    "web-request": "网络响应",
    "page-probe": "页面探针",
  };

  let host = null;
  let shadow = null;
  let dialog = null;
  let listNode = null;
  let tabsNode = null;
  let summaryNode = null;
  let statusNode = null;
  let batchButton = null;
  let selectButton = null;
  let candidates = [];
  let captionPanel = null;
  let postImagesButton = null;
  let activeFilter = "all";
  const selectedIds = new Set();
  // Only the currently mounted rows are indexed. Inventory/filter changes
  // rebuild this map together with the DOM; selection changes never do.
  const renderedDirectControls = new Map();
  let submitting = false;
  let submissionVersion = 0;
  let currentInventoryStamp = null;
  let paintedInventory = null;
  let refreshVersion = 0;
  let dialogOpenVersion = 0;
  // Volatile receipt state only for this exact current identified gallery.
  // It is not download completion or permission to reuse sources elsewhere.
  let postSubmission = null;

  function matchesFilter(candidate) {
    if (activeFilter === "all") return true;
    if (activeFilter === "stream") return candidate.mediaKind === "hls" || candidate.mediaKind === "dash";
    return candidate.mediaKind === activeFilter;
  }

  function visibleCandidates() {
    return candidates.filter(matchesFilter);
  }

  function directVisibleCandidates() {
    return visibleCandidates().filter((candidate) => candidate.directDownload);
  }

  function mediaLabel(kind) {
    return {
      video: "视频",
      audio: "音频",
      image: "图片",
      hls: "HLS",
      dash: "DASH",
    }[kind] || "媒体";
  }

  function sourceLabel(source) {
    return SOURCE_LABELS[source] || "已发现媒体源";
  }

  function setStatus(text, kind = "info") {
    if (!statusNode) return;
    statusNode.textContent = String(text || "").slice(0, 220);
    statusNode.dataset.kind = kind;
  }

  function openGalaxy(targetUrl) {
    const target = String(targetUrl || location.href);
    const anchor = document.createElement("a");
    anchor.href = `galaxy-downloader://download?url=${encodeURIComponent(target)}&include_audio=1&preview=1`;
    anchor.style.display = "none";
    document.documentElement.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setStatus("已发送到 Galaxy 桌面工作台预览；浏览器可能会询问是否打开桌面应用。", "success");
  }

  async function handoffCandidate(candidate) {
    if (candidate.mediaKind === "hls" || candidate.mediaKind === "dash") {
      try {
        const response = await chrome.runtime.sendMessage({ type: "galaxy:get-handoff-source", id: candidate.id });
        if (response?.ok && response.url) openGalaxy(response.url);
        else setStatus(response?.error || "候选来源已失效，请刷新。", "error");
      } catch (error) {
        setStatus(String(error?.message || error), "error");
      }
      return;
    }
    openGalaxy(location.href);
  }

  function preserveSubmissionFocus(control) {
    // Disabling a native focused button can blur it even without user input.
    // Keep the original control, not a reconstructed row or a guessed target.
    if (!control?.isConnected || shadow?.activeElement !== control) return null;
    const page = location.href;
    const visibilityVersion = dialogOpenVersion;
    const focusRoot = shadow, focusHost = host, focusDialog = dialog;
    let abandoned = false;
    const abandon = () => { abandoned = true; };
    const userInput = event => { if (event.isTrusted) abandon(); };
    const focusChanged = () => {
      const active = focusRoot?.activeElement || document.activeElement;
      if (active && active !== control && active !== focusHost && active !== document.body && active !== document.documentElement) abandon();
    };
    document.addEventListener("pointerdown", userInput, true);
    document.addEventListener("keydown", userInput, true);
    document.addEventListener("focusin", focusChanged, true);
    focusRoot?.addEventListener("focusin", focusChanged, true);
    // Window blur only. Capturing descendant blur would mistake disabling
    // this button itself for a deliberate user focus change.
    window.addEventListener("blur", abandon);
    return () => {
      document.removeEventListener("pointerdown", userInput, true);
      document.removeEventListener("keydown", userInput, true);
      document.removeEventListener("focusin", focusChanged, true);
      focusRoot?.removeEventListener("focusin", focusChanged, true);
      window.removeEventListener("blur", abandon);
      if (abandoned || location.href !== page || dialogOpenVersion !== visibilityVersion ||
          !document.hasFocus() || shadow !== focusRoot ||
          host !== focusHost || dialog !== focusDialog || !focusDialog?.classList.contains("open") ||
          !control.isConnected || control.disabled) return;
      const focused = focusRoot?.activeElement;
      const active = document.activeElement;
      if (focused || (active && active !== focusHost && active !== document.body && active !== document.documentElement)) return;
      control.focus({preventScroll:true});
    };
  }

  async function downloadOne(candidate, control) {
    if (submitting) return;
    const restoreFocus = preserveSubmissionFocus(control);
    submissionVersion++;
    submitting = true;
    updateSelectionUi();
    setStatus(`正在创建 ${mediaLabel(candidate.mediaKind)} 下载任务…`);
    try {
      const response = await chrome.runtime.sendMessage({ type: "galaxy:download-candidate", id: candidate.id });
      if (response?.ok) {
        selectedIds.delete(candidate.id);
        updateSelectionUi();
        setStatus("已创建 Chrome 下载任务。", "success");
      }
      else setStatus(response?.error || "无法直接下载该媒体源。", "error");
    } catch (error) {
      setStatus(String(error?.message || error), "error");
    } finally {
      submitting = false;
      try { updateSelectionUi(); } finally { restoreFocus?.(); }
    }
  }

  async function batchDownload() {
    if (submitting) return;
    const ids = [...selectedIds].slice(0, 20);
    if (!ids.length) {
      setStatus("请先勾选要批量下载的项目。", "error");
      return;
    }
    const restoreFocus = preserveSubmissionFocus(batchButton);
    submissionVersion++;
    submitting = true;
    updateSelectionUi();
    setStatus(`正在提交 ${ids.length} 个下载任务…`);
    try {
      const response = await chrome.runtime.sendMessage({ type: "galaxy:download-candidates", ids });
      if (!response?.ok) {
        setStatus(response?.error || "批量下载失败。", "error");
        return;
      }
      const rejected = Array.isArray(response.rejected) ? response.rejected.length : 0;
      setStatus(`已启动 ${response.started || 0} 项${response.failed ? ` · 失败 ${response.failed}（仍选中，可重试）` : ""}${rejected ? ` · 拒绝 ${rejected}（请刷新候选）` : ""}。`, response.failed || rejected ? "warn" : "success");
      // Only remove confirmed submissions and invalid IDs. An unsuccessful
      // browser submission stays selected so a retry never repeats successes.
      for (const id of [...(response.startedIds || []), ...(response.rejected || [])]) selectedIds.delete(id);
      updateSelectionUi();
    } catch (error) {
      setStatus(String(error?.message || error), "error");
    } finally {
      submitting = false;
      try { updateSelectionUi(); } finally { restoreFocus?.(); }
    }
  }

  function countForFilter(filter) {
    if (filter === "all") return candidates.length;
    if (filter === "stream") return candidates.filter((candidate) => candidate.mediaKind === "hls" || candidate.mediaKind === "dash").length;
    return candidates.filter((candidate) => candidate.mediaKind === filter).length;
  }

  function renderTabs() {
    tabsNode.replaceChildren();
    for (const [key, label] of FILTERS) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = key === activeFilter ? "active" : "";
      button.textContent = `${label} ${countForFilter(key)}`;
      button.addEventListener("click", () => {
        activeFilter = key;
        renderInventoryView();
      });
      tabsNode.appendChild(button);
    }
  }

  function updateSelectionUi() {
    const visibleDirect = directVisibleCandidates();
    const selectedVisible = visibleDirect.filter((candidate) => selectedIds.has(candidate.id));
    batchButton.textContent = selectedIds.size ? `批量下载 ${Math.min(selectedIds.size, 20)}` : "批量下载";
    batchButton.disabled = submitting || selectedIds.size === 0;
    for (const [id, {checkbox, direct}] of renderedDirectControls) {
      const checked = selectedIds.has(id);
      if (checkbox.checked !== checked) checkbox.checked = checked;
      if (checkbox.disabled !== submitting) checkbox.disabled = submitting;
      if (direct.disabled !== submitting) direct.disabled = submitting;
    }
    selectButton.textContent = visibleDirect.length && selectedVisible.length === visibleDirect.length ? "取消全选" : "全选当前";
    selectButton.disabled = submitting || visibleDirect.length === 0;
    if (postImagesButton) postImagesButton.disabled = submitting;
    summaryNode.textContent = `${visibleCandidates().length} 个当前候选 · ${candidates.length} 个总候选 · 单次最多批量下载 20 项`;
  }

  function toggleSelectVisible() {
    if (submitting) return;
    const visibleDirect = directVisibleCandidates();
    const allSelected = visibleDirect.length > 0 && visibleDirect.every((candidate) => selectedIds.has(candidate.id));
    for (const candidate of visibleDirect) {
      if (allSelected) selectedIds.delete(candidate.id);
      else selectedIds.add(candidate.id);
    }
    updateSelectionUi();
  }

  function renderRows() {
    renderedDirectControls.clear();
    listNode.replaceChildren();
    const visible = visibleCandidates();
    if (!visible.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "当前分类没有发现媒体。播放视频、滚动页面或等待资源加载后再试。";
      listNode.appendChild(empty);
      updateSelectionUi();
      return;
    }

    for (const candidate of visible) {
      const row = document.createElement("div");
      row.className = "row";

      const select = document.createElement("label");
      select.className = "select";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.disabled = submitting || !candidate.directDownload;
      if (candidate.directDownload) checkbox.dataset.directControl = "";
      checkbox.checked = selectedIds.has(candidate.id);
      checkbox.title = candidate.directDownload ? "加入批量下载" : "流媒体需交给 Galaxy";
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) selectedIds.add(candidate.id);
        else selectedIds.delete(candidate.id);
        updateSelectionUi();
      });
      select.appendChild(checkbox);

      const info = document.createElement("div");
      info.className = "info";
      const title = document.createElement("div");
      title.className = "title";
      const typeBadge = document.createElement("span");
      typeBadge.className = `type ${candidate.mediaKind}`;
      typeBadge.textContent = mediaLabel(candidate.mediaKind);
      const quality = document.createElement("strong");
      quality.textContent = candidate.qualityLabel || "质量未知";
      title.append(typeBadge, quality);

      const meta = document.createElement("div");
      meta.className = "meta";
      const source = document.createElement("span");
      source.textContent = sourceLabel(candidate.source);
      const rank = document.createElement("span");
      rank.textContent = `优先级 ${Number(candidate.rankScore) || 0}`;
      meta.append(source, rank);

      const label = document.createElement("div");
      label.className = "label";
      label.textContent = candidate.label || "未命名媒体源";
      info.append(title, meta, label);

      const actions = document.createElement("div");
      actions.className = "actions";
      if (candidate.directDownload) {
        const direct = document.createElement("button");
        direct.type = "button";
        direct.textContent = "下载";
        direct.dataset.directControl = "";
        direct.disabled = submitting;
        direct.addEventListener("click", () => void downloadOne(candidate, direct));
        renderedDirectControls.set(candidate.id, {checkbox, direct});
        actions.appendChild(direct);
      }
      const galaxy = document.createElement("button");
      galaxy.type = "button";
      galaxy.className = "primary";
      galaxy.textContent = candidate.mediaKind === "hls" || candidate.mediaKind === "dash" ? "桌面解析" : "桌面预览";
      galaxy.addEventListener("click", () => void handoffCandidate(candidate));
      actions.appendChild(galaxy);

      row.append(select, info, actions);
      listNode.appendChild(row);
    }
    updateSelectionUi();
  }

  // Stamp only successful, complete public candidate data. Unknown nested
  // or malformed fields conservatively force the original render path.
  // This is a paint-equality check, never a cache of source permissions.
  function inventoryStamp(response) {
    const rows = response?.candidates;
    if (response?.ok !== true || !Array.isArray(rows) || !Number.isSafeInteger(response.count) ||
        response.count !== rows.length || rows.length > 200) return null;
    const ids = new Set(), stamp = [];
    for (const row of rows) {
      if (!row || typeof row !== "object" || Array.isArray(row)) return null;
      const keys = Object.keys(row).sort();
      const owns = key => Object.prototype.hasOwnProperty.call(row, key);
      const strings = ["id","mediaKind","source","label","qualityLabel"];
      const booleans = ["directDownload","galaxyHandoff"];
      if (strings.some(key => !owns(key) || typeof row[key] !== "string") ||
          booleans.some(key => !owns(key) || typeof row[key] !== "boolean") ||
          ["width","height"].some(key => !owns(key) || (row[key] !== null && !Number.isFinite(row[key]))) ||
          !owns("rankScore") || !Number.isFinite(row.rankScore) || !row.id || ids.has(row.id)) return null;
      ids.add(row.id);
      const tuple = [];
      for (const key of keys) {
        const value = row[key];
        if (value !== null && typeof value !== "string" && typeof value !== "boolean" && !Number.isFinite(value)) return null;
        tuple.push(key, value);
      }
      stamp.push(Object.freeze(tuple));
    }
    return Object.freeze(stamp);
  }

  function sameInventoryStamp(a, b) {
    return a && b && a.length === b.length && a.every((tuple, i) =>
      tuple.length === b[i].length && tuple.every((value, j) => Object.is(value, b[i][j])));
  }

  function renderInventoryView() {
    paintedInventory = null;
    renderTabs();
    renderRows();
    if (currentInventoryStamp) paintedInventory = {
      stamp: currentInventoryStamp, pageUrl: location.href, filter: activeFilter,
      openVersion: dialogOpenVersion, host, shadow, dialog, listNode, tabsNode,
    };
  }

  function canReuseInventoryPaint(nextStamp, next, pageUrl) {
    const view = paintedInventory;
    if (!view || view.pageUrl !== pageUrl || view.filter !== activeFilter ||
        view.openVersion !== dialogOpenVersion || view.host !== host || view.shadow !== shadow ||
        view.dialog !== dialog || view.listNode !== listNode || view.tabsNode !== tabsNode ||
        !host?.isConnected || !listNode?.isConnected || !tabsNode?.isConnected ||
        !dialog?.classList.contains("open") || !sameInventoryStamp(view.stamp, nextStamp)) return false;
    // Ensure the actual rows and short-lived direct-control map still
    // describe the current selection and visible filter, not stale DOM.
    const visible = next.filter(matchesFilter);
    const direct = visible.filter(candidate => candidate.directDownload);
    if (listNode.childElementCount !== Math.max(1, visible.length) ||
        tabsNode.childElementCount !== FILTERS.length || renderedDirectControls.size !== direct.length) return false;
    return direct.every(candidate => {
      const controls = renderedDirectControls.get(candidate.id);
      return !!controls && controls.checkbox.isConnected && controls.direct.isConnected &&
        listNode.contains(controls.checkbox) && listNode.contains(controls.direct) &&
        controls.checkbox.checked === selectedIds.has(candidate.id) &&
        controls.checkbox.disabled === submitting && controls.direct.disabled === submitting;
    });
  }

  async function refreshCandidates(rediscover = false) {
    const version = ++refreshVersion;
    const pageUrl = location.href;
    const duringSubmission = submitting;
    const submissionAtStart = submissionVersion;
    const discovery = globalThis.GalaxyCandidateDiscovery;
    const usedLiveRecovery = rediscover && !duringSubmission && typeof discovery?.refreshCurrentCandidates === "function";
    // A refresh can outlive a whole later submission (both flags false
    // again by reply time). Do not replace that newer action receipt.
    const canReportRefresh = () => !submitting && !duringSubmission && submissionAtStart === submissionVersion;
    if (!submitting) setStatus("正在读取当前页面候选源…");
    try {
      const response = await (usedLiveRecovery
        ? discovery.refreshCurrentCandidates()
        : chrome.runtime.sendMessage({ type: "galaxy:get-candidates" }));
      if (version !== refreshVersion) return;
      if (location.href !== pageUrl) {
        selectedIds.clear(); candidates = []; currentInventoryStamp = null; renderInventoryView();
        if (canReportRefresh()) setStatus("页面已切换，请刷新候选。", "warn");
        return;
      }
      const next = response?.ok && Array.isArray(response.candidates) ? response.candidates : [];
      const nextStamp = inventoryStamp(response);
      candidates = next;
      currentInventoryStamp = nextStamp;
      const validIds = new Set(candidates.filter((candidate) => candidate.directDownload).map((candidate) => candidate.id));
      for (const id of [...selectedIds]) if (!validIds.has(id)) selectedIds.delete(id);
      if (usedLiveRecovery && !duringSubmission && !submitting && submissionAtStart === submissionVersion &&
          canReuseInventoryPaint(nextStamp, next, pageUrl)) {
        // Same successful inventory; keep actual DOM/control/focus identity.
        // The source scan, live policy, reply status and current selection
        // synchronization still ran exactly as on the full paint path.
        updateSelectionUi();
        paintedInventory.stamp = nextStamp;
      } else renderInventoryView();
      if (canReportRefresh()) {
        if (response?.ok) {
          const candidateLimit = response.recoveryCandidateLimited ? "本次达到200候选上限，可能还有未显示或未检查的元素。" : "";
          const resourceLimit = response.recoveryLimited ? "本次扫描达到资源上限，部分元素未检查。" : "";
          setStatus(`已加载 ${candidates.length} 个候选源；${candidateLimit}${resourceLimit}图片为发现的源文件，水印状态未验证。`, candidateLimit || resourceLimit ? "warn" : "success");
        } else setStatus(response?.error || "无法读取当前候选，请重试。", "warn");
      }
    } catch (error) {
      if (version !== refreshVersion) return;
      candidates = []; selectedIds.clear(); currentInventoryStamp = null;
      renderInventoryView();
      if (canReportRefresh()) setStatus(String(error?.message || error), "error");
    }
  }

  function extractPostText() {
    const structured = globalThis.GalaxyPostAssets?.fromPage(document,location.href);
    if(structured?.caption)return {text:structured.caption,source:structured.platform==="homedepot"?"当前公开商品摘要（匹配商品 ID 的页面数据）":"当前作品正文（匹配作品 ID 的页面数据）"};
    const hostname = location.hostname.toLowerCase();
    const selectors = /(^|\.)douyin\.com$/.test(hostname) ? ["[data-e2e=video-desc]", "[data-e2e=video-detail-desc]"] : /(^|\.)xiaohongshu\.com$/.test(hostname) ? ["#detail-desc"] : [];
    for (const selector of selectors) {
      const matches = [...document.querySelectorAll(selector)].filter(node => node.getClientRects().length);
      if (matches.length !== 1) continue;
      const text = String(matches[0].innerText || matches[0].textContent || "").trim();
      if (text) return {text:text.slice(0,50000),source:"当前作品正文（页面）"};
    }
    for (const selector of ['meta[property="og:description"]', 'meta[name="description"]', 'meta[name="twitter:description"]']) {
      const text = String(document.querySelector(selector)?.content || "").trim();
      if (text) return {text:text.slice(0,50000),source:"网页描述（可能为摘要，并非完整作品文案）"};
    }
    return null;
  }
  async function downloadPostImages() {
    if (submitting) return;
    const page = location.href;
    const product = Boolean(globalThis.GalaxyPostAssets?.productId(page));
    const post = globalThis.GalaxyPostAssets?.galleryFromPage(document, page);
    if (!post?.images?.length) {
      setStatus(product ? "未能确认当前可见的公开商品图集。请确认商品页正常显示后重试；未下载任何图片。" : "未能确认当前正常显示的作品图集。请确认页面正常显示后重试；本次未提交新图片。", "warn");
      return;
    }
    const images = [...new Set(post.images)];
    const platform = post.platform || "";
    const productId = product ? post.pageProductId : "";
    if (!postSubmission || postSubmission.page !== page || postSubmission.platform !== platform || postSubmission.productId !== productId) {
      postSubmission = { page, platform, productId, accepted: new Set(), failed: new Set(), unconfirmed: new Set() };
    }
    const receipt = postSubmission;
    const pending = () => {
      const remaining = images.filter(url => !receipt.accepted.has(url) && !receipt.unconfirmed.has(url));
      // A batch of definitive failures must not starve never-attempted
      // sources after item 20. A later explicit click prioritizes untried
      // current sources, then known failures, still with the same cap.
      return [...remaining.filter(url => !receipt.failed.has(url)), ...remaining.filter(url => receipt.failed.has(url))];
    };
    const acceptedCount = () => images.filter(url => receipt.accepted.has(url)).length;
    const unknownCount = () => images.filter(url => receipt.unconfirmed.has(url)).length;
    const prefix = product ? "公开商品图集" : "作品原图候选";
    const currentPending = pending();
    if (!currentPending.length) {
      const unknown = unknownCount();
      setStatus(prefix+ "：当前图集已确认提交 "+acceptedCount()+" 项"+(unknown ? "，另有 "+unknown+" 项回执未确认，不重复提交；请在浏览器下载列表核实。" : "；请在下载中心确认完成状态。")+
        " 如需手动重新下载，可在图片分类选择。水印状态未验证。", unknown ? "warn" : "success");
      return;
    }
    submissionVersion++;
    submitting = true;
    updateSelectionUi();
    let accepted = 0, failed = 0, unconfirmed = 0, changed = false, unavailable = false, rejected = false;
    try {
      for (const url of currentPending.slice(0,20)) {
        if (location.href !== page || postSubmission !== receipt) {changed=true;break;}
        // Preserve the current product proof for every explicit retry and
        // never substitute a different URL or bypass an access challenge.
        if (product) {
          if (!globalThis.GalaxyPostAssets?.confirmProductImage(document,location.href,post.pageProductId,url)) {
            unavailable=true;break;
          }
        } else {
          // The same address can display changed hydration data. Re-read
          // the current identified work using the existing parser; never
          // submit a remaining URL solely from the earlier snapshot.
          const current = globalThis.GalaxyPostAssets?.galleryFromPage(document,location.href);
          if (!current?.images?.includes(url) || (current.platform || "") !== platform) {
            unavailable=true;break;
          }
        }
        const index = images.indexOf(url);
        try {
          const response = await chrome.runtime.sendMessage({type:"galaxy:download-observed",pageUrl:page,...(product?{pageProductId:post.pageProductId}:{}),candidate:{url,mediaKind:"image",source:"meta-media",label:product?"Product "+post.pageProductId+" · "+(index+1):"Post original candidate"},saveAs:false});
          if (response?.ok === true && Number.isSafeInteger(response.downloadId) && response.downloadId >= 0) {receipt.failed.delete(url);receipt.accepted.add(url);accepted++;}
          else if (response?.ok === false) {
            receipt.failed.add(url);failed++;
            // These exact background refusals cover stale page/source,
            // saved exclusion policy, product proof and submission busy.
            // Stop this round; permissions and source checks are unchanged.
            if ([
              "候选来源已失效，请刷新当前页面的候选后重试。",
              "This observed element is not an allowed direct-download source.",
              "The current product page could not be verified.",
              "正在提交下载任务，请等待本次回执。",
            ].includes(response.error)) {rejected=true;break;}
          } else {receipt.failed.delete(url);receipt.unconfirmed.add(url);unconfirmed++;}
        } catch {
          // A disconnected message port could have lost an accepted receipt.
          // Don't automatically repeat an uncertain browser submission.
          receipt.failed.delete(url);receipt.unconfirmed.add(url);unconfirmed++;
        }
      }
      changed ||= location.href !== page || postSubmission !== receipt;
      const omitted = currentPending.length-accepted-failed-unconfirmed;
      const remaining = pending().length;
      const unknown = unknownCount();
      setStatus(prefix+"：已提交 "+accepted+"，提交失败 "+failed+
        (unconfirmed ? "，回执未确认 "+unconfirmed : "")+
        (omitted>0 ? "，未提交 "+omitted+" 项" : "")+
        "；当前图集累计已确认提交 "+acceptedCount()+" 项"+
        (remaining ? "，仍待提交 "+remaining+" 项（确认当前页面正常后点击继续）" : "")+
        (unknown ? "；"+unknown+" 项回执未确认，请查看浏览器下载列表，避免重复提交" : "")+
        (changed?"；页面已切换，停止提交。":unavailable?(product?"；当前公开商品或访问状态无法确认，停止提交。":"；当前作品图集或访问状态无法确认，停止提交。"):rejected?"；当前来源、访问规则或提交状态拒绝，停止提交。":"；请在下载中心确认完成状态。")+
        " 水印状态未验证。",failed||omitted||unconfirmed||unknown||changed||unavailable||rejected?"warn":"success");
    } finally {submitting=false;updateSelectionUi();}
  }
  function renderCaption() {
    captionPanel.replaceChildren();
    const result = extractPostText();
    const title = document.createElement("strong");
    title.textContent = "作品文案"; captionPanel.append(title);
    const note = document.createElement("p"); note.textContent = result?.source || "未发现当前作品文案，请打开单条作品详情页后重试。"; captionPanel.append(note);
    if (!result) return;
    const text = document.createElement("textarea"); text.readOnly=true; text.rows=4; text.value=result.text; text.setAttribute("aria-label","提取的作品文案"); captionPanel.append(text);
    const actions=document.createElement("div"); actions.className="actions";
    const copy=document.createElement("button"); copy.type="button";copy.textContent="复制文案";copy.addEventListener("click",async()=>{try{await navigator.clipboard.writeText(text.value);setStatus("已复制文案","success");}catch{text.focus();text.select();setStatus("请按 Ctrl+C 手动复制","warn");}});
    const save=document.createElement("button");save.type="button";save.textContent="保存 TXT";save.addEventListener("click",()=>{const url=URL.createObjectURL(new Blob([text.value],{type:"text/plain;charset=utf-8"}));const a=document.createElement("a");a.href=url;a.download="galaxy-post.txt";captionPanel.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);});
    actions.append(copy,save);captionPanel.append(actions);
  }

  function closeBrowser() {
    if (dialog?.classList.contains("open")) dialogOpenVersion++;
    paintedInventory = null;
    if (dialog) dialog.classList.remove("open");
  }

  function updatePostButton(){
    const product=Boolean(globalThis.GalaxyPostAssets?.productId(location.href));
    postImagesButton.textContent=product?"下载商品图集":"作品原图";
    postImagesButton.title=product?"仅下载当前正常显示公开商品明确列出的图集（每批最多20张）":"只保存当前作品结构化数据提供的图片（每批最多20张）";
  }
  function toggleBrowser() {
    install();
    updatePostButton();
    const opening = !dialog.classList.contains("open");
    // A toolbar-message close/reopen is a new UI session even if no
    // trusted pointer/key event reaches this document during submission.
    dialogOpenVersion++;
    paintedInventory = null;
    dialog.classList.toggle("open", opening);
    if (opening) void refreshCandidates(true);
  }

  function install() {
    if (host && document.documentElement.contains(host)) return;
    paintedInventory = null;
    currentInventoryStamp = null;
    host = document.createElement("div");
    host.id = HOST_ID;
    host.style.cssText = "all:initial;position:fixed;inset:0;z-index:2147483646;pointer-events:none;";
    shadow = host.attachShadow({ mode: "closed" });

    const style = document.createElement("style");
    style.textContent = `
      :host{all:initial}*{box-sizing:border-box}
      .dialog{display:none;pointer-events:auto;position:fixed;inset:0;background:rgba(2,6,23,.54);font:13px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;color:#e5edf7;padding:32px}
      .dialog.open{display:flex;align-items:center;justify-content:center}
      .shell{width:min(920px,100%);max-height:min(760px,calc(100vh - 64px));display:flex;flex-direction:column;overflow:hidden;background:#0b1220;border:1px solid #263348;border-radius:16px;box-shadow:0 28px 100px rgba(0,0,0,.48)}
      .header{display:flex;align-items:center;gap:12px;padding:15px 17px;border-bottom:1px solid #202c3d}.header strong{font-size:15px}.header span{color:#8fa1b7;flex:1}.header button{border:0;background:transparent;color:#94a3b8;font-size:24px;cursor:pointer}
      .tabs{display:flex;gap:6px;padding:10px 14px;border-bottom:1px solid #202c3d;overflow:auto}.tabs button,.toolbar button,.actions button{border:1px solid #34445c;background:#172238;color:#dce8f6;border-radius:8px;padding:7px 9px;font:600 12px/1 system-ui;cursor:pointer;white-space:nowrap}.tabs button.active{background:#e2e8f0;color:#0f172a;border-color:#e2e8f0}
      .toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:7px;padding:10px 14px;background:#0e1728;border-bottom:1px solid #202c3d}.toolbar .summary{flex:1;color:#8fa1b7}.toolbar button.primary,.actions button.primary{background:#0ea5e9;border-color:#0ea5e9;color:white}.toolbar button:disabled,.actions button:disabled{opacity:.45;cursor:default}
      .list{min-height:180px;max-height:520px;overflow:auto;padding:7px}.row{display:grid;grid-template-columns:28px minmax(0,1fr) auto;gap:10px;align-items:center;padding:10px;border-radius:11px}.row:hover{background:#121d30}.select{display:flex;align-items:center;justify-content:center}.select input{width:15px;height:15px;accent-color:#0ea5e9}
      .info{min-width:0}.title{display:flex;align-items:center;gap:8px}.title strong{font-size:13px;color:#f8fafc}.type{display:inline-flex;padding:2px 6px;border-radius:999px;background:#1e293b;color:#cbd5e1;font-size:10px;font-weight:700}.type.video{color:#bae6fd}.type.audio{color:#ddd6fe}.type.image{color:#bbf7d0}.type.hls,.type.dash{color:#fde68a}
      .meta{display:flex;gap:10px;color:#7f93aa;font-size:11px;margin-top:3px}.label{color:#9badc1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:580px;margin-top:2px}.actions{display:flex;gap:6px}.empty{padding:36px 18px;text-align:center;color:#8fa1b7}
      .caption-panel{flex:0 1 auto;max-height:230px;overflow:auto;padding:12px 14px;border-bottom:1px solid #263348}.caption-panel[hidden]{display:none}.caption-panel p{margin:5px 0;color:#9badc1}.caption-panel textarea{display:block;width:100%;resize:vertical;min-height:60px;max-height:130px;background:#09111e;border:1px solid #34445c;color:#e5edf7;font:inherit;border-radius:6px;padding:8px;margin-bottom:8px}.caption-panel button:focus-visible{outline:2px solid #7dd3fc}
      .status{padding:9px 14px;border-top:1px solid #202c3d;color:#7dd3fc;background:#09111e}.status[data-kind="success"]{color:#86efac}.status[data-kind="error"]{color:#fca5a5}.status[data-kind="warn"]{color:#fde68a}
      @media(max-width:680px){.dialog{padding:12px}.shell{max-height:calc(100vh - 24px)}.row{grid-template-columns:24px minmax(0,1fr)}.actions{grid-column:2}.label{max-width:58vw}.header span{display:none}}
    `;

    dialog = document.createElement("div");
    dialog.className = "dialog";
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) closeBrowser();
    });

    const shell = document.createElement("div");
    shell.className = "shell";
    const header = document.createElement("div");
    header.className = "header";
    const heading = document.createElement("strong");
    heading.textContent = "Galaxy 媒体候选浏览器";
    const subtitle = document.createElement("span");
    subtitle.textContent = "筛选、比较、直接下载，或送到桌面工作台预览";
    const close = document.createElement("button");
    close.type = "button";
    close.textContent = "×";
    close.setAttribute("aria-label", "关闭媒体候选浏览器");
    close.addEventListener("click", closeBrowser);
    header.append(heading, subtitle, close);

    tabsNode = document.createElement("div");
    tabsNode.className = "tabs";
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    summaryNode = document.createElement("div");
    summaryNode.className = "summary";
    selectButton = document.createElement("button");
    selectButton.type = "button";
    selectButton.textContent = "全选当前";
    selectButton.addEventListener("click", toggleSelectVisible);
    const refresh = document.createElement("button");
    refresh.type = "button";
    refresh.textContent = "刷新";
    refresh.addEventListener("click", () => void refreshCandidates(true));
    batchButton = document.createElement("button");
    batchButton.type = "button";
    batchButton.className = "primary";
    batchButton.textContent = "批量下载";
    batchButton.addEventListener("click", () => void batchDownload());
    const center = document.createElement("button");
    center.type = "button";
    center.textContent = "下载中心";
    center.addEventListener("click", async () => {
      try { const result = await chrome.runtime.sendMessage({type:"galaxy:open-download-center"}); if (!result?.ok) throw new Error(result?.error || "无法打开下载中心"); }
      catch (error) { setStatus(String(error?.message || error), "error"); }
    });
    const captionButton=document.createElement("button");captionButton.type="button";captionButton.textContent="提取文案";captionButton.addEventListener("click",()=>{captionPanel.hidden=!captionPanel.hidden;if(!captionPanel.hidden)renderCaption();captionButton.setAttribute("aria-expanded",String(!captionPanel.hidden));});captionButton.setAttribute("aria-expanded","false");
    postImagesButton=document.createElement("button");postImagesButton.type="button";updatePostButton();postImagesButton.addEventListener("click",event=>{if(event.isTrusted)void downloadPostImages();});
    toolbar.append(summaryNode, selectButton, refresh, batchButton, center, captionButton, postImagesButton);
    captionPanel=document.createElement("section");captionPanel.className="caption-panel";captionPanel.hidden=true;

    listNode = document.createElement("div");
    listNode.className = "list";
    statusNode = document.createElement("div");
    statusNode.className = "status";
    statusNode.textContent = "等待打开候选浏览器。";

    shell.append(header, tabsNode, toolbar, captionPanel, listNode, statusNode);
    dialog.appendChild(shell);
    shadow.append(style, dialog);
    document.documentElement.appendChild(host);
    renderInventoryView();
  }

  chrome.runtime.onMessage.addListener((message) => {
    if (message?.type === "galaxy:toggle-candidate-browser") {
      toggleBrowser();
      return;
    }
    if (message?.type === "galaxy:page-reset") {
      selectedIds.clear();
      postSubmission = null;
      if(postImagesButton)updatePostButton();
      if(captionPanel){captionPanel.hidden=true;captionPanel.replaceChildren();}
      candidates = [];
      currentInventoryStamp = null;
      paintedInventory = null;
      if (dialog?.classList.contains("open")) void refreshCandidates();
    }
  });
})();