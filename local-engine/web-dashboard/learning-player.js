(() => {
  'use strict'

  const $ = (id) => document.getElementById(id)
  const idPattern = /^[a-f0-9]{32}$/
  const playbackPathPattern = /^\/v1\/learning\/playback\/[A-Za-z0-9_-]{32,128}\/[a-f0-9]{32}$/
  const PROGRESS_INTERVAL_SECONDS = 10
  const state = {
    courseId: '',
    resume: null,
    retry: null,
    refreshTimer: 0,
    observer: null,
    media: null,
    loading: false,
    activeItemId: '',
    activeTitle: '',
    lastSavedSeconds: 0,
    lastQueuedSeconds: 0,
    saveChain: Promise.resolve(),
    suppressProgress: false,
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

  function selectedCourseId() {
    const value = String(document.querySelector('[data-learning-course].is-selected')?.dataset.learningCourse || '').trim().toLowerCase()
    return idPattern.test(value) ? value : ''
  }

  function publicId(value) {
    const clean = String(value || '').trim().toLowerCase()
    return idPattern.test(clean) ? clean : ''
  }

  function safeSeconds(value) {
    const seconds = Number(value)
    return Number.isFinite(seconds) && seconds > 0 ? seconds : 0
  }

  function formatTime(value) {
    const total = Math.max(0, Math.floor(safeSeconds(value)))
    const hours = Math.floor(total / 3600)
    const minutes = Math.floor((total % 3600) / 60)
    const seconds = total % 60
    if (hours) return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
    return `${minutes}:${String(seconds).padStart(2, '0')}`
  }

  function installPanel() {
    const detail = $('learningCourseDetail')
    if (!detail || $('learningPlayerPanel')) return
    const panel = document.createElement('section')
    panel.id = 'learningPlayerPanel'
    panel.className = 'learning-player-panel'
    panel.innerHTML = `
      <div class="learning-player-head">
        <div>
          <h3>继续学习</h3>
          <p>从已保存进度继续播放最近未完成的本地视频或音频。</p>
        </div>
        <button class="button primary" id="learningPlayerAction" type="button" disabled>继续</button>
      </div>
      <div id="learningPlayerStatus" class="learning-player-status" aria-live="polite">请选择课程以继续学习。</div>
      <div id="learningPlayerStage" class="learning-player-stage is-hidden"></div>`
    const sections = $('learningSections')
    if (sections && sections.parentNode === detail) detail.insertBefore(panel, sections)
    else detail.appendChild(panel)
    $('learningPlayerAction')?.addEventListener('click', () => startPlayback())
  }

  function setStatus(message, tone = '') {
    const node = $('learningPlayerStatus')
    if (!node) return
    node.textContent = String(message || '')
    node.dataset.tone = tone
  }

  function setAction(label, enabled) {
    const button = $('learningPlayerAction')
    if (!button) return
    button.textContent = label
    button.disabled = !enabled || state.loading
  }

  function activeProgressSnapshot(completed = false) {
    const media = state.media
    const itemId = publicId(state.activeItemId)
    // A seek immediately changes currentTime, before any new sample has
    // decoded. Never save an unfulfilled seek, a failed stream or a fake end.
    if (!media || !itemId || media.error || media.seeking || media.readyState < 2 ||
        (completed && !media.ended)) return null
    const seconds = safeSeconds(media.currentTime)
    return { media, itemId, seconds, completed: Boolean(completed) }
  }

  function currentProgress(snapshot) {
    return state.media === snapshot.media && publicId(state.activeItemId) === snapshot.itemId
  }

  async function writeProgress(snapshot, { keepalive = false } = {}) {
    const response = await fetch(`/v1/learning/items/${encodeURIComponent(snapshot.itemId)}/progress`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ progressSeconds: snapshot.seconds, completed: snapshot.completed }),
      cache: 'no-store',
      keepalive: Boolean(keepalive),
    })
    if (response.status === 401) throw requestError(401)
    const payload = await response.json().catch(() => ({}))
    if (!response.ok) throw requestError(response.status)
    return payload
  }

  function queueProgress(completed = false, { force = false, keepalive = false } = {}) {
    const snapshot = activeProgressSnapshot(completed)
    if (!snapshot) return Promise.resolve(false)
    const distance = Math.abs(snapshot.seconds - state.lastQueuedSeconds)
    if (!completed && !force && distance < PROGRESS_INTERVAL_SECONDS) return Promise.resolve(false)
    state.lastQueuedSeconds = snapshot.seconds

    if (keepalive) {
      return writeProgress(snapshot, { keepalive: true })
        .then(() => {
          if (currentProgress(snapshot)) state.lastSavedSeconds = snapshot.seconds
          return true
        })
        .catch(() => {
          if (currentProgress(snapshot)) state.lastQueuedSeconds = state.lastSavedSeconds
          return false
        })
    }

    const task = async () => {
      try {
        await writeProgress(snapshot)
        if (currentProgress(snapshot)) state.lastSavedSeconds = snapshot.seconds
        return true
      } catch (_) {
        if (currentProgress(snapshot)) {
          state.lastQueuedSeconds = state.lastSavedSeconds
          if (state.media && !state.media.error) setStatus('播放将继续，但进度未能保存。', 'error')
        }
        return false
      }
    }
    state.saveChain = state.saveChain.catch(() => false).then(task)
    return state.saveChain
  }

  function flushProgressKeepalive() {
    const snapshot = activeProgressSnapshot(false)
    if (!snapshot) return
    state.lastQueuedSeconds = snapshot.seconds
    void writeProgress(snapshot, { keepalive: true })
      .then(() => {
        if (currentProgress(snapshot)) state.lastSavedSeconds = snapshot.seconds
      })
      .catch(() => {})
  }

  function stopMedia({ save = true } = {}) {
    if (save) void queueProgress(false, { force: true })
    const media = state.media
    state.suppressProgress = true
    state.media = null
    state.activeItemId = ''
    state.activeTitle = ''
    if (media) {
      try { media.pause() } catch (_) {}
      media.removeAttribute('src')
      try { media.load() } catch (_) {}
      media.remove()
    }
    state.suppressProgress = false
    const stage = $('learningPlayerStage')
    if (stage) {
      stage.textContent = ''
      stage.classList.add('is-hidden')
    }
  }

  function actionableResume() {
    const resume = state.resume
    if (!resume || typeof resume !== 'object') return null
    const item = resume.item && typeof resume.item === 'object' ? resume.item : null
    const mediaId = publicId(item?.mediaId)
    const itemId = publicId(item?.id)
    const mediaType = String(item?.mediaType || '').toLowerCase()
    const resumeState = String(resume.state || '')
    if (!item || !mediaId || !itemId || !['video', 'audio'].includes(mediaType) || !['resume', 'start'].includes(resumeState)) return null
    return { item, mediaId, itemId, mediaType, resumeState }
  }

  function currentRetry() {
    const retry = state.retry
    return retry && retry.courseId === state.courseId && retry.courseId === selectedCourseId() ? retry : null
  }

  function renderResume() {
    const retry = currentRetry()
    if (retry) {
      setAction('重试课时', true)
      setStatus(retry.message, 'error')
      return
    }
    const resume = state.resume
    if (!resume || typeof resume !== 'object') {
      setAction('继续', false)
      setStatus('暂时无法获取续播状态。')
      return
    }
    const target = actionableResume()
    if (target) {
      const title = String(target.item.title || '课时')
      if (target.resumeState === 'resume') {
        const progress = safeSeconds(resume.progressSeconds)
        setAction(`继续 · ${formatTime(progress)}`, true)
        setStatus(`${title} · 上次保存于 ${formatTime(progress)}`)
      } else {
        setAction('开始课程', true)
        setStatus(`${title} · 准备就绪`)
      }
      return
    }
    const resumeState = String(resume.state || '')
    if (resumeState === 'completed') {
      setAction('已完成', false)
      setStatus('所有可用的本地课时均已完成。', 'success')
    } else if (resumeState === 'empty') {
      setAction('不可用', false)
      setStatus('本课程暂无可播放的本地视频或音频。')
    } else {
      setAction('继续', false)
      setStatus('本课程暂无安全可用的续播目标。')
    }
  }

  async function refreshCurrent() {
    installPanel()
    const courseId = selectedCourseId()
    if (!courseId) {
      state.courseId = ''
      state.resume = null
      state.retry = null
      stopMedia()
      renderResume()
      return
    }
    try {
      const payload = await api(`/v1/learning/courses/${encodeURIComponent(courseId)}/resume`)
      if (courseId !== selectedCourseId()) return
      if (state.courseId && state.courseId !== courseId) {
        stopMedia()
        state.retry = null
      }
      state.courseId = courseId
      state.resume = payload?.resume && typeof payload.resume === 'object' ? payload.resume : null
      if (!state.media) renderResume()
    } catch (error) {
      if (courseId !== selectedCourseId()) return
      if (state.courseId !== courseId) state.retry = null
      state.courseId = courseId
      state.resume = null
      stopMedia()
      if (currentRetry()) renderResume()
      else {
        setAction('继续', false)
        setStatus(displayError(error, '无法获取课程续播位置，请重试。'), 'error')
      }
    }
  }

  async function issuePlayback(mediaId) {
    const payload = await api(`/v1/learning/media/${encodeURIComponent(mediaId)}/playback-ticket`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    })
    const playback = payload?.playback && typeof payload.playback === 'object' ? payload.playback : null
    const url = String(playback?.url || '')
    if (publicId(playback?.mediaId) !== mediaId || !playbackPathPattern.test(url)) {
      throw new LearningUiError('播放凭证响应无效，请重试。')
    }
    return url
  }

  async function completePlayback(media) {
    if (state.media !== media || state.suppressProgress || media.error || media.seeking || !media.ended) return
    setStatus('正在保存课时完成状态…')
    const saved = await queueProgress(true, { force: true })
    if (state.media !== media) return
    if (!saved) {
      setStatus('课时已播放结束，但完成状态未能保存。请重新加载或播放后重试。', 'error')
      setAction('继续', false)
      return
    }
    setStatus('课时已完成，正在查找下一课时…', 'success')
    stopMedia({ save: false })
    state.resume = null
    await refreshCurrent()
  }

  function failLearningMedia(media, target, courseId) {
    if (state.media !== media) return
    // Capture only an acknowledged safe position; a failed seek may have
    // changed currentTime by minutes. Invalidate the old element before its
    // queued pause/play promises can overwrite the error or persist that seek.
    const seconds = state.lastSavedSeconds
    stopMedia({ save: false })
    if (courseId !== state.courseId || courseId !== selectedCourseId()) return
    state.retry = { courseId, target, seconds,
      message: '本地媒体流不可用或已变化，播放已停止。请重试以重新打开本课时。' }
    renderResume()
  }

  function mountMedia(target, playbackUrl, startSeconds) {
    const stage = $('learningPlayerStage')
    if (!stage) throw new LearningUiError('播放器暂不可用，请重试。')
    stopMedia()
    const media = document.createElement(target.mediaType === 'audio' ? 'audio' : 'video')
    media.className = 'learning-player-media'
    media.dataset.learningItemId = target.itemId
    media.controls = true
    media.preload = 'metadata'
    media.setAttribute('playsinline', '')
    const courseId = state.courseId
    let lastClock = startSeconds
    let metadataReady = false
    const current = () => state.media === media
    const working = () => {
      if (!current()) return false
      if (media.error) { failLearningMedia(media, target, courseId); return false }
      return true
    }
    const preparing = () => setStatus(`${state.activeTitle || '课时'} · 正在准备播放…`)
    state.activeItemId = target.itemId
    state.activeTitle = String(target.item.title || '课时')
    state.lastSavedSeconds = startSeconds
    state.lastQueuedSeconds = startSeconds
    media.addEventListener('loadedmetadata', () => {
      if (!working()) return
      metadataReady = true
      lastClock = media.currentTime
      if (!startSeconds || !Number.isFinite(media.duration) || media.duration <= 0) return
      const ceiling = Math.max(0, media.duration - 0.25)
      media.currentTime = Math.min(startSeconds, ceiling)
    }, { once: true })
    media.addEventListener('play', () => {
      if (!working()) return
      lastClock = media.currentTime
      preparing()
    })
    media.addEventListener('playing', () => {
      if (working()) lastClock = media.currentTime
    })
    media.addEventListener('timeupdate', () => {
      if (!working() || state.suppressProgress) return
      const now = media.currentTime
      if (metadataReady && media.readyState >= 2 && !media.paused && !media.ended &&
          !media.seeking && now > lastClock + .01) {
        setStatus(`${state.activeTitle || '课时'} · 正在本地播放`, 'success')
      }
      lastClock = now
      void queueProgress(false)
    })
    media.addEventListener('seeking', () => {
      if (!working()) return
      lastClock = media.currentTime
      setStatus(`${state.activeTitle || '课时'} · 正在跳转…`)
    })
    media.addEventListener('seeked', () => {
      if (!working() || state.suppressProgress) return
      lastClock = media.currentTime
      if (!media.paused) preparing()
      else setStatus(`${state.activeTitle || '课时'} · 已暂停`)
      void queueProgress(false, { force: true })
    })
    for (const event of ['waiting', 'stalled']) media.addEventListener(event, () => {
      if (working() && !media.paused) setStatus(`${state.activeTitle || '课时'} · 缓冲中…`)
    })
    media.addEventListener('pause', () => {
      if (!working() || state.suppressProgress || media.ended || media.seeking) return
      if (metadataReady) setStatus(`${state.activeTitle || '课时'} · 已暂停`)
      void queueProgress(false, { force: true }).then((saved) => {
        if (saved && current() && !media.error && media.paused && !media.ended && !media.seeking) {
          setStatus(`${state.activeTitle || '课时'} · 已暂停 · 进度已保存`)
        }
      })
    })
    media.addEventListener('ended', () => {
      if (working()) void completePlayback(media)
    })
    media.addEventListener('error', () => failLearningMedia(media, target, courseId))
    stage.textContent = ''
    stage.appendChild(media)
    stage.classList.remove('is-hidden')
    state.media = media
    media.src = playbackUrl
    media.load()
    return media
  }

  async function startPlayback() {
    if (state.loading) return
    const retry = currentRetry()
    const target = retry?.target || actionableResume()
    const launchCourseId = state.courseId
    if (!target || !launchCourseId) {
      renderResume()
      return
    }
    const startSeconds = retry ? safeSeconds(retry.seconds) : target.resumeState === 'resume' ? safeSeconds(state.resume?.progressSeconds) : 0
    state.loading = true
    setAction(retry || target.resumeState === 'resume' ? '正在打开…' : '正在开始…', false)
    setStatus('正在准备安全本地播放流…')
    try {
      const playbackUrl = await issuePlayback(target.mediaId)
      if (launchCourseId !== state.courseId || launchCourseId !== selectedCourseId()) return
      if (retry ? currentRetry() !== retry : target.mediaId !== publicId(state.resume?.item?.mediaId) ||
          target.itemId !== publicId(state.resume?.item?.id)) return
      state.retry = null
      const media = mountMedia(target, playbackUrl, startSeconds)
      setAction('播放中', false)
      setStatus(`${String(target.item.title || '课时')} · 正在准备播放…`)
      try {
        await media.play()
      } catch (_) {
        if (state.media !== media) return
        if (media.error) failLearningMedia(media, target, launchCourseId)
        else setStatus('播放器已就绪，点击播放键开始。')
      }
    } catch (error) {
      if (launchCourseId === state.courseId && launchCourseId === selectedCourseId()) {
        state.retry = { courseId: launchCourseId, target, seconds: startSeconds,
          message: (displayError(error, '无法开始本地播放，请重试。')) + ' 请重试以重新打开本课时。' }
        renderResume()
      }
    } finally {
      state.loading = false
      if (state.media) setAction('播放中', false)
      else renderResume()
    }
  }

  function scheduleRefresh(delay = 80) {
    window.clearTimeout(state.refreshTimer)
    state.refreshTimer = window.setTimeout(refreshCurrent, delay)
  }

  function observeLearning() {
    const sections = $('learningSections')
    if (!sections || state.observer) return
    state.observer = new MutationObserver(() => scheduleRefresh())
    state.observer.observe(sections, { childList: true, subtree: true })
  }

  document.addEventListener('DOMContentLoaded', () => {
    installPanel()
    observeLearning()
  })

  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') flushProgressKeepalive()
  })

  document.addEventListener('click', (event) => {
    const target = event.target
    if (!(target instanceof Element)) return
    const course = target.closest('[data-learning-course]')
    if (course) {
      const nextCourseId = publicId(course.dataset.learningCourse)
      if (nextCourseId && nextCourseId !== state.courseId) {
        if (state.media) stopMedia()
        state.retry = null
      }
      scheduleRefresh(140)
      return
    }
    const navItem = target.closest('.sidebar .nav-item')
    if (navItem && !navItem.matches('[data-learning-view]') && state.media) stopMedia()
  })

  window.addEventListener('beforeunload', () => {
    window.clearTimeout(state.refreshTimer)
    state.observer?.disconnect()
    flushProgressKeepalive()
    stopMedia({ save: false })
  })
})()
