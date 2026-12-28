(() => {
  'use strict'

  const $ = (id) => document.getElementById(id)
  const esc = (value) => String(value ?? '').replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]))
  const terminalJobs = new Set(['completed', 'failed', 'cancelled'])
  const terminalSync = new Set(['synced', 'failed'])
  const state = {
    courses: [],
    providers: [],
    selectedCourseId: '',
    currentJobId: '',
    currentStatus: null,
    pollTimer: 0,
  }

  class LearningUiError extends Error {}

  function requestError(status) {
    const messages = {
      400: '请求参数不正确，请检查后重试。',
      401: '连接认证已失效，请重新连接。',
      403: '无权执行此操作，请检查权限。',
      404: '所选资源已不可用，请刷新后重试。',
      409: '资源状态已变化，请刷新后重试。',
      415: '不支持当前文件格式。',
      429: '请求过于频繁，请稍后重试。',
    }
    return new LearningUiError(messages[status] || `请求失败（HTTP ${status}），请稍后重试。`)
  }

  function displayError(error, fallback) {
    return error instanceof LearningUiError ? error.message : fallback
  }

  function authHeaders(extra = {}) {
    const headers = { Accept: 'application/json', ...extra }
    const token = sessionStorage.getItem('galaxy.headless.token') || ''
    if (token) headers.Authorization = `Bearer ${token}`
    return headers
  }

  async function api(path, options = {}) {
    const response = await fetch(path, { ...options, headers: authHeaders(options.headers || {}), cache: 'no-store' })
    if (response.status === 401) {
      $('credentialsPanel')?.classList.remove('is-hidden')
      throw requestError(401)
    }
    const payload = await response.json().catch(() => ({}))
    if (!response.ok) throw requestError(response.status)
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

  function providerLabel(value) {
    const original = String(value || 'generic')
    switch (original.toLowerCase()) {
      case 'generic': return '通用'
      case 'auto': return '自动识别'
      case 'udemy': return 'Udemy'
      case 'hotmart': return 'Hotmart'
      default: return original
    }
  }

  function downloadStateLabel(value) {
    const labels = { queued: '排队中', running: '下载中', pausing: '正在暂停', paused: '已暂停',
      cancelling: '正在取消', cancelled: '已取消', completed: '已完成', failed: '下载失败' }
    return Object.prototype.hasOwnProperty.call(labels, value) ? labels[value] : '未知状态'
  }

  function syncStateLabel(value) {
    const labels = { pending: '待同步', syncing: '同步中', synced: '已同步', failed: '同步失败' }
    return Object.prototype.hasOwnProperty.call(labels, value) ? labels[value] : '未知状态'
  }

  function installWorkspace() {
    const nav = document.querySelector('.sidebar nav')
    const main = document.querySelector('main')
    if (!nav || !main || $('learningView')) return

    const navButton = document.createElement('button')
    navButton.className = 'nav-item'
    navButton.type = 'button'
    navButton.dataset.learningView = 'learning'
    navButton.textContent = '学习中心'
    nav.appendChild(navButton)

    const view = document.createElement('section')
    view.id = 'learningView'
    view.className = 'view is-hidden learning-view'
    view.innerHTML = `
      <section class="panel learning-download-panel">
        <div class="panel-header">
          <div><h2>授权课程下载</h2><p>使用现有浏览器登录状态下载已授权的课程，并同步到学习中心。</p></div>
          <button class="button secondary" id="learningRefreshButton" type="button">刷新</button>
        </div>
        <form id="learningDownloadForm" class="learning-form">
          <label class="field learning-source"><span>课程链接</span><input id="learningSourceUrl" type="url" required maxlength="1200" autocomplete="off" placeholder="https://www.udemy.com/course/..."></label>
          <label class="field"><span>课程平台</span><select id="learningProvider"><option value="auto">自动识别</option><option value="udemy">Udemy</option></select></label>
          <label class="field"><span>浏览器登录</span><select id="learningBrowser"><option value="none">不使用</option><option value="edge">Edge</option><option value="chrome">Chrome</option><option value="firefox">Firefox</option><option value="brave">Brave</option></select></label>
          <label class="field"><span>目标课程</span><select id="learningTargetCourse"><option value="">新建课程</option></select></label>
          <label class="field"><span>课程名称</span><input id="learningCourseName" maxlength="180" placeholder="创建新课程时选填"></label>
          <div class="learning-form-actions"><button class="button primary" id="learningDownloadButton" type="submit">开始下载</button></div>
        </form>
        <div id="learningDownloadStatus" class="learning-status is-hidden" aria-live="polite"></div>
      </section>

      <div class="learning-columns">
        <section class="panel learning-course-list-panel">
          <div class="panel-header"><div><h2>课程列表</h2><p id="learningCourseCount">0 门课程</p></div></div>
          <div id="learningCourseList" class="learning-course-list"><div class="empty">暂无课程。</div></div>
        </section>
        <section class="panel learning-detail-panel">
          <div id="learningCourseEmpty" class="empty">请选择课程以查看章节和课时。</div>
          <div id="learningCourseDetail" class="is-hidden">
            <div class="learning-detail-head"><div><h2 id="learningDetailTitle">课程</h2><p id="learningDetailMeta"></p></div><span id="learningDetailProvider" class="ops-status"></span></div>
            <div id="learningSections" class="learning-sections"></div>
          </div>
        </section>
      </div>`
    main.appendChild(view)
  }

  function closeLearningView() {
    $('learningView')?.classList.add('is-hidden')
    document.querySelectorAll('[data-learning-view]').forEach((button) => button.classList.remove('is-active'))
  }

  async function showLearningView() {
    document.querySelectorAll('main .view').forEach((view) => view.classList.add('is-hidden'))
    document.querySelectorAll('.sidebar .nav-item').forEach((button) => button.classList.remove('is-active'))
    $('learningView')?.classList.remove('is-hidden')
    document.querySelector('[data-learning-view="learning"]')?.classList.add('is-active')
    if ($('viewTitle')) $('viewTitle').textContent = '学习中心'
    await loadLearning()
  }

  function providerOptions() {
    const discovered = state.providers
      .filter((provider) => provider && provider.downloadAvailable !== false)
      .map((provider) => String(provider.id || '').trim().toLowerCase())
      .filter(Boolean)
    const values = ['auto', ...new Set(discovered)]
    if (!values.includes('udemy')) values.push('udemy')
    $('learningProvider').innerHTML = values.map((value) => `<option value="${esc(value)}">${esc(providerLabel(value))}</option>`).join('')
  }

  function renderTargetCourses() {
    const select = $('learningTargetCourse')
    const current = select.value
    select.innerHTML = '<option value="">新建课程</option>' + state.courses.map((course) => `<option value="${esc(course.id)}">${esc(course.name || '未命名课程')}</option>`).join('')
    if (state.courses.some((course) => course.id === current)) select.value = current
  }

  function renderCourses() {
    $('learningCourseCount').textContent = `${state.courses.length} 门课程`
    $('learningCourseList').innerHTML = state.courses.length ? state.courses.map((course) => {
      const active = course.id === state.selectedCourseId ? ' is-selected' : ''
      const provider = course.provider || 'generic'
      return `<button class="learning-course-row${active}" data-learning-course="${esc(course.id)}" type="button"><strong>${esc(course.name || '未命名课程')}</strong><span>${esc(providerLabel(provider))}${course.sourceUrl ? ` · ${esc(course.sourceUrl)}` : ''}</span></button>`
    }).join('') : '<div class="empty">暂无课程，可在上方开始下载已授权的课程。</div>'
    renderTargetCourses()
  }

  function itemRow(item) {
    const progress = Number(item.progressSeconds) || 0
    const completion = item.completed ? '已完成' : progress > 0 ? `已观看 ${Math.round(progress)} 秒` : '未开始'
    return `<article class="learning-lecture"><div><strong>${esc(item.title || item.fileName || '课时')}</strong><span>${esc(completion)}</span></div>${item.providerItemId ? `<span class="learning-provider-id">${esc(item.providerItemId)}</span>` : ''}</article>`
  }

  function renderCourseDetail(payload) {
    const course = payload.course || {}
    const items = Array.isArray(payload.items) ? [...payload.items] : []
    // The shared API ordinal is the same chain used by Previous/Next.
    // A legacy or incomplete response has no authority to reorder cards.
    const indices = items.map((item) => item?.courseItemIndex)
    if (indices.every((index) => Number.isSafeInteger(index) && index > 0)
        && new Set(indices).size === items.length) {
      items.sort((a, b) => a.courseItemIndex - b.courseItemIndex)
    }
    const sections = Array.isArray(payload.sections) ? [...payload.sections] : []
    sections.sort((a, b) => (Number(a.position) || 0) - (Number(b.position) || 0))
    const bySection = new Map(sections.map((section) => [String(section.id || ''), []]))
    const unsectioned = []
    for (const item of items) {
      const key = String(item.sectionId || '')
      if (key && bySection.has(key)) bySection.get(key).push(item)
      else unsectioned.push(item)
    }

    $('learningCourseEmpty').classList.add('is-hidden')
    $('learningCourseDetail').classList.remove('is-hidden')
    $('learningDetailTitle').textContent = course.name || '未命名课程'
    $('learningDetailMeta').textContent = course.sourceUrl || '本地 / 手动课程'
    $('learningDetailProvider').textContent = providerLabel(course.provider)

    const blocks = sections.map((section) => {
      const rows = bySection.get(String(section.id || '')) || []
      return `<section class="learning-section"><div class="learning-section-head"><strong>${esc(section.title || '章节')}</strong><span>${rows.length} 个课时</span></div><div class="learning-lectures">${rows.map(itemRow).join('') || '<div class="empty compact-empty">本章节暂无课时。</div>'}</div></section>`
    })
    if (unsectioned.length) blocks.push(`<section class="learning-section"><div class="learning-section-head"><strong>未分章节</strong><span>${unsectioned.length} 个课时</span></div><div class="learning-lectures">${unsectioned.map(itemRow).join('')}</div></section>`)
    $('learningSections').innerHTML = blocks.join('') || '<div class="empty">此课程暂无课时。</div>'
  }

  async function selectCourse(courseId) {
    state.selectedCourseId = String(courseId || '')
    renderCourses()
    if (!state.selectedCourseId) return
    const detail = await api(`/v1/learning/courses/${encodeURIComponent(state.selectedCourseId)}?itemLimit=2000`)
    renderCourseDetail(detail)
  }

  function renderDownloadStatus(payload) {
    state.currentStatus = payload
    const status = $('learningDownloadStatus')
    const job = payload?.job || {}
    const session = payload?.session || {}
    const jobState = String(job.state || 'queued')
    const syncState = String(session.syncState || 'pending')
    const outputCount = Number(session.outputCount) || 0
    const syncedCount = Number(session.syncedCount) || 0
    const canCancel = job.id && !terminalJobs.has(jobState)
    const canSync = jobState === 'completed' && syncState === 'failed'
    status.classList.remove('is-hidden')
    status.innerHTML = `<div><strong>${esc(downloadStateLabel(jobState))}</strong><span>课程同步：${esc(syncStateLabel(syncState))} · 已索引 ${syncedCount}/${outputCount}</span></div><div class="learning-status-actions">${canCancel ? '<button class="button secondary danger-button" data-learning-cancel type="button">取消</button>' : ''}${canSync ? '<button class="button secondary" data-learning-sync type="button">重试同步</button>' : ''}</div>`
  }

  function stopPolling() {
    window.clearTimeout(state.pollTimer)
    state.pollTimer = 0
  }

  function shouldPoll(payload) {
    const jobState = String(payload?.job?.state || '')
    const syncState = String(payload?.session?.syncState || '')
    if (!jobState) return false
    if (!terminalJobs.has(jobState)) return true
    return jobState === 'completed' && !terminalSync.has(syncState)
  }

  async function pollDownload() {
    stopPolling()
    if (!state.currentJobId) return
    try {
      const payload = await api(`/v1/learning/providers/downloads/${encodeURIComponent(state.currentJobId)}`)
      renderDownloadStatus(payload)
      if (payload.session?.courseId) {
        state.selectedCourseId = String(payload.session.courseId)
      }
      if (shouldPoll(payload)) state.pollTimer = window.setTimeout(pollDownload, 1400)
      else {
        await loadCourses()
        if (state.selectedCourseId) await selectCourse(state.selectedCourseId)
      }
    } catch (error) {
      showError(displayError(error, '无法刷新课程下载状态，请重试。'))
    }
  }

  async function submitDownload() {
    const sourceUrl = $('learningSourceUrl').value.trim()
    if (!sourceUrl) throw new LearningUiError('请输入课程链接。')
    const payload = {
      sourceUrl,
      provider: $('learningProvider').value || 'auto',
      browser: $('learningBrowser').value || 'none',
      courseName: $('learningCourseName').value.trim(),
    }
    const courseId = $('learningTargetCourse').value
    if (courseId) payload.courseId = courseId
    $('learningDownloadButton').disabled = true
    try {
      const result = await postJson('/v1/learning/providers/download', payload)
      state.currentJobId = String(result.job?.id || '')
      state.selectedCourseId = String(result.course?.id || courseId || '')
      renderDownloadStatus(result)
      await loadCourses()
      if (state.selectedCourseId) await selectCourse(state.selectedCourseId)
      if (state.currentJobId) state.pollTimer = window.setTimeout(pollDownload, 800)
    } finally {
      $('learningDownloadButton').disabled = false
    }
  }

  async function cancelDownload() {
    if (!state.currentJobId) return
    await api(`/v1/jobs/${encodeURIComponent(state.currentJobId)}/cancel`, { method: 'POST' })
    await pollDownload()
  }

  async function retrySync() {
    if (!state.currentJobId) return
    const result = await postJson(`/v1/learning/providers/downloads/${encodeURIComponent(state.currentJobId)}/sync`)
    renderDownloadStatus(result)
    await loadCourses()
    if (state.selectedCourseId) await selectCourse(state.selectedCourseId)
  }

  async function loadCourses() {
    const payload = await api('/v1/learning/courses?limit=500')
    state.courses = Array.isArray(payload.courses) ? payload.courses : []
    renderCourses()
  }

  async function loadLearning() {
    try {
      const [courses, providers] = await Promise.all([
        api('/v1/learning/courses?limit=500'),
        api('/v1/learning/providers'),
      ])
      state.courses = Array.isArray(courses.courses) ? courses.courses : []
      state.providers = Array.isArray(providers.providers) ? providers.providers : []
      providerOptions()
      renderCourses()
      if (state.selectedCourseId && state.courses.some((course) => course.id === state.selectedCourseId)) await selectCourse(state.selectedCourseId)
      else if (state.courses.length) await selectCourse(state.courses[0].id)
      showError('')
    } catch (error) {
      showError(displayError(error, '无法加载学习中心，请重试。'))
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    installWorkspace()
    $('learningDownloadForm')?.addEventListener('submit', (event) => {
      event.preventDefault()
      submitDownload().catch((error) => showError(displayError(error, '课程下载失败，请重试。')))
    })
    $('learningRefreshButton')?.addEventListener('click', () => loadLearning())
  })

  document.addEventListener('click', (event) => {
    const learningNav = event.target.closest('[data-learning-view]')
    if (learningNav) {
      showLearningView().catch((error) => showError(displayError(error, '无法打开学习中心，请重试。')))
      return
    }
    const navItem = event.target.closest('.sidebar .nav-item')
    if (navItem) closeLearningView()
    const course = event.target.closest('[data-learning-course]')
    if (course) selectCourse(course.dataset.learningCourse).catch((error) => showError(displayError(error, '无法加载课程，请重试。')))
    if (event.target.closest('[data-learning-cancel]')) cancelDownload().catch((error) => showError(displayError(error, '无法取消课程下载，请重试。')))
    if (event.target.closest('[data-learning-sync]')) retrySync().catch((error) => showError(displayError(error, '无法同步课程，请重试。')))
  })

  window.addEventListener('beforeunload', stopPolling)
})()
