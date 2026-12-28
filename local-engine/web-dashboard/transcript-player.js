(() => {
  'use strict'

  const mediaIdPattern = /^[a-f0-9]{16,64}$/
  const playbackPathPattern = /^\/v1\/media\/playback\/[A-Za-z0-9_-]{32,128}\/[a-f0-9]{16,64}$/
  const state = {
    media: null,
    mediaId: '',
    mediaType: '',
    requestedSeconds: 0,
    metadataReady: false,
    activeButton: null,
    segments: [],
    generation: 0,
    pending: null,
    observer: null,
    lifecycleObserver: null,
  }

  const $ = (id) => document.getElementById(id)

  function authHeaders(extra = {}) {
    const headers = { Accept: 'application/json', ...extra }
    const token = sessionStorage.getItem('galaxy.headless.token') || ''
    if (token) headers.Authorization = 'Bearer ' + token
    return headers
  }

  function publicMediaId(value) {
    const clean = String(value || '').trim().toLowerCase()
    return mediaIdPattern.test(clean) ? clean : ''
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
    if (hours) return hours + ':' + String(minutes).padStart(2, '0') + ':' + String(seconds).padStart(2, '0')
    return minutes + ':' + String(seconds).padStart(2, '0')
  }

  function mediaTitle(mediaId) {
    const node = document.querySelector('[data-transcript-media="' + mediaId + '"] strong')
    return String(node?.textContent || mediaId)
  }

  function installPlayer() {
    const content = document.querySelector('#transcriptView .transcript-content')
    if (!content || $('transcriptPlayer')) return

    const panel = document.createElement('section')
    panel.id = 'transcriptPlayer'
    panel.className = 'transcript-player'
    panel.setAttribute('aria-label', 'Transcript media player')

    const head = document.createElement('div')
    head.className = 'transcript-player-head'
    const copy = document.createElement('div')
    const title = document.createElement('strong')
    title.textContent = 'Player'
    const description = document.createElement('span')
    description.textContent = 'Click a transcript timestamp to open the indexed local media at that position.'
    copy.append(title, description)

    const status = document.createElement('div')
    status.id = 'transcriptPlayerStatus'
    status.className = 'transcript-player-status'
    status.setAttribute('aria-live', 'polite')
    status.textContent = 'Choose a transcript timestamp to begin.'

    head.append(copy, status)

    const stage = document.createElement('div')
    stage.id = 'transcriptPlayerStage'
    stage.className = 'transcript-player-stage is-hidden'

    panel.append(head, stage)
    content.insertBefore(panel, content.firstChild)
  }

  function setStatus(message, tone = '') {
    const node = $('transcriptPlayerStatus')
    if (!node) return
    node.textContent = String(message || '')
    node.dataset.tone = tone
  }

  function clearActiveSegment() {
    const previous = state.activeButton?.closest('.segment')
    if (previous) previous.classList.remove('is-active')
    if (state.activeButton) state.activeButton.removeAttribute('aria-current')
    state.activeButton = null
  }

  function collectSegments(mediaId = state.mediaId) {
    const clean = publicMediaId(mediaId)
    if (!clean) {
      state.segments = []
      clearActiveSegment()
      return
    }
    state.segments = Array.from(document.querySelectorAll('[data-transcript-seek]'))
      .filter((button) => publicMediaId(button.dataset.transcriptMediaId) === clean)
      .map((button) => {
        const start = safeSeconds(button.dataset.transcriptSeek)
        const rawEnd = Number(button.dataset.transcriptEnd)
        const end = Number.isFinite(rawEnd) && rawEnd > start ? rawEnd : start + 0.5
        return { button, start, end }
      })
      .sort((a, b) => a.start - b.start || a.end - b.end)
    clearActiveSegment()
  }

  function setActiveSegment(entry) {
    if (state.activeButton === entry?.button) return
    clearActiveSegment()
    if (!entry?.button) return
    state.activeButton = entry.button
    state.activeButton.setAttribute('aria-current', 'true')
    const row = state.activeButton.closest('.segment')
    if (row) {
      row.classList.add('is-active')
      row.scrollIntoView({ block: 'nearest', behavior: 'auto' })
    }
  }

  function syncActiveSegment(seconds) {
    const rows = state.segments
    if (!rows.length) {
      clearActiveSegment()
      return
    }
    let low = 0
    let high = rows.length - 1
    let candidate = -1
    while (low <= high) {
      const mid = Math.floor((low + high) / 2)
      if (rows[mid].start <= seconds) {
        candidate = mid
        low = mid + 1
      } else {
        high = mid - 1
      }
    }
    const entry = candidate >= 0 ? rows[candidate] : null
    setActiveSegment(entry && seconds < entry.end ? entry : null)
  }

  async function issuePlayback(mediaId, signal) {
    const response = await fetch('/v1/media/' + encodeURIComponent(mediaId) + '/playback-ticket', {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: '{}',
      cache: 'no-store',
      signal,
    })
    if (response.status === 401) throw new Error('Headless API requires a valid Bearer token')
    const payload = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(payload.error || 'Unable to create media playback ticket')
    const playback = payload?.playback && typeof payload.playback === 'object' ? payload.playback : null
    const returnedId = publicMediaId(playback?.mediaId)
    const mediaType = String(playback?.mediaType || '')
    const url = String(playback?.url || '')
    if (
      returnedId !== mediaId ||
      !['video', 'audio'].includes(mediaType) ||
      !playbackPathPattern.test(url)
    ) {
      throw new Error('Playback ticket response is invalid')
    }
    return { mediaType, url }
  }

  function transcriptVisible() {
    const view = $('transcriptView')
    return Boolean(view && !view.hidden && !view.classList.contains('is-hidden') &&
      !document.body.classList.contains('credential-context-switching') &&
      !document.documentElement.classList.contains('credential-cache-suspended'))
  }

  function stopPlayer({ keepStatus = false } = {}) {
    state.generation += 1
    const pending = state.pending
    state.pending = null
    pending?.abort()
    const media = state.media
    state.media = null
    state.mediaId = ''
    state.mediaType = ''
    state.requestedSeconds = 0
    state.metadataReady = false
    state.segments = []
    clearActiveSegment()
    if (media) {
      try { media.pause() } catch (_) {}
      media.removeAttribute('src')
      try { media.load() } catch (_) {}
      media.remove()
    }
    const stage = $('transcriptPlayerStage')
    if (stage) {
      stage.textContent = ''
      stage.classList.add('is-hidden')
    }
    if (!keepStatus) setStatus('Choose a transcript timestamp to begin.')
  }

  function transcriptCurrent(media, generation) {
    return state.media === media && state.generation === generation && transcriptVisible()
  }

  function failTranscriptPlayer(media, generation) {
    if (!transcriptCurrent(media, generation)) return
    // Invalidate before removing the failed element. Queued pause/error
    // events and rejected play promises from it cannot erase this error.
    stopPlayer({ keepStatus: true })
    setStatus('Playback stopped because the local media stream became unavailable or changed. Click a timestamp again to reopen the current file.', 'error')
  }

  function seekMounted(seconds) {
    const media = state.media
    if (!media) return false
    const generation = state.generation
    const target = safeSeconds(seconds)
    if (media.error) { failTranscriptPlayer(media, generation); return false }
    // Retain only the newest explicit timestamp while the mounted file is
    // still reading metadata. Do not seek/play or highlight an unready clock.
    state.requestedSeconds = target
    if (!state.metadataReady) return true
    try {
      if (Number.isFinite(media.duration) && media.duration > 0) {
        media.currentTime = Math.min(target, Math.max(0, media.duration - 0.05))
      } else {
        media.currentTime = target
      }
      syncActiveSegment(media.currentTime)
      const playAttempt = media.play()
      if (playAttempt && typeof playAttempt.catch === 'function') {
        playAttempt.catch(() => {
          if (!transcriptCurrent(media, generation)) return
          if (media.error) { failTranscriptPlayer(media, generation); return }
          setStatus(mediaTitle(state.mediaId) + ' · ready at ' + formatTime(target) + '. Press play to continue.')
        })
      }
      return true
    } catch (_) {
      failTranscriptPlayer(media, generation)
      return false
    }
  }

  function mountPlayer(mediaId, mediaType, playbackUrl, seconds) {
    const stage = $('transcriptPlayerStage')
    if (!stage) throw new Error('Transcript player surface is unavailable')
    stopPlayer({ keepStatus: true })

    const media = document.createElement(mediaType === 'audio' ? 'audio' : 'video')
    media.className = 'transcript-player-media'
    media.controls = true
    media.preload = 'metadata'
    media.setAttribute('playsinline', '')

    state.media = media
    state.mediaId = mediaId
    state.mediaType = mediaType
    state.requestedSeconds = safeSeconds(seconds)
    state.metadataReady = false
    collectSegments(mediaId)
    const generation = state.generation
    const current = () => transcriptCurrent(media, generation)
    const working = () => {
      if (!current()) return false
      if (media.error) { failTranscriptPlayer(media, generation); return false }
      return true
    }
    let lastClock = 0
    const preparing = () => setStatus(mediaTitle(mediaId) + ' · preparing playback…')
    media.addEventListener('loadedmetadata', () => {
      if (!working()) return
      state.metadataReady = true
      lastClock = media.currentTime
      seekMounted(state.requestedSeconds)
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
      if (!working()) return
      const now = media.currentTime
      syncActiveSegment(now)
      // A seek, ticket or play event alone is not a running media clock.
      if (state.metadataReady && !media.paused && !media.ended && !media.seeking && now > lastClock + .01) {
        setStatus(mediaTitle(mediaId) + ' · playing at ' + formatTime(now), 'success')
      }
      lastClock = now
    })
    media.addEventListener('seeking', () => {
      if (!working()) return
      lastClock = media.currentTime
      setStatus(mediaTitle(mediaId) + ' · seeking…')
    })
    media.addEventListener('seeked', () => {
      if (!working()) return
      lastClock = media.currentTime
      syncActiveSegment(lastClock)
      if (media.paused) setStatus(mediaTitle(mediaId) + ' · paused at ' + formatTime(lastClock))
      else preparing()
    })
    for (const event of ['waiting', 'stalled']) media.addEventListener(event, () => {
      if (working() && !media.paused) setStatus(mediaTitle(mediaId) + ' · buffering…')
    })
    media.addEventListener('pause', () => {
      if (working() && !media.ended && state.metadataReady) setStatus(mediaTitle(mediaId) + ' · paused at ' + formatTime(media.currentTime))
    })
    media.addEventListener('ended', () => {
      if (working() && media.ended) {
        clearActiveSegment()
        setStatus(mediaTitle(mediaId) + ' · playback complete', 'success')
      }
    })
    media.addEventListener('error', () => failTranscriptPlayer(media, generation))

    stage.textContent = ''
    stage.appendChild(media)
    stage.classList.remove('is-hidden')
    media.src = playbackUrl
    media.load()
  }

  async function openAtTimestamp(button) {
    if (!transcriptVisible()) return
    installPlayer()
    const mediaId = publicMediaId(button?.dataset?.transcriptMediaId)
    const seconds = safeSeconds(button?.dataset?.transcriptSeek)
    if (!mediaId) {
      setStatus('This transcript row is not linked to a playable Library item.', 'error')
      return
    }
    if (state.media && state.mediaId === mediaId && !state.media.error) {
      seekMounted(seconds)
      return
    }
    // An explicit timestamp activation can reopen an unavailable media item.
    // A failed player never requests another ticket on its own.
    if (state.media || state.pending) stopPlayer({ keepStatus: true })

    const generation = ++state.generation
    const pending = new AbortController()
    state.pending = pending
    setStatus('Preparing secure local playback…')
    try {
      const playback = await issuePlayback(mediaId, pending.signal)
      if (generation !== state.generation || state.pending !== pending) return
      if (!transcriptVisible()) { stopPlayer(); return }
      state.pending = null
      mountPlayer(mediaId, playback.mediaType, playback.url, seconds)
    } catch (error) {
      if (generation !== state.generation || state.pending !== pending) return
      if (!transcriptVisible()) { stopPlayer(); return }
      state.pending = null
      setStatus(error instanceof Error ? error.message : 'Unable to open local media.', 'error')
    }
  }

  // The Library is a separate, modeless preview surface. It never writes a
  // transcript/course/music position or requests a source URL from the user.
  // Only the existing same-origin indexed-media playback ticket is used.
  const library = { generation: 0, session: null, observer: null }
  const LIBRARY_TICKET_WAIT = 15000
  const LIBRARY_METADATA_WAIT = 20000

  function libraryVisible() {
    const view = $('libraryView')
    return Boolean(view && !view.hidden && !view.classList.contains('is-hidden') &&
      !document.body.classList.contains('credential-context-switching') &&
      !document.documentElement.classList.contains('credential-cache-suspended'))
  }

  function libraryCurrent(session) {
    return library.session === session && session.generation === library.generation && libraryVisible()
  }

  function libraryStatus(session, message, tone = '') {
    if (!libraryCurrent(session)) return
    const node = $('libraryPreviewStatus')
    if (node.textContent !== message) node.textContent = message
    node.dataset.tone = tone
  }

  function releaseLibraryMedia(session) {
    clearTimeout(session.ticketTimer)
    clearTimeout(session.metadataTimer)
    session.controller.abort()
    const media = session.media
    session.media = null
    if (media) {
      try { media.pause() } catch (_) {}
      media.removeAttribute('src')
      try { media.load() } catch (_) {}
      media.remove()
    }
    $('libraryPreviewStage').replaceChildren()
    $('libraryPreviewStage').hidden = true
  }

  function closeLibraryPreview({ returnFocus = false } = {}) {
    const session = library.session
    if (!session) return
    const panel = $('libraryPreview')
    const ownsFocus = panel.contains(document.activeElement)
    library.session = null
    ++library.generation
    releaseLibraryMedia(session)
    panel.hidden = true
    $('libraryPreviewRetry').hidden = true
    $('libraryPreviewName').textContent = ''
    $('libraryPreviewStatus').textContent = ''
    delete $('libraryPreviewStatus').dataset.tone
    if (returnFocus && ownsFocus && libraryVisible()) {
      // A list/filter refresh may have replaced the original row.
      const opener = Array.from(document.querySelectorAll('#libraryBody [data-library-preview]'))
        .find((button) => button.dataset.libraryPreview === session.mediaId && !button.disabled && button.getClientRects().length)
      const fallback = $('librarySearch')
      const target = opener || (fallback?.getClientRects().length ? fallback : null)
      target?.focus()
    }
  }

  function libraryFailure(session, message) {
    if (!libraryCurrent(session)) return
    const focusedMedia = session.media !== null && document.activeElement === session.media
    releaseLibraryMedia(session)
    session.failed = true
    libraryStatus(session, message, 'error')
    const retry = $('libraryPreviewRetry')
    retry.hidden = false
    // Native controls retarget keyboard focus to their media host. Removing
    // a failed focused host can drop focus onto BODY; hand it to the real
    // recovery action, without stealing focus from another surface.
    const focused = document.activeElement
    if (focusedMedia && libraryCurrent(session) &&
        (!focused || focused === document.body || focused === document.documentElement)) retry.focus()
  }

  function mountLibraryMedia(session, playback) {
    if (!libraryCurrent(session) || session.failed) return
    // Do not accept an inconsistent type or a response URL for another ID.
    if (playback.mediaType !== session.mediaType || !playback.url.endsWith('/' + session.mediaId)) {
      throw new Error('Playback ticket response is invalid')
    }
    const media = document.createElement(playback.mediaType === 'audio' ? 'audio' : 'video')
    media.className = 'library-preview-media'
    media.controls = true
    media.preload = 'metadata'
    media.setAttribute('playsinline', '')
    media.setAttribute('aria-label', '本地媒体播放器：' + session.title)
    session.media = media
    const current = () => libraryCurrent(session) && session.media === media && !session.failed
    let lastClock = 0
    let metadataReady = false

    media.addEventListener('loadedmetadata', () => {
      if (!current()) return
      clearTimeout(session.metadataTimer)
      metadataReady = true
      lastClock = media.currentTime
      // Metadata/ticket success is not successful playback.
      if (media.paused) libraryStatus(session, '已就绪，点击播放器的播放键开始。')
    }, { once: true })
    media.addEventListener('play', () => {
      if (!current()) return
      lastClock = media.currentTime
      libraryStatus(session, '正在准备播放…')
    })
    media.addEventListener('playing', () => {
      if (!current()) return
      lastClock = media.currentTime
    })
    media.addEventListener('timeupdate', () => {
      if (!current()) return
      const now = media.currentTime
      // A seek or a resolved play promise is not evidence of a running clock.
      if (metadataReady && !media.paused && !media.ended && !media.seeking && now > lastClock + .01) {
        libraryStatus(session, '正在播放', 'success')
      }
      lastClock = now
    })
    media.addEventListener('pause', () => {
      if (current() && !media.ended && metadataReady) libraryStatus(session, '已暂停')
    })
    for (const event of ['waiting', 'stalled']) media.addEventListener(event, () => {
      if (current() && !media.paused) {
        libraryStatus(session, '正在缓冲…')
      }
    })
    media.addEventListener('seeking', () => {
      if (!current()) return
      lastClock = media.currentTime
      libraryStatus(session, '正在跳转…')
    })
    media.addEventListener('seeked', () => {
      if (!current()) return
      lastClock = media.currentTime
      libraryStatus(session, media.paused ? '已暂停' : '正在准备播放…')
    })
    media.addEventListener('ended', () => {
      if (current() && media.ended) libraryStatus(session, '播放完毕', 'success')
    })
    media.addEventListener('error', () => {
      if (current()) libraryFailure(session, '无法播放此本地文件。请检查文件是否仍然可用、浏览器是否支持此格式，或重新打开预览。')
    })

    const stage = $('libraryPreviewStage')
    stage.replaceChildren(media)
    stage.hidden = false
    libraryStatus(session, '正在读取媒体信息…')
    session.metadataTimer = setTimeout(() => {
      if (current() && !metadataReady) libraryFailure(session, '读取媒体信息超时。请检查文件，或重新打开预览。')
    }, LIBRARY_METADATA_WAIT)
    media.src = playback.url
    media.load()
    // There is deliberately no autoplay, no automatic seek, and no call
    // to play(). The browser's real playback controls own user interaction.
  }

  async function openLibraryPreview(item, { moveFocus = true } = {}) {
    if (!libraryVisible() || !item.mediaId || !['audio', 'video'].includes(item.mediaType)) return
    if (library.session?.mediaId === item.mediaId && libraryCurrent(library.session) && !library.session.failed) {
      if (moveFocus) $('libraryPreviewTitle').focus()
      return
    }
    closeLibraryPreview()
    // Cancel the old transcript session, including its pending ticket before
    // it can mount a hidden/autoplaying player. Timestamp behavior is unchanged.
    stopPlayer()
    const session = {
      ...item, generation: ++library.generation, controller: new AbortController(),
      media: null, ticketTimer: 0, metadataTimer: 0, failed: false,
    }
    library.session = session
    $('libraryPreviewName').textContent = item.title
    $('libraryPreview').hidden = false
    $('libraryPreviewRetry').hidden = true
    libraryStatus(session, '正在准备本地预览…')
    if (moveFocus) {
      // Explicit activation brings the stable player heading to the start
      // of the viewport before its asynchronously loaded video expands.
      // No later media event scrolls or steals the user's focus.
      $('libraryPreviewTitle').focus({ preventScroll: true })
      $('libraryPreview').scrollIntoView({ block: 'start', behavior: 'auto' })
    }
    session.ticketTimer = setTimeout(() => {
      libraryFailure(session, '准备预览超时，请重新打开。')
    }, LIBRARY_TICKET_WAIT)
    try {
      const playback = await issuePlayback(item.mediaId, session.controller.signal)
      clearTimeout(session.ticketTimer)
      if (!libraryCurrent(session) || session.failed) return
      mountLibraryMedia(session, playback)
    } catch (error) {
      clearTimeout(session.ticketTimer)
      if (!libraryCurrent(session) || session.failed) return
      const authentication = error instanceof Error && error.message === 'Headless API requires a valid Bearer token'
      // Never expose a raw ticket, path, server detail or bearer in the UI.
      libraryFailure(session, authentication ? '连接认证已失效，请重新连接后再预览。' : '无法准备本地预览。请检查文件是否仍然可用，或重新打开。')
    }
  }

  function observeLibraryLifecycle() {
    const view = $('libraryView')
    if (!view || library.observer) return
    library.observer = new MutationObserver(() => {
      if (library.session && !libraryVisible()) closeLibraryPreview()
    })
    for (const node of [view, document.body, document.documentElement]) {
      library.observer.observe(node, { attributes: true, attributeFilter: ['class', 'hidden', 'inert'] })
    }
    $('libraryPreviewClose').addEventListener('click', () => closeLibraryPreview({ returnFocus: true }))
    $('libraryPreview').addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !document.fullscreenElement) {
        event.preventDefault()
        closeLibraryPreview({ returnFocus: true })
      }
    })
    $('libraryPreviewRetry').addEventListener('click', () => {
      const old = library.session
      if (old?.failed) void openLibraryPreview({ mediaId: old.mediaId, mediaType: old.mediaType, title: old.title })
    })
  }

  function observeTranscriptResults() {
    const results = $('transcriptResults')
    if (!results || state.observer) return
    state.observer = new MutationObserver(() => {
      if (state.mediaId) collectSegments(state.mediaId)
    })
    state.observer.observe(results, { childList: true, subtree: true })
  }

  function observeTranscriptLifecycle() {
    const view = $('transcriptView')
    if (!view || state.lifecycleObserver) return
    // All dashboard routes, including optional views, use the actual view
    // visibility class. Stop even if the departure has no navigation button.
    state.lifecycleObserver = new MutationObserver(() => {
      if ((state.media || state.pending) && !transcriptVisible()) stopPlayer()
    })
    for (const node of [view, document.body, document.documentElement]) {
      state.lifecycleObserver.observe(node, { attributes: true, attributeFilter: ['class', 'hidden'] })
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    installPlayer()
    observeTranscriptResults()
    observeTranscriptLifecycle()
    observeLibraryLifecycle()
  })

  document.addEventListener('click', (event) => {
    const target = event.target
    if (!(target instanceof Element)) return

    const preview = target.closest('#libraryBody [data-library-preview]')
    if (preview && !preview.disabled) {
      const mediaId = publicMediaId(preview.dataset.libraryPreview)
      const mediaType = preview.dataset.libraryMediaType
      const title = String(preview.closest('tr')?.querySelector('.title-primary')?.textContent || mediaId)
      if (mediaId) void openLibraryPreview({ mediaId, mediaType, title })
      return
    }
    const timestamp = target.closest('[data-transcript-seek]')
    if (timestamp) {
      event.preventDefault()
      closeLibraryPreview()
      void openAtTimestamp(timestamp)
      return
    }

    const mediaChoice = target.closest('[data-transcript-media]')
    if (mediaChoice) {
      const nextId = publicMediaId(mediaChoice.dataset.transcriptMedia)
      if (state.media && nextId && nextId !== state.mediaId) stopPlayer()
    }
  })

  window.addEventListener('pagehide', () => closeLibraryPreview())
  window.addEventListener('pagehide', () => {
    if (state.media || state.pending) stopPlayer()
  })
  window.addEventListener('beforeunload', () => {
    state.observer?.disconnect()
    state.lifecycleObserver?.disconnect()
    library.observer?.disconnect()
    closeLibraryPreview()
    stopPlayer({ keepStatus: true })
  })
})()
