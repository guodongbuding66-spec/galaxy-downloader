/* Accessible dynamic navigation and compact toolbar labels. Idempotent DOM
 * updates are mandatory: feature modules load asynchronously in this shell. */
(() => {
  'use strict';
  const nav=document.querySelector('.sidebar nav');
  const main=document.querySelector('main.main');
  if(!nav)return;
  // Context belongs to the visible route, not the last clicked control.
  // Inline navigation, feature-injected views and sidebar shortcuts use the
  // same eleven built-in descriptions. Never infer them from customer data.
  const pageMeta={
    dashboardView:['快速下载','粘贴媒体链接，选择质量与登录状态，然后交给本地引擎处理。'],
    downloadsView:['下载队列','查看当前任务、真实进度与批量控制。'],
    libraryView:['媒体库','检索已完成的本地媒体，并同步文件可用状态。'],
    transcriptView:['字幕与转写','搜索、整理并导出已索引的字幕与转写内容。'],
    musicView:['音乐库','播放本地音乐，管理收藏与播放队列。'],
    learningView:['学习中心','整理课程和课时，继续学习、记录进度与笔记。'],
    aiView:['AI 工具','管理本地 AI 任务、Provider 与提示词。'],
    subscriptionsView:['订阅监控','持续跟踪频道与播放列表，并按规则筛选新内容。'],
    galleryDlView:['原图 / 图集','批量抓取网页原图、图集，并由受管 gallery-dl 处理归档与续传。'],
    pluginsView:['插件','管理本地插件、能力权限与更新。'],
    settingsView:['设置','查看本地引擎运行状态、安全配置与可用模块。']
  };
  function syncPageMeta(){
    if(!main)return;
    const visible=Array.from(main.children).filter(view=>view.matches('.view:not(.is-hidden)')&&!view.hidden);
    if(visible.length!==1)return;
    const meta=pageMeta[visible[0].id];
    if(!meta)return;
    for(const [id,value] of [['viewTitle',meta[0]],['pageSubtitle',meta[1]]]){
      const node=document.getElementById(id);
      if(node&&node.textContent!==value)node.textContent=value;
    }
  }
  const icons={
    music:'<path d="M9 17V6l12-3v11M9 8l12-3"/><ellipse cx="6" cy="18" rx="3" ry="2"/><ellipse cx="18" cy="15" rx="3" ry="2"/>',
    learning:'<path d="M3 5a9 9 0 0 1 9 2 9 9 0 0 1 9-2v13a9 9 0 0 0-9 2 9 9 0 0 0-9-2zM12 7v13"/>',
    refresh:'<path d="M20 11a8 8 0 1 0-2 6M20 4v7h-7"/>',
    connection:'<path d="M8 4v5m8-5v5M6 9h12v3a6 6 0 0 1-6 6v3M6 12a6 6 0 0 0 6 6"/>',
    skin:'<path d="M12 3a9 9 0 1 0 0 18h2a2 2 0 0 0 0-4h-1a2 2 0 0 1 0-4h5a3 3 0 0 0 3-3c0-4-4-7-9-7Z"/><circle cx="8" cy="8" r=".8"/><circle cx="6" cy="12" r=".8"/><circle cx="12" cy="6" r=".8"/>'
  };
  const svg=name=>`<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">${icons[name]}</svg>`;
  function sync(){
    for(const button of nav.querySelectorAll('button')){
      const known=button.matches('[data-music-view]')?['音乐库','music']:button.matches('[data-learning-view]')?['学习中心','learning']:null;
      if(known&&!button.dataset.workbenchIcon){button.dataset.workbenchIcon='true';button.innerHTML=svg(known[1])+`<span class="nav-text">${known[0]}</span>`;}
      const label=button.querySelector('.nav-text')?.textContent?.trim()||button.textContent.trim();
      if(label){button.title=label;if(button.getAttribute('aria-label')!==label)button.setAttribute('aria-label',label);}
      if(button.matches('.nav-item')){
        if(button.classList.contains('is-active'))button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');
      }
    }
  }
  function syncTopbar(){
    for(const [id,label,icon] of [['skinStudioButton','外观','skin'],['refreshButton','刷新','refresh'],['credentialsButton','连接设置','connection']]){
      const button=document.getElementById(id);if(!button||button.dataset.workbenchToolbar)continue;
      button.dataset.workbenchToolbar='true';button.setAttribute('aria-label',label);button.title=label;
      button.innerHTML=svg(icon)+`<span class="topbar-action-label">${label}</span>`;
    }
  }
  // Reuse the navigation observer. Watch only direct route class changes
  // and inserted views, not the live tables or player DOM inside each view.
  const observer=new MutationObserver(()=>{observeViews();sync();syncPageMeta();});
  function observeViews(){
    if(!main)return;
    for(const view of main.children)if(view.matches('.view'))observer.observe(view,{attributes:true,attributeFilter:['class','hidden']});
  }
  observer.observe(nav,{childList:true,subtree:true,attributes:true,attributeFilter:['class']});
  if(main)observer.observe(main,{childList:true});
  observeViews();sync();syncPageMeta();syncTopbar();
  const toolbar=document.querySelector('.topbar-actions');const toolbarObserver=new MutationObserver(syncTopbar);if(toolbar)toolbarObserver.observe(toolbar,{childList:true,subtree:true});
  window.addEventListener('pagehide',()=>{observer.disconnect();toolbarObserver.disconnect();},{once:true});
})();
