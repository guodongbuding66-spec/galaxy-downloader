import {INPUT_LIMIT,httpUrl,directFilename,outputArgs,readLimited} from "./download-center-core.js";
import {collectStream,muxArgs} from "./stream-core.js";
const $ = id => document.getElementById(id);
const api = globalThis.browser || globalThis.chrome;
const stateKey = "galaxyDownloadCenterIds";
const say = (id,text) => { $(id).textContent = text; };
const urlFor = path => api.runtime.getURL(path);
async function remember(id) {
  try { return (await api.runtime.sendMessage({type:"galaxy:remember-download",id})).ok === true; }
  catch { return false; }
}
let refreshVersion = 0;
async function refresh() {
  const version = ++refreshVersion;
  const stored = await api.storage.local.get(stateKey);
  const list = document.createDocumentFragment();
  for (const id of (stored[stateKey]||[]).slice(0,15)) {
    if (version !== refreshVersion) return;
    const [item] = await api.downloads.search({id}); if (!item) continue;
    const row = document.createElement("li"), label = document.createElement("div"), detail = document.createElement("small"), actions = document.createElement("div");
    label.textContent = item.filename.split(/[\\/]/).pop();
    const pct = item.totalBytes>0 ? " · "+Math.min(100,Math.round(100*item.bytesReceived/item.totalBytes))+"%" : "";
    detail.textContent = ({complete:"已完成",in_progress:"下载中",interrupted:"已中断"})[item.state] || item.state;
    detail.textContent += (item.paused?" · 已暂停":"")+pct;
    label.append(detail); actions.className="task-actions";
    function action(text,fn) {const b=document.createElement("button");b.type="button";b.className="secondary";b.textContent=text;b.addEventListener("click",async()=>{b.disabled=true;try{await fn();await refresh();}catch(e){say("download-status",String(e.message||e));b.disabled=false;}});actions.append(b);}
    if(item.state==="in_progress"){if(item.paused)action("继续",()=>api.downloads.resume(id));else action("暂停",()=>api.downloads.pause(id));action("取消",()=>api.downloads.cancel(id));}
    if(item.state==="interrupted"&&item.canResume)action("重试",()=>api.downloads.resume(id));
    if(item.state==="complete")action("显示文件",()=>api.downloads.show(id));
    row.append(label,actions);list.append(row);
  }
  if(!list.children.length){const row=document.createElement("li");row.textContent="暂无下载任务";list.append(row);}
  if (version === refreshVersion) $("download-list").replaceChildren(list);
}
// Submission, history storage and presentation are separate outcomes.
// A browser-accepted ID is never converted back into a submission failure
// just because a subsequent history read/write or download query fails.
async function refreshAccepted(statusId,message) {
  say(statusId,message);
  try { await refresh(); }
  catch { say(statusId,message+" 下载中心暂未刷新，请查看浏览器下载列表确认实际状态。"); }
}
$("direct-form").addEventListener("submit",async e=>{
  e.preventDefault();const btn=e.submitter;btn.disabled=true;
  try {
    const url=httpUrl($("direct-url").value);
    const id=await api.downloads.download({url:url.href,filename:directFilename(url.href),saveAs:true,conflictAction:"uniquify"});
    say("download-status","已提交给浏览器，正在记录历史。");
    const saved=await remember(id);
    await refreshAccepted("download-status",saved?"已提交给浏览器，实际完成状态以浏览器下载记录为准。":"已提交给浏览器，但历史记录未保存。请查看浏览器下载列表。");
  } catch(error) { say("download-status",String(error.message||error)); }
  finally { btn.disabled=false; }
});
$("history-refresh").addEventListener("click",()=>refresh().catch(e=>say("download-status",String(e.message||e))));
const onDownloadChange=()=>refresh().catch(()=>{});
const onHistoryChange=(changes,area)=>{if(area==="local" && changes[stateKey])onDownloadChange();};
api.storage.onChanged.addListener(onHistoryChange);
api.downloads.onChanged.addListener(onDownloadChange);
window.addEventListener("pagehide",()=>{api.downloads.onChanged.removeListener(onDownloadChange);api.storage.onChanged.removeListener(onHistoryChange);},{once:true});
void refresh().catch(e=>say("download-status",String(e.message||e)));
let ffmpeg=null, controller=null, busy=false, ready=false;
const streamMode=()=> $("media-format").value==="stream";
function syncFrameTime(){const frame=$("media-format").value==="png";$("frame-time-label").hidden=!frame;$("frame-time").disabled=!frame;$("media-file").disabled=streamMode();if(streamMode())$("media-file").value="";}
$("media-format").addEventListener("change",syncFrameTime);syncFrameTime();
async function detect() {
  try {
    const ffmpegModule=await import(urlFor("vendor/ffmpeg/index.js"));
    const response=await fetch(urlFor("vendor/core/ffmpeg-core.js"));
    if(!response.ok||typeof ffmpegModule.FFmpeg!=="function")throw Error("missing");
    await response.body?.cancel();
    ready=true;say("engine-state","已打包 · 按需启动");$("media-run").disabled=false;
  }catch{say("engine-state","未打包");say("media-status","当前为轻量版。请使用 build-enhanced.mjs 构建内置 FFmpeg 版本，或使用桌面引擎。");}
}
$("media-cancel").addEventListener("click",()=>{
  if($("media-cancel").disabled||!controller)return;
  controller.abort();ffmpeg?.terminate();ffmpeg=null;say("media-status","正在取消…");
});
$("media-form").addEventListener("submit",async e=>{
  e.preventDefault();if(busy||!ready)return;busy=true;
  $("media-run").disabled=true;$("media-cancel").disabled=false;$("media-progress").hidden=false;$("media-progress").removeAttribute("value");
  const current=new AbortController();controller=current;
  const check=()=>{if(current.signal.aborted)throw new DOMException("Cancelled","AbortError");};
  let engine;let output;let input="input.media";
  try{
    const file=$("media-file").files[0], link=$("media-url").value.trim();
    const format=$("media-format").value;
    const stream=format==="stream";
    const args=stream?[]:outputArgs(format,$("frame-time").value);
    if(Boolean(file)===Boolean(link)||stream&&!link)throw Error("请选择一个本地文件或输入一个在线媒体链接；流媒体模式仅接受清单链接");
    if(file&&file.size>INPUT_LIMIT)throw Error("文件超过 128 MiB，请使用桌面引擎");
    say("media-status","正在读取媒体…");
    const tracks=stream?await collectStream(link,current.signal,(done,total,bytes)=>{say("media-status",`正在下载分段 ${done}/${total} · ${(bytes/1048576).toFixed(1)} MiB`);$("media-progress").value=done/total*.8;}):null;
    const data=stream?null:file?new Uint8Array(await file.arrayBuffer()):await readLimited(await fetch(httpUrl(link).href,{credentials:"omit",signal:current.signal}),current.signal);
    check();
    const {FFmpeg}=await import(urlFor("vendor/ffmpeg/index.js"));check();engine=new FFmpeg();ffmpeg=engine;
    engine.on("progress",({progress})=>{if(Number.isFinite(progress))$("media-progress").value=Math.max(0,Math.min(.99,progress));});
    say("media-status","正在启动 FFmpeg…");
    await engine.load({coreURL:urlFor("vendor/core/ffmpeg-core.js"),wasmURL:urlFor("vendor/core/ffmpeg-core.wasm")});check();
    output=stream?"galaxy-stream.mp4":"galaxy-output."+format;
    if(tracks){for(const [index,track] of tracks.entries()){check();await engine.writeFile("stream-"+index+"."+track.extension,track.data);}}else await engine.writeFile(input,data);
    check();say("media-status",stream?"正在无损封装音视频…":"正在处理媒体…");
    const code=await engine.exec(tracks?muxArgs(tracks):["-i",input,...args,output]);check();
    if(code!==0)throw Error("FFmpeg 处理失败（退出码 "+code+"）");
    const result=await engine.readFile(output);check();if(!(result instanceof Uint8Array)||!result.length)throw Error("输出为空");
    const blobUrl=URL.createObjectURL(new Blob([result],{type:format==="png"?"image/png":(format==="mp4"||stream)?"video/mp4":format==="mp3"?"audio/mpeg":"audio/wav"}));
    // Once handed to saveAs the browser owns the pending save. Processing
    // cancellation cannot undo a save dialog or a download ID not yet known.
    $("media-cancel").disabled=true;
    say("media-status","媒体处理完成，等待浏览器确认保存。请在浏览器保存对话框或下载列表中取消。");
    let id;
    try { id=await api.downloads.download({url:blobUrl,filename:output,saveAs:true,conflictAction:"uniquify"}); }
    catch(error) { URL.revokeObjectURL(blobUrl);throw error; }
    // The browser has accepted the blob. Retain it until a terminal receipt
    // (or page closure), even if its immediate status query/history fails.
    let released=false, observationUnavailable=false;
    const release=delta=>{
      if(released||delta.id!==id||!["complete","interrupted"].includes(delta.state?.current))return;
      released=true;URL.revokeObjectURL(blobUrl);api.downloads.onChanged.removeListener(release);
    };
    say("media-status","处理完成，已提交保存任务，正在记录历史。");
    try {
      api.downloads.onChanged.addListener(release);
      const [item]=await api.downloads.search({id});
      if(item&&["complete","interrupted"].includes(item.state))release({id,state:{current:item.state}});
    } catch { observationUnavailable=true; }
    const saved=await remember(id);
    $("media-progress").value=1;
    const message=saved?"处理完成，已提交保存任务。":"已提交保存任务，但历史记录未保存。请查看浏览器下载列表。";
    await refreshAccepted("media-status",message+(observationUnavailable?" 暂无法直接确认浏览器下载状态。":""));
  }catch(error){say("media-status",current.signal.aborted?"任务已取消。":String(error.message||error));}
  finally{if(engine&&ffmpeg===engine){engine.terminate();ffmpeg=null;}controller=null;busy=false;$("media-run").disabled=!ready;$("media-cancel").disabled=true;$("media-progress").hidden=true;}
});
void detect();
