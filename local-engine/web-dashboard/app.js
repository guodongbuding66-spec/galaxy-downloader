(() => {
  'use strict'

  const $ = (id) => document.getElementById(id)
  const TOKEN_KEY = 'galaxy.headless.token'
  const PENDING_TOKEN_KEY = 'galaxy.headless.pending-token'
  const CONTEXT_KEY = 'galaxy.headless.connection-context'
  function loadCredentialContext() {
    try {
      // Only a newly initialized document promotes the pending credential.
      // The outgoing document retains its old credential until destruction.
      const pending = sessionStorage.getItem(PENDING_TOKEN_KEY)
      if (pending !== null) {
        sessionStorage.removeItem(TOKEN_KEY)
        sessionStorage.removeItem(PENDING_TOKEN_KEY)
        if (pending) sessionStorage.setItem(TOKEN_KEY, pending)
        sessionStorage.setItem(CONTEXT_KEY, globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`)
      }
      if (!sessionStorage.getItem(CONTEXT_KEY)) sessionStorage.setItem(CONTEXT_KEY, globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`)
      return { token: sessionStorage.getItem(TOKEN_KEY) || '', id: sessionStorage.getItem(CONTEXT_KEY), failed: false }
    } catch {
      // If promotion fails, never issue requests using an uncertain credential.
      return { token: '', id: null, failed: true }
    }
  }
  const credentialContext = loadCredentialContext()
  const credentialLifetime = new AbortController()
  let credentialSwitching = credentialContext.failed
  function credentialContextMatches() {
    try {
      return !credentialContext.failed &&
        sessionStorage.getItem(CONTEXT_KEY) === credentialContext.id &&
        (sessionStorage.getItem(TOKEN_KEY) || '') === credentialContext.token &&
        sessionStorage.getItem(PENDING_TOKEN_KEY) === null
    } catch { return false }
  }
  const browserFetch = window.fetch.bind(window)
  window.fetch = (input, init) => {
    // All first-party workbench API modules use this same-origin /v1/ surface,
    // including unload/keepalive writers. External public preview requests
    // and the static asset loader keep their existing behavior.
    let url
    try { url = new URL(input instanceof Request ? input.url : String(input), location.href) }
    catch { return browserFetch(input, init) }
    if (url.origin !== location.origin || !url.pathname.startsWith('/v1/')) return browserFetch(input, init)
    if (credentialSwitching) return Promise.reject(new DOMException('Connection context changed', 'AbortError'))
    // Check live context at dispatch, not just on navigation events. A
    // restored/cached document or changed sessionStorage must never send old
    // module state using a newer bearer, even before pageshow is handled.
    if (!credentialContextMatches()) {
      freezeCredentialContext()
      location.reload()
      return Promise.reject(new DOMException('Connection context changed', 'AbortError'))
    }
    const callerSignal = init?.signal || (input instanceof Request ? input.signal : null)
    const signal = callerSignal && typeof AbortSignal.any === 'function'
      ? AbortSignal.any([callerSignal, credentialLifetime.signal])
      : callerSignal || credentialLifetime.signal
    return browserFetch(input, { ...init, signal })
  }
  const state = {
    status: null,
    jobs: [],
    token: credentialContext.token,
    credentialsKeepOpen: false,
    view: 'dashboard',
    sortKey: 'createdAt',
    sortDirection: 'desc',
    refreshTimer: 0,
    refreshGeneration: 0,
    appliedRefreshGeneration: 0,
    authGeneration: 0,
    eventController: null,
    mediaSummary: null,
    mediaItems: [],
    mediaLimit: 50,
    mediaOffset: 0,
    mediaQuery: '',
    mediaType: '',
    transcriptMediaItems: [],
    selectedMediaId: '',
    transcriptRows: [],
    selectedDownloadId: '',
    downloadSignature: '',
    detailProgressMarkup: '',
    pendingJobs: new Set(),
    batchPending: false,
  }

  const terminal = new Set(['completed', 'failed', 'cancelled'])
  const active = new Set(['running', 'pausing', 'cancelling'])
  const pauseable = new Set(['queued', 'running'])
  const resumable = new Set(['paused', 'pausing'])
  const retryable = new Set(['failed', 'cancelled'])
  const cancellable = new Set(['queued', 'running', 'pausing', 'paused'])
  const stateLabels = { running:'进行中',queued:'等待中',pausing:'正在暂停',paused:'已暂停',cancelling:'正在取消',cancelled:'已取消',completed:'已完成',failed:'失败' }
  const actionLabels = {pause:'暂停',resume:'继续',retry:'重试',cancel:'取消'}
  const detailLabels = {downloading:'正在下载',queued:'等待调度',paused:'已暂停',pausing:'正在暂停',cancelled:'已取消',cancelling:'正在取消',completed:'已完成'}
  const esc = (value) => String(value ?? '').replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]))
  const jobTitle = (job) => job.fileName || job.sourceHost || `任务 ${String(job.id || '').slice(0, 8)}`
  const progressValue = (job) => Math.max(0, Math.min(Number(job.progress) || 0, 100))

  function requestHeaders(extra = {}) {
    const headers = { Accept: 'application/json', ...extra }
    if (state.token) headers.Authorization = `Bearer ${state.token}`
    return headers
  }

  async function api(path, options = {}, isCurrent = () => true) {
    const authGeneration = state.authGeneration
    const response = await fetch(path, { ...options, headers: requestHeaders(options.headers || {}), cache: 'no-store' })
    if (response.status === 401) {
      // An obsolete request must not reopen the credential panel or change
      // the connection indicator after the user connected successfully.
      if (authGeneration === state.authGeneration && isCurrent()) {
        showCredentials(true)
        setConnection(false, 'Authentication required')
      }
      throw new Error('Headless API requires a valid Bearer token')
    }
    const payload = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(payload.error || `Request failed (${response.status})`)
    return payload
  }

  function postJson(path, payload = {}) {
    return api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
  }

  function setConnection(ok, label) {
    $('connectionDot').classList.toggle('online', ok)
    $('connectionDot').classList.toggle('offline', !ok)
    $('connectionLabel').textContent = ({Connected:'已连接',Disconnected:'未连接','Authentication required':'需要凭证'})[label] || label
  }

  function showCredentials(force) {
    const panel = $('credentialsPanel')
    const wasOpen = !panel.classList.contains('is-hidden')
    const manualToggle = force === undefined
    const show = manualToggle ? !wasOpen : Boolean(force)
    // A user's open editor is not the same as an automatically displayed
    // authentication prompt. Background success may dismiss only the latter.
    if (!show) state.credentialsKeepOpen = false
    else if (manualToggle) state.credentialsKeepOpen = true
    panel.classList.toggle('is-hidden', !show)
    if (show && !wasOpen) {
      // Repeated 401/SSE responses must not overwrite a visible draft or
      // steal its focus. Initialize the field only on a fresh opening.
      $('tokenInput').value = state.token
      $('tokenInput').focus()
    }
  }

  function showError(message) {
    $('errorText').textContent = message || ''
    $('errorNotice').classList.toggle('is-hidden', !message)
  }

  function formatDate(value) {
    if (!value) return '—'
    const date = new Date(value)
    return Number.isNaN(date.getTime()) ? '—' : new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle:'h23' }).format(date)
  }

  function formatDuration(value) {
    const total = Math.max(0, Math.floor(Number(value) || 0))
    if (!total) return '—'
    const hours = Math.floor(total / 3600)
    const minutes = Math.floor((total % 3600) / 60)
    const seconds = total % 60
    return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}` : `${minutes}:${String(seconds).padStart(2, '0')}`
  }

  function formatTimestamp(value) {
    const total = Math.max(0, Number(value) || 0)
    const hours = Math.floor(total / 3600)
    const minutes = Math.floor((total % 3600) / 60)
    const seconds = Math.floor(total % 60)
    const millis = Math.floor((total - Math.floor(total)) * 1000)
    const base = hours ? `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}` : `${minutes}:${String(seconds).padStart(2, '0')}`
    return millis ? `${base}.${String(millis).padStart(3, '0')}` : base
  }

  function formatBytes(value) {
    let bytes = Math.max(0, Number(value) || 0)
    if (!bytes) return '—'
    const units = ['B', 'KB', 'MB', 'GB', 'TB']
    let unit = 0
    while (bytes >= 1024 && unit < units.length - 1) { bytes /= 1024; unit += 1 }
    return `${bytes >= 10 || unit === 0 ? bytes.toFixed(0) : bytes.toFixed(1)} ${units[unit]}`
  }

  function badge(job) {
    const value = String(job.state || 'unknown')
    return `<span class="state queue-state" data-state="${esc(value)}"><i aria-hidden="true"></i>${esc(stateLabels[value] || '未知状态')}</span>`
  }

  function progress(job) {
    const meaningful = typeof job.progress === 'number' && Number.isFinite(job.progress) && !(job.state === 'queued' && job.progress === 0)
    if (!meaningful) return '<span class="queue-progress-unknown">暂无进度</span>'
    const value = progressValue(job)
    return `<div class="progress-cell" role="progressbar" aria-label="任务进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${value}"><div class="progress-track" aria-hidden="true"><div class="progress-bar"></div></div><span class="progress-number">${value.toFixed(1)}%</span></div>`
  }

  function applyProgressWidths(root) {
    // The dashboard's style-src 'self' deliberately rejects inline HTML
    // style attributes. Set only the bounded numeric width through CSSOM
    // after insertion, before the browser can paint an incorrect fill.
    for (const indicator of root.querySelectorAll('.progress-cell[aria-valuenow]')) {
      const fill = indicator.querySelector('.progress-bar')
      if (fill) fill.style.width = `${progressValue({progress: indicator.getAttribute('aria-valuenow')})}%`
    }
  }

  function allowedActions(job) {
    return Object.entries({pause:pauseable,resume:resumable,retry:retryable,cancel:cancellable}).filter(([,set])=>set.has(job.state)).map(([action])=>action)
  }
  function jobActions(job) {
    return allowedActions(job).map(action=>`<button class="action queue-action${action==='cancel'?' danger-action':''}" data-action="${action}" data-id="${esc(job.id)}" type="button" ${state.pendingJobs.has(job.id)||state.batchPending?'disabled':''}>${actionLabels[action]}</button>`).join('') || '<span class="queue-progress-unknown">—</span>'
  }

  function sortedJobs() {
    const key = state.sortKey
    const value = (job) => key === 'title' ? jobTitle(job).toLowerCase() : key === 'progress' ? progressValue(job) : key === 'createdAt' ? Date.parse(job.createdAt || '') || 0 : String(job[key] || '').toLowerCase()
    return [...state.jobs].sort((a, b) => {
      const av = value(a), bv = value(b)
      const order = typeof av === 'number' ? av - bv : String(av).localeCompare(String(bv))
      return state.sortDirection === 'asc' ? order : -order
    })
  }

  function renderDownloadSort() {
    document.querySelectorAll('[data-sort-header]').forEach((header) => header.removeAttribute('aria-sort'))
    document.querySelectorAll('[data-sort]').forEach((button) => {
      const selected = button.dataset.sort === state.sortKey
      button.dataset.direction = selected ? state.sortDirection : ''
      if (selected) button.closest('th').setAttribute('aria-sort', state.sortDirection === 'asc' ? 'ascending' : 'descending')
    })
  }

  function renderMetrics() {
    const count = (name) => state.jobs.filter((job) => job.state === name).length
    $('metricEngine').textContent = state.status ? '在线' : '—'
    $('metricEngineDetail').textContent = state.status ? (state.status.version || state.status.service || '本地引擎 v2') : '正在检查'
    $('metricActive').textContent = state.jobs.filter((job) => active.has(job.state)).length
    $('metricQueued').textContent = count('queued')
    $('metricFailed').textContent = count('failed')
    $('metricCompleted').textContent = count('completed')
  }

  function renderRecent() {
    const jobs = [...state.jobs].sort((a, b) => String(b.createdAt || '').localeCompare(String(a.createdAt || ''))).slice(0, 8)
    const recent = $('recentJobs')
    recent.innerHTML = jobs.length ? jobs.map((job) => `<div class="recent-row">${badge(job)}<div class="title-cell"><div class="title-primary">${esc(jobTitle(job))}</div><div class="title-secondary">${esc(job.sourceHost || '')}</div></div>${progress(job)}<time class="numeric">${esc(formatDate(job.createdAt))}</time></div>`).join('') : '<div class="empty">No download jobs yet.</div>'
    applyProgressWidths(recent)
  }

  function visibleDownloads() {
    const query = $('downloadFilterSearch').value.trim().toLowerCase()
    const status = $('downloadFilterStatus').value
    return sortedJobs().filter(job => (!status || job.state === status) && (!query || [job.fileName,job.sourceHost,job.id,job.detail,stateLabels[job.state]].some(value=>String(value||'').toLowerCase().includes(query))))
  }

  function setDetailText(id, value) { const node=$(id); const text=String(value ?? '—'); if(node.textContent!==text)node.textContent=text }
  function detailButtonFor(id) { return Array.from($('downloadsBody').querySelectorAll('[data-job-detail]')).find(button=>button.dataset.jobDetail===id) }
  function updateDetail() {
    const panel=$('downloadDetailsPanel'),job=visibleDownloads().find(item=>item.id===state.selectedDownloadId)
    if (!job) state.selectedDownloadId=''
    panel.hidden=!job
    $('downloadsWorkbench').classList.toggle('has-details',Boolean(job))
    for (const button of $('downloadsBody').querySelectorAll('[data-job-detail]')) {
      const selected=!!job && button.dataset.jobDetail===job.id
      button.setAttribute('aria-expanded',String(selected));button.closest('tr').classList.toggle('is-selected',selected)
    }
    if(!job)return
    setDetailText('downloadDetailTitle',jobTitle(job))
    setDetailText('downloadDetailNameHint',job.fileName?'引擎报告的文件名':'引擎尚未报告文件名')
    const status=badge(job),bar=progress(job)
    if($('downloadDetailState').innerHTML!==status)$('downloadDetailState').innerHTML=status
    if(state.detailProgressMarkup!==bar){
      const progressHost=$('downloadDetailProgress')
      progressHost.innerHTML=bar
      applyProgressWidths(progressHost)
      state.detailProgressMarkup=bar
    }
    if($('downloadFullFilename').value!==String(job.fileName||''))$('downloadFullFilename').value=job.fileName||''
    if($('downloadFullId').value!==String(job.id||''))$('downloadFullId').value=job.id||''
    $('downloadCopyFilename').disabled=!job.fileName
    $('downloadCopyId').disabled=!job.id
    setDetailText('downloadDetailSource',job.sourceHost||'—')
    setDetailText('downloadDetailAttempt',job.attempt??'—')
    setDetailText('downloadDetailCreated',job.createdAt?new Date(job.createdAt).toLocaleString('zh-CN'):'—')
    setDetailText('downloadDetailUpdated',job.updatedAt?new Date(job.updatedAt).toLocaleString('zh-CN'):'—')
    setDetailText('downloadDetailMessage',detailLabels[job.detail]||job.detail||'—')
  }
  function selectDownload(id) {
    if(!visibleDownloads().some(job=>job.id===id))return
    if(state.selectedDownloadId!==id){$('downloadFilenameDisclosure').open=false;setDetailText('downloadCopyStatus','')}
    state.selectedDownloadId=id;updateDetail();$('downloadDetailsHeading').focus({preventScroll:true})
    if(matchMedia('(max-width: 1120px)').matches)$('downloadDetailsPanel').scrollIntoView({block:'start',behavior:'auto'})
  }
  function closeDownloadDetail() {
    const previous=state.selectedDownloadId;state.selectedDownloadId='';updateDetail();detailButtonFor(previous)?.focus()
  }
  async function copyDownloadField(field) {
    const job=state.jobs.find(item=>item.id===state.selectedDownloadId)
    const value=field==='fileName'?job?.fileName:job?.id
    if(!value)return
    const currentId=job.id
    try{await navigator.clipboard.writeText(value);if(state.selectedDownloadId===currentId)setDetailText('downloadCopyStatus',field==='fileName'?'已复制完整文件名。':'已复制任务 ID。')}
    catch{if(state.selectedDownloadId!==currentId)return;$('downloadFilenameDisclosure').open=true;const control=$(field==='fileName'?'downloadFullFilename':'downloadFullId');control.focus();control.select();setDetailText('downloadCopyStatus','剪贴板不可用，已选中文本，请手动复制。') }
  }

  function renderDownloads() {
    const jobs=visibleDownloads(),body=$('downloadsBody')
    $('downloadCount').textContent=`${state.jobs.length} 个任务 · 当前快照`
    $('downloadFilterMeta').textContent=`${jobs.length} / ${state.jobs.length} 项`
    const signature=JSON.stringify([jobs,state.batchPending,[...state.pendingJobs]])
    if(signature!==state.downloadSignature){
      const focus=document.activeElement?.closest('#downloadsBody button'),focusId=focus?.dataset.id||focus?.dataset.jobDetail,action=focus?.dataset.action
      state.downloadSignature=signature
      body.innerHTML=jobs.length?jobs.map(job=>`<tr data-job-row="${esc(job.id)}"><td class="queue-title-cell"><button class="queue-title-button" data-job-detail="${esc(job.id)}" aria-controls="downloadDetailsPanel" aria-expanded="false" type="button"><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M6 3h8l4 4v14H6zM14 3v5h4M9 12h6M9 16h6"/></svg><span class="queue-title-copy"><strong>${esc(jobTitle(job))}</strong><small>${esc(detailLabels[job.detail]||job.detail||'—')}</small></span><svg class="queue-chevron" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="m9 6 6 6-6 6"/></svg></button></td><td class="queue-state-cell">${badge(job)}</td><td class="queue-progress-cell">${progress(job)}</td><td class="queue-source-cell" title="${esc(job.sourceHost||'')}">${esc(job.sourceHost||'—')}</td><td class="queue-date-cell">${esc(formatDate(job.createdAt))}</td><td class="queue-action-cell"><div class="table-actions">${jobActions(job)}</div></td></tr>`).join(''):`<tr class="queue-empty-row"><td colspan="6"><div class="empty">${state.jobs.length?'没有符合筛选条件的任务。':'暂无任务。前往“快速下载”新建任务。'}</div></td></tr>`
      applyProgressWidths(body)
      if(focusId){const next=Array.from(body.querySelectorAll('[data-action]')).find(button=>button.dataset.id===focusId&&button.dataset.action===action&&!button.disabled)||detailButtonFor(focusId);(next||$('downloadFilterSearch')).focus({preventScroll:true})}
    }
    $('pauseAllButton').disabled=state.batchPending||!state.jobs.some(job=>pauseable.has(job.state)&&!state.pendingJobs.has(job.id))
    $('resumeAllButton').disabled=state.batchPending||!state.jobs.some(job=>resumable.has(job.state)&&!state.pendingJobs.has(job.id))
    $('retryFailedButton').disabled=state.batchPending||!state.jobs.some(job=>retryable.has(job.state)&&!state.pendingJobs.has(job.id))
    renderDownloadSort();updateDetail()
  }

  function renderCore() {
    renderMetrics()
    renderRecent()
    renderDownloads()
  }

  async function refreshCore({ quiet = false } = {}) {
    // Manual refresh, SSE and post-action refresh may overlap. Only the
    // newest request in the same credential context may change the UI.
    const generation = ++state.refreshGeneration
    const authGeneration = state.authGeneration
    const current = () => generation === state.refreshGeneration && authGeneration === state.authGeneration
    if (!quiet) $('refreshButton').disabled = true
    try {
      const [status, jobs] = await Promise.all([api('/v1/status', {}, current), api('/v1/jobs', {}, current)])
      if (!current()) return
      state.status = status
      state.jobs = Array.isArray(jobs.jobs) ? jobs.jobs : []
      state.appliedRefreshGeneration = generation
      renderCore()
      setConnection(true, 'Connected')
      showError('')
      if (!state.credentialsKeepOpen && !$('credentialsPanel').classList.contains('is-hidden') && state.token) showCredentials(false)
    } catch (error) {
      if (!current()) return
      // Preserve last acknowledged job states; current engine connectivity
      // is no longer confirmed. A failed GET must not roll back a POST.
      state.status = null
      renderMetrics()
      showError(error instanceof Error ? error.message : 'Unable to load Headless API')
      if (!String(error).includes('Bearer token')) setConnection(false, 'Disconnected')
    } finally {
      if (current()) $('refreshButton').disabled = false
    }
  }

  function acknowledgeJobAction(id, payload, requestGeneration) {
    // The engine returns its job snapshot with each successful POST. Reflect
    // it immediately, invalidate earlier GETs, and then reconcile. Missing or
    // mismatched snapshots fail closed: no unconfirmed job action is offered.
    ++state.refreshGeneration
    $('refreshButton').disabled = false
    const snapshot = payload?.job
    state.jobs = state.jobs.map(job => {
      if(job.id!==id)return job
      const unknown = () => ({ ...job, state:'unknown', detail:'状态待同步', progress:null })
      if(!snapshot || snapshot.id!==id || typeof snapshot.state!=='string' || !Object.hasOwn(stateLabels, snapshot.state))return unknown()
      // A GET started after this POST may have seen a newer worker state,
      // or may have preceded the server's write. Seconds-only timestamps
      // cannot resolve that ordering. Fail closed on conflicting snapshots
      // until the post-action reconciliation completes.
      if(state.appliedRefreshGeneration>requestGeneration &&
         ['state','detail','progress','attempt','fileName','updatedAt'].some(key=>job[key]!==snapshot[key]))return unknown()
      return snapshot
    })
    renderCore()
  }

  function renderLibrarySummary() {
    const summary = state.mediaSummary || {}
    $('libraryTotal').textContent = Number(summary.total) || 0
    $('libraryAvailable').textContent = Number(summary.available) || 0
    $('libraryMissing').textContent = Number(summary.missing) || 0
    $('libraryVideo').textContent = Number(summary.video) || 0
    $('libraryAudio').textContent = Number(summary.audio) || 0
  }

  function libraryPreviewAction(item) {
    // The existing scoped playback ticket is only requested for indexed
    // audio/video. Do not infer playable bytes from a filename or a title.
    const id = String(item.id || '')
    if (!/^[a-f0-9]{16,64}$/.test(id) || !['video', 'audio'].includes(item.mediaType)) return ''
    const available = item.available === true
    const title = item.title || item.fileName || id
    return `<button class="button secondary library-preview-action" data-library-preview="${esc(id)}" data-library-media-type="${esc(item.mediaType)}" aria-controls="libraryPreview" aria-label="${esc(available ? '预览 ' + title : '文件缺失，无法预览 ' + title)}" type="button"${available ? '' : ' disabled'}>预览</button>`
  }

  const libraryMediaTypeLabels = new Map([['video','视频'], ['audio','音频'], ['image','图片'], ['other','其他']])

  function renderLibrary() {
    renderLibrarySummary()
    $('libraryCount').textContent = `当前页 ${state.mediaItems.length} 项`
    $('libraryPageLabel').textContent = `第 ${Math.floor(state.mediaOffset / state.mediaLimit) + 1} 页`
    $('libraryPrevButton').disabled = state.mediaOffset === 0
    $('libraryNextButton').disabled = state.mediaItems.length < state.mediaLimit
    $('libraryBody').innerHTML = state.mediaItems.length ? state.mediaItems.map((item) => `<tr><td><div class="library-title-entry"><div class="title-cell"><div class="title-primary">${esc(item.title || item.fileName)}</div><div class="title-secondary">${esc(item.fileName || item.id)}</div></div>${libraryPreviewAction(item)}</div></td><td><span class="media-type">${esc(libraryMediaTypeLabels.get(item.mediaType) || '其他')}</span></td><td class="numeric">${esc(formatDuration(item.durationSeconds))}</td><td class="numeric">${esc(formatBytes(item.sizeBytes))}</td><td>${esc(item.sourceHost || '—')}</td><td class="numeric">${esc(formatDate(item.finishedAt))}</td><td><span class="availability ${item.available ? 'available' : 'missing'}">${item.available ? '可用' : '缺失'}</span></td><td><button class="action" data-media-transcript="${esc(item.id)}" type="button">查看转写</button></td></tr>`).join('') : '<tr><td colspan="8"><div class="empty">没有匹配的媒体项目。</div></td></tr>'
  }

  function libraryErrorMessage(error, fallback) {
    // Keep the Chinese UI useful without rewriting identifiers, filenames,
    // source hosts or passing arbitrary server detail into this surface.
    if (error instanceof Error && error.message === 'Headless API requires a valid Bearer token') {
      return '连接认证已失效，请重新连接后重试。'
    }
    return fallback
  }

  async function loadLibrary({ preserveOffset = true } = {}) {
    if (!preserveOffset) state.mediaOffset = 0
    $('libraryBody').innerHTML = '<tr><td colspan="8"><div class="empty">正在读取媒体库…</div></td></tr>'
    const params = new URLSearchParams({ limit: String(state.mediaLimit), offset: String(state.mediaOffset) })
    if (state.mediaQuery) params.set('q', state.mediaQuery)
    if (state.mediaType) params.set('type', state.mediaType)
    try {
      const [summary, items] = await Promise.all([api('/v1/media/summary'), api(`/v1/media?${params}`)])
      state.mediaSummary = summary.summary || {}
      state.mediaItems = Array.isArray(items.items) ? items.items : []
      renderLibrary()
      showError('')
    } catch (error) {
      showError(libraryErrorMessage(error, '读取媒体库失败，请检查本机连接后重试。'))
      $('libraryBody').innerHTML = '<tr><td colspan="8"><div class="empty">媒体库暂不可用。</div></td></tr>'
    }
  }

  async function syncLibrary() {
    $('librarySyncButton').disabled = true
    try {
      const result = await postJson('/v1/media/sync')
      state.mediaSummary = result.summary || state.mediaSummary
      await loadLibrary({ preserveOffset: false })
    } catch (error) {
      showError(libraryErrorMessage(error, '同步媒体库失败，请检查本机连接后重试。'))
    } finally {
      $('librarySyncButton').disabled = false
    }
  }

  function mediaTitle(mediaId) {
    const item = [...state.transcriptMediaItems, ...state.mediaItems].find((media) => media.id === mediaId)
    return item ? (item.title || item.fileName || mediaId) : mediaId
  }

  function renderTranscriptMediaList() {
    $('transcriptMediaCount').textContent = String(state.transcriptMediaItems.length)
    $('transcriptMediaList').innerHTML = state.transcriptMediaItems.length ? state.transcriptMediaItems.map((item) => `<button class="media-list-item ${item.id === state.selectedMediaId ? 'is-selected' : ''}" data-transcript-media="${esc(item.id)}" type="button"><strong>${esc(item.title || item.fileName)}</strong><span>${esc(item.mediaType || 'other')} · ${esc(formatDuration(item.durationSeconds))}</span></button>`).join('') : '<div class="empty small-empty">No media items available.</div>'
  }

  async function loadTranscriptMedia() {
    try {
      const result = await api('/v1/media?limit=100&offset=0')
      state.transcriptMediaItems = Array.isArray(result.items) ? result.items : []
      renderTranscriptMediaList()
    } catch (error) {
      showError(error instanceof Error ? error.message : 'Unable to load transcript media list')
    }
  }

  function transcriptRowMarkup(row) {
    const mediaId = row.mediaId || state.selectedMediaId
    const seekMediaId = String(mediaId || '')
    const seekStart = Math.max(0, Number(row.startSeconds) || 0)
    const seekEnd = Math.max(seekStart, Number(row.endSeconds) || seekStart)
    const seekAttrs = seekMediaId ? `data-transcript-seek="${esc(seekStart)}" data-transcript-end="${esc(seekEnd)}" data-transcript-media-id="${esc(seekMediaId)}" aria-label="Seek ${esc(mediaTitle(seekMediaId))} to ${esc(formatTimestamp(seekStart))}"` : 'disabled'
    const mediaLabel = row.mediaId && !state.selectedMediaId ? `<span class="segment-media">${esc(mediaTitle(mediaId))}</span>` : ''
    const speaker = row.speaker ? `<button class="speaker-chip" data-speaker-fill="${esc(row.speaker)}" type="button">${esc(row.speaker)}</button>` : '<span class="muted">No speaker</span>'
    return `<article class="segment"><div class="segment-time"><button class="time-button" type="button" ${seekAttrs}>${esc(formatTimestamp(row.startSeconds))}</button><span>→ ${esc(formatTimestamp(row.endSeconds))}</span></div><div class="segment-body"><div class="segment-meta">${speaker}${mediaLabel}</div><p>${esc(row.text || '')}</p></div></article>`
  }

  function renderTranscriptRows(message = '') {
    $('transcriptResults').innerHTML = state.transcriptRows.length ? state.transcriptRows.map(transcriptRowMarkup).join('') : `<div class="empty">${esc(message || 'No transcript segments found.')}</div>`
  }

  function updateTranscriptSelection() {
    const selected = state.selectedMediaId
    $('transcriptIndexButton').disabled = !selected
    $('transcriptExportButton').disabled = !selected
    $('speakerRelabelButton').disabled = !selected
    $('transcriptTitle').textContent = selected ? mediaTitle(selected) : 'Transcript'
    $('transcriptMeta').textContent = selected ? 'Indexed transcript segments for this Library item.' : 'Search all indexed transcripts or select a Library item.'
    renderTranscriptMediaList()
  }

  async function selectTranscriptMedia(mediaId) {
    state.selectedMediaId = String(mediaId || '')
    updateTranscriptSelection()
    if (!state.selectedMediaId) {
      state.transcriptRows = []
      renderTranscriptRows('Select a media item or run a global transcript search.')
      return
    }
    $('transcriptResults').innerHTML = '<div class="empty">Loading transcript…</div>'
    try {
      const result = await api(`/v1/transcripts/${encodeURIComponent(state.selectedMediaId)}?limit=5000`)
      state.transcriptRows = Array.isArray(result.segments) ? result.segments : []
      renderTranscriptRows('No indexed segments. Use Index Transcript if a subtitle transcript exists for this media item.')
      showError('')
    } catch (error) {
      state.transcriptRows = []
      renderTranscriptRows('Transcript is unavailable for this item.')
      showError(error instanceof Error ? error.message : 'Unable to load transcript')
    }
  }

  async function searchTranscript() {
    const query = $('transcriptSearch').value.trim()
    const speaker = $('transcriptSpeaker').value.trim()
    const params = new URLSearchParams({ limit: '500' })
    if (query) params.set('q', query)
    if (speaker) params.set('speaker', speaker)
    if (state.selectedMediaId) params.set('mediaId', state.selectedMediaId)
    $('transcriptResults').innerHTML = '<div class="empty">Searching transcripts…</div>'
    try {
      const result = await api(`/v1/transcripts/search?${params}`)
      state.transcriptRows = Array.isArray(result.results) ? result.results : []
      renderTranscriptRows('No matching transcript segments.')
      $('transcriptMeta').textContent = `${state.transcriptRows.length} result${state.transcriptRows.length === 1 ? '' : 's'}${state.selectedMediaId ? ` in ${mediaTitle(state.selectedMediaId)}` : ' across indexed transcripts'}.`
      showError('')
    } catch (error) {
      state.transcriptRows = []
      renderTranscriptRows('Transcript search failed.')
      showError(error instanceof Error ? error.message : 'Transcript search failed')
    }
  }

  async function indexTranscript() {
    if (!state.selectedMediaId) return
    $('transcriptIndexButton').disabled = true
    try {
      const result = await postJson(`/v1/transcripts/${encodeURIComponent(state.selectedMediaId)}/index`)
      $('transcriptMeta').textContent = `Indexed ${Number(result.segmentCount) || 0} segment${Number(result.segmentCount) === 1 ? '' : 's'}.`
      await selectTranscriptMedia(state.selectedMediaId)
    } catch (error) {
      showError(error instanceof Error ? error.message : 'Transcript indexing failed')
    } finally {
      $('transcriptIndexButton').disabled = !state.selectedMediaId
    }
  }

  async function exportTranscript() {
    if (!state.selectedMediaId) return
    $('transcriptExportButton').disabled = true
    try {
      const format = $('transcriptExportFormat').value
      const result = await postJson(`/v1/transcripts/${encodeURIComponent(state.selectedMediaId)}/export`, { format, basename: mediaTitle(state.selectedMediaId), includeSpeaker: true })
      const exported = result.export || {}
      $('transcriptMeta').textContent = `Exported ${exported.fileName || format} · ${Number(exported.segmentCount) || 0} segments · ${formatBytes(exported.sizeBytes)}`
      showError('')
    } catch (error) {
      showError(error instanceof Error ? error.message : 'Transcript export failed')
    } finally {
      $('transcriptExportButton').disabled = !state.selectedMediaId
    }
  }

  async function relabelSpeaker() {
    if (!state.selectedMediaId) return
    const oldLabel = $('oldSpeaker').value.trim()
    const newLabel = $('newSpeaker').value.trim()
    if (!oldLabel || !newLabel) {
      showError('Old speaker and new speaker are required')
      return
    }
    $('speakerRelabelButton').disabled = true
    try {
      const result = await postJson(`/v1/transcripts/${encodeURIComponent(state.selectedMediaId)}/speakers/relabel`, { oldLabel, newLabel })
      $('oldSpeaker').value = ''
      $('newSpeaker').value = ''
      $('transcriptMeta').textContent = `Relabeled ${Number(result.updated) || 0} segment${Number(result.updated) === 1 ? '' : 's'} from ${oldLabel} to ${newLabel}.`
      await selectTranscriptMedia(state.selectedMediaId)
      showError('')
    } catch (error) {
      showError(error instanceof Error ? error.message : 'Speaker relabel failed')
    } finally {
      $('speakerRelabelButton').disabled = !state.selectedMediaId
    }
  }

  async function refreshCurrent() {
    await refreshCore()
    if (state.view === 'library') await loadLibrary()
    if (state.view === 'transcript') {
      await loadTranscriptMedia()
      if (state.selectedMediaId) await selectTranscriptMedia(state.selectedMediaId)
    }
  }

  function scheduleRefresh() {
    clearTimeout(state.refreshTimer)
    state.refreshTimer = setTimeout(() => refreshCore({ quiet: true }), 180)
  }

  async function runJobAction(id, action) {
    const job=state.jobs.find(item=>item.id===id)
    if(!job||!allowedActions(job).includes(action)||state.pendingJobs.has(id)||state.batchPending)return
    const authGeneration = state.authGeneration
    state.pendingJobs.add(id);renderDownloads()
    try {
      const requestGeneration = state.refreshGeneration
      const result=await api(`/v1/jobs/${encodeURIComponent(id)}/${action}`, { method:'POST' })
      if(authGeneration!==state.authGeneration)return
      acknowledgeJobAction(id,result,requestGeneration)
      await refreshCore({quiet:true})
    } catch(error) {
      if(authGeneration===state.authGeneration)showError(error instanceof Error?error.message:'操作失败')
    } finally {
      if(authGeneration===state.authGeneration){state.pendingJobs.delete(id);renderDownloads()}
    }
  }

  async function batchJobAction(action,predicate) {
    if(state.batchPending)return
    const jobs=state.jobs.filter(job=>predicate(job)&&!state.pendingJobs.has(job.id))
    if(!jobs.length)return
    const authGeneration = state.authGeneration
    state.batchPending=true;renderDownloads();let message=''
    try {
      for(const job of jobs){
        // Never send subsequent batch requests under changed credentials.
        if(authGeneration!==state.authGeneration)return
        try{
          const requestGeneration = state.refreshGeneration
          const result=await api(`/v1/jobs/${encodeURIComponent(job.id)}/${action}`,{method:'POST'})
          if(authGeneration!==state.authGeneration)return
          acknowledgeJobAction(job.id,result,requestGeneration)
        }catch(error){message=error instanceof Error?error.message:'批量操作失败';break}
      }
      if(authGeneration!==state.authGeneration)return
      await refreshCore({quiet:true})
      if(message&&authGeneration===state.authGeneration)showError(message)
    } finally {
      if(authGeneration===state.authGeneration){state.batchPending=false;renderDownloads()}
    }
  }

  function switchView(view) {
    const allowed = new Set(['dashboard', 'downloads', 'library', 'transcript'])
    state.view = allowed.has(view) ? view : 'dashboard'
    const titles = { dashboard: '快速下载', downloads: '下载队列', library: '媒体库', transcript: '字幕与转写' }
    for (const name of allowed) $(`${name}View`).classList.toggle('is-hidden', state.view !== name)
    $('viewTitle').textContent = titles[state.view]
    document.querySelectorAll('[data-view]').forEach((button) => button.classList.toggle('is-active', button.dataset.view === state.view))
    if (state.view === 'library') loadLibrary()
    if (state.view === 'transcript') {
      loadTranscriptMedia().then(() => {
        updateTranscriptSelection()
        if (state.selectedMediaId) selectTranscriptMedia(state.selectedMediaId)
      })
    }
  }

  async function connectEvents() {
    if (state.eventController) state.eventController.abort()
    const controller = new AbortController()
    state.eventController = controller
    try {
      const response = await fetch('/v1/events', { headers: requestHeaders(), cache: 'no-store', signal: controller.signal })
      if (controller.signal.aborted || state.eventController !== controller) return
      if (response.status === 401) { showCredentials(true); return }
      if (!response.ok || !response.body) throw new Error(`Events unavailable (${response.status})`)
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      while (!controller.signal.aborted) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const frames = buffer.split('\n\n')
        buffer = frames.pop() || ''
        if (frames.some((frame) => frame.split('\n').some((line) => line.startsWith('data:')))) scheduleRefresh()
      }
    } catch {
      if (!controller.signal.aborted) setTimeout(connectEvents, 2500)
      return
    }
    if (!controller.signal.aborted) setTimeout(connectEvents, 500)
  }

  document.addEventListener('click', (event) => {
    const view = event.target.closest('[data-view]')
    if (view) switchView(view.dataset.view)
    const jump = event.target.closest('[data-view-jump]')
    if (jump) switchView(jump.dataset.viewJump)
    const action = event.target.closest('[data-action]')
    if (action && !action.disabled) runJobAction(action.dataset.id, action.dataset.action)
    const detail=event.target.closest('[data-job-detail]')
    if(detail)selectDownload(detail.dataset.jobDetail)
    const sort = event.target.closest('[data-sort]')
    if (sort) {
      const key = sort.dataset.sort
      state.sortDirection = state.sortKey === key && state.sortDirection === 'asc' ? 'desc' : 'asc'
      state.sortKey = key
      renderDownloads()
    }
    const mediaTranscript = event.target.closest('[data-media-transcript]')
    if (mediaTranscript) {
      state.selectedMediaId = mediaTranscript.dataset.mediaTranscript
      switchView('transcript')
    }
    const transcriptMedia = event.target.closest('[data-transcript-media]')
    if (transcriptMedia) selectTranscriptMedia(transcriptMedia.dataset.transcriptMedia)
    const speakerFill = event.target.closest('[data-speaker-fill]')
    if (speakerFill) {
      $('oldSpeaker').value = speakerFill.dataset.speakerFill
      $('newSpeaker').focus()
    }
  })

  $('refreshButton').addEventListener('click', refreshCurrent)
  $('retryButton').addEventListener('click', refreshCurrent)
  $('credentialsButton').addEventListener('click', () => showCredentials())
  $('tokenInput').addEventListener('input', () => {
    // An auto-opened prompt also becomes the user's editor when they type.
    // The draft is never an active credential until explicit submission.
    if (!$('credentialsPanel').classList.contains('is-hidden')) state.credentialsKeepOpen = true
  })
  function freezeCredentialContext(message = '正在切换连接…') {
    credentialSwitching = true
    ++state.authGeneration
    ++state.refreshGeneration
    // Mask every outgoing module (including a dynamically inserted dialog)
    // before changing the document. No private cached UI remains interactive.
    document.documentElement.classList.remove('credential-cache-suspended')
    document.body.classList.add('credential-context-switching')
    for (const child of document.body.children) child.inert = true
    let overlay = $('credentialSwitchStatus')
    if (!overlay) {
      overlay = document.createElement('section')
      overlay.id = 'credentialSwitchStatus'
      const text = document.createElement('p')
      text.id = 'credentialSwitchMessage'
      text.setAttribute('role','status')
      overlay.append(text)
      const retry = document.createElement('button')
      retry.type='button';retry.className='button secondary';retry.textContent='重新连接'
      retry.addEventListener('click',()=>location.reload())
      overlay.append(retry)
      document.body.append(overlay)
    }
    overlay.inert=false
    $('credentialSwitchMessage').textContent=message
    state.eventController?.abort()
    credentialLifetime.abort()
    // These controls may have queued progress writes on pause/unload; the
    // shared API gate is already closed, so none can use another credential.
    for (const media of document.querySelectorAll('audio,video')) {
      try { media.pause();media.removeAttribute('src');for(const source of media.querySelectorAll('source'))source.removeAttribute('src');media.load() } catch {}
    }
  }

  function changeCredentialContext(token) {
    if (credentialSwitching) return
    if (token === state.token) {
      // Same credential reconnect: no navigation, keep the user's form state.
      showCredentials(false)
      refreshCurrent()
      connectEvents()
      return
    }
    try { sessionStorage.setItem(PENDING_TOKEN_KEY, token) }
    catch { showError('无法保存新的连接凭证；仍保留当前连接。');return }
    freezeCredentialContext()
    location.reload()
  }

  $('credentialsForm').addEventListener('submit', (event) => {
    event.preventDefault()
    changeCredentialContext($('tokenInput').value.trim())
  })
  $('clearTokenButton').addEventListener('click', () => {
    $('tokenInput').value = ''
    changeCredentialContext('')
  })

  // Back/forward cache may restore a previous document in the same tab.
  // Hide its contents while cached; only the matching context may reappear.
  window.addEventListener('pagehide', event => {
    if (event.persisted) document.documentElement.classList.add('credential-cache-suspended')
  })
  window.addEventListener('pageshow', event => {
    if (!event.persisted) return
    if (!credentialContextMatches() || credentialSwitching) {
      freezeCredentialContext()
      location.reload()
    } else {
      document.documentElement.classList.remove('credential-cache-suspended')
    }
  })

  $('pauseAllButton').addEventListener('click', () => batchJobAction('pause',job=>pauseable.has(job.state)))
  $('resumeAllButton').addEventListener('click', () => batchJobAction('resume',job=>resumable.has(job.state)))
  $('retryFailedButton').addEventListener('click', () => batchJobAction('retry',job=>retryable.has(job.state)))

  $('downloadFilterSearch').addEventListener('input',renderDownloads)
  $('downloadFilterStatus').addEventListener('change',renderDownloads)
  $('downloadDetailClose').addEventListener('click',closeDownloadDetail)
  $('downloadCopyFilename').addEventListener('click',()=>copyDownloadField('fileName'))
  $('downloadCopyId').addEventListener('click',()=>copyDownloadField('id'))
  $('downloadDetailsPanel').addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();closeDownloadDetail()}})

  $('libraryFilterForm').addEventListener('submit', (event) => {
    event.preventDefault()
    state.mediaQuery = $('librarySearch').value.trim()
    state.mediaType = $('libraryType').value
    loadLibrary({ preserveOffset: false })
  })
  $('libraryResetButton').addEventListener('click', () => {
    $('librarySearch').value = ''
    $('libraryType').value = ''
    state.mediaQuery = ''
    state.mediaType = ''
    loadLibrary({ preserveOffset: false })
  })
  $('librarySyncButton').addEventListener('click', syncLibrary)
  $('libraryPrevButton').addEventListener('click', () => { state.mediaOffset = Math.max(0, state.mediaOffset - state.mediaLimit); loadLibrary() })
  $('libraryNextButton').addEventListener('click', () => { state.mediaOffset += state.mediaLimit; loadLibrary() })

  $('transcriptSearchForm').addEventListener('submit', (event) => { event.preventDefault(); searchTranscript() })
  $('transcriptClearButton').addEventListener('click', () => {
    $('transcriptSearch').value = ''
    $('transcriptSpeaker').value = ''
    if (state.selectedMediaId) selectTranscriptMedia(state.selectedMediaId)
    else { state.transcriptRows = []; $('transcriptMeta').textContent = 'Search all indexed transcripts or select a Library item.'; renderTranscriptRows('Select a media item or run a global transcript search.') }
  })
  $('transcriptIndexButton').addEventListener('click', indexTranscript)
  $('transcriptExportButton').addEventListener('click', exportTranscript)
  $('speakerRelabelForm').addEventListener('submit', (event) => { event.preventDefault(); relabelSpeaker() })

  switchView('dashboard')
  if (credentialContext.failed) { freezeCredentialContext('无法恢复连接，请重新连接。');return }
  refreshCore()
  connectEvents()
  setInterval(() => refreshCore({ quiet: true }), 15000)
})()
