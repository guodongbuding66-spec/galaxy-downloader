(() => {
  'use strict'

  const $ = (id) => document.getElementById(id)
  const idPattern = /^[a-f0-9]{16,64}$/
  const queueIdPattern = /^[a-f0-9]{32}$/
  const playbackPathPattern = /^\/v1\/music\/playback\/[A-Za-z0-9_-]{32,128}\/[a-f0-9]{16,64}$/
  const PROGRESS_INTERVAL_SECONDS = 10
  const MAX_LYRICS_ROWS = 5000

  const state = {
    songs: [],
    queue: [],
    player: { currentMediaId: '', repeatMode: 'off', shuffle: false, volume: 1 },
    query: '',
    favoritesOnly: false,
    currentSong: null,
    audio: null,
    loading: false,
    lastSavedSeconds: 0,
    lastQueuedSeconds: 0,
    saveChain: Promise.resolve(),
    immediateProgress: new Set(),
    volumeTimer: 0,
    session: null,
    failure: null,
    operation: null,
    viewEpoch: 0,
    viewOpen: false,
    loadEpoch: 0,
  }

  const esc = (value) => String(value ?? '').replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]))

  function mediaId(value) {
    const clean = String(value || '').trim().toLowerCase()
    return idPattern.test(clean) ? clean : ''
  }

  function credentialStamp() {
    try {
      if (document.body?.classList.contains('credential-context-switching') ||
          sessionStorage.getItem('galaxy.headless.pending-token') !== null) return null
      return {
        token: sessionStorage.getItem('galaxy.headless.token') || '',
        context: sessionStorage.getItem('galaxy.headless.connection-context'),
      }
    } catch { return null }
  }

  function sameCredential(stamp) {
    const live = credentialStamp()
    return Boolean(stamp && live && live.token === stamp.token && live.context === stamp.context)
  }

  function operationCurrent(operation) {
    return state.operation === operation && operation.viewEpoch === state.viewEpoch && sameCredential(operation.credential)
  }

  function beginOperation() {
    const credential = credentialStamp()
    if (!credential || state.loading) return null
    ++state.loadEpoch
    $('musicRefreshButton').disabled = false
    const operation = { credential, viewEpoch: state.viewEpoch }
    state.operation = operation
    state.loading = true
    renderQueue()
    return operation
  }

  function endOperation(operation) {
    if (!operation || state.operation !== operation) return
    state.operation = null
    state.loading = false
    renderQueue()
    if (state.viewOpen && operation.viewEpoch !== state.viewEpoch && sameCredential(operation.credential)) {
      void loadMusic({ prepareCurrent: false })
    }
  }

  function sessionCurrent(session) {
    return Boolean(session && !session.navigationPending && state.session === session && state.audio === session.audio &&
      session.audio.dataset.mediaId === session.id && mediaId(state.player.currentMediaId) === session.id &&
      sameCredential(session.credential))
  }

  class MusicUiError extends Error {}

  function requestError(status) {
    const messages = {
      400: '请求参数不正确，请检查后重试。',
      401: '连接认证已失效，请重新连接。',
      403: '无权执行此操作，请检查权限。',
      404: '所选资源已不可用，请刷新后重试。',
      409: '资源状态已变化，请刷新后重试。',
      415: '不支持当前音频格式。',
      429: '请求过于频繁，请稍后重试。',
    }
    return new MusicUiError(messages[status] || `请求失败（HTTP ${status}），请稍后重试。`)
  }

  function displayError(error, fallback) {
    return error instanceof MusicUiError ? error.message : fallback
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
    if (response.status === 401) {
      $('credentialsPanel')?.classList.remove('is-hidden')
      throw requestError(401)
    }
    const payload = await response.json().catch(() => ({}))
    if (!response.ok) throw requestError(response.status)
    return payload
  }

  function postJson(path, payload = {}) {
    return api(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
  }

  function setStatus(message, tone = '') {
    const node = $('musicStatus')
    if (!node) return
    // Playback failure remains visible through late pause/save/load results.
    node.textContent = state.failure ? state.failure.message : String(message || '')
    node.dataset.tone = state.failure ? 'error' : tone
  }

  function showError(message) {
    const notice = $('errorNotice')
    if (!notice) return
    $('errorText').textContent = message || ''
    notice.classList.toggle('is-hidden', !message)
  }

  function formatDuration(value) {
    const total = Math.max(0, Math.floor(Number(value) || 0))
    if (!total) return '—'
    const hours = Math.floor(total / 3600)
    const minutes = Math.floor((total % 3600) / 60)
    const seconds = total % 60
    return hours
      ? `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
      : `${minutes}:${String(seconds).padStart(2, '0')}`
  }

  function installSurface() {
    if (!$('musicNavButton')) {
      const nav = document.querySelector('.sidebar nav')
      const button = document.createElement('button')
      button.id = 'musicNavButton'
      button.className = 'nav-item'
      button.type = 'button'
      button.dataset.musicView = 'music'
      button.textContent = '音乐库'
      const library = document.querySelector('[data-view="library"]')
      if (nav && library?.parentNode === nav) library.insertAdjacentElement('afterend', button)
      else nav?.appendChild(button)
    }

    if ($('musicView')) return
    const main = document.querySelector('.main')
    if (!main) return
    const view = document.createElement('section')
    view.id = 'musicView'
    view.className = 'view is-hidden music-view'
    view.innerHTML = `
      <div class="music-metrics" aria-label="音乐库摘要">
        <article class="metric"><span>曲目</span><strong id="musicSongCount">0</strong><small>当前筛选</small></article>
        <article class="metric"><span>收藏</span><strong id="musicFavoriteCount">0</strong><small>当前结果</small></article>
        <article class="metric"><span>队列</span><strong id="musicQueueCount">0</strong><small>播放顺序</small></article>
        <article class="metric"><span>播放器</span><strong id="musicPlayerState">空闲</strong><small id="musicPlayerStateDetail">尚未选择曲目</small></article>
      </div>

      <div class="music-layout">
        <section class="panel music-library-panel">
          <div class="panel-header music-panel-header">
            <div><h2>音乐库</h2><p>播放已索引的本地音频，无需暴露本地文件路径。</p></div>
            <div class="toolbar">
              <button class="button secondary" id="musicSyncButton" type="button">同步音乐库</button>
              <button class="button secondary" id="musicRefreshButton" type="button">刷新</button>
            </div>
          </div>
          <form class="music-filterbar" id="musicSearchForm">
            <label class="field grow" for="musicSearch"><span>搜索</span><input id="musicSearch" type="search" autocomplete="off" placeholder="曲目、歌手、专辑或流派"></label>
            <label class="music-check"><input id="musicFavoritesOnly" type="checkbox"><span>仅显示收藏</span></label>
            <button class="button primary" type="submit">应用</button>
            <button class="button secondary" id="musicClearSearch" type="button">清空</button>
          </form>
          <div id="musicSongs" class="music-song-list"><div class="empty">打开音乐库以加载本地曲目。</div></div>
        </section>

        <div class="music-side-stack">
          <section class="panel music-player-panel" aria-labelledby="musicNowPlayingTitle">
            <div class="panel-header"><div><h2 id="musicNowPlayingTitle">正在播放</h2><p id="musicNowPlayingMeta">选择曲目以开始播放。</p></div></div>
            <div class="music-player-body">
              <div class="music-now-playing">
                <strong id="musicCurrentTitle">未选择曲目</strong>
                <span id="musicCurrentArtist">—</span>
              </div>
              <audio id="musicAudio" class="music-audio" controls preload="metadata"></audio>
              <div class="music-transport" aria-label="播放控制">
                <button class="button secondary" id="musicPrevious" type="button" disabled>上一首</button>
                <button class="button secondary" id="musicNext" type="button" disabled>下一首</button>
              </div>
              <div class="music-player-options">
                <label class="field" for="musicRepeat"><span>循环模式</span><select id="musicRepeat"><option value="off">不循环</option><option value="all">列表循环</option><option value="one">单曲循环</option></select></label>
                <label class="music-check music-option-check"><input id="musicShuffle" type="checkbox"><span>随机播放</span></label>
                <label class="field music-volume-field" for="musicVolume"><span>音量</span><input id="musicVolume" type="range" min="0" max="1" step="0.05" value="1"></label>
              </div>
              <div id="musicStatus" class="music-status" aria-live="polite">已就绪。</div>
              <button class="button secondary is-hidden" id="musicRetryButton" type="button">重试当前曲目</button>
            </div>
          </section>

          <section class="panel music-queue-panel">
            <div class="panel-header"><div><h2>队列</h2><p id="musicQueueMeta">0 首曲目</p></div><button class="button secondary" id="musicClearQueue" type="button" disabled>清空</button></div>
            <div id="musicQueue" class="music-queue-list"><div class="empty small-empty">队列为空。</div></div>
          </section>

          <section class="panel music-lyrics-panel">
            <div class="panel-header"><div><h2>歌词</h2><p id="musicLyricsMeta">请选择曲目。</p></div></div>
            <pre id="musicLyrics" class="music-lyrics" tabindex="0">尚未加载歌词。</pre>
          </section>
        </div>
      </div>`

    const anchor = $('aiView') || $('subscriptionsView')
    if (anchor?.parentNode === main) main.insertBefore(view, anchor)
    else main.appendChild(view)
    state.audio = $('musicAudio')
    bindSurfaceEvents()
  }

  function hideCoreAndOpsViews() {
    for (const id of ['dashboardView', 'downloadsView', 'libraryView', 'transcriptView', 'aiView', 'subscriptionsView', 'learningView']) {
      $(id)?.classList.add('is-hidden')
    }
    document.querySelectorAll('[data-view], [data-ops-view], [data-learning-view]').forEach((button) => button.classList.remove('is-active'))
  }

  function closeMusicView() {
    if (state.viewOpen) {
      state.viewOpen = false
      ++state.viewEpoch
      ++state.loadEpoch
      // Let an already dispatched selection finish its request before
      // releasing the lock; its old view epoch cannot mount audio.
    }
    $('musicView')?.classList.add('is-hidden')
    $('musicNavButton')?.classList.remove('is-active')
  }

  async function showMusicView() {
    installSurface()
    if (!state.viewOpen) {
      state.viewOpen = true
      ++state.viewEpoch
    }
    hideCoreAndOpsViews()
    $('musicView')?.classList.remove('is-hidden')
    $('musicNavButton')?.classList.add('is-active')
    if ($('viewTitle')) $('viewTitle').textContent = '音乐库'
    await loadMusic({ prepareCurrent: true })
  }

  function currentSongFromCollections() {
    const id = mediaId(state.player.currentMediaId)
    if (!id) return null
    return state.songs.find((song) => mediaId(song.mediaId) === id)
      || state.queue.map((row) => row?.track).find((song) => mediaId(song?.mediaId) === id)
      || null
  }

  function renderSongs() {
    const container = $('musicSongs')
    if (!container) return
    $('musicSongCount').textContent = String(state.songs.length)
    $('musicFavoriteCount').textContent = String(state.songs.filter((song) => Boolean(song.favorite)).length)
    if (!state.songs.length) {
      container.innerHTML = '<div class="empty">未找到匹配的曲目。</div>'
      return
    }
    container.innerHTML = state.songs.map((song) => {
      const id = mediaId(song.mediaId)
      if (!id) return ''
      const active = id === mediaId(state.player.currentMediaId)
      return `<article class="music-song-row${active ? ' is-current' : ''}" data-music-song-row="${esc(id)}">
        <button class="music-song-main" data-music-play="${esc(id)}" type="button" aria-label="播放 ${esc(song.title || '曲目')}">
          <strong>${esc(song.title || '未知曲目')}</strong>
          <span>${esc(song.artist || '未知歌手')}${song.album ? ` · ${esc(song.album)}` : ''}${song.year ? ` · ${esc(song.year)}` : ''}</span>
        </button>
        <span class="music-duration numeric">${esc(formatDuration(song.durationSeconds))}</span>
        <button class="action music-favorite" data-music-favorite="${esc(id)}" type="button" aria-pressed="${song.favorite ? 'true' : 'false'}" aria-label="${song.favorite ? '取消收藏' : '添加收藏'}">${song.favorite ? '★' : '☆'}</button>
        <button class="action" data-music-enqueue="${esc(id)}" type="button">加入队列</button>
      </article>`
    }).join('')
  }

  function renderQueue() {
    const container = $('musicQueue')
    if (!container) return
    $('musicQueueCount').textContent = String(state.queue.length)
    $('musicQueueMeta').textContent = `${state.queue.length} 首曲目`
    $('musicClearQueue').disabled = state.queue.length === 0 || state.loading
    $('musicPrevious').disabled = state.queue.length === 0 || state.loading
    $('musicNext').disabled = state.queue.length === 0 || state.loading
    const retry = $('musicRetryButton')
    if (retry) {
      retry.classList.toggle('is-hidden', !state.failure)
      retry.disabled = !state.failure || state.loading
    }
    if (!state.queue.length) {
      container.innerHTML = '<div class="empty small-empty">队列为空。</div>'
      return
    }
    container.innerHTML = state.queue.map((row) => {
      const id = mediaId(row?.track?.mediaId)
      if (!id) return ''
      const current = id === mediaId(state.player.currentMediaId)
      const queueId = queueIdPattern.test(String(row?.id || '')) ? row.id : ''
      return `<article class="music-queue-row${current ? ' is-current' : ''}">
        <button class="music-queue-main" data-music-queue-play="${esc(id)}" type="button"><span class="numeric">${esc(row.position || '')}</span><span><strong>${esc(row.track.title || '未知曲目')}</strong><small>${esc(row.track.artist || '未知歌手')}</small></span></button>
        ${queueId ? `<button class="action" data-music-queue-remove="${esc(queueId)}" type="button" aria-label="从队列移除 ${esc(row.track.title || '曲目')}">移除</button>` : ''}
      </article>`
    }).join('')
  }

  function renderPlayer() {
    const song = state.currentSong || currentSongFromCollections()
    const player = state.player || {}
    $('musicRepeat').value = ['off', 'all', 'one'].includes(String(player.repeatMode || '')) ? player.repeatMode : 'off'
    $('musicShuffle').checked = Boolean(player.shuffle)
    const volume = Math.max(0, Math.min(Number(player.volume ?? 1), 1))
    $('musicVolume').value = String(volume)
    if (state.audio && Math.abs(state.audio.volume - volume) > 0.01) state.audio.volume = volume
    if (song) {
      $('musicCurrentTitle').textContent = song.title || '未知曲目'
      $('musicCurrentArtist').textContent = song.artist || '未知歌手'
      $('musicNowPlayingMeta').textContent = `${song.album || '未知专辑'} · ${formatDuration(song.durationSeconds)}`
      $('musicPlayerState').textContent = state.failure ? '不可用'
        : sessionCurrent(state.session) && !state.audio.paused
          ? state.session.clockConfirmed ? '播放中' : '准备中'
          : '就绪'
      $('musicPlayerStateDetail').textContent = song.title || '已选曲目'
    } else {
      $('musicCurrentTitle').textContent = '未选择曲目'
      $('musicCurrentArtist').textContent = '—'
      $('musicNowPlayingMeta').textContent = '选择曲目以开始播放。'
      $('musicPlayerState').textContent = '空闲'
      $('musicPlayerStateDetail').textContent = '尚未选择曲目'
    }
    renderSongs()
    renderQueue()
  }

  function renderLyrics(payload, song) {
    const node = $('musicLyrics')
    if (!node) return
    const lyrics = payload?.lyrics && typeof payload.lyrics === 'object' ? payload.lyrics : null
    $('musicLyricsMeta').textContent = song ? `${song.artist || '未知歌手'} — ${song.title || '未知曲目'}` : '请选择曲目。'
    if (!lyrics) {
      node.textContent = '暂无歌词。'
      return
    }
    const synced = Array.isArray(lyrics.synced) ? lyrics.synced.slice(0, MAX_LYRICS_ROWS) : []
    if (synced.length) {
      node.textContent = synced.map((row) => `${formatDuration(row.time)}  ${String(row.text || '').trim()}`).filter((line) => line.trim()).join('\n') || '暂无歌词。'
      return
    }
    node.textContent = String(lyrics.text || '').trim() || '暂无歌词。'
  }

  async function loadLyrics(song, session) {
    const id = mediaId(song?.mediaId)
    if (!id) {
      renderLyrics(null, null)
      return
    }
    try {
      const payload = await api(`/v1/music/songs/${encodeURIComponent(id)}/lyrics`)
      if (sessionCurrent(session)) renderLyrics(payload, song)
    } catch {
      if (sessionCurrent(session)) renderLyrics(null, song)
    }
  }

  async function loadMusic({ prepareCurrent = false } = {}) {
    installSurface()
    if (state.loading) return
    const loadEpoch = ++state.loadEpoch
    const viewEpoch = state.viewEpoch
    const credential = credentialStamp()
    const current = () => loadEpoch === state.loadEpoch && viewEpoch === state.viewEpoch && sameCredential(credential)
    setStatus('正在加载音乐库…')
    $('musicRefreshButton').disabled = true
    try {
      const params = new URLSearchParams({ limit: '2000' })
      if (state.query) params.set('q', state.query)
      if (state.favoritesOnly) params.set('favoritesOnly', 'true')
      const [songs, queue, player] = await Promise.all([
        api(`/v1/music/songs?${params.toString()}`),
        api('/v1/music/queue'),
        api('/v1/music/player'),
      ])
      if (!current()) return
      state.songs = Array.isArray(songs.songs) ? songs.songs : []
      state.queue = Array.isArray(queue.queue) ? queue.queue : []
      state.player = player?.player && typeof player.player === 'object' ? player.player : state.player
      const selected = currentSongFromCollections()
      state.currentSong = selected || (mediaId(state.currentSong?.mediaId) === mediaId(state.player.currentMediaId) ? state.currentSong : null)
      renderPlayer()
      showError('')
      setStatus(`已加载 ${state.songs.length} 首曲目。`, 'success')
      const currentId = mediaId(state.currentSong?.mediaId)
      const mountedId = mediaId(state.audio?.dataset.mediaId)
      if (state.session && state.session.id !== currentId) clearAudioSource()
      if (prepareCurrent && !state.failure && currentId && currentId !== mountedId) {
        await prepareSong(state.currentSong, { autoplay: false, incrementPlay: false, resume: true, updatePlayer: false, explicit: false })
      }
    } catch (error) {
      if (!current()) return
      showError(displayError(error, '无法加载音乐库，请重试。'))
      setStatus('无法加载音乐库，请重试。', 'error')
    } finally {
      if (current()) $('musicRefreshButton').disabled = false
    }
  }

  async function issuePlayback(id) {
    const payload = await postJson(`/v1/music/media/${encodeURIComponent(id)}/playback-ticket`, {})
    const playback = payload?.playback && typeof payload.playback === 'object' ? payload.playback : null
    const url = String(playback?.url || '')
    if (mediaId(playback?.mediaId) !== id || !playbackPathPattern.test(url)) throw new MusicUiError('播放凭证响应无效，请重试。')
    return url
  }

  async function ensureQueued(id, operation) {
    if (state.queue.some((row) => mediaId(row?.track?.mediaId) === id)) return
    const payload = await postJson('/v1/music/queue', { mediaIds: [id] })
    if (operationCurrent(operation)) state.queue = Array.isArray(payload.queue) ? payload.queue : state.queue
  }

  function confirmedPosition(session) {
    if (!sessionCurrent(session)) return false
    const audio = session.audio
    const seconds = audio.currentTime
    // currentTime changes immediately when the native timeline is dragged,
    // even when that target still has no decodable frame and will fail.
    if (audio.seeking || audio.error || audio.readyState < 2 || !Number.isFinite(seconds) || seconds < 0) return false
    if (!audio.ended && !Array.from({ length: audio.buffered.length }, (_, i) => i).some((i) =>
      seconds >= audio.buffered.start(i) - 0.05 && seconds <= audio.buffered.end(i) + 0.05)) return false
    session.confirmedSeconds = seconds
    session.positionConfirmed = true
    return true
  }

  function progressSnapshot() {
    const session = state.session
    if (!sessionCurrent(session)) return null
    confirmedPosition(session)
    if (!session.positionConfirmed) return null
    return { id: session.id, seconds: session.confirmedSeconds, credential: session.credential, session }
  }

  function trackImmediateProgress(request) {
    // Lifecycle keepalive and repeat-one reset have to start immediately, but
    // their writes target the server's selected track just like queued saves.
    state.immediateProgress.add(request)
    const finished = () => state.immediateProgress.delete(request)
    request.then(finished, finished)
    return request
  }

  async function drainSelectionProgress() {
    // The caller has stopped old-source progress production first. Drain
    // every already accepted update before changing the server's selected ID.
    await state.saveChain.catch(() => false)
    await Promise.allSettled([...state.immediateProgress])
  }

  function queueProgress({ force = false, keepalive = false } = {}) {
    const snapshot = progressSnapshot()
    if (!snapshot) return Promise.resolve(false)
    const distance = Math.abs(snapshot.seconds - state.lastQueuedSeconds)
    if (!force && distance < PROGRESS_INTERVAL_SECONDS) return Promise.resolve(false)
    state.lastQueuedSeconds = snapshot.seconds

    const write = async () => {
      if (!sameCredential(snapshot.credential) || mediaId(state.player.currentMediaId) !== snapshot.id) return false
      try {
        const response = await fetch('/v1/music/player/seek', {
          method: 'POST',
          headers: authHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({ positionSeconds: snapshot.seconds }),
          cache: 'no-store',
          keepalive: Boolean(keepalive),
        })
        const payload = await response.json().catch(() => ({}))
        if (!response.ok) throw requestError(response.status)
        if (state.session === snapshot.session && sameCredential(snapshot.credential) && mediaId(state.player.currentMediaId) === snapshot.id) state.lastSavedSeconds = snapshot.seconds
        return true
      } catch {
        if (state.session === snapshot.session && sameCredential(snapshot.credential) && mediaId(state.player.currentMediaId) === snapshot.id) state.lastQueuedSeconds = state.lastSavedSeconds
        return false
      }
    }

    if (keepalive) return trackImmediateProgress(write())
    state.saveChain = state.saveChain.catch(() => false).then(write)
    return state.saveChain
  }

  function clearAudioSource() {
    const audio = state.audio
    // Invalidate before pause/load dispatch teardown events. Never save their
    // reset time or let their promises replace the next track's status.
    state.session = null
    if (!audio) return
    try { audio.pause() } catch (_) {}
    audio.removeAttribute('src')
    audio.removeAttribute('data-media-id')
    try { audio.load() } catch (_) {}
  }

  function failPlayback(session) {
    if (!sessionCurrent(session)) return
    // Save only a previously decoded point, never the attempted failed seek.
    const position = session.confirmedSeconds
    void queueProgress({ force: true })
    state.failure = {
      id: session.id,
      position,
      message: '本地音频流不可用，播放已停止。请重试当前曲目以重新打开。',
    }
    clearAudioSource()
    renderPlayer()
    setStatus(state.failure.message, 'error')
  }

  function bindAudioEvents(session) {
    const audio = session.audio
    audio.addEventListener('loadedmetadata', () => {
      if (!sessionCurrent(session) || !session.startSeconds || !Number.isFinite(audio.duration) || audio.duration <= 0) return
      audio.currentTime = Math.min(session.startSeconds, Math.max(0, audio.duration - 0.25))
    }, { once: true })
    audio.addEventListener('play', () => {
      if (!sessionCurrent(session)) return
      session.clockBase = null
      session.clockConfirmed = false
      $('musicPlayerState').textContent = '准备中'
      setStatus('正在缓冲本地音频…')
    })
    audio.addEventListener('playing', () => {
      if (!sessionCurrent(session) || audio.seeking || audio.error) return
      session.clockBase = audio.currentTime
    })
    audio.addEventListener('seeking', () => {
      if (!sessionCurrent(session)) return
      session.clockBase = null
      session.clockConfirmed = false
    })
    audio.addEventListener('pause', () => {
      if (!sessionCurrent(session) || audio.ended) return
      $('musicPlayerState').textContent = state.currentSong ? '已暂停' : '空闲'
      void queueProgress({ force: true }).then((saved) => {
        if (sessionCurrent(session) && saved && audio.paused && !audio.ended && !audio.seeking && !audio.error) setStatus('已暂停 · 播放位置已保存。')
      })
    })
    audio.addEventListener('timeupdate', () => {
      if (!confirmedPosition(session)) return
      if (!audio.paused && !audio.ended && !session.clockConfirmed) {
        if (session.clockBase === null) session.clockBase = audio.currentTime
        else if (audio.currentTime > session.clockBase + 0.02) {
          session.clockConfirmed = true
          $('musicPlayerState').textContent = '播放中'
          setStatus(`${state.currentSong?.title || '曲目'} · 正在本地播放`, 'success')
        }
      }
      void queueProgress()
    })
    audio.addEventListener('seeked', () => {
      if (!sessionCurrent(session)) return
      session.clockBase = confirmedPosition(session) ? audio.currentTime : null
      session.clockConfirmed = false
      void queueProgress({ force: true })
    })
    audio.addEventListener('ended', async () => {
      if (!sessionCurrent(session) || !audio.ended || audio.error) return
      await queueProgress({ force: true })
      if (!sessionCurrent(session) || !audio.ended || audio.error) return
      if (String(state.player.repeatMode || 'off') === 'one') {
        audio.currentTime = 0
        state.lastSavedSeconds = 0
        state.lastQueuedSeconds = 0
        await trackImmediateProgress(postJson('/v1/music/player/seek', { positionSeconds: 0 }).catch(() => null))
        if (!sessionCurrent(session)) return
        try { await audio.play() } catch (_) {}
        return
      }
      void navigate('next')
    })
    audio.addEventListener('error', () => failPlayback(session))
  }

  async function prepareSong(song, { autoplay = true, incrementPlay = true, resume = true, updatePlayer = true, explicit = true, enqueue = false } = {}) {
    const id = mediaId(song?.mediaId)
    if (!id || (!explicit && state.failure)) return false
    const operation = beginOperation()
    if (!operation) return false
    setStatus('正在准备安全本地音频…')
    let session = null
    try {
      await queueProgress({ force: true })
      await state.saveChain.catch(() => false)
      if (!operationCurrent(operation)) return false
      if (enqueue) {
        await ensureQueued(id, operation)
        if (!operationCurrent(operation)) return false
      }
      // Obtain a fresh ticket only in a new preparation requested by the
      // user (or the ordinary initial ready state). Never from error events.
      const url = await issuePlayback(id)
      if (!operationCurrent(operation)) return false
      // The old track may have accepted additional valid progress while
      // the new ticket was pending. Capture the latest confirmed position,
      // then stop producing old-track saves synchronously. Keep the server's
      // old selected ID until all accepted progress has actually settled.
      void queueProgress({ force: true })
      clearAudioSource()
      await drainSelectionProgress()
      if (!operationCurrent(operation)) return false
      if (updatePlayer) {
        const playerPayload = await postJson('/v1/music/player', { currentMediaId: id })
        if (!operationCurrent(operation)) return false
        state.player = playerPayload.player || state.player
      }
      if (incrementPlay) {
        const statePayload = await postJson(`/v1/music/songs/${encodeURIComponent(id)}/state`, { incrementPlay: true })
        if (!operationCurrent(operation)) return false
        if (statePayload.song) song = statePayload.song
      }
      const previousFailure = state.failure?.id === id ? state.failure : null
      const startSeconds = resume ? Math.max(0, Number(previousFailure ? previousFailure.position : song.lastPosition) || 0) : 0
      state.currentSong = song
      state.player.currentMediaId = id
      state.failure = null
      const oldAudio = state.audio
      if (!oldAudio) throw new MusicUiError('音乐播放器暂不可用，请重试。')
      // A distinct element prevents queued events from a previous load from
      // being mistaken for events belonging to the new ticket.
      const audio = oldAudio.cloneNode(false)
      oldAudio.replaceWith(audio)
      state.audio = audio
      state.lastSavedSeconds = startSeconds
      state.lastQueuedSeconds = startSeconds
      session = {
        id, audio, credential: operation.credential, startSeconds,
        confirmedSeconds: startSeconds, positionConfirmed: false, clockBase: null, clockConfirmed: false,
      }
      state.session = session
      audio.dataset.mediaId = id
      audio.preload = 'metadata'
      audio.volume = Math.max(0, Math.min(Number(state.player.volume ?? 1), 1))
      bindAudioEvents(session)
      audio.src = url
      audio.load()
      renderPlayer()
      void loadLyrics(song, session)
      if (!autoplay) {
        setStatus(`${song.title || '曲目'} · 已就绪，位置 ${formatDuration(startSeconds)}`)
        return true
      }
      // Do not hold the selection lock while the decoder buffers. A new
      // explicit selection can replace this element, and stale play results
      // cannot update the new session. Only its advancing clock owns success.
      const playRejected = () => {
        if (sessionCurrent(session)) setStatus('播放器已就绪，点击播放键开始。')
      }
      try { void audio.play().catch(playRejected) } catch { playRejected() }
      return sessionCurrent(session)
    } catch (error) {
      if (!operationCurrent(operation) || (session && !sessionCurrent(session))) return false
      setStatus(displayError(error, '无法开始音乐播放，请重试。'), 'error')
      showError(displayError(error, '无法开始音乐播放，请重试。'))
      return false
    } finally {
      endOperation(operation)
    }
  }

  async function playFromLibrary(id) {
    const song = state.songs.find((item) => mediaId(item.mediaId) === id)
    if (!song || state.loading) return
    await prepareSong(song, { autoplay: true, incrementPlay: true, resume: true, updatePlayer: true, enqueue: true })
  }

  async function retryCurrentTrack() {
    const failure = state.failure
    if (!failure || state.loading) return
    const song = currentSongFromCollections() || state.currentSong
    if (mediaId(song?.mediaId) !== failure.id) return
    await prepareSong(song, { autoplay: true, incrementPlay: true, resume: true, updatePlayer: true })
  }

  async function navigate(direction) {
    if (state.loading || !['previous', 'next'].includes(direction)) return
    const operation = beginOperation()
    if (!operation) return
    let song = null, previous = null
    try {
      // Capture the old track before freezing its progress production. Even
      // if additional events queued a write, all accepted writes must settle
      // before the navigation API can change the server's selected ID.
      void queueProgress({ force: true })
      previous = state.session
      if (previous) previous.navigationPending = true
      await drainSelectionProgress()
      if (!operationCurrent(operation)) return
      const payload = await postJson(`/v1/music/player/${direction}`, {})
      if (!operationCurrent(operation)) {
        if (previous && state.session === previous) clearAudioSource()
        return
      }
      state.player = payload.player || state.player
      song = payload.song || null
      if (previous && state.session === previous) {
        if (previous.id !== mediaId(state.player.currentMediaId) || previous.audio.error) clearAudioSource()
        else previous.navigationPending = false
      }
      if (!payload.moved && payload.boundary) {
        setStatus(direction === 'next' ? '已到队列末尾。' : '已到队列开头。')
        return
      }
    } catch (error) {
      if (previous && state.session === previous) clearAudioSource()
      if (operationCurrent(operation)) setStatus(displayError(error, '切换曲目失败，请重试。'), 'error')
      return
    } finally {
      // A stale intent before the navigation POST never changed the server
      // track; release its temporary progress freeze if it is still active.
      if (previous && state.session === previous && previous.navigationPending) {
        previous.navigationPending = false
        if (previous.audio.error) failPlayback(previous)
      }
      endOperation(operation)
    }
    if (song) await prepareSong(song, { autoplay: true, incrementPlay: true, resume: true, updatePlayer: false })
  }

  async function updateFavorite(id) {
    const song = state.songs.find((item) => mediaId(item.mediaId) === id)
    if (!song) return
    try {
      const payload = await postJson(`/v1/music/songs/${encodeURIComponent(id)}/state`, { favorite: !Boolean(song.favorite) })
      if (payload.song) Object.assign(song, payload.song)
      if (state.favoritesOnly && !song.favorite) state.songs = state.songs.filter((item) => mediaId(item.mediaId) !== id)
      renderSongs()
      setStatus(song.favorite ? '已加入收藏。' : '已取消收藏。', 'success')
    } catch (error) {
      setStatus(displayError(error, '收藏更新失败，请重试。'), 'error')
    }
  }

  async function enqueueSong(id) {
    if (!id) return
    try {
      const payload = await postJson('/v1/music/queue', { mediaIds: [id] })
      state.queue = Array.isArray(payload.queue) ? payload.queue : state.queue
      renderQueue()
      setStatus(payload.added ? '已加入队列。' : '此曲目已在队列中。', 'success')
    } catch (error) {
      setStatus(displayError(error, '队列更新失败，请重试。'), 'error')
    }
  }

  async function removeQueueItem(queueId) {
    if (!queueIdPattern.test(String(queueId || ''))) return
    try {
      await postJson(`/v1/music/queue/${encodeURIComponent(queueId)}/delete`, {})
      state.queue = state.queue.filter((row) => row.id !== queueId)
      renderQueue()
      setStatus('已从队列移除。', 'success')
    } catch (error) {
      setStatus(displayError(error, '无法移除队列中的曲目，请重试。'), 'error')
    }
  }

  async function clearQueue() {
    if (state.loading) return
    try {
      const payload = await postJson('/v1/music/queue/clear', {})
      state.queue = Array.isArray(payload.queue) ? payload.queue : []
      renderQueue()
      setStatus('队列已清空。', 'success')
    } catch (error) {
      setStatus(displayError(error, '无法清空队列，请重试。'), 'error')
    }
  }

  async function updatePlayerOptions(payload) {
    const credential = credentialStamp()
    if (!credential) return
    try {
      const result = await postJson('/v1/music/player', payload)
      if (!sameCredential(credential)) return
      // Option writes must not restore an earlier selected media ID.
      if (result.player) state.player = { ...result.player, currentMediaId: state.player.currentMediaId }
      renderPlayer()
    } catch (error) {
      if (sameCredential(credential)) setStatus(displayError(error, '播放器设置更新失败，请重试。'), 'error')
    }
  }

  async function syncMusic() {
    $('musicSyncButton').disabled = true
    setStatus('正在同步音乐库…')
    try {
      await postJson('/v1/music/sync', {})
      await loadMusic({ prepareCurrent: false })
      setStatus('音乐库已同步。', 'success')
    } catch (error) {
      setStatus(displayError(error, '音乐库同步失败，请重试。'), 'error')
    } finally {
      $('musicSyncButton').disabled = false
    }
  }

  function bindSurfaceEvents() {
    $('musicSearchForm')?.addEventListener('submit', (event) => {
      event.preventDefault()
      state.query = $('musicSearch').value.trim()
      state.favoritesOnly = Boolean($('musicFavoritesOnly').checked)
      void loadMusic({ prepareCurrent: false })
    })
    $('musicClearSearch')?.addEventListener('click', () => {
      $('musicSearch').value = ''
      $('musicFavoritesOnly').checked = false
      state.query = ''
      state.favoritesOnly = false
      void loadMusic({ prepareCurrent: false })
    })
    $('musicSyncButton')?.addEventListener('click', () => void syncMusic())
    $('musicRefreshButton')?.addEventListener('click', () => void loadMusic({ prepareCurrent: false }))
    $('musicPrevious')?.addEventListener('click', () => void navigate('previous'))
    $('musicNext')?.addEventListener('click', () => void navigate('next'))
    $('musicClearQueue')?.addEventListener('click', () => void clearQueue())
    $('musicRetryButton')?.addEventListener('click', () => void retryCurrentTrack())
    $('musicRepeat')?.addEventListener('change', () => void updatePlayerOptions({ repeatMode: $('musicRepeat').value }))
    $('musicShuffle')?.addEventListener('change', () => void updatePlayerOptions({ shuffle: Boolean($('musicShuffle').checked) }))
    $('musicVolume')?.addEventListener('input', () => {
      const value = Math.max(0, Math.min(Number($('musicVolume').value) || 0, 1))
      if (state.audio) state.audio.volume = value
      window.clearTimeout(state.volumeTimer)
      state.volumeTimer = window.setTimeout(() => void updatePlayerOptions({ volume: value }), 180)
    })


  }

  document.addEventListener('click', (event) => {
    const target = event.target
    if (!(target instanceof Element)) return
    if (target.closest('[data-music-view]')) {
      void showMusicView()
      return
    }
    if (target.closest('.sidebar .nav-item')) closeMusicView()

    const play = target.closest('[data-music-play]')
    if (play) void playFromLibrary(mediaId(play.dataset.musicPlay))
    const favorite = target.closest('[data-music-favorite]')
    if (favorite) void updateFavorite(mediaId(favorite.dataset.musicFavorite))
    const enqueue = target.closest('[data-music-enqueue]')
    if (enqueue) void enqueueSong(mediaId(enqueue.dataset.musicEnqueue))
    const queuePlay = target.closest('[data-music-queue-play]')
    if (queuePlay) {
      const id = mediaId(queuePlay.dataset.musicQueuePlay)
      const row = state.queue.find((item) => mediaId(item?.track?.mediaId) === id)
      if (row?.track) void prepareSong(row.track, { autoplay: true, incrementPlay: true, resume: true, updatePlayer: true })
    }
    const remove = target.closest('[data-music-queue-remove]')
    if (remove) void removeQueueItem(remove.dataset.musicQueueRemove)
  })

  document.addEventListener('DOMContentLoaded', installSurface)
  $('refreshButton')?.addEventListener('click', () => {
    if (!$('musicView')?.classList.contains('is-hidden')) void loadMusic({ prepareCurrent: false })
  })
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') void queueProgress({ force: true, keepalive: true })
  })
  window.addEventListener('beforeunload', () => {
    window.clearTimeout(state.volumeTimer)
    void queueProgress({ force: true, keepalive: true })
  })
})()
