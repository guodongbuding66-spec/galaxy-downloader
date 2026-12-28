(() => {
  'use strict'

  const $ = (id) => document.getElementById(id)
  const idPattern = /^[a-f0-9]{32}$/
  const state = {
    courseId: '',
    itemId: '',
    resumeSeconds: 0,
    notesItemId: '',
    notes: [],
    loading: false,
    resolving: false,
    scopeGeneration: 0,
    observer: null,
    refreshTimer: 0,
    requestSerial: 0,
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
    const response = await fetch(path, {
      ...options,
      headers: authHeaders(options.headers || {}),
      cache: 'no-store',
    })
    if (response.status === 401) throw requestError(401)
    const payload = await response.json().catch(() => ({}))
    if (!response.ok) throw requestError(response.status)
    return payload
  }

  function publicId(value) {
    const clean = String(value || '').trim().toLowerCase()
    return idPattern.test(clean) ? clean : ''
  }

  function selectedCourseId() {
    return publicId(document.querySelector('[data-learning-course].is-selected')?.dataset.learningCourse)
  }

  function safeSeconds(value) {
    const seconds = Number(value)
    return Number.isFinite(seconds) && seconds >= 0 ? seconds : 0
  }

  function formatTime(value) {
    const total = Math.max(0, Math.floor(safeSeconds(value)))
    const hours = Math.floor(total / 3600)
    const minutes = Math.floor((total % 3600) / 60)
    const seconds = total % 60
    if (hours) return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
    return `${minutes}:${String(seconds).padStart(2, '0')}`
  }

  function makeElement(tag, className = '', text = '') {
    const node = document.createElement(tag)
    if (className) node.className = className
    if (text) node.textContent = text
    return node
  }

  function installPanel() {
    const detail = $('learningCourseDetail')
    if (!detail || $('learningNotesPanel')) return

    const panel = makeElement('section', 'learning-notes-panel')
    panel.id = 'learningNotesPanel'
    panel.setAttribute('aria-labelledby', 'learningNotesTitle')

    const head = makeElement('div', 'learning-notes-head')
    const titleWrap = makeElement('div')
    const title = makeElement('h3', '', '时间点笔记')
    title.id = 'learningNotesTitle'
    const helper = makeElement('p', '', '在当前本地播放时间记录笔记，稍后可跳转回该时间点。')
    titleWrap.append(title, helper)
    const count = makeElement('span', 'learning-notes-count', '0 条笔记')
    count.id = 'learningNotesCount'
    head.append(titleWrap, count)

    const form = document.createElement('form')
    form.id = 'learningNotesForm'
    form.className = 'learning-notes-form'
    const label = document.createElement('label')
    label.htmlFor = 'learningNoteBody'
    label.textContent = '笔记'
    const textarea = document.createElement('textarea')
    textarea.id = 'learningNoteBody'
    textarea.rows = 3
    textarea.maxLength = 20000
    textarea.placeholder = '记录此刻的笔记…'
    textarea.autocomplete = 'off'
    const actions = makeElement('div', 'learning-notes-actions')
    const timestamp = makeElement('span', 'learning-notes-timestamp', '当前时间 0:00')
    timestamp.id = 'learningNoteTimestamp'
    const saveButton = makeElement('button', 'button primary', '保存笔记')
    saveButton.id = 'learningNoteSave'
    saveButton.type = 'submit'
    actions.append(timestamp, saveButton)
    label.appendChild(textarea)
    form.append(label, actions)

    const status = makeElement('div', 'learning-notes-status', '请选择课程以查看笔记。')
    status.id = 'learningNotesStatus'
    status.setAttribute('aria-live', 'polite')
    status.setAttribute('role', 'status')

    const list = makeElement('div', 'learning-notes-list')
    list.id = 'learningNotesList'

    panel.append(head, form, status, list)
    const sections = $('learningSections')
    if (sections && sections.parentNode === detail) detail.insertBefore(panel, sections)
    else detail.appendChild(panel)

    form.addEventListener('submit', (event) => {
      event.preventDefault()
      void saveNote()
    })
    textarea.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
        event.preventDefault()
        if (!state.loading) void saveNote()
      }
    })
    panel.addEventListener('click', (event) => {
      const target = event.target
      if (!(target instanceof Element)) return
      const seek = target.closest('[data-learning-note-seek]')
      if (seek) {
        seekToNote(seek.dataset.learningNoteSeek, seek.dataset.learningNoteItemId)
        return
      }
      const remove = target.closest('[data-learning-note-delete]')
      if (remove) void deleteNote(remove.dataset.learningNoteDelete, remove.dataset.learningNoteItemId)
    })
    syncControls()
  }

  function setStatus(message, tone = '') {
    const node = $('learningNotesStatus')
    if (!node) return
    node.textContent = String(message || '')
    node.dataset.tone = tone
  }

  function activeSeconds() {
    const media = document.querySelector('.learning-player-media')
    // Use the current lecture's real media position when valid, otherwise the
    // exact numeric resume response for that same item. Never parse UI text.
    if (media instanceof HTMLMediaElement && publicId(media.dataset.learningItemId) === state.itemId &&
        !media.error && !media.seeking && media.readyState >= 2 && Number.isFinite(media.currentTime)) {
      return safeSeconds(media.currentTime)
    }
    return state.resumeSeconds
  }

  function updateTimestampPreview() {
    const node = $('learningNoteTimestamp')
    const text = `当前时间 ${formatTime(activeSeconds())}`
    // This node is inside the observed detail panel. Writing the unchanged
    // text emits another child-list mutation and can starve DOMContentLoaded.
    if (node && node.textContent !== text) node.textContent = text
  }

  function currentNoteScope() {
    const courseId = selectedCourseId()
    const itemId = publicId(state.itemId)
    if (!courseId || state.courseId !== courseId || !itemId || state.notesItemId !== itemId) return null
    return { courseId, itemId, generation: state.scopeGeneration }
  }

  function sameNoteScope(scope) {
    const current = currentNoteScope()
    return Boolean(scope && current && scope.courseId === current.courseId &&
      scope.itemId === current.itemId && scope.generation === current.generation)
  }

  function resetNoteItem(itemId, resolving) {
    // A previously accepted mutation can finish for its original item, but
    // its late receipt must not change a newer selection or clear its draft.
    state.scopeGeneration++
    state.itemId = itemId
    state.notesItemId = ''
    state.notes = []
    state.resumeSeconds = 0
    state.loading = false
    state.resolving = resolving
  }

  function adoptSelectedCourse(courseId) {
    if (state.courseId === courseId) return
    state.requestSerial++
    state.courseId = courseId
    resetNoteItem('', Boolean(courseId))
    setStatus(courseId ? '正在加载时间点笔记…' : '请选择课程以查看笔记。')
    renderNotes()
    syncControls()
  }

  function syncControls() {
    const textarea = $('learningNoteBody')
    const save = $('learningNoteSave')
    const scope = currentNoteScope()
    const enabled = Boolean(scope) && !state.loading
    if (textarea) textarea.disabled = !enabled
    if (save) {
      save.disabled = !enabled
      save.textContent = state.loading ? '保存中…' : '保存笔记'
    }
    const list = $('learningNotesList')
    if (list) {
      for (const button of list.querySelectorAll('[data-learning-note-delete]')) {
        button.disabled = !enabled || button.dataset.learningNoteItemId !== scope?.itemId
      }
      for (const button of list.querySelectorAll('[data-learning-note-seek]')) {
        button.disabled = !scope || button.dataset.learningNoteItemId !== scope.itemId
      }
    }
    updateTimestampPreview()
  }

  function renderNotes() {
    const list = $('learningNotesList')
    const count = $('learningNotesCount')
    if (!list || !count) return
    const loadedForItem = publicId(state.notesItemId) === state.itemId
    count.textContent = `${loadedForItem ? state.notes.length : 0} 条笔记`
    list.textContent = ''

    if (!state.itemId) {
      const empty = makeElement('div', 'learning-notes-empty', state.resolving ? '正在加载当前课时的笔记。' : '请选择可播放的课时以查看时间点笔记。')
      list.appendChild(empty)
      return
    }
    if (!loadedForItem) {
      list.appendChild(makeElement('div', 'learning-notes-empty', '正在加载当前课时的笔记。'))
      return
    }
    if (!state.notes.length) {
      const empty = makeElement('div', 'learning-notes-empty', '当前课时暂无笔记。')
      list.appendChild(empty)
      return
    }

    for (const note of state.notes) {
      const noteId = publicId(note?.id)
      if (!noteId) continue
      const row = makeElement('article', 'learning-note-row')
      const main = makeElement('div', 'learning-note-main')
      const seek = makeElement('button', 'learning-note-time', formatTime(note?.timestampSeconds))
      seek.type = 'button'
      seek.dataset.learningNoteSeek = String(safeSeconds(note?.timestampSeconds))
      seek.dataset.learningNoteItemId = state.notesItemId
      seek.setAttribute('aria-label', `跳转至 ${formatTime(note?.timestampSeconds)}`)
      const body = makeElement('p', 'learning-note-body')
      body.textContent = String(note?.body || '')
      main.append(seek, body)
      const remove = makeElement('button', 'button secondary learning-note-delete', '删除')
      remove.type = 'button'
      remove.dataset.learningNoteDelete = noteId
      remove.dataset.learningNoteItemId = state.notesItemId
      remove.setAttribute('aria-label', `删除 ${formatTime(note?.timestampSeconds)} 的笔记`)
      row.append(main, remove)
      list.appendChild(row)
    }
  }

  function resolveResumeItem(payload) {
    const resume = payload?.resume && typeof payload.resume === 'object' ? payload.resume : null
    const itemId = publicId(resume?.item?.id)
    const stateName = String(resume?.state || '')
    if (!itemId || !['resume', 'start'].includes(stateName)) return ''
    return itemId
  }

  async function loadNotesForItem(itemId) {
    const payload = await api(`/v1/learning/items/${encodeURIComponent(itemId)}/notes?limit=1000`)
    if (publicId(payload?.itemId) !== itemId) throw new LearningUiError('笔记响应无效，请刷新后重试。')
    return Array.isArray(payload.notes) ? payload.notes : []
  }

  async function refreshCurrent() {
    installPanel()
    const courseId = selectedCourseId()
    adoptSelectedCourse(courseId)
    const serial = ++state.requestSerial
    if (!courseId) {
      setStatus('请选择课程以查看笔记。')
      renderNotes()
      syncControls()
      return
    }

    setStatus('正在加载时间点笔记…')
    try {
      const resumePayload = await api(`/v1/learning/courses/${encodeURIComponent(courseId)}/resume`)
      if (serial !== state.requestSerial || courseId !== selectedCourseId()) return
      const itemId = resolveResumeItem(resumePayload)
      if (state.itemId !== itemId) resetNoteItem(itemId, Boolean(itemId))
      state.resumeSeconds = itemId ? safeSeconds(resumePayload.resume?.progressSeconds) : 0
      if (state.notesItemId !== itemId) {
        renderNotes()
        syncControls()
      }
      if (!itemId) {
        state.resolving = false
        setStatus('暂无可用于时间点笔记的本地课时。')
        renderNotes()
        syncControls()
        return
      }
      const notes = await loadNotesForItem(itemId)
      if (serial !== state.requestSerial || itemId !== state.itemId || courseId !== selectedCourseId()) return
      state.notesItemId = itemId
      state.notes = notes
      state.resolving = false
      setStatus(notes.length ? '时间点笔记已更新。' : '暂无笔记，可在当前播放时间添加。', notes.length ? 'success' : '')
      renderNotes()
      syncControls()
    } catch (error) {
      if (serial !== state.requestSerial || courseId !== selectedCourseId()) return
      resetNoteItem('', false)
      setStatus(displayError(error, '无法加载时间点笔记，请重试。'), 'error')
      renderNotes()
      syncControls()
    }
  }

  async function saveNote() {
    const scope = currentNoteScope()
    const textarea = $('learningNoteBody')
    const body = String(textarea?.value || '').trim()
    if (!scope) {
      setStatus('课时笔记尚未就绪，请等加载完成后再保存。', 'error')
      syncControls()
      return
    }
    if (state.loading) return
    const { itemId } = scope
    if (!body) {
      setStatus('请输入笔记内容。', 'error')
      textarea?.focus()
      return
    }
    if (body.length > 20000) {
      setStatus('笔记内容过长，请缩短后重试。', 'error')
      textarea?.focus()
      return
    }

    state.loading = true
    syncControls()
    setStatus('正在保存时间点笔记…')
    const timestampSeconds = activeSeconds()
    try {
      const payload = await api(`/v1/learning/items/${encodeURIComponent(itemId)}/notes`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ timestampSeconds, body }),
      })
      if (!sameNoteScope(scope)) return
      const note = payload?.note && typeof payload.note === 'object' ? payload.note : null
      if (!note || !publicId(note.id)) throw new LearningUiError('保存笔记的响应无效，请刷新后重试。')
      if (textarea) textarea.value = ''
      const notes = await loadNotesForItem(itemId)
      if (!sameNoteScope(scope)) return
      state.notesItemId = itemId
      state.notes = notes
      setStatus(`已保存 ${formatTime(note.timestampSeconds)} 的笔记。`, 'success')
      renderNotes()
    } catch (error) {
      if (sameNoteScope(scope)) setStatus(displayError(error, '无法保存时间点笔记，请重试。'), 'error')
    } finally {
      if (sameNoteScope(scope)) {
        state.loading = false
        syncControls()
      }
    }
  }

  async function deleteNote(noteIdValue, itemIdValue) {
    const noteId = publicId(noteIdValue)
    const scope = currentNoteScope()
    if (!scope || publicId(itemIdValue) !== scope.itemId || !noteId || !state.notes.some(note => publicId(note?.id) === noteId)) {
      setStatus('笔记所属课时已变化，请刷新后重试。', 'error')
      syncControls()
      return
    }
    if (state.loading) return
    const { itemId } = scope
    state.loading = true
    syncControls()
    setStatus('正在删除时间点笔记…')
    try {
      const payload = await api(`/v1/learning/notes/${encodeURIComponent(noteId)}/delete`, { method: 'POST' })
      if (publicId(payload?.noteId) !== noteId || payload?.deleted !== true) throw new LearningUiError('删除笔记的响应无效，请刷新后重试。')
      if (!sameNoteScope(scope)) return
      const notes = await loadNotesForItem(itemId)
      if (!sameNoteScope(scope)) return
      state.notesItemId = itemId
      state.notes = notes
      setStatus('时间点笔记已删除。', 'success')
      renderNotes()
    } catch (error) {
      if (sameNoteScope(scope)) setStatus(displayError(error, '无法删除时间点笔记，请重试。'), 'error')
    } finally {
      if (sameNoteScope(scope)) {
        state.loading = false
        syncControls()
      }
    }
  }

  function seekToNote(rawSeconds, rawItemId) {
    const itemId = publicId(rawItemId)
    if (!itemId || itemId !== state.notesItemId || itemId !== state.itemId || state.courseId !== selectedCourseId()) {
      setStatus('笔记所属课时已变化，请刷新后重试。', 'error')
      return
    }
    const seconds = safeSeconds(rawSeconds)
    const media = document.querySelector('.learning-player-media')
    if (!(media instanceof HTMLMediaElement)) {
      setStatus('请先开始本地播放，再跳转到指定时间点。', 'error')
      return
    }
    // A completion receipt can be pending while the current course already
    // exposes the next lesson and its notes. Never seek the prior element.
    if (publicId(media.dataset.learningItemId) !== itemId) {
      setStatus('当前播放器不是此笔记所属的课时，请先打开对应课时。', 'error')
      return
    }
    if (media.ended || media.error || media.readyState < 1) {
      setStatus('当前课时的播放已结束或尚未就绪，请打开课时后再跳转。', 'error')
      return
    }
    const ceiling = Number.isFinite(media.duration) && media.duration > 0 ? Math.max(0, media.duration - 0.25) : seconds
    media.currentTime = Math.min(seconds, ceiling)
    setStatus(`已跳转至 ${formatTime(seconds)}。`, 'success')
    updateTimestampPreview()
    try { media.focus({ preventScroll: true }) } catch (_) {}
  }

  function scheduleRefresh(delay = 100) {
    window.clearTimeout(state.refreshTimer)
    state.refreshTimer = window.setTimeout(() => { void refreshCurrent() }, delay)
  }

  function observeLearning() {
    const detail = $('learningCourseDetail')
    if (!detail || state.observer) return
    state.observer = new MutationObserver((records) => {
      const meaningful = records.some((record) => {
        if (record.type === 'attributes') return record.attributeName === 'class'
        if (record.target instanceof Element && record.target.closest('#learningSections')) return true
        return Array.from(record.addedNodes).some((node) => node instanceof Element && (node.matches('.learning-player-media') || node.querySelector?.('.learning-player-media')))
      })
      if (meaningful) scheduleRefresh(120)
      updateTimestampPreview()
    })
    state.observer.observe(detail, { childList: true, subtree: true, attributes: true, attributeFilter: ['class'] })
  }

  document.addEventListener('DOMContentLoaded', () => {
    installPanel()
    observeLearning()
    scheduleRefresh(140)
  })

  document.addEventListener('timeupdate', (event) => {
    if (event.target instanceof HTMLMediaElement && event.target.matches('.learning-player-media')) updateTimestampPreview()
  }, true)

  document.addEventListener('click', (event) => {
    const target = event.target
    if (!(target instanceof Element)) return
    const course = target.closest('[data-learning-course]')
    if (course) {
      const courseId = publicId(course.dataset.learningCourse)
      if (courseId && courseId === selectedCourseId()) adoptSelectedCourse(courseId)
      scheduleRefresh(160)
    }
  })

  window.addEventListener('beforeunload', () => {
    window.clearTimeout(state.refreshTimer)
    state.observer?.disconnect()
  })
})()
