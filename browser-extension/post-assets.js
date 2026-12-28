(() => {
  "use strict";
  function extract(page, payloads) {
    let base;try{base=new URL(page);}catch{return null;}
    const domain=(host,root)=>host===root||host.endsWith("."+root);
    const platform=domain(base.hostname,"douyin.com")?"douyin":domain(base.hostname,"xiaohongshu.com")?"xiaohongshu":"";
    if(!platform)return null;
    const id=platform==="douyin"?base.pathname.match(/\/(?:note|video)\/(\d+)(?:\/|$)/)?.[1]:base.pathname.match(/\/(?:explore|discovery\/item)\/([a-f0-9]+)(?:\/|$)/i)?.[1];
    if(!id)return null;
    const str=value=>typeof value==="string"?value.trim():"";
    const list=value=>Array.isArray(value)?value:value==null?[]:[value];
    const object=value=>value&&typeof value==="object"&&!Array.isArray(value);
    function asset(value){
      if(!str(value)||!/^https?:\/\//i.test(value))return "";
      try{const url=new URL(value);const allowed=platform==="douyin"?["douyinpic.com","douyincdn.com","byteimg.com","douyin.com"]:["xhscdn.com","xiaohongshu.com"];
        if(url.username||url.password||!allowed.some(root=>domain(url.hostname,root))||/\.(?:mp4|webm|m3u8|mpd)$/i.test(url.pathname))return "";
        return url.href;
      }catch{return "";}
    }
    function image(value){
      if(typeof value==="string")return asset(value);
      if(!object(value))return "";
      const originalInfo=[],defaultInfo=[];
      for(const info of list(value.infoList??value.info_list)){
        if(!object(info))continue;
        const scene=str(info.imageScene??info.image_scene);
        if(/^(?:original|origin)$/i.test(scene))originalInfo.push(info.url);
        if(/^WB_DFT$/i.test(scene))defaultInfo.push(info.url);
      }
      const candidates=[value.originalUrl,value.originUrl,value.original_url,value.origin_url,...originalInfo,...list(value.download_url_list),...list(value.downloadUrlList),value.urlDefault,value.url_default,...defaultInfo,...list(value.url_list),...list(value.urlList),value.url,value.urlPre];
      for(const candidate of candidates){const found=asset(candidate);if(found)return found;}
      return "";
    }
    const stack=payloads.slice(0,30).map(value=>({value,key:""}));let visited=0;
    while(stack.length&&visited++<20000){
      const {value,key}=stack.pop();
      if(Array.isArray(value)){for(const child of value.slice(0,2000))stack.push({value:child,key:""});continue;}
      if(!object(value))continue;
      const explicit=str(value.aweme_id??value.awemeId??value.noteId??value.note_id??value.id);
      if(explicit===id||(!explicit&&key===id)){
        const images=[...new Set(list(value.images??value.imageList??value.image_list).slice(0,120).map(image).filter(Boolean))];
        const caption=str(value.desc??value.description??value.caption).slice(0,50000);
        if(caption||images.length)return {caption,images,title:str(value.title??value.displayTitle).slice(0,300),platform};
      }
      for(const [childKey,child] of Object.entries(value))if(child&&typeof child==="object")stack.push({value:child,key:childKey});
    }
    return null;
  }
  function parseHydrationAssignment(raw) {
    // Only a single known assignment containing JSON (plus bare undefined values).
    // No evaluation, function calls, comments, arbitrary JS or property access.
    const match=raw.match(/^(?:window\.)?__(?:INITIAL_STATE|INITIAL_DATA)__\s*=\s*([\s\S]+?)\s*;?\s*$/);
    if(!match)return null;
    const body=match[1].trim();
    if(body.length>2500000||!body.startsWith("{"))return null;
    let quoted=false,escaped=false,start=0;
    const pieces=[];
    for(let i=0;i<body.length;i++){
      const c=body[i];
      if(quoted){if(escaped)escaped=false;else if(c==="\\")escaped=true;else if(c==='"')quoted=false;continue;}
      if(c==='"'){quoted=true;continue;}
      if(c==="u"&&body.startsWith("undefined",i)&&/[:\[,]\s*$/.test(body.slice(Math.max(0,i-128),i))&&/^\s*[,}\]]/.test(body.slice(i+9,i+137))){
        pieces.push(body.slice(start,i),"null");i+=8;start=i+1;
      }
    }
    pieces.push(body.slice(start));
    try{const value=JSON.parse(pieces.join(""));return value&&typeof value==="object"&&!Array.isArray(value)?value:null;}catch{return null;}
  }
  // A Home Depot gallery is a user-triggered capture of the *already open*
  // public product. Never navigate or call a parser, scrape hidden account
  // state, invent a rendition, or substitute recommendations for the SKU.
  function productId(value) {
    try {
      const url=new URL(value);
      if(url.protocol!=="https:"||url.username||url.password||url.port||!(url.hostname==="homedepot.com"||url.hostname.endsWith(".homedepot.com")))return "";
      return url.pathname.match(/^\/(?:p|pep)\/(?:[^/]+\/)?(\d{6,16})\/?$/)?.[1]||"";
    } catch { return ""; }
  }
  const record=value=>value&&typeof value==="object"&&!Array.isArray(value)?value:null;
  const text=value=>typeof value==="string"?value.trim().replace(/\s+/g," "):"";
  function productImage(value){
    if(typeof value!=="string"||value.length>2048)return null;
    try{
      const url=new URL(value);
      if(url.protocol!=="https:"||url.hostname!=="images.thdstatic.com"||url.username||url.password||url.port)return null;
      const parts=url.pathname.match(/^(\/productImages\/[a-z0-9-]+\/[a-z0-9_-]+\/[a-z0-9_.-]+?)(?:_(\d{2,5}))?(\.(?:jpe?g|png|webp|avif|gif))$/i);
      if(!parts)return null;
      url.hash="";
      return {key:parts[1]+parts[3],url:url.href,size:Number(parts[2]||0)};
    }catch{return null;}
  }
  function catalogImage(raw){
    const image=record(raw);
    if(!image||typeof image.url!=="string")return null;
    if(!image.url.includes("<SIZE>"))return productImage(image.url);
    const sizes=(Array.isArray(image.sizes)?image.sizes:[]).filter(n=>(typeof n==="number"||typeof n==="string")&&/^\d{2,5}$/.test(String(n))).map(Number).filter(n=>n>=32&&n<=8192);
    return sizes.length?productImage(image.url.replace("<SIZE>",String(Math.max(...sizes)))):null;
  }
  function apolloState(raw){
    const body=raw.replace(/^window\.__APOLLO_STATE__\s*=\s*/,"");
    if(body===raw||!body.startsWith("{")||body.length>2500000)return null;
    let depth=0,quoted=false,escaped=false;
    for(let i=0;i<body.length;i++){
      const c=body[i];
      if(quoted){if(escaped)escaped=false;else if(c==="\\")escaped=true;else if(c==='"')quoted=false;continue;}
      if(c==='"')quoted=true;
      else if(c==="{")depth++;
      else if(c==="}"&&--depth===0){try{return record(JSON.parse(body.slice(0,i+1)));}catch{return null;}}
    }
    return null;
  }
  function rendered(node){
    if(!node?.getClientRects?.().length)return false;
    if(typeof node.checkVisibility==="function"&&!node.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}))return false;
    const style=node.ownerDocument?.defaultView?.getComputedStyle(node);
    return style?.display!=="none"&&style?.visibility!=="hidden"&&style?.visibility!=="collapse";
  }
  // Check the full visible body within an explicit budget, not a prefix.
  // Above the budget, access cannot be established from a truncated sample.
  const MAX_VISIBLE_TEXT=1000000;
  const BLOCKED_TEXT=/\b(?:access (?:is )?denied|request (?:has been |was |is )?blocked|verify (?:that )?you(?:['’]re| are) (?:a )?human|are you (?:a )?human|robot check|captcha challenge|human verification (?:required|challenge)|(?:complete|pass|perform) (?:the |a |this )?security check|security check (?:is )?required|unusual traffic|automated access (?:has been )?(?:denied|blocked|detected)|(?:sign in|log in) to (?:continue|view this (?:page|product))|press and hold to verify)\b/i;
  const BLOCKED_UI=/(?:captcha|robot[\s_-]*check|human[\s_-]*verification|challenge[\s_-]*(?:frame|form|platform)|security[\s_-]*check)/i;
  function visibleAccessBlocked(doc){
    const body=doc.body?.innerText;
    if(typeof body!=="string"||body.length>MAX_VISIBLE_TEXT)return true;
    if(BLOCKED_TEXT.test(String(doc.title||"").replace(/\s+/g," "))||BLOCKED_TEXT.test(body.replace(/\s+/g," ")))return true;
    // Modal/form text, ARIA names and visible challenge iframe markers can
    // be absent from body.innerText (for example cross-origin iframe UI).
    const nodes=doc.querySelectorAll('dialog,[role="dialog"],[role="alertdialog"],[aria-modal="true"],form,iframe,[id*="captcha" i],[id*="challenge" i]');
    if(nodes.length>2000)return true;
    for(const node of nodes){
      if(!rendered(node))continue;
      const rect=node.getBoundingClientRect?.();
      if(rect&&(rect.width<=0||rect.height<=0))continue;
      const inner=String(node.innerText||"");
      if(inner.length>MAX_VISIBLE_TEXT)return true;
      const names=["aria-label","title"].map(name=>String(node.getAttribute?.(name)||"")).join(" ");
      if(BLOCKED_TEXT.test((inner+" "+names).replace(/\s+/g," ")))return true;
      const markers=["id","name","src","action"].map(name=>String(node.getAttribute?.(name)||"")).join(" ");
      if(BLOCKED_UI.test(markers+" "+names))return true;
    }
    return false;
  }
  function productFromPage(doc,page){
    const id=productId(page);if(!id)return null;
    if(visibleAccessBlocked(doc))return null;
    const canonical=doc.querySelector('link[rel="canonical"]')?.href;
    if(canonical&&productId(canonical)!==id)return null;
    const headings=[...doc.querySelectorAll("h1")].filter(rendered).map(n=>text(n.innerText||n.textContent).toLowerCase()).filter(s=>s.length>=12);
    if(!headings.length)return null;
    function matchesHeading(value){
      const label=text(value).toLowerCase();
      return label.length>=12&&headings.some(h=>h===label||label.includes(h)||h.includes(label));
    }
    const visibleAssets=new Set([...doc.querySelectorAll("img")].filter(n=>rendered(n)&&n.naturalWidth>0&&n.naturalHeight>0)
      .map(n=>productImage(n.currentSrc||n.src)?.key).filter(Boolean));
    if(!visibleAssets.size)return null;
    const images=new Map();let title="",caption="";
    function add(item){
      if(!item)return;
      const previous=images.get(item.key);
      if(previous?item.size>previous.size:images.size<120)images.set(item.key,item);
    }
    for(const node of doc.querySelectorAll('script:not([src])')){
      const raw=String(node.textContent||"").trim();if(!raw||raw.length>2500000)continue;
      const product=record(apolloState(raw)?.["base-catalog-"+id]);
      const identity=record(product?.identifiers);
      if(product&&String(identity?.itemId)===id&&(product.itemId==null||String(product.itemId)===id)&&matchesHeading(identity.productLabel)){
        title ||= text(identity.productLabel);
        for(const item of (Array.isArray(product.media?.images)?product.media.images:[]).slice(0,120))add(catalogImage(item));
        continue;
      }
      if(node.getAttribute("type")!=="application/ld+json")continue;
      let parsed;try{parsed=JSON.parse(raw);}catch{continue;}
      const items=Array.isArray(parsed)?parsed:Array.isArray(parsed?.["@graph"])?parsed["@graph"]:[parsed];
      for(const item of items.slice(0,100)){
        if(item?.["@type"]!=="Product"||String(item.productID)!==id||!matchesHeading(item.name))continue;
        if(typeof item.offers?.url==="string"){
          try{if(productId(new URL(item.offers.url,page))!==id)continue;}catch{continue;}
        }
        title ||= text(item.name);caption ||= text(item.description).slice(0,50000);
        for(const rawImage of (Array.isArray(item.image)?item.image:[item.image]).slice(0,120))add(productImage(typeof rawImage==="string"?rawImage:rawImage?.url));
      }
    }
    // Public rendering must independently confirm at least one asset from
    // the current item. A hidden hydration shell or blocked page cannot seed
    // an automatic gallery. Only larger renditions explicitly listed in the
    // matching public structured record are eligible.
    if(!title||!images.size||![...images.keys()].some(key=>visibleAssets.has(key)))return null;
    return {platform:"homedepot",pageProductId:id,title,caption,images:[...images.values()].map(v=>v.url)};
  }
  function confirmProductImage(doc,page,id,url){
    // Re-read the live document before each queued image. No stale gallery
    // snapshot survives a same-URL challenge, replaced product or changed URL.
    if(!id||productId(page)!==id)return false;
    const current=productFromPage(doc,page);
    return Boolean(current&&current.pageProductId===id&&current.images.includes(url));
  }
  function fromPage(doc,page){
    if(productId(page))return productFromPage(doc,page);
    const payloads=[];
    for(const node of doc.querySelectorAll('script:not([src])')){
      if(payloads.length>=30)break;
      let raw=String(node.textContent||"").trim();
      if(!raw||raw.length>2500000)continue;
      const assigned=parseHydrationAssignment(raw);
      if(assigned!==null){payloads.push(assigned);continue;}
      if(!/^[\[{]|^%7b|^%5b/i.test(raw))continue;
      try{if(/^%7b|^%5b/i.test(raw))raw=decodeURIComponent(raw);payloads.push(JSON.parse(raw));}catch{/* no execution of page scripts */}
    }
    return extract(page,payloads);
  }
  function galleryFromPage(doc,page){
    // A current, identified structured record is not sufficient when the
    // visitor can no longer see a normal public page. Preserve the existing
    // caption parser and product-specific proof, and apply the same visible
    // access guard only to automatic structured-gallery submissions.
    if(productId(page))return productFromPage(doc,page);
    if(visibleAccessBlocked(doc))return null;
    return fromPage(doc,page);
  }
  globalThis.GalaxyPostAssets=Object.freeze({extract,fromPage,productId,confirmProductImage,galleryFromPage,visibleAccessBlocked});
})();
