/* Strict bounded clear-VOD support. Never fetch keys, licenses or remote scripts. */
import { httpUrl, INPUT_LIMIT } from "./download-center-core.js";
export const MAX_SEGMENTS=800;
const MAX_MANIFEST=1024*1024;
function fail(message){throw new Error(message+"；请使用本地引擎处理该资源");}
function source(value,base){
  const url=httpUrl(new URL(value,base).href);
  if(new URL(base).protocol==="https:"&&url.protocol!=="https:")fail("拒绝 HTTPS 降级资源");
  return url.href;
}
function attribute(line,name){
  const match=line.match(new RegExp("(?:^|[:,])"+name+'=("([^"]*)"|([^,]*))'));
  return match?(match[2]??match[3]):"";
}
export function parseHls(text,base){
  const lines=text.replace(/^\uFEFF/,"").split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
  if(lines[0]!=="#EXTM3U")fail("无效 HLS 清单");
  for(const line of lines){
    if(/^#EXT-X-(?:KEY|SESSION-KEY):/.test(line)&&attribute(line,"METHOD")!=="NONE")fail("不支持加密流");
    if(/^#EXT-X-(?:BYTERANGE|DISCONTINUITY|GAP|SKIP|DEFINE|PART|PRELOAD-HINT|I-FRAMES-ONLY)(?::|$)/.test(line))fail("不支持该 HLS 分段类型");
  }
  const variants=[];
  for(let i=0;i<lines.length;i++){
    if(lines[i].startsWith("#EXT-X-STREAM-INF:")){
      const line=lines[i],uri=lines[i+1];
      if(!uri||uri.startsWith("#"))fail("无效 HLS 变体");
      if(attribute(line,"AUDIO")||attribute(line,"VIDEO"))continue;
      variants.push({url:source(uri,base),bandwidth:Number(attribute(line,"BANDWIDTH"))||0});
    }
  }
  if(lines.some(x=>x.startsWith("#EXT-X-STREAM-INF:"))){
    if(!variants.length)fail("独立音视频变体暂不支持");
    variants.sort((a,b)=>b.bandwidth-a.bandwidth);
    return {kind:"master",url:variants[0].url};
  }
  if(!lines.includes("#EXT-X-ENDLIST"))fail("仅支持已结束的点播流");
  let map=null;
  const segments=[];
  for(const line of lines){
    if(line.startsWith("#EXT-X-MAP:")){
      if(attribute(line,"BYTERANGE"))fail("不支持初始化分段字节范围");
      const uri=attribute(line,"URI");
      if(!uri)fail("初始化分段缺失");
      const next=source(uri,base);
      if((map&&map!==next)||(!map&&segments.length))fail("不支持多初始化分段");
      map=next;
    }else if(!line.startsWith("#")){
      if(segments.length>=MAX_SEGMENTS)fail("分段数量超出限制");
      segments.push(source(line,base));
    }
  }
  if(!segments.length)fail("无可下载分段");
  return {kind:"media",tracks:[{kind:"muxed",extension:map?"mp4":"ts",urls:map?[map,...segments]:segments}]};
}
function children(node,name){return Array.from(node.children).filter(x=>x.localName===name);}
function child(node,name){return children(node,name)[0];}
function nestedBase(node,base){
  const items=children(node,"BaseURL");
  if(items.length>1)fail("不支持多 CDN BaseURL");
  return items.length?source(items[0].textContent.trim(),base):base;
}
function dashInt(value,label,min=0){
  if(!/^\d+$/.test(String(value??"")))fail("无效 DASH "+label);
  const n=Number(value);
  if(!Number.isSafeInteger(n)||n<min)fail("无效 DASH "+label);
  return n;
}
function isoSeconds(value){
  const m=String(value||"").match(/^P(?:(\d+)D)?T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$/);
  return m?Number(m[1]||0)*86400+Number(m[2]||0)*3600+Number(m[3]||0)*60+Number(m[4]||0):NaN;
}
function dashUrl(template,rep,number,time,base){
  const rendered=template.replace(/\$\$|\$(RepresentationID|Bandwidth|Number|Time)(?:%0(\d{1,2})d)?\$/g,(token,key,width)=>{
    if(token==="$$")return "\u0000";
    const value=key==="RepresentationID"?rep.getAttribute("id"):key==="Bandwidth"?rep.getAttribute("bandwidth"):key==="Number"?number:time;
    if(value==null||String(value)===""||(width&&(!/^\d+$/.test(String(value))||Number(width)>20)))fail("无法展开 DASH 模板");
    return width?String(value).padStart(Number(width),"0"):String(value);
  });
  if(rendered.includes("$"))fail("不支持 DASH 模板变量");
  return source(rendered.replaceAll("\u0000","$"),base);
}
function templateUrls(nodes,rep,base,duration){
  const templates=nodes.map(n=>child(n,"SegmentTemplate")).filter(Boolean);
  if(!templates.length)return null;
  const attr=(name,fallback)=>{for(const node of [...templates].reverse()){if(node.hasAttribute(name))return node.getAttribute(name);}return fallback;};
  const init=attr("initialization",""),media=attr("media","");
  if(!init||!media)fail("DASH 模板缺少初始化或媒体地址");
  const timescale=dashInt(attr("timescale","1"),"timescale",1);
  let number=dashInt(attr("startNumber","1"),"startNumber");
  const offset=dashInt(attr("presentationTimeOffset","0"),"presentationTimeOffset");
  const timeline=[...templates].reverse().map(n=>child(n,"SegmentTimeline")).find(Boolean);
  const urls=[dashUrl(init,rep,number,offset,base)];
  const push=(time)=>{
    if(urls.length>MAX_SEGMENTS||!Number.isSafeInteger(time)||!Number.isSafeInteger(number))fail("DASH 模板分段数量或时间超限");
    urls.push(dashUrl(media,rep,number++,time,base));
  };
  if(timeline){
    const entries=children(timeline,"S");
    if(!entries.length)fail("DASH 时间轴为空");
    let time=0;
    for(let i=0;i<entries.length;i++){
      const entry=entries[i];
      if(entry.hasAttribute("t"))time=dashInt(entry.getAttribute("t"),"t");
      const d=dashInt(entry.getAttribute("d"),"d",1);
      const raw=entry.getAttribute("r")??"0";
      if(!/^-?\d+$/.test(raw))fail("无效 DASH 重复次数");
      let repeat=Number(raw);
      if(!Number.isSafeInteger(repeat)||repeat < -1)fail("无效 DASH 重复次数");
      if(repeat===-1){
        const next=entries[i+1];
        if(next&&!next.hasAttribute("t"))fail("无法确定 DASH 重复分段边界");
        const end=next?dashInt(next.getAttribute("t"),"t"):offset+duration*timescale;
        if(!Number.isFinite(end)||end<=time)fail("DASH 无限时间轴");
        repeat=Math.ceil((end-time)/d)-1;
      }
      if(repeat+1>MAX_SEGMENTS+1-urls.length)fail("DASH 分段数量超出限制");
      for(let j=0;j<=repeat;j++){push(time);time+=d;}
    }
  }else{
    const d=dashInt(attr("duration",null),"duration",1);
    const count=Math.ceil(duration*timescale/d);
    if(!Number.isFinite(count)||count<1||count>MAX_SEGMENTS)fail("无法确定 DASH 模板分段数量");
    for(let i=0;i<count;i++)push(i*d+offset);
  }
  if(urls.length<2)fail("DASH 无媒体分段");
  return urls;
}
export function parseDash(text,base){
  if(/<!DOCTYPE|<!ENTITY/i.test(text))fail("不支持外部 XML 实体");
  const doc=new DOMParser().parseFromString(text,"application/xml");
  const root=doc.documentElement;
  if(root.localName!=="MPD"||doc.getElementsByTagName("parsererror").length)fail("无效 DASH 清单");
  if(Array.from(doc.getElementsByTagName("*")).some(x=>x.localName==="ContentProtection"))fail("不支持加密 DASH");
  if((root.getAttribute("type")||"static")!=="static")fail("仅支持静态 DASH");
  const periods=children(root,"Period");
  if(periods.length!==1)fail("仅支持单 Period DASH");
  const period=periods[0];
  const rootBase=nestedBase(period,nestedBase(root,base));
  const tracks=[];
  for(const type of ["video","audio"]){
    const choices=[];
    for(const group of children(period,"AdaptationSet")){
      const groupBase=nestedBase(group,rootBase);
      for(const rep of children(group,"Representation")){
        const mime=rep.getAttribute("mimeType")||group.getAttribute("mimeType")||"";
        const kind=rep.getAttribute("contentType")||group.getAttribute("contentType")||mime.split("/")[0];
        if(kind!==type||!mime.endsWith("/mp4"))continue;
        choices.push({rep,group,base:nestedBase(rep,groupBase),bandwidth:Number(rep.getAttribute("bandwidth"))||0});
      }
    }
    choices.sort((a,b)=>b.bandwidth-a.bandwidth);
    if(!choices.length)continue;
    const {rep,group,base:repBase}=choices[0];
    const nodes=[period,group,rep];
    if(nodes.some(n=>child(n,"SegmentBase")))fail("不支持 DASH SegmentBase");
    const list=child(rep,"SegmentList")||child(group,"SegmentList")||child(period,"SegmentList");
    const hasTemplate=nodes.some(n=>child(n,"SegmentTemplate"));
    if(list&&hasTemplate)fail("不支持混合 DASH 分段描述");
    if(hasTemplate){
      const duration=isoSeconds(period.getAttribute("duration")||root.getAttribute("mediaPresentationDuration"));
      tracks.push({kind:type,extension:"mp4",urls:templateUrls(nodes,rep,repBase,duration)});
      continue;
    }
    if(!list)fail("DASH 分段描述缺失");
    const init=child(list,"Initialization"),urls=[];
    if(!init?.getAttribute("sourceURL")||init.hasAttribute("range"))fail("DASH 初始化分段缺失或使用范围");
    urls.push(source(init.getAttribute("sourceURL"),repBase));
    for(const segment of children(list,"SegmentURL")){
      if(segment.hasAttribute("mediaRange")||segment.hasAttribute("indexRange")||!segment.getAttribute("media"))fail("不支持 DASH 分段范围");
      if(urls.length>MAX_SEGMENTS)fail("DASH 分段数量超出限制");
      urls.push(source(segment.getAttribute("media"),repBase));
    }
    if(urls.length<2)fail("DASH 无媒体分段");
    tracks.push({kind:type,extension:"mp4",urls});
  }
  if(!tracks.some(t=>t.kind==="video"))fail("未找到受支持的 DASH 视频轨");
  return {kind:"media",tracks};
}
async function readBounded(response,limit,signal){
  if(!response.ok||!response.body)throw Error("资源读取失败：HTTP "+response.status);
  if(Number(response.headers.get("content-length"))>limit)throw Error("媒体超过大小限制");
  const reader=response.body.getReader(),parts=[];let size=0;
  try{
    for(;;){
      if(signal?.aborted)throw new DOMException("Cancelled","AbortError");
      const {done,value}=await reader.read();
      if(done)break;
      size+=value.byteLength;
      if(size>limit)throw Error("媒体超过大小限制");
      parts.push(value);
    }
  }catch(e){await reader.cancel().catch(()=>{});throw e;}
  finally{reader.releaseLock();}
  if(!size)throw Error("空资源");
  return parts;
}
export async function collectStream(value,signal,onProgress=()=>{},fetcher=fetch){
  let url=httpUrl(value).href;
  let plan;
  for(let depth=0;depth<4;depth++){
    const response=await fetcher(url,{credentials:"omit",redirect:"follow",signal});
    const finalUrl=source(response.url||url,url);
    const bytes=await readBounded(response,MAX_MANIFEST,signal);
    const text=new TextDecoder().decode(new Uint8Array(await new Blob(bytes).arrayBuffer())).trim();
    plan=text.startsWith("#EXTM3U")?parseHls(text,finalUrl):parseDash(text,finalUrl);
    if(plan.kind==="media")break;
    url=plan.url;
  }
  if(plan?.kind!=="media")fail("变体嵌套过深");
  const count=plan.tracks.reduce((n,t)=>n+t.urls.length,0);
  if(count>MAX_SEGMENTS+2)fail("分段总数超出限制");
  let used=0,done=0;
  const tracks=[];
  for(const track of plan.tracks){
    const parts=[];
    for(const target of track.urls){
      const response=await fetcher(target,{credentials:"omit",redirect:"follow",signal});
      source(response.url||target,target);
      if(/^(?:text\/|application\/(?:json|xml|dash\+xml|vnd\.apple\.mpegurl))/i.test(response.headers.get("content-type")||""))throw Error("分段返回了非媒体内容");
      for(const bytes of await readBounded(response,INPUT_LIMIT-used,signal)){used+=bytes.byteLength;parts.push(bytes);}
      onProgress(++done,count,used);
    }
    tracks.push({kind:track.kind,extension:track.extension,data:new Uint8Array(await new Blob(parts).arrayBuffer())});
  }
  return tracks;
}
export function muxArgs(tracks){
  const args=[];
  tracks.forEach((track,index)=>args.push("-i","stream-"+index+"."+track.extension));
  const video=tracks.findIndex(t=>t.kind==="video"),audio=tracks.findIndex(t=>t.kind==="audio");
  if(video>=0){args.push("-map",video+":v:0");if(audio>=0)args.push("-map",audio+":a:0");}
  return [...args,"-c","copy","-movflags","+faststart","galaxy-stream.mp4"];
}
