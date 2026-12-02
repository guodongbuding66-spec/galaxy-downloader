import {sampleTimes,imageHash,distance,exportSegments} from "./media-lab-core.js";
const $=id=>document.getElementById(id);
const api=globalThis.browser||globalThis.chrome;
const local=path=>api.runtime.getURL(path);
const status=(id,msg)=>{$(id).textContent=msg;};
function save(blob,name){const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);}
const scripts=new Map();
function script(path){if(!scripts.has(path))scripts.set(path,new Promise((resolve,reject)=>{const s=document.createElement("script");s.src=local(path);s.onload=resolve;s.onerror=()=>{scripts.delete(path);reject(Error("未打包 "+path));};document.head.append(s);}));return scripts.get(path);}
let ocrAvailable=false, ocrBusy=false, sceneBusy=false, stop=false;
async function openOCR(){
  await script("vendor/ocr/tesseract.min.js");
  return globalThis.Tesseract.createWorker(["chi_sim","eng"],1,{workerPath:local("vendor/ocr/worker.min.js"),corePath:local("vendor/ocr/core"),langPath:local("vendor/ocr/lang"),workerBlobURL:false,cacheMethod:"none"});
}
async function detectOCR(){try{await script("vendor/ocr/tesseract.min.js");ocrAvailable=true;status("ocr-status","已打包本地 OCR，中文 / 英文");$("ocr-run").disabled=false;}catch{status("ocr-status","未安装 OCR 增强资源。请按 ENGINE.md 构建 OCR 版。");$("scene-ocr").disabled=true;}}
$("ocr-form").addEventListener("submit",async e=>{e.preventDefault();if(ocrBusy||sceneBusy||!ocrAvailable)return;const file=$("ocr-file").files[0];if(!file||file.size>32*1024*1024){status("ocr-status","请选择不超过 32 MiB 的图片");return;}ocrBusy=true;$("ocr-run").disabled=true;$("scene-run").disabled=true;$("ocr-result").value="";$("ocr-save").disabled=true;let worker;try{status("ocr-status","正在启动识别模型…");worker=await openOCR();const result=await worker.recognize(file);$("ocr-result").value=result.data.text||"";$("ocr-save").disabled=!$("ocr-result").value;status("ocr-status","识别完成，结果需人工核对");}catch(error){status("ocr-status",String(error.message||error));}finally{if(worker)await worker.terminate().catch(()=>{});ocrBusy=false;$("ocr-run").disabled=false;$("scene-run").disabled=false;}});
$("ocr-save").addEventListener("click",()=>save(new Blob([$("ocr-result").value],{type:"text/plain;charset=utf-8"}),"galaxy-ocr.txt"));
function eventOnce(video,name,trigger){return new Promise((resolve,reject)=>{let timer;const cleanup=()=>{clearTimeout(timer);video.removeEventListener(name,ok);video.removeEventListener("error",fail);};const ok=()=>{cleanup();resolve();};const fail=()=>{cleanup();reject(Error("视频无法解码或定位"));};video.addEventListener(name,ok,{once:true});video.addEventListener("error",fail,{once:true});timer=setTimeout(fail,12000);try{trigger();}catch{fail();}});}
$("scene-stop").addEventListener("click",()=>{stop=true;status("scene-status","当前帧处理完成后停止");});
$("scene-form").addEventListener("submit",async e=>{
  e.preventDefault();if(sceneBusy||ocrBusy)return;const file=$("scene-file").files[0];if(!file||file.size>512*1024*1024){status("scene-status","请选择不超过 512 MiB 的本地视频");return;}
  sceneBusy=true;stop=false;$("scene-run").disabled=true;$("scene-stop").disabled=false;$("ocr-run").disabled=true;
  const object=URL.createObjectURL(file),video=document.createElement("video");video.preload="auto";video.muted=true;
  let worker;
  try{
    await script("vendor/jszip.min.js");
    await eventOnce(video,"loadeddata",()=>{video.src=object;});
    const times=sampleTimes(video.duration,Number($("scene-count").value));
    const threshold=Number($("scene-threshold").value);
    if(!Number.isInteger(threshold)||threshold<1||threshold>64)throw Error("阈值必须为 1–64");
    const zip=new globalThis.JSZip(),small=document.createElement("canvas"),large=document.createElement("canvas");small.width=9;small.height=8;
    const ctx=small.getContext("2d",{willReadFrequently:true}),largeCtx=large.getContext("2d");
    const scale=Math.min(1,1920/Math.max(video.videoWidth,video.videoHeight));
    large.width=Math.max(1,Math.round(video.videoWidth*scale));large.height=Math.max(1,Math.round(video.videoHeight*scale));
    const hashes=[],report=[];let bytes=0;
    if($("scene-ocr").checked){if(!ocrAvailable)throw Error("OCR 未打包");worker=await openOCR();}
    for(let n=0;n<times.length;n++){
      if(stop)break;
      status("scene-status","采样 "+(n+1)+"/"+times.length+" · 已保留 "+report.length+" 帧");
      const time=times[n];if(Math.abs(video.currentTime-time)>.0001)await eventOnce(video,"seeked",()=>{video.currentTime=time;});
      ctx.drawImage(video,0,0,9,8);const hash=imageHash(ctx.getImageData(0,0,9,8).data);
      if(hashes.some(old=>distance(old,hash)<threshold))continue;
      hashes.push(hash);largeCtx.drawImage(video,0,0,large.width,large.height);
      const blob=await new Promise(resolve=>large.toBlob(resolve,"image/jpeg",.94));if(!blob)throw Error("帧导出失败");
      if(bytes+blob.size>128*1024*1024){stop=true;break;}bytes+=blob.size;
      const name="frame-"+String(report.length+1).padStart(3,"0")+".jpg";zip.file(name,blob);
      let text="";if(worker){try{text=(await worker.recognize(blob)).data.text||"";}catch(error){text="";report.push({file:name,timeSeconds:time,ocrError:String(error.message||error)});continue;}}
      report.push({file:name,timeSeconds:time,text});
    }
    if(!report.length)throw Error("没有可导出的关键帧");
    zip.file("frames.json",JSON.stringify({sampled:times.length,partial:stop,watermarkStatus:"preserved",frames:report},null,2));
    if(worker)zip.file("ocr.txt",report.map(x=>x.timeSeconds.toFixed(3)+"s\n"+(x.text||"")).join("\n\n"));
    save(await zip.generateAsync({type:"blob",compression:"STORE"}),"galaxy-keyframes.zip");status("scene-status","已导出 "+report.length+" 帧"+(stop?"（部分结果）":""));
  }catch(error){status("scene-status",String(error.message||error));}
  finally{if(worker)await worker.terminate().catch(()=>{});video.removeAttribute("src");video.load();URL.revokeObjectURL(object);sceneBusy=false;$("scene-run").disabled=false;$("scene-stop").disabled=true;$("ocr-run").disabled=!ocrAvailable;}
});
let segments=[],asrBusy=false;
const BASE="http://127.0.0.1:17837";
async function request(path,body,timeout=30000){
  const token=$("asr-token").value.trim();const headers={};if(token)headers.Authorization="Bearer "+token;
  if(body!==undefined)headers["Content-Type"]="application/json";
  const response=await fetch(BASE+path,{method:body===undefined?"GET":"POST",headers,body:body===undefined?undefined:JSON.stringify(body),credentials:"omit",redirect:"error",signal:AbortSignal.timeout(timeout)});
  const data=await response.json();if(!response.ok||!data.ok)throw Error(data.error||data.code||"HTTP "+response.status);return data;
}
$("asr-load").addEventListener("click",async()=>{if(asrBusy)return;asrBusy=true;$("asr-load").disabled=true;$("asr-run").disabled=true;
  try{await request("/v1/asr/providers");await request("/v1/media/sync",{});const data=await request("/v1/media?limit=100");const select=$("asr-media");select.replaceChildren();
    for(const item of data.items||[]){if(!["audio","video"].includes(item.mediaType)||!/^[a-f0-9]{16,64}$/.test(item.id))continue;const option=document.createElement("option");option.value=item.id;option.textContent=item.title||item.id;select.append(option);}
    select.disabled=!select.options.length;$("asr-run").disabled=select.disabled;status("asr-status",select.disabled?"媒体库为空，请先下载媒体":"已连接 · "+select.options.length+" 项媒体");
  }catch(error){status("asr-status","本机 ASR 不可用："+String(error.message||error));}
  finally{asrBusy=false;$("asr-load").disabled=false;}
});
$("asr-run").addEventListener("click",async()=>{if(asrBusy)return;const mediaId=$("asr-media").value;if(!/^[a-f0-9]{16,64}$/.test(mediaId))return;asrBusy=true;$("asr-run").disabled=true;$("asr-load").disabled=true;$("asr-media").disabled=true;segments=[];$("asr-result").value="";for(const format of ["txt","srt","vtt"])$("asr-"+format).disabled=true;
  try{status("asr-status","本机语音识别运行中，请保持页面打开");await request("/v1/asr/transcribe",{mediaId,language:$("asr-language").value},14400000);
    await request("/v1/transcripts/"+mediaId+"/index",{},120000);
    const data=await request("/v1/transcripts/"+mediaId+"?limit=5000");segments=Array.isArray(data.segments)?data.segments:[];
    $("asr-result").value=exportSegments(segments,"txt");for(const format of ["txt","srt","vtt"])$("asr-"+format).disabled=!segments.length;
    status("asr-status","识别完成 · "+segments.length+" 段"+(segments.length>=5000?"（展示与导出上限 5000 段）":""));
  }catch(error){status("asr-status",String(error.message||error));}
  finally{asrBusy=false;$("asr-run").disabled=false;$("asr-load").disabled=false;$("asr-media").disabled=false;}
});
for(const format of ["txt","srt","vtt"])$("asr-"+format).addEventListener("click",()=>save(new Blob([exportSegments(segments,format)],{type:"text/plain;charset=utf-8"}),"galaxy-transcript."+format));
void detectOCR();
