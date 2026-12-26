/* Accessible dynamic navigation and compact toolbar labels. Idempotent DOM
 * updates are mandatory: feature modules load asynchronously in this shell. */
(() => {
  'use strict';
  const nav=document.querySelector('.sidebar nav');
  if(!nav)return;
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
  sync();syncTopbar();
  const observer=new MutationObserver(sync);observer.observe(nav,{childList:true,subtree:true,attributes:true,attributeFilter:['class']});
  const toolbar=document.querySelector('.topbar-actions');const toolbarObserver=new MutationObserver(syncTopbar);if(toolbar)toolbarObserver.observe(toolbar,{childList:true,subtree:true});
  window.addEventListener('pagehide',()=>{observer.disconnect();toolbarObserver.disconnect();},{once:true});
})();
