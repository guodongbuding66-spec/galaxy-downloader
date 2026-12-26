(() => {
  'use strict'

  const $ = (id) => document.getElementById(id)
  const state = { settings: null }

  function authHeaders(extra = {}) {
    const headers = { Accept: 'application/json', ...extra }
    const token = sessionStorage.getItem('galaxy.headless.token') || ''
    if (token) headers.Authorization = `Bearer ${token}`
    return headers
  }

  async function api(path) {
    const response = await fetch(path, { headers: authHeaders(), cache: 'no-store' })
    if (response.status === 401) {
      $('credentialsPanel')?.classList.remove('is-hidden')
      throw new Error('Headless API requires a valid Bearer token')
    }
    const payload = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(payload.error || `Request failed (${response.status})`)
    return payload
  }

  function showError(message) {
    const notice = $('errorNotice')
    if (!notice) return
    $('errorText').textContent = message || ''
    notice.classList.toggle('is-hidden', !message)
  }

  function injectStyles() {
    if (document.querySelector('link[data-settings-style]')) return
    const link = document.createElement('link')
    link.rel = 'stylesheet'
    link.href = '/dashboard/settings.css'
    link.dataset.settingsStyle = 'true'
    document.head.appendChild(link)
  }

  // Read-only settings: change values through environment variables or CLI.
  function injectShell() {
    const nav = document.querySelector('.sidebar nav')
    const main = document.querySelector('.main')
    if (!nav || !main || $('settingsView')) return

    const button = document.createElement('button')
    button.className = 'nav-item'
    button.type = 'button'
    button.dataset.settingsView = 'settings'
    button.textContent = '设置'
    button.setAttribute('aria-label','设置')
    nav.appendChild(button)

    const section = document.createElement('section')
    section.id = 'settingsView'
    section.className = 'view is-hidden settings-view'
    section.innerHTML = `
      <div class="settings-grid">
        <section class="panel settings-runtime-panel" aria-labelledby="settingsRuntimeHeading">
          <div class="panel-header"><div><h2 id="settingsRuntimeHeading">连接与安全</h2><p>当前本地引擎报告的只读运行状态。</p></div><div class="toolbar"><button class="button secondary" id="settingsRefreshButton" type="button">刷新状态</button><button class="button secondary" id="settingsCredentialsButton" type="button">连接设置</button></div></div>
          <div class="settings-security-note" id="settingsSecurityNote" role="status">正在读取安全状态…</div>
          <dl class="settings-facts" id="settingsFacts">
            <div><dt>绑定范围</dt><dd id="settingsFactBinding">—</dd></div>
            <div><dt>远程访问</dt><dd id="settingsFactRemote">—</dd></div>
            <div><dt>认证方式</dt><dd id="settingsFactAuth">—</dd></div>
            <div><dt>令牌已配置</dt><dd id="settingsFactConfigured">—</dd></div>
            <div><dt>令牌必需</dt><dd id="settingsFactRequired">—</dd></div>
            <div><dt>队列容量</dt><dd id="settingsFactQueue">—</dd></div>
          </dl>
        </section>
        <section class="panel settings-features-panel" aria-labelledby="settingsFeaturesHeading">
          <div class="panel-header"><div><h2 id="settingsFeaturesHeading">可用模块</h2><p id="settingsFeaturesMeta">正在读取模块状态…</p></div></div>
          <div id="settingsFeatureList" class="settings-feature-list"><div class="empty">正在加载…</div></div>
        </section>
      </div>
      <details class="panel settings-config-panel" id="settingsDiagnostics">
        <summary class="settings-diagnostics-summary"><span><strong>配置方式与诊断</strong><small>环境变量、模块标识和只读配置说明</small></span></summary>
        <div class="settings-diagnostics-body">
          <p id="settingsConfigMeta">正在读取配置模式…</p>
          <div class="settings-readonly-banner"><strong>只读配置</strong><span>通过环境变量或命令行修改配置后重启本地服务；当前敏感配置值不会返回浏览器。</span></div>
          <div class="settings-config-head"><span>环境变量</span><span>分类</span><span>生效方式</span></div>
          <div id="settingsEnvironmentList" class="settings-env-list"><div class="empty">正在加载配置元数据…</div></div>
          <h3 class="settings-diagnostic-title">模块标识（技术诊断）</h3><div id="settingsModuleIds" class="settings-env-list"></div>
        </div>
      </details>`
    main.appendChild(section)
  }

  function hideOtherViews() {
    document.querySelectorAll('.main > .view').forEach((view) => view.classList.add('is-hidden'))
    document.querySelectorAll('.sidebar .nav-item').forEach((button) => button.classList.remove('is-active'))
  }

  function hideSettings() {
    $('settingsView')?.classList.add('is-hidden')
    document.querySelector('[data-settings-view="settings"]')?.classList.remove('is-active')
  }

  function showSettings() {
    hideOtherViews()
    $('settingsView').classList.remove('is-hidden')
    document.querySelector('[data-settings-view="settings"]')?.classList.add('is-active')
    $('viewTitle').textContent = '设置'
    loadSettings()
  }

  function setText(id, value) {
    const element = $(id)
    if (element) element.textContent = String(value ?? '—')
  }

  function humanFeature(name) {
    const labels = {
      ai:'AI 工具', asr:'语音识别', downloads:'下载队列', learning:'学习中心', media:'媒体库', music:'音乐库', plugins:'插件', reader:'阅读器', subscriptions:'订阅监控', transcript:'字幕与转写', transfer:'文件传输', webDashboard:'本地工作台', whisperx:'WhisperX 转写',
    }
    return labels[name] || name
  }

  function statusPill(text, tone = '') {
    const span = document.createElement('span')
    span.className = `settings-pill${tone ? ` ${tone}` : ''}`
    span.textContent = text
    return span
  }

  function renderFeatures(features) {
    const list = $('settingsFeatureList'),diagnostics=$('settingsModuleIds')
    const wasOpen=list.querySelector('details')?.open||false
    list.replaceChildren();diagnostics.replaceChildren()
    const rows=Object.entries(features||{}).sort(([a],[b])=>humanFeature(a).localeCompare(humanFeature(b),'zh-CN'))
    const enabled=rows.filter(([,value])=>Boolean(value));const disabled=rows.filter(([,value])=>!value)
    setText('settingsFeaturesMeta',`已确认 ${enabled.length} / ${rows.length} 个模块可用`)
    if(!rows.length){const empty=document.createElement('div');empty.className='empty';empty.textContent='引擎未提供模块能力元数据。';list.append(empty);return}
    function makeRow(key,value){const row=document.createElement('div');row.className='settings-feature-row';const name=document.createElement('strong');name.textContent=humanFeature(key);row.append(name,statusPill(value?'可用':'未启用',value?'ok':'muted'));return row}
    if(!enabled.length){const empty=document.createElement('p');empty.className='settings-feature-empty';empty.textContent='当前没有已启用的模块。';list.append(empty)}
    for(const [key,value] of enabled)list.append(makeRow(key,value))
    if(disabled.length){const disclosure=document.createElement('details');disclosure.className='settings-feature-disclosure';disclosure.open=wasOpen;const summary=document.createElement('summary');summary.textContent=`查看未启用模块（${disabled.length}）`;disclosure.append(summary);for(const [key,value] of disabled)disclosure.append(makeRow(key,value));list.append(disclosure)}
    for(const [key,value] of rows){const row=document.createElement('div');row.className='settings-module-id';const name=document.createElement('span');name.textContent=humanFeature(key);const code=document.createElement('code');code.textContent=key;row.append(name,code,statusPill(value?'可用':'未启用',value?'ok':'muted'));diagnostics.append(row)}
  }

  function renderEnvironment(configuration) {
    const list = $('settingsEnvironmentList')
    list.replaceChildren()
    const rows = Array.isArray(configuration?.environment) ? configuration.environment : []
    const mode = configuration?.mode || 'environment-or-cli'
    setText('settingsConfigMeta', `配置模式：${mode==='environment-or-cli'?'环境变量 / 命令行':mode} · 网页配置：${configuration?.writable?'引擎报告可写（本界面仍只读）':'只读'}`)

    if (!rows.length) {
      const empty = document.createElement('div')
      empty.className = 'empty'
      empty.textContent = '引擎未返回配置元数据。'
      list.appendChild(empty)
      return
    }

    for (const item of rows) {
      const row = document.createElement('div')
      row.className = 'settings-env-row'
      const variable = document.createElement('code')
      variable.textContent = item.name || 'UNKNOWN'

      const classification = document.createElement('div')
      classification.className = 'settings-pill-group'
      if (item.secret) classification.appendChild(statusPill('机密', 'danger'))
      else if (item.sensitive) classification.appendChild(statusPill('敏感', 'warn'))
      else classification.appendChild(statusPill('非机密', 'muted'))

      const apply = document.createElement('span')
      apply.className = 'settings-apply'
      apply.textContent = item.restartRequired ? '重启后生效' : '立即生效'
      row.append(variable, classification, apply)
      list.appendChild(row)
    }
  }

  function render(settings) {
    const authentication = settings.authentication || {}
    const binding = settings.bindingMode || 'unknown'
    const remote = Boolean(settings.remoteAccess)
    const authMode = authentication.mode || 'none'
    const configured = Boolean(authentication.configured)
    const required = Boolean(authentication.required)
    const queueCapacity = Number(settings.queue?.capacity) || 0

    setText('settingsFactBinding', binding==='loopback'?'仅限本机':binding==='remote'?'网络绑定':binding)
    setText('settingsFactRemote',remote?'开启':'关闭')
    setText('settingsFactAuth',authMode==='bearer'?'Bearer 令牌':authMode==='none'?'无':authMode)
    setText('settingsFactConfigured',configured?'是':'否')
    setText('settingsFactRequired',required?'是':'否')
    setText('settingsFactQueue',queueCapacity||'—')

    const note=$('settingsSecurityNote');note.classList.toggle('is-warning',remote&&!configured)
    if(remote&&required&&configured)note.textContent='远程访问已配置认证；不要向他人共享访问令牌。'
    else if(remote&&required)note.textContent='远程访问需要认证；请先在本地服务配置令牌，不要暴露未受保护的服务。'
    else if(remote&&!configured)note.textContent='远程访问未配置令牌，请检查服务绑定和访问控制。'
    else if(configured)note.textContent='本机访问已就绪，令牌值不会显示在设置页。'
    else note.textContent='本机访问已就绪，无需为本地访问设置令牌。'

    renderFeatures(settings.features || {})
    renderEnvironment(settings.configuration || {})
  }

  async function loadSettings() {
    setText('settingsSecurityNote', '正在读取安全状态…')
    try {
      const result = await api('/v1/settings')
      state.settings = result.settings || {}
      render(state.settings)
      showError('')
    } catch (error) {
      state.settings = null
      setText('settingsSecurityNote', '无法读取运行状态，请检查连接或重试。')
      showError(error instanceof Error ? error.message : '无法读取运行设置')
    }
  }

  injectStyles()
  injectShell()

  document.addEventListener('click', (event) => {
    const settingsView = event.target.closest('[data-settings-view]')
    if (settingsView) {
      showSettings()
      return
    }
    if (event.target.closest('[data-view], [data-view-jump], [data-ops-view], [data-plugin-view]')) hideSettings()
  })

  $('settingsRefreshButton').addEventListener('click', loadSettings)
  $('settingsCredentialsButton').addEventListener('click', () => {
    $('credentialsButton')?.click()
    $('tokenInput')?.focus()
  })
  $('refreshButton')?.addEventListener('click', () => {
    if (!$('settingsView').classList.contains('is-hidden')) loadSettings()
  })
})()
