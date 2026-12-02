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
  function fromPage(doc,page){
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
  globalThis.GalaxyPostAssets=Object.freeze({extract,fromPage});
})();
