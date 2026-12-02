import {httpUrl} from "./download-center-core.js";
const api=globalThis.browser||globalThis.chrome;
const $=id=>document.getElementById(id);
const HOST="com.galaxy_downloader.local_engine";
const status=message=>{$("native-status").textContent=message;};
let connected=false,busy=false,parsed=null;
$("native-id").value=api.runtime.id;
function sync(){
  $("native-connect").disabled=busy;
  $("native-parse").disabled=busy||!connected;
  $("native-download").disabled=busy||!parsed||!connected;
  $("native-copy").disabled=busy||!parsed?.caption;
}
function clear(){parsed=null;$("native-preview").hidden=true;sync();}
async function send(message){
  const result=await api.runtime.sendNativeMessage(HOST,message);
  if(!result||result.ok!==true)throw Error(result?.error||"本机连接器请求失败");
  return result;
}
$("native-connect").addEventListener("click",async()=>{
  if(busy)return;
  busy=true;connected=false;clear();status("正在检测本机连接器…");
  try{
    // Optional permission is requested from this explicit user gesture only.
    const permission=await api.permissions.request({permissions:["nativeMessaging"]});
    if(!permission)throw Error("未授予本机消息权限");
    const result=await send({op:"status"});
    connected=true;status("已连接本地引擎 "+(result.version||"")+" · yt-dlp "+(result.ytDlpReady?"就绪":"状态待确认"));
  }catch(error){status(String(error.message||error)+"。请确认已注册连接器并启动本地引擎。");}
  finally{busy=false;sync();}
});
$("native-url").addEventListener("input",clear);
$("native-form").addEventListener("submit",async event=>{
  event.preventDefault();if(busy||!connected)return;
  clear();let source;
  try{source=httpUrl($("native-url").value).href;}catch(error){status(String(error.message||error));return;}
  busy=true;sync();status("正在通过本机 yt-dlp 解析…");
  try{
    const result=await send({op:"parse",url:source});
    if(httpUrl($("native-url").value).href!==source)return;
    parsed={...result,url:source};$("native-title").textContent=result.title||"未命名作品";
    $("native-meta").textContent=[result.platform,result.author,result.publishedAt].filter(Boolean).join(" · ");
    $("native-caption").value=result.caption||"";$("native-preview").hidden=false;
    status("解析完成。下载将由本地引擎执行。");
  }catch(error){status(String(error.message||error));}
  finally{busy=false;sync();}
});
$("native-copy").addEventListener("click",async()=>{
  if(!parsed?.caption)return;
  try{await navigator.clipboard.writeText(parsed.caption);status("已复制作品文案");}
  catch{$("native-caption").select();status("无法访问剪贴板，请手动复制。");}
});
$("native-download").addEventListener("click",async()=>{
  if(busy||!parsed||!connected)return;
  busy=true;sync();
  try{const result=await send({op:"download",url:parsed.url,quality:$("native-quality").value});status(result.message||"已提交至本机队列；请在 Local Engine 中查看实际进度。");}
  catch(error){status(String(error.message||error));}
  finally{busy=false;sync();}
});
sync();
