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
// All callers below fetch whole resources, without a Range request. A playable
// prefix is not proof of a complete file. Compare actual decoded bytes too.
function incomplete() { return new Error("源站未返回完整数据，已停止处理。"); }
function natural(raw) {
  if (!/^\d+$/.test(raw ?? "")) throw incomplete();
  const n = Number(raw);
  if (!Number.isSafeInteger(n)) throw incomplete();
  return n;
}
function expectedLength(response) {
  const {headers, status} = response;
  const range = headers.get("content-range");
  const encoding = headers.get("content-encoding")?.trim().toLowerCase();
  const length = headers.has("content-length") ? natural(headers.get("content-length")) : null;
  if (/^multipart\/byteranges(?:\s*;|$)/i.test(headers.get("content-type") || "")) throw incomplete();
  if (status === 206) {
    const m = /^bytes 0-(\d+)\/(\d+)$/i.exec(range || "");
    if (!m || (encoding && encoding !== "identity")) throw incomplete();
    const total = natural(m[2]);
    if (!total || natural(m[1]) !== total-1 || (length !== null && length !== total)) throw incomplete();
    return total;
  }
  if (status !== 200 || range !== null) throw incomplete();
  // Encoded Content-Length counts wire bytes; a CORS-filtered response can
  // expose Content-Length while hiding Content-Encoding.
  return encoding === "identity" || (!encoding && response.type !== "cors" && response.type !== "opaque")
    ? length : null;
}
export async function readWholeParts(response, limit, signal) {
  let expected;
  try {
    if (!response.ok) throw new Error("下载失败：HTTP " + response.status);
    expected = expectedLength(response);
    if (expected !== null && expected > limit) throw new Error("媒体超过大小限制，请使用桌面引擎");
    if (!response.body) throw new Error("响应无可读取内容");
  } catch (e) {
    await response.body?.cancel().catch(()=>{});
    throw e;
  }
  const reader = response.body.getReader(); let size = 0; const chunks = [];
  try {
    for (;;) {
      if (signal?.aborted) throw new DOMException("Cancelled","AbortError");
      const {done,value} = await reader.read(); if (done) break;
      size += value.byteLength;
      if (size > limit) throw new Error("媒体超过大小限制，请使用桌面引擎");
      if (expected !== null && size > expected) throw incomplete();
      chunks.push(value);
    }
    if (expected !== null && size !== expected) throw incomplete();
    if (!size) throw new Error("文件为空");
    return chunks;
  } catch (error) { await reader.cancel().catch(()=>{}); throw error; }
  finally { reader.releaseLock(); }
}
export async function readLimited(response, signal) {
  if (response.ok && /^(?:text\/html|application\/(?:json|dash\+xml|vnd\.apple\.mpegurl)|audio\/mpegurl)/i.test(response.headers.get("content-type") || "")) {
    await response.body?.cancel().catch(()=>{});
    throw new Error("该链接不是直接媒体文件");
  }
  const chunks = await readWholeParts(response, INPUT_LIMIT, signal);
  const bytes = new Uint8Array(chunks.reduce((total, chunk)=>total+chunk.byteLength,0)); let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk,offset); offset += chunk.byteLength; }
  return bytes;
}
