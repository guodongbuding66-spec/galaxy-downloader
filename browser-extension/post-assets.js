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
      const candidates=[value.originalUrl,value.originUrl,value.original_url,value.origin_url,value.urlDefault,value.url_default,...list(value.download_url_list),...list(value.downloadUrlList),...list(value.url_list),...list(value.urlList),value.url,value.urlPre];
      for(const info of list(value.infoList??value.info_list))if(object(info)&&/^(?:WB_DFT|original|origin)$/i.test(str(info.imageScene??info.image_scene)))candidates.unshift(info.url);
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
  function fromPage(doc,page){
    const payloads=[];
    for(const node of doc.querySelectorAll('script[type="application/json"],script[type="application/ld+json"],script#RENDER_DATA,script#__NEXT_DATA__')){
      if(payloads.length>=30)break;
      let raw=String(node.textContent||"").trim();
      if(!raw||raw.length>2500000)continue;
      try{if(/^%7b|^%5b/i.test(raw))raw=decodeURIComponent(raw);payloads.push(JSON.parse(raw));}catch{/* no execution of page scripts */}
    }
    return extract(page,payloads);
  }
  globalThis.GalaxyPostAssets=Object.freeze({extract,fromPage});
})();
