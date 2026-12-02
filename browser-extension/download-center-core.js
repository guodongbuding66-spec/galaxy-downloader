export const INPUT_LIMIT = 128 * 1024 * 1024;
export function httpUrl(value) {
  const url = new URL(String(value).trim());
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) throw new Error("仅支持不含账号密码的 HTTP(S) 链接");
  return url;
}
export function outputArgs(format, seconds = 0) {
  if (format === "png") {
    const time = Number(seconds);
    if (!Number.isFinite(time) || time < 0 || time > 86400) throw new Error("截帧时间超出范围");
    return ["-ss",String(time),"-map","0:v:0","-frames:v","1","-c:v","png"];
  }
  if (format === "mp3") return ["-vn","-c:a","libmp3lame","-q:a","2"];
  if (format === "wav") return ["-vn","-c:a","pcm_s16le"];
  if (format === "mp4") return ["-c:v","libx264","-preset","fast","-c:a","aac","-movflags","+faststart"];
  throw new Error("不支持的输出格式");
}
export function directFilename(value) {
  const url = httpUrl(value);
  let name = url.pathname.split("/").pop() || "";
  try { name = decodeURIComponent(name); } catch { /* preserve encoded name */ }
  name = name.replace(/[\\/:*?"<>|\u0000-\u001f]/g,"_").replace(/^\.+|[. ]+$/g,"").slice(0,120);
  if (!name || !/\.[a-z0-9]{1,8}$/i.test(name) || /\.(?:html?|m3u8|mpd)$/i.test(name)) throw new Error("请填写可直接保存的文件链接；网页和流媒体清单请使用解析引擎");
  return name;
}
export async function readLimited(response, signal) {
  if (!response.ok) throw new Error("下载失败：HTTP " + response.status);
  if (/^(?:text\/html|application\/(?:json|dash\+xml|vnd\.apple\.mpegurl)|audio\/mpegurl)/i.test(response.headers.get("content-type") || "")) throw new Error("该链接不是直接媒体文件");
  if (Number(response.headers.get("content-length")) > INPUT_LIMIT) throw new Error("文件超过 128 MiB，请使用桌面引擎");
  if (!response.body) throw new Error("响应无可读取内容");
  const reader = response.body.getReader(); let size = 0; const chunks = [];
  try {
    for (;;) {
      if (signal?.aborted) throw new DOMException("Cancelled","AbortError");
      const {done,value} = await reader.read(); if (done) break;
      size += value.byteLength;
      if (size > INPUT_LIMIT) throw new Error("文件超过 128 MiB，请使用桌面引擎");
      chunks.push(value);
    }
  } catch (error) { await reader.cancel().catch(()=>{}); throw error; }
  finally { reader.releaseLock(); }
  if (!size) throw new Error("文件为空");
  const bytes = new Uint8Array(size); let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk,offset); offset += chunk.byteLength; }
  return bytes;
}
