(() => {
  'use strict'

  const $ = (id) => document.getElementById(id)
  const esc = (value) => String(value ?? '').replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]))
  const state = {
    providers: [],
    providerTests: {},
    prompts: [],
    queue: { active: [], waiting: [], activeCount: 0, waitingCount: 0 },
    history: [],
    media: [],
    subscriptions: [],
    selectedSubscriptionId: '',
    selectedSubscriptionDetail: null,
    subscriptionItems: [],
    subscriptionSelectionGeneration: 0,
    subscriptionListGeneration: 0,
    subscriptionItemsGeneration: 0,
    subscriptionMode: 'empty',
    subscriptionItemsOwner: '',
    subscriptionItemsLoading: false,
    subscriptionWrite: null,
    subscriptionCoreDirty: false,
    subscriptionRulesDirty: false,
  }
  const subscriptionTransitions = {
    waiting: ['approved', 'skipped'],
    approved: ['queued', 'skipped', 'waiting'],
    queued: ['downloading', 'completed', 'failed', 'approved', 'waiting', 'skipped'],
    downloading: ['completed', 'failed', 'approved', 'waiting'],
    completed: [],
    failed: ['approved', 'waiting', 'skipped'],
    skipped: ['approved', 'waiting'],
  }

  function authHeaders(extra = {}) {
    const headers = { Accept: 'application/json', ...extra }
    const token = sessionStorage.getItem('galaxy.headless.token') || ''
    if (token) headers.Authorization = `Bearer ${token}`
    return headers
  }

  async function api(path, options = {}, current = () => true) {
    const response = await fetch(path, { ...options, headers: authHeaders(options.headers || {}), cache: 'no-store' })
    if (response.status === 401) {
      if (current()) $('credentialsPanel')?.classList.remove('is-hidden')
      throw new Error('Headless API requires a valid Bearer token')
    }
    const payload = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(payload.error || `Request failed (${response.status})`)
    return payload
  }

  function postJson(path, payload = {}) {
    return api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
  }

  function showError(message) {
    const notice = $('errorNotice')
    if (!notice) return
    $('errorText').textContent = message || ''
    notice.classList.toggle('is-hidden', !message)
  }

  function formatDate(value) {
    if (value === null || value === undefined || value === '') return '—'
    const numeric = Number(value)
    const date = Number.isFinite(numeric) && String(value).trim() !== '' ? new Date(numeric * 1000) : new Date(value)
    return Number.isNaN(date.getTime()) ? '—' : new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle:'h23' }).format(date)
  }

  function listTerms(value) {
    return String(value || '').split(',').map((item) => item.trim()).filter(Boolean).slice(0, 30)
  }

  function hideCoreViews() {
    for (const id of ['dashboardView', 'downloadsView', 'libraryView', 'transcriptView']) $(id)?.classList.add('is-hidden')
  }

  function closeOpsViews() {
    $('aiView')?.classList.add('is-hidden')
    $('subscriptionsView')?.classList.add('is-hidden')
    document.querySelectorAll('[data-ops-view]').forEach((button) => button.classList.remove('is-active'))
  }

  function showOpsView(name) {
    hideCoreViews()
    closeOpsViews()
    document.querySelectorAll('[data-view]').forEach((button) => button.classList.remove('is-active'))
    const view = name === 'subscriptions' ? 'subscriptions' : 'ai'
    $(`${view}View`).classList.remove('is-hidden')
    document.querySelector(`[data-ops-view="${view}"]`)?.classList.add('is-active')
    $('viewTitle').textContent = view === 'ai' ? 'AI 工具' : '订阅监控'
    if (view === 'ai') loadAI()
    else loadSubscriptions({ refreshSelected: true })
  }

  function providerLabel(provider) {
    const status = provider.enabled ? (provider.hasApiKey || provider.allowLocal ? '就绪' : '缺少凭证') : '未启用'
    return `${provider.name || provider.id} · ${status}`
  }

  function renderAISelectors() {
    $('aiTaskProvider').innerHTML = state.providers.length ? state.providers.map((provider) => `<option value="${esc(provider.id)}">${esc(providerLabel(provider))}</option>`).join('') : '<option value="">暂无模型服务</option>'
    $('aiTaskPrompt').innerHTML = '<option value="">自定义指令</option>' + state.prompts.map((prompt) => `<option value="${esc(prompt.id)}">${esc(prompt.title || prompt.id)}</option>`).join('')
    $('aiTaskMedia').innerHTML = '<option value="">文本任务</option>' + state.media.map((item) => `<option value="${esc(item.id)}">${esc(item.title || item.fileName || item.id)}</option>`).join('')
  }

  function providerTestStatus(providerId) {
    const result = state.providerTests[providerId]
    if (!result) return ''
    if (result.state === 'testing') return '<span class="ops-status">测试中…</span>'
    const success = result.state === 'success'
    const label = success ? `已连接 · ${result.code || 'OK'}` : (result.code || '失败')
    return `<span class="ops-status ${success ? 'ok' : 'bad'}" title="${esc(result.detail || '')}">${esc(label)}</span>`
  }

  function renderAIProviders() {
    $('aiProviderCount').textContent = String(state.providers.length)
    const ready = state.providers.filter((provider) => provider.enabled && (provider.hasApiKey || provider.allowLocal)).length
    $('aiProviderReady').textContent = `${ready} 个就绪`
    $('aiProviderList').innerHTML = state.providers.length ? state.providers.map((provider) => {
      const test = state.providerTests[provider.id]
      const testing = test?.state === 'testing'
      return `<article class="ops-row"><div class="ops-row-main"><strong>${esc(provider.name || provider.id)}</strong><span>${esc(provider.id)} · ${esc(provider.protocol || '')} · ${esc(provider.model || '未设置模型')}</span><span>${esc(provider.baseUrl || '未设置接口')}</span></div><div class="ops-row-meta"><span class="ops-status ${provider.enabled ? 'ok' : 'muted-status'}">${provider.enabled ? '已启用' : '已停用'}</span><span class="ops-status ${provider.hasApiKey || provider.allowLocal ? 'ok' : 'warn'}">${provider.hasApiKey ? '凭证就绪' : provider.allowLocal ? '本机' : '缺少凭证'}</span>${providerTestStatus(provider.id)}</div><div class="ops-row-actions"><button class="action" data-ai-provider-test="${esc(provider.id)}" type="button"${testing ? ' disabled' : ''}>${testing ? '测试中…' : '测试'}</button><button class="action" data-ai-provider-edit="${esc(provider.id)}" type="button">编辑</button>${provider.custom ? `<button class="action danger-text" data-ai-provider-delete="${esc(provider.id)}" type="button">删除</button>` : `<button class="action" data-ai-provider-reset="${esc(provider.id)}" type="button">重置</button>`}</div></article>`
    }).join('') : '<div class="empty">暂无模型服务。</div>'
  }

  function renderAIPrompts() {
    $('aiPromptCount').textContent = String(state.prompts.length)
    $('aiPromptList').innerHTML = state.prompts.length ? state.prompts.map((prompt) => `<article class="ops-row"><div class="ops-row-main"><strong>${esc(prompt.title || prompt.id)}</strong><span>${esc(prompt.id)} · ${prompt.builtin ? '内置' : '自定义'}</span><span class="line-clamp">${esc(prompt.instructions || '')}</span></div><div class="ops-row-actions"><button class="action" data-ai-prompt-edit="${esc(prompt.id)}" type="button">编辑</button><button class="action" data-ai-prompt-duplicate="${esc(prompt.id)}" type="button">复制</button><button class="action ${prompt.builtin ? '' : 'danger-text'}" data-ai-prompt-delete="${esc(prompt.id)}" type="button">${prompt.builtin ? '重置' : '删除'}</button></div></article>`).join('') : '<div class="empty">暂无提示词。</div>'
  }

  const aiStateLabels = {queued:'等待中',running:'进行中',cancelling:'正在取消',succeeded:'成功',failed:'失败',cancelled:'已取消'}
  function aiTaskRow(task, waiting = false) {
    const canCancel = ['queued', 'running', 'cancelling'].includes(String(task.state || ''))
    return `<article class="ops-row compact"><div class="ops-row-main"><strong>${esc(task.label || task.id)}</strong><span>${esc(task.providerId || '')}${task.promptId ? ` · ${esc(task.promptId)}` : ''}${waiting && task.position ? ` · 第 ${esc(task.position)} 位` : ''}</span></div><div class="ops-row-meta"><span class="ops-status">${esc(aiStateLabels[task.state] || '未知状态')}</span></div><div class="ops-row-actions">${canCancel ? `<button class="action danger-text" data-ai-task-cancel="${esc(task.id)}" type="button">取消</button>` : ''}</div></article>`
  }

  function renderAIQueue() {
    const active = Array.isArray(state.queue.active) ? state.queue.active : []
    const waiting = Array.isArray(state.queue.waiting) ? state.queue.waiting : []
    $('aiActiveCount').textContent = String(Number(state.queue.activeCount) || active.length)
    $('aiWaitingCount').textContent = String(Number(state.queue.waitingCount) || waiting.length)
    $('aiQueueMeta').textContent = `${active.length} 进行中 · ${waiting.length} 等待中`
    $('aiQueueList').innerHTML = [...active.map((task) => aiTaskRow(task)), ...waiting.map((task) => aiTaskRow(task, true))].join('') || '<div class="empty">暂无 AI 任务。</div>'
  }

  function renderAIHistory() {
    $('aiHistoryCount').textContent = String(state.history.length)
    $('aiHistoryMeta').textContent = `最近 ${state.history.length} 次运行`
    $('aiHistoryList').innerHTML = state.history.length ? state.history.map((run) => `<article class="ops-row"><div class="ops-row-main"><strong>${esc(run.promptId || run.model || run.providerId || 'AI 运行')}</strong><span>${esc(run.providerId || '')} · ${esc(aiStateLabels[run.status] || '未知状态')} · ${esc(formatDate(run.createdAt))}</span><span class="line-clamp">${esc(run.resultPreview || run.errorDetail || '')}</span></div><div class="ops-row-meta"><span class="ops-status ${run.status === 'succeeded' ? 'ok' : run.status === 'failed' ? 'bad' : ''}">${esc(aiStateLabels[run.status] || '未知状态')}</span><span class="numeric">${Number(run.durationMs) ? `${Math.round(Number(run.durationMs))} ms` : '—'}</span></div><div class="ops-row-actions"><button class="action" data-ai-history-detail="${esc(run.id)}" type="button">详情</button><button class="action danger-text" data-ai-history-delete="${esc(run.id)}" type="button">删除</button></div></article>`).join('') : '<div class="empty">暂无 AI 历史。</div>'
  }

  async function loadAI() {
    try {
      const status = $('aiHistoryStatus').value
      const historyQuery = status ? `?status=${encodeURIComponent(status)}&limit=100` : '?limit=100'
      const [providers, prompts, queue, history, media] = await Promise.all([
        api('/v1/ai/providers'),
        api('/v1/ai/prompts'),
        api('/v1/ai/queue'),
        api(`/v1/ai/history${historyQuery}`),
        api('/v1/media?limit=100&offset=0'),
      ])
      state.providers = Array.isArray(providers.providers) ? providers.providers : []
      const currentProviderIds = new Set(state.providers.map((provider) => provider.id))
      for (const providerId of Object.keys(state.providerTests)) {
        if (!currentProviderIds.has(providerId)) delete state.providerTests[providerId]
      }
      state.prompts = Array.isArray(prompts.prompts) ? prompts.prompts : []
      state.queue = queue
      state.history = Array.isArray(history.runs) ? history.runs : []
      state.media = Array.isArray(media.items) ? media.items : []
      renderAISelectors()
      renderAIProviders()
      renderAIPrompts()
      renderAIQueue()
      renderAIHistory()
      showError('')
    } catch (error) {
      showError(error instanceof Error ? error.message : 'Unable to load AI workspace')
    }
  }

  function editProvider(providerId = '') {
    const provider = state.providers.find((item) => item.id === providerId)
    $('aiProviderForm').classList.remove('is-hidden')
    $('aiProviderOriginalId').value = provider?.id || ''
    $('aiProviderId').value = provider?.id || ''
    $('aiProviderId').disabled = Boolean(provider)
    $('aiProviderName').value = provider?.name || ''
    $('aiProviderProtocol').value = provider?.protocol || 'openai'
    $('aiProviderModel').value = provider?.model || ''
    $('aiProviderBaseUrl').value = provider?.baseUrl || ''
    $('aiProviderCredential').value = provider?.credentialReference || ''
    $('aiProviderTimeout').value = String(provider?.timeoutSeconds || 180)
    $('aiProviderEnabled').checked = provider ? Boolean(provider.enabled) : true
    $('aiProviderAllowLocal').checked = Boolean(provider?.allowLocal)
    $('aiProviderName').focus()
  }

  function closeProviderEditor() {
    $('aiProviderForm').classList.add('is-hidden')
    $('aiProviderId').disabled = false
  }

  async function saveProvider() {
    const payload = {
      id: $('aiProviderOriginalId').value || $('aiProviderId').value.trim(),
      name: $('aiProviderName').value.trim(),
      protocol: $('aiProviderProtocol').value,
      baseUrl: $('aiProviderBaseUrl').value.trim(),
      model: $('aiProviderModel').value.trim(),
      enabled: $('aiProviderEnabled').checked,
      allowLocal: $('aiProviderAllowLocal').checked,
      timeoutSeconds: Number($('aiProviderTimeout').value) || 180,
      credentialReference: $('aiProviderCredential').value.trim(),
    }
    await postJson('/v1/ai/providers', payload)
    closeProviderEditor()
    await loadAI()
  }

  async function testProvider(providerId) {
    const clean = String(providerId || '')
    if (!clean) return
    state.providerTests[clean] = { state: 'testing', code: '', detail: 'Testing connection…' }
    renderAIProviders()
    try {
      const result = await postJson(`/v1/ai/providers/${encodeURIComponent(clean)}/test`)
      const test = result?.test && typeof result.test === 'object' ? result.test : {}
      state.providerTests[clean] = {
        state: test.success ? 'success' : 'failed',
        code: String(test.code || (test.success ? 'OK' : 'PROVIDER_ERROR')),
        detail: String(test.detail || ''),
      }
    } catch (error) {
      state.providerTests[clean] = {
        state: 'failed',
        code: 'REQUEST_FAILED',
        detail: error instanceof Error ? error.message : 'Provider test request failed',
      }
    }
    renderAIProviders()
  }

  function editPrompt(promptId = '') {
    const prompt = state.prompts.find((item) => item.id === promptId)
    $('aiPromptForm').classList.remove('is-hidden')
    $('aiPromptId').value = prompt?.id || ''
    $('aiPromptId').disabled = Boolean(prompt)
    $('aiPromptTitle').value = prompt?.title || ''
    $('aiPromptIcon').value = prompt?.icon || 'sparkles'
    $('aiPromptInstructions').value = prompt?.instructions || ''
    $('aiPromptTitle').focus()
  }

  function closePromptEditor() {
    $('aiPromptForm').classList.add('is-hidden')
    $('aiPromptId').disabled = false
  }

  async function savePrompt() {
    await postJson('/v1/ai/prompts', {
      id: $('aiPromptId').value.trim(),
      title: $('aiPromptTitle').value.trim(),
      icon: $('aiPromptIcon').value.trim() || 'sparkles',
      instructions: $('aiPromptInstructions').value.trim(),
    })
    closePromptEditor()
    await loadAI()
  }

  async function submitAITask() {
    const providerId = $('aiTaskProvider').value
    const promptId = $('aiTaskPrompt').value
    const mediaId = $('aiTaskMedia').value
    const instructions = $('aiTaskInstructions').value.trim()
    const base = {
      providerId,
      promptId,
      instructions,
      extraInstruction: $('aiTaskExtra').value.trim(),
      label: $('aiTaskLabel').value.trim(),
    }
    if (!providerId) throw new Error('Select an AI provider')
    if (!promptId && !instructions) throw new Error('Select a Prompt or provide raw instructions')
    if (mediaId) await postJson('/v1/ai/tasks/transcript', { ...base, mediaId })
    else {
      const content = $('aiTaskContent').value.trim()
      if (!content) throw new Error('Content is required for a text AI task')
      await postJson('/v1/ai/tasks/text', { ...base, content })
    }
    $('aiTaskContent').value = ''
    $('aiTaskExtra').value = ''
    $('aiTaskLabel').value = ''
    await loadAI()
  }

  async function showHistoryDetail(runId) {
    const result = await api(`/v1/ai/history/${encodeURIComponent(runId)}`)
    const run = result.run || {}
    const detail = $('aiHistoryDetail')
    detail.classList.remove('is-hidden')
    detail.innerHTML = `<div class="history-detail-header"><div><strong>${esc(run.promptId || run.model || run.providerId || 'AI 运行')}</strong><span>${esc(aiStateLabels[run.status] || '未知状态')} · ${esc(formatDate(run.createdAt))}</span></div><button class="action" id="aiHistoryCloseDetail" type="button">关闭</button></div><dl><div><dt>模型服务</dt><dd>${esc(run.providerId || '—')}</dd></div><div><dt>模型</dt><dd>${esc(run.model || '—')}</dd></div><div><dt>输入</dt><dd>${esc(run.inputChars ?? 0)} 字符</dd></div><div><dt>输出</dt><dd>${esc(run.outputChars ?? 0)} 字符</dd></div><div><dt>耗时</dt><dd>${esc(run.durationMs ?? 0)} ms</dd></div></dl><pre>${esc(run.resultText || run.errorDetail || '暂无结果文本')}</pre>`
    $('aiHistoryCloseDetail').addEventListener('click', () => detail.classList.add('is-hidden'), { once: true })
  }

  const subscriptionStateLabels = { waiting:'等待中', approved:'已批准', queued:'已排队', downloading:'下载中', completed:'已完成', failed:'失败', skipped:'已跳过' }
  const subscriptionActionLabels = { waiting:'恢复等待', approved:'批准', queued:'加入队列', downloading:'下载中', completed:'已完成', failed:'失败', skipped:'跳过' }

  function subscriptionIntervalLabel(value) {
    const minutes = Number(value)
    if (!Number.isFinite(minutes) || minutes <= 0) return '—'
    if (minutes % 1440 === 0) return `${minutes / 1440} 天`
    if (minutes % 60 === 0) return `${minutes / 60} 小时`
    return `${minutes} 分钟`
  }

  function renderSubscriptionSummary() {
    $('subsTotal').textContent = String(state.subscriptions.length)
    $('subsEnabled').textContent = String(state.subscriptions.filter((item) => item.enabled).length)
    $('subsAuto').textContent = String(state.subscriptions.filter((item) => item.autoDownload).length)
    $('subsErrors').textContent = String(state.subscriptions.filter((item) => item.lastError).length)
  }

  function subscriptionButton(id) {
    return Array.from($('subsList').querySelectorAll('[data-subscription-select]')).find(button => button.dataset.subscriptionSelect === id)
  }

  function renderSubscriptions() {
    const focusedId = document.activeElement?.closest('#subsList [data-subscription-select]')?.dataset.subscriptionSelect
    renderSubscriptionSummary()
    $('subsList').innerHTML = state.subscriptions.length ? state.subscriptions.map((item) => `<button class="subscription-list-item ${item.id === state.selectedSubscriptionId ? 'is-selected' : ''}" aria-pressed="${item.id === state.selectedSubscriptionId}" data-subscription-select="${esc(item.id)}" type="button"><strong>${esc(item.title || item.sourceUrl || item.id)}</strong><span>${esc(item.sourceUrl || '')}</span><span>${item.enabled ? '已启用' : '已停用'} · ${subscriptionIntervalLabel(item.intervalMinutes)} · 已发现 ${esc(item.seenCount ?? 0)} 项</span>${item.lastError ? `<em>${esc(item.lastError)}</em>` : ''}</button>`).join('') : '<div class="empty">暂无订阅。</div>'
    if (focusedId) (subscriptionButton(focusedId) || $('subsNewButton')).focus({ preventScroll: true })
  }

  function selectionIs(id, generation) {
    return state.selectedSubscriptionId === id && state.subscriptionSelectionGeneration === generation
  }

  function editorReady(id = state.selectedSubscriptionId) {
    return !!id && state.subscriptionMode === 'ready' && id === state.selectedSubscriptionId &&
      $('subsId').value === id && state.selectedSubscriptionDetail?.subscription?.id === id
  }

  function updateSubscriptionControls() {
    const ready = editorReady()
    const draft = state.subscriptionMode === 'draft' && !state.selectedSubscriptionId && !$('subsId').value
    const writing = Boolean(state.subscriptionWrite)
    const writingHere = writing && state.subscriptionWrite.generation === state.subscriptionSelectionGeneration
    for (const control of $('subsForm').querySelectorAll('input:not([type=hidden]),select,textarea')) control.disabled = writingHere || (!ready && !draft)
    for (const control of $('subsRulesForm').querySelectorAll('input,select,textarea')) control.disabled = writingHere || !ready
    $('subsForm').querySelector('button[type=submit]').disabled = writing || (!ready && !draft)
    $('subsRulesForm').querySelector('button[type=submit]').disabled = writing || !ready
    $('subsDeleteButton').disabled = writing || !ready
    $('subsReconcileButton').disabled = writing || !ready
    $('subsItemState').disabled = !ready || writingHere
    $('subsEditor').setAttribute('aria-busy', String(writingHere || state.subscriptionMode === 'loading'))
    $('subsItems').setAttribute('aria-busy', String(state.subscriptionItemsLoading))
    for (const button of $('subsItems').querySelectorAll('[data-sub-item-state]')) {
      button.disabled = writing || !ready || state.subscriptionItemsLoading || state.subscriptionItemsOwner !== state.selectedSubscriptionId
    }
  }

  function clearSubscriptionItems(message = '尚未加载项目。') {
    ++state.subscriptionItemsGeneration
    state.subscriptionItems = []
    state.subscriptionItemsOwner = ''
    state.subscriptionItemsLoading = false
    $('subsItems').textContent = message
    $('subsItemTotal').textContent = '0'
    $('subsCountsMeta').textContent = '尚未加载项目统计。'
  }

  function setSubscriptionNotice(text) {
    $('subsEditor').classList.add('is-hidden')
    $('subsEmpty').classList.remove('is-hidden')
    $('subsEmpty').setAttribute('role', 'status')
    $('subsEmpty').textContent = text
    $('subsId').value = ''
    $('subsTitle').value = ''
    $('subsSourceUrl').value = ''
  }

  function resetSubscriptionSelection(id, mode, notice) {
    const generation = ++state.subscriptionSelectionGeneration
    state.selectedSubscriptionId = id
    state.subscriptionMode = mode
    state.selectedSubscriptionDetail = null
    state.subscriptionCoreDirty = false
    state.subscriptionRulesDirty = false
    setSubscriptionNotice(notice)
    clearSubscriptionItems()
    renderSubscriptions()
    updateSubscriptionControls()
    return generation
  }

  async function loadSubscriptions({ refreshSelected = false } = {}) {
    const request = ++state.subscriptionListGeneration
    const selection = state.subscriptionSelectionGeneration
    const current = () => request === state.subscriptionListGeneration
    try {
      const result = await api('/v1/subscriptions', {}, () => current() && selection === state.subscriptionSelectionGeneration)
      if (!current()) return
      if (!Array.isArray(result.subscriptions) || result.subscriptions.some(item => typeof item?.id !== 'string' || !item.id) || new Set(result.subscriptions.map(item => item.id)).size !== result.subscriptions.length) throw new Error('订阅列表响应无效，请重试。')
      // Do not replace a newer selection with an older list that does not
      // even contain it (for example, a newly created subscription).
      if (selection !== state.subscriptionSelectionGeneration && state.selectedSubscriptionId &&
          !result.subscriptions.some(item => item.id === state.selectedSubscriptionId)) return
      state.subscriptions = result.subscriptions
      if (selection === state.subscriptionSelectionGeneration && state.selectedSubscriptionId &&
          !state.subscriptions.some(item => item.id === state.selectedSubscriptionId)) {
        closeSubscriptionEditor('此订阅已不存在，请重新选择。')
      } else {
        renderSubscriptions()
      }
      if (refreshSelected && selection === state.subscriptionSelectionGeneration && editorReady() && !state.subscriptionWrite) {
        // Refresh a clean detail only. A user may be editing either form.
        if (!state.subscriptionCoreDirty && !state.subscriptionRulesDirty) await selectSubscription(state.selectedSubscriptionId)
        else await refreshSubscriptionStatus(state.selectedSubscriptionId, selection)
        return // detail/status refresh owns its own error state
      }
      if (current() && selection === state.subscriptionSelectionGeneration) showError('')
    } catch (error) {
      if (current() && selection === state.subscriptionSelectionGeneration) showError(error instanceof Error ? error.message : '无法加载订阅列表。')
    }
  }

  function openSubscriptionEditor(subscription = null) {
    $('subsEmpty').classList.add('is-hidden')
    $('subsEditor').classList.remove('is-hidden')
    $('subsOperational').classList.toggle('is-hidden', !subscription)
    $('subsDeleteButton').classList.toggle('is-hidden', !subscription)
    $('subsId').value = subscription?.id || ''
    $('subsSourceUrl').value = subscription?.sourceUrl || ''
    $('subsTitle').value = subscription?.title || ''
    $('subsBrowser').value = subscription?.browser || 'none'
    $('subsInterval').value = String(subscription?.intervalMinutes || 60)
    $('subsVideoQuality').value = subscription?.videoQuality || 'best'
    $('subsAudioQuality').value = subscription?.audioQuality || 'best'
    $('subsEnabledField').checked = subscription ? Boolean(subscription.enabled) : true
    $('subsAutoField').checked = Boolean(subscription?.autoDownload)
    $('subsIncludeAudio').checked = subscription ? Boolean(subscription.includeAudio) : true
    state.subscriptionCoreDirty = false
  }

  function newSubscription() {
    resetSubscriptionSelection('', 'draft', '新建订阅')
    openSubscriptionEditor(null)
    fillRules()
    updateSubscriptionControls()
    $('subsSourceUrl').focus()
  }

  function closeSubscriptionEditor(notice = '选择一个订阅，或创建新订阅。') {
    const previous = state.selectedSubscriptionId
    const wasFocused = $('subsEditor').contains(document.activeElement)
    resetSubscriptionSelection('', 'empty', notice)
    if (wasFocused) (subscriptionButton(previous) || $('subsNewButton')).focus({ preventScroll: true })
  }

  function fillRules(rules = {}) {
    $('subsIncludeKeywords').value = Array.isArray(rules.includeKeywords) ? rules.includeKeywords.join(', ') : ''
    $('subsExcludeKeywords').value = Array.isArray(rules.excludeKeywords) ? rules.excludeKeywords.join(', ') : ''
    $('subsLatestN').value = String(Number(rules.latestN) || 0)
    $('subsTags').value = Array.isArray(rules.tags) ? rules.tags.join(', ') : ''
    $('subsProfile').value = rules.profile || ''
    $('subsFilename').value = rules.filename || ''
    $('subsManualReview').checked = Boolean(rules.manualReview)
    $('subsRulesAuto').checked = Boolean(rules.autoDownload)
    state.subscriptionRulesDirty = false
  }

  function renderSubscriptionCounts(counts = {}, note = '') {
    const entries = Object.entries(counts).filter(([, value]) => Number.isFinite(Number(value)))
    const total = entries.reduce((sum, [, value]) => sum + Number(value || 0), 0)
    $('subsItemTotal').textContent = String(total)
    const summary = entries.length ? entries.map(([key, value]) => `${subscriptionStateLabels[key] || '其他状态'}：${value}`).join(' · ') : '暂无项目统计。'
    $('subsCountsMeta').textContent = note ? `${note} · ${summary}` : summary
  }

  function itemActionButtons(item) {
    const next = subscriptionTransitions[item.state] || []
    return next.slice(0, 6).map((target) => `<button class="mini-action" data-sub-item-owner="${esc(item.subscriptionId)}" data-sub-item-id="${esc(item.entryId)}" data-sub-item-state="${esc(target)}" type="button">${esc(subscriptionActionLabels[target] || target)}</button>`).join('')
  }

  function itemFocus() {
    const button = document.activeElement?.closest('#subsItems [data-sub-item-state]')
    return button ? { owner: button.dataset.subItemOwner, id: button.dataset.subItemId, action: button.dataset.subItemState } : null
  }

  function restoreItemFocus(focus) {
    if (!focus || focus.owner !== state.selectedSubscriptionId || document.activeElement !== document.body) return
    const matches = Array.from($('subsItems').querySelectorAll('[data-sub-item-state]')).filter(button => !button.disabled && button.dataset.subItemOwner === focus.owner && button.dataset.subItemId === focus.id)
    ;(matches.find(button => button.dataset.subItemState === focus.action) || matches[0] || $('subsItemState')).focus({ preventScroll: true })
  }

  function renderSubscriptionItems(focus) {
    $('subsItems').innerHTML = state.subscriptionItems.length ? state.subscriptionItems.map((item) => `<article class="ops-row"><div class="ops-row-main"><strong>${esc(item.title || item.entryId)}</strong><span>${esc(item.sourceHost || '')}${item.published ? ` · ${esc(item.published)}` : ''}</span><span>${esc(item.stateReason || item.lastError || '')}</span></div><div class="ops-row-meta"><span class="ops-status ${item.state === 'completed' ? 'ok' : item.state === 'failed' ? 'bad' : ''}" data-state="${esc(item.state || 'unknown')}">${esc(subscriptionStateLabels[item.state] || '未知状态')}</span><span>${item.present ? '已发现' : `未发现 ×${esc(item.missingCount || 0)}`}</span></div><div class="ops-row-actions wrap-actions">${itemActionButtons(item)}</div></article>`).join('') : '<div class="empty">没有符合筛选条件的项目。</div>'
    updateSubscriptionControls()
    restoreItemFocus(focus)
  }

  async function loadSubscriptionItems(subscriptionId = state.selectedSubscriptionId, generation = state.subscriptionSelectionGeneration, previousFocus = itemFocus()) {
    if (!editorReady(subscriptionId) || !selectionIs(subscriptionId, generation)) return false
    const request = ++state.subscriptionItemsGeneration
    const filter = $('subsItemState').value
    const current = () => selectionIs(subscriptionId, generation) && editorReady(subscriptionId) &&
      request === state.subscriptionItemsGeneration && $('subsItemState').value === filter
    state.subscriptionItems = []
    state.subscriptionItemsOwner = ''
    state.subscriptionItemsLoading = true
    $('subsItems').textContent = '正在加载项目…'
    updateSubscriptionControls()
    const query = new URLSearchParams({ limit: '500' })
    if (filter) query.set('state', filter)
    try {
      const result = await api(`/v1/subscriptions/${encodeURIComponent(subscriptionId)}/items?${query}`, {}, current)
      if (!current()) return false
      // The current engine returns subscriptionId on every public item. Do
      // not expose controls for malformed or cross-subscription rows.
      if (!Array.isArray(result.items) || result.items.some(item => item?.subscriptionId !== subscriptionId || typeof item.entryId !== 'string' || !item.entryId) || new Set(result.items.map(item => item.entryId)).size !== result.items.length) throw new Error('项目归属无法验证，请重新加载。')
      state.subscriptionItems = result.items
      state.subscriptionItemsOwner = subscriptionId
      state.subscriptionItemsLoading = false
      renderSubscriptionItems(previousFocus)
      return true
    } catch (error) {
      if (!current()) return false
      state.subscriptionItemsLoading = false
      $('subsItems').textContent = '无法加载此订阅的项目，请重试。'
      updateSubscriptionControls()
      restoreItemFocus(previousFocus)
      showError(error instanceof Error ? error.message : '无法筛选订阅项目。')
      return false
    }
  }

  async function selectSubscription(subscriptionId) {
    const id = String(subscriptionId || '')
    if (!id || !state.subscriptions.some(item => item.id === id)) return
    if (editorReady(id) && (state.subscriptionCoreDirty || state.subscriptionRulesDirty)) return
    const generation = resetSubscriptionSelection(id, 'loading', '正在读取此订阅…')
    const current = () => selectionIs(id, generation)
    try {
      const detail = await api(`/v1/subscriptions/${encodeURIComponent(id)}`, {}, current)
      if (!current()) return
      if (detail.subscription?.id !== id) throw new Error('订阅响应与当前选择不一致，请重新选择。')
      state.selectedSubscriptionDetail = detail
      state.subscriptionMode = 'ready'
      openSubscriptionEditor(detail.subscription)
      fillRules(detail.rules || {})
      renderSubscriptionCounts(detail.counts || {})
      updateSubscriptionControls()
      if (await loadSubscriptionItems(id, generation) && current()) showError('')
    } catch (error) {
      if (!current()) return
      state.selectedSubscriptionDetail = null
      state.subscriptionMode = 'error'
      setSubscriptionNotice('无法读取当前订阅，请重新选择或刷新。')
      clearSubscriptionItems()
      updateSubscriptionControls()
      showError(error instanceof Error ? error.message : '无法加载订阅。')
    }
  }

  function subscriptionTarget(allowDraft = false) {
    const id = state.selectedSubscriptionId
    if ($('subscriptionsView').classList.contains('is-hidden')) return null
    if (!editorReady(id) && !(allowDraft && state.subscriptionMode === 'draft' && !id && !$('subsId').value)) return null
    return { id, generation: state.subscriptionSelectionGeneration, mode: state.subscriptionMode, label: state.selectedSubscriptionDetail?.subscription?.title || state.selectedSubscriptionDetail?.subscription?.sourceUrl || id || $('subsTitle').value || '新建订阅' }
  }

  function targetIsCurrent(target) {
    return selectionIs(target.id, target.generation) && state.subscriptionMode === target.mode &&
      (target.mode === 'draft' ? !$('subsId').value : editorReady(target.id))
  }

  async function withSubscriptionWrite(target, operation) {
    if (!target || !targetIsCurrent(target) || state.subscriptionWrite) return
    state.subscriptionWrite = target
    updateSubscriptionControls()
    try {
      await operation(target)
    } catch (error) {
      const message = error instanceof Error ? error.message : '订阅操作失败。'
      // An admitted write still deserves an outcome even if the user opens a
      // different subscription; name its owner instead of changing the form.
      showError(targetIsCurrent(target) ? message : `“${target.label}”操作失败：${message}`)
    } finally {
      if (state.subscriptionWrite === target) {
        state.subscriptionWrite = null
        updateSubscriptionControls()
      }
    }
  }

  function upsertSubscription(subscription) {
    const index = state.subscriptions.findIndex(item => item.id === subscription.id)
    if (index < 0) state.subscriptions.push(subscription)
    else state.subscriptions[index] = subscription
    renderSubscriptions()
  }

  async function saveSubscription() {
    const target = subscriptionTarget(true)
    if (!target || state.subscriptionWrite) return
    const payload = {
      sourceUrl: $('subsSourceUrl').value.trim(),
      title: $('subsTitle').value.trim(),
      browser: $('subsBrowser').value,
      enabled: $('subsEnabledField').checked,
      autoDownload: $('subsAutoField').checked,
      intervalMinutes: Number($('subsInterval').value) || 60,
      videoQuality: $('subsVideoQuality').value.trim() || 'best',
      audioQuality: $('subsAudioQuality').value.trim() || 'best',
      includeAudio: $('subsIncludeAudio').checked,
    }
    await withSubscriptionWrite(target, async ({ id }) => {
      const result = id ? await postJson(`/v1/subscriptions/${encodeURIComponent(id)}/update`, payload) : await postJson('/v1/subscriptions', payload)
      const saved = result.subscription
      if (!saved?.id || (id && saved.id !== id)) throw new Error('未能确认已保存的订阅，请刷新列表核对。')
      upsertSubscription(saved)
      if (targetIsCurrent(target)) {
        if (id) {
          state.selectedSubscriptionDetail.subscription = saved
          openSubscriptionEditor(saved) // Do not replace the user's separate rule draft.
          updateSubscriptionControls()
          showError('')
        } else await selectSubscription(saved.id)
      }
      await loadSubscriptions()
    })
  }

  async function saveSubscriptionRules() {
    const target = subscriptionTarget()
    if (!target || state.subscriptionWrite) return
    const payload = {
      includeKeywords: listTerms($('subsIncludeKeywords').value),
      excludeKeywords: listTerms($('subsExcludeKeywords').value),
      latestN: Number($('subsLatestN').value) || 0,
      tags: listTerms($('subsTags').value),
      manualReview: $('subsManualReview').checked,
      autoDownload: $('subsRulesAuto').checked,
      profile: $('subsProfile').value.trim(),
      filename: $('subsFilename').value.trim(),
    }
    await withSubscriptionWrite(target, async ({ id }) => {
      const result = await postJson(`/v1/subscriptions/${encodeURIComponent(id)}/rules`, payload)
      if (!targetIsCurrent(target)) return
      if (!result.rules || typeof result.rules !== 'object' || Array.isArray(result.rules)) throw new Error('未能确认已保存的规则，请刷新核对。')
      state.selectedSubscriptionDetail.rules = result.rules
      fillRules(result.rules) // Do not overwrite unsaved subscription fields.
      showError('')
    })
  }

  async function refreshSubscriptionStatus(id, generation, note = '', focus = itemFocus()) {
    const current = () => selectionIs(id, generation) && editorReady(id)
    if (!current()) return
    let countsLoaded = false
    try {
      const result = await api(`/v1/subscriptions/${encodeURIComponent(id)}/counts`, {}, current)
      if (!current()) return
      state.selectedSubscriptionDetail.counts = result.counts || {}
      renderSubscriptionCounts(state.selectedSubscriptionDetail.counts, note)
      countsLoaded = true
    } catch (error) {
      if (current()) showError(error instanceof Error ? error.message : '无法读取项目统计。')
    }
    if (current() && await loadSubscriptionItems(id, generation, focus) && countsLoaded) showError('')
  }

  async function reconcileSubscription() {
    const target = subscriptionTarget()
    await withSubscriptionWrite(target, async ({ id, generation }) => {
      const result = await postJson(`/v1/subscriptions/${encodeURIComponent(id)}/reconcile`, { retryFailed: false, maxAttempts: 3 })
      if (targetIsCurrent(target)) await refreshSubscriptionStatus(id,generation,`重新核对：缺失 ${Number(result.missing) || 0} · 重复 ${Number(result.duplicates) || 0} · 恢复 ${Number(result.recovered) || 0}`)
    })
  }

  async function transitionSubscriptionItem(owner, entryId, targetState) {
    const target = subscriptionTarget()
    if (!target || owner !== target.id || state.subscriptionItemsOwner !== owner || state.subscriptionItemsLoading) return
    const item = state.subscriptionItems.find(item => item.subscriptionId === owner && item.entryId === entryId)
    if (!item || !(subscriptionTransitions[item.state] || []).includes(targetState)) return
    const focus = itemFocus()
    await withSubscriptionWrite(target, async ({ id, generation }) => {
      await postJson(`/v1/subscriptions/${encodeURIComponent(id)}/items/transition`, { entryId, state: targetState, reason: 'web-dashboard' })
      if (targetIsCurrent(target)) await refreshSubscriptionStatus(id, generation, '', focus)
    })
    if (targetIsCurrent(target)) restoreItemFocus(focus)
  }

  async function deleteSubscription() {
    const target = subscriptionTarget()
    if (!target || state.subscriptionWrite || !window.confirm(`删除订阅“${target.label}”及其项目状态？`)) return
    await withSubscriptionWrite(target, async ({ id }) => {
      const result = await postJson(`/v1/subscriptions/${encodeURIComponent(id)}/delete`)
      if (result.deleted !== true || result.subscriptionId !== id) throw new Error('未能确认已删除的订阅，请刷新列表核对。')
      state.subscriptions = state.subscriptions.filter(item => item.id !== id)
      if (targetIsCurrent(target)) closeSubscriptionEditor()
      else renderSubscriptions()
      await loadSubscriptions()
    })
  }

  document.addEventListener('click', async (event) => {
    const opsView = event.target.closest('[data-ops-view]')
    if (opsView) { showOpsView(opsView.dataset.opsView); return }
    const coreView = event.target.closest('[data-view], [data-view-jump]')
    if (coreView) closeOpsViews()

    try {
      const providerTest = event.target.closest('[data-ai-provider-test]')
      if (providerTest) await testProvider(providerTest.dataset.aiProviderTest)
      const providerEdit = event.target.closest('[data-ai-provider-edit]')
      if (providerEdit) editProvider(providerEdit.dataset.aiProviderEdit)
      const providerReset = event.target.closest('[data-ai-provider-reset]')
      if (providerReset) { await postJson(`/v1/ai/providers/${encodeURIComponent(providerReset.dataset.aiProviderReset)}/reset`); await loadAI() }
      const providerDelete = event.target.closest('[data-ai-provider-delete]')
      if (providerDelete && window.confirm('Delete this custom AI provider?')) { await postJson(`/v1/ai/providers/${encodeURIComponent(providerDelete.dataset.aiProviderDelete)}/delete`); await loadAI() }

      const promptEdit = event.target.closest('[data-ai-prompt-edit]')
      if (promptEdit) editPrompt(promptEdit.dataset.aiPromptEdit)
      const promptDuplicate = event.target.closest('[data-ai-prompt-duplicate]')
      if (promptDuplicate) { await postJson(`/v1/ai/prompts/${encodeURIComponent(promptDuplicate.dataset.aiPromptDuplicate)}/duplicate`, {}); await loadAI() }
      const promptDelete = event.target.closest('[data-ai-prompt-delete]')
      if (promptDelete && window.confirm('Reset or delete this prompt?')) { await postJson(`/v1/ai/prompts/${encodeURIComponent(promptDelete.dataset.aiPromptDelete)}/delete`); await loadAI() }
      const taskCancel = event.target.closest('[data-ai-task-cancel]')
      if (taskCancel) { await postJson(`/v1/ai/tasks/${encodeURIComponent(taskCancel.dataset.aiTaskCancel)}/cancel`); await loadAI() }
      const historyDetail = event.target.closest('[data-ai-history-detail]')
      if (historyDetail) await showHistoryDetail(historyDetail.dataset.aiHistoryDetail)
      const historyDelete = event.target.closest('[data-ai-history-delete]')
      if (historyDelete && window.confirm('Delete this AI history run?')) { await postJson(`/v1/ai/history/${encodeURIComponent(historyDelete.dataset.aiHistoryDelete)}/delete`); await loadAI() }

      const subscriptionSelect = event.target.closest('[data-subscription-select]')
      if (subscriptionSelect) await selectSubscription(subscriptionSelect.dataset.subscriptionSelect)
      const transition = event.target.closest('[data-sub-item-state]')
      if (transition) await transitionSubscriptionItem(transition.dataset.subItemOwner, transition.dataset.subItemId, transition.dataset.subItemState)
    } catch (error) {
      showError(error instanceof Error ? error.message : 'Operation failed')
    }
  })

  $('aiRefreshButton').addEventListener('click', loadAI)
  $('aiHistoryApplyButton').addEventListener('click', loadAI)
  $('aiProviderNewButton').addEventListener('click', () => editProvider())
  $('aiProviderCancelButton').addEventListener('click', closeProviderEditor)
  $('aiProviderForm').addEventListener('submit', async (event) => { event.preventDefault(); try { await saveProvider(); showError('') } catch (error) { showError(error instanceof Error ? error.message : 'Provider save failed') } })
  $('aiPromptNewButton').addEventListener('click', () => editPrompt())
  $('aiPromptCancelButton').addEventListener('click', closePromptEditor)
  $('aiPromptResetButton').addEventListener('click', async () => { try { await postJson('/v1/ai/prompts/reset'); await loadAI() } catch (error) { showError(error instanceof Error ? error.message : 'Prompt reset failed') } })
  $('aiPromptForm').addEventListener('submit', async (event) => { event.preventDefault(); try { await savePrompt(); showError('') } catch (error) { showError(error instanceof Error ? error.message : 'Prompt save failed') } })
  $('aiTaskForm').addEventListener('submit', async (event) => { event.preventDefault(); try { await submitAITask(); showError('') } catch (error) { showError(error instanceof Error ? error.message : 'AI task submission failed') } })
  $('aiHistoryClearButton').addEventListener('click', async () => { if (!window.confirm('Clear all AI history?')) return; try { await postJson('/v1/ai/history/clear'); $('aiHistoryDetail').classList.add('is-hidden'); await loadAI() } catch (error) { showError(error instanceof Error ? error.message : 'History clear failed') } })

  $('subsRefreshButton').addEventListener('click', () => loadSubscriptions({ refreshSelected: true }))
  $('subsNewButton').addEventListener('click', newSubscription)
  $('subsCancelButton').addEventListener('click', () => closeSubscriptionEditor())
  $('subsForm').addEventListener('submit', (event) => { event.preventDefault(); void saveSubscription() })
  $('subsDeleteButton').addEventListener('click', () => void deleteSubscription())
  $('subsRulesForm').addEventListener('submit', (event) => { event.preventDefault(); void saveSubscriptionRules() })
  $('subsReconcileButton').addEventListener('click', () => void reconcileSubscription())
  $('subsItemState').addEventListener('change', () => void loadSubscriptionItems())
  for (const event of ['input','change']) {
    $('subsForm').addEventListener(event, () => { state.subscriptionCoreDirty = true })
    $('subsRulesForm').addEventListener(event, () => { state.subscriptionRulesDirty = true })
  }
  updateSubscriptionControls()
})()
