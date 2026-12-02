/* Add keyboard/assistive labels to dynamic navigation; do not replace API handlers. */
(() => {
  "use strict";
  const nav=document.querySelector(".sidebar nav");
  if(!nav)return;
  function sync(){
    for(const button of nav.querySelectorAll("button")){
      const label=button.querySelector(".nav-text")?.textContent?.trim()||button.textContent.trim();
      if(label&&!button.hasAttribute("aria-label"))button.setAttribute("aria-label",label);
      if(button.matches("[data-view],[data-ops-view]")) {
        if(button.classList.contains("is-active"))button.setAttribute("aria-current","page");
        else button.removeAttribute("aria-current");
      }
    }
  }
  sync();
  const observer=new MutationObserver(sync);
  observer.observe(nav,{childList:true,subtree:true,attributes:true,attributeFilter:["class"]});
  window.addEventListener("pagehide",()=>observer.disconnect(),{once:true});
})();
