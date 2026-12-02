export interface XhsResolverRuntime {
  XHS_RESOLVER_URL?: string;
  XHS_RESOLVER_TOKEN?: string;
  XHS_RESOLVER_MODE?: string;
  XHS_RESOLVER_TIMEOUT_MS?: string;
  XHS_RESOLVER_FAILURE_THRESHOLD?: string;
  XHS_RESOLVER_COOLDOWN_MS?: string;
  XHS_MEDIA_HOST_SUFFIXES?: string;
  XHS_MAX_STREAM_BYTES?: string;
  YTDLP_USER_AGENT?: string;
}

type JsonObject = Record<string, unknown>;

type XhsMediaItem = {
  index: number;
  kind: string;
  url: string;
  suffix: string;
  previewUrl: string | null;
};

type PublicXhsError = {
  status: number;
  message: string;
  retryAfterSeconds?: number;
};

export type XhsDetailSchema = 'media-v1' | 'download-address-v1' | 'unknown';
export type XhsResolverCircuitState = 'closed' | 'open' | 'half-open';

const DEFAULT_TIMEOUT_MS = 20_000;
const DEFAULT_FAILURE_THRESHOLD = 3;
const DEFAULT_COOLDOWN_MS = 30_000;
const DEFAULT_MAX_STREAM_BYTES = 6 * 1024 * 1024 * 1024;
const MAX_RESOLVER_RESPONSE_CHARS = 2 * 1024 * 1024;
const DEFAULT_MEDIA_HOST_SUFFIXES = ['xhscdn.com', 'xiaohongshu.com'];
const DEFAULT_USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36';
const REDIRECT_STATUSES = new Set([301, 302, 303, 307, 308]);

let resolverConsecutiveFailures = 0;
let resolverCircuitOpenUntil = 0;
let resolverProbeInFlight = false;

class XhsResolverError extends Error {
  status: number;

  constructor(message: string, status = 502) {
    super(message);
    this.name = 'XhsResolverError';
    this.status = status;
  }
}

function asObject(value: unknown): JsonObject | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? value as JsonObject
    : null;
}

function stringValue(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function stringArray(value: unknown): string[] {
  if (Array.isArray(value)) {
    return value.map(stringValue).filter((item) => item && item.toLowerCase() !== 'nan');
  }
  const single = stringValue(value);
  if (!single) return [];
  return single.split(/\s+/).map((item) => item.trim()).filter((item) => item && item.toLowerCase() !== 'nan');
}

function positiveInteger(value: string | undefined, fallback: number): number {
  const parsed = Number.parseInt(value || '', 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

function suffixFromUrl(value: string, fallback: string): string {
  try {
    const pathname = new URL(value).pathname;
    const match = pathname.match(/\.([a-zA-Z0-9]{2,8})$/);
    if (match) return match[1].toLowerCase();
  } catch {
    // The URL itself is validated before streaming. Schema normalization only
    // needs a safe extension hint for the UI.
  }
  return fallback;
}

function resolverFailureThreshold(runtime: XhsResolverRuntime): number {
  return positiveInteger(runtime.XHS_RESOLVER_FAILURE_THRESHOLD, DEFAULT_FAILURE_THRESHOLD);
}

function resolverCooldownMs(runtime: XhsResolverRuntime): number {
  return positiveInteger(runtime.XHS_RESOLVER_COOLDOWN_MS, DEFAULT_COOLDOWN_MS);
}

export function resetXhsResolverCircuitState(): void {
  resolverConsecutiveFailures = 0;
  resolverCircuitOpenUntil = 0;
  resolverProbeInFlight = false;
}

export function getXhsResolverCircuitState(runtime: XhsResolverRuntime = {}): {
  state: XhsResolverCircuitState;
  consecutiveFailures: number;
  retryAfterMs: number;
} {
  const now = Date.now();
  const threshold = resolverFailureThreshold(runtime);
  if (resolverCircuitOpenUntil > now) {
    return {
      state: 'open',
      consecutiveFailures: resolverConsecutiveFailures,
      retryAfterMs: resolverCircuitOpenUntil - now,
    };
  }
  if (resolverConsecutiveFailures >= threshold) {
    return {
      state: 'half-open',
      consecutiveFailures: resolverConsecutiveFailures,
      retryAfterMs: 0,
    };
  }
  return {
    state: 'closed',
    consecutiveFailures: resolverConsecutiveFailures,
    retryAfterMs: 0,
  };
}

function beginResolverAttempt(runtime: XhsResolverRuntime): void {
  const state = getXhsResolverCircuitState(runtime);
  if (state.state === 'open') {
    throw new XhsResolverError(`XHS resolver circuit is open; retry in ${Math.max(1, Math.ceil(state.retryAfterMs / 1000))}s`, 503);
  }
  if (state.state === 'half-open') {
    if (resolverProbeInFlight) {
      throw new XhsResolverError('XHS resolver recovery probe is already in progress', 503);
    }
    resolverProbeInFlight = true;
  }
}

function markResolverHealthy(): void {
  resetXhsResolverCircuitState();
}

function markResolverInfrastructureFailure(runtime: XhsResolverRuntime): void {
  resolverProbeInFlight = false;
  resolverConsecutiveFailures += 1;
  if (resolverConsecutiveFailures >= resolverFailureThreshold(runtime)) {
    resolverCircuitOpenUntil = Date.now() + resolverCooldownMs(runtime);
  }
}

function isInfrastructureFailure(status: number): boolean {
  return status === 429 || status >= 500;
}

function publicXhsError(
  error: unknown,
  runtime: XhsResolverRuntime,
  operation: 'parsing' | 'download',
): PublicXhsError {
  const status = error instanceof XhsResolverError ? error.status : 502;

  if (status === 400) return { status, message: 'XHS provider rejected the request.' };
  if (status === 401 || status === 403) return { status, message: 'XHS provider authorization failed.' };
  if (status === 404) return { status, message: 'XHS media was not found.' };
  if (status === 413) return { status, message: 'XHS media exceeds the configured size limit.' };
  if (status === 429) {
    return {
      status,
      message: 'XHS provider is rate limited. Please retry later.',
      retryAfterSeconds: 60,
    };
  }
  if (status === 503) {
    const circuit = getXhsResolverCircuitState(runtime);
    const retryAfterSeconds = circuit.state === 'open'
      ? Math.max(1, Math.ceil(circuit.retryAfterMs / 1000))
      : 10;
    return {
      status,
      message: 'XHS provider is temporarily unavailable.',
      retryAfterSeconds,
    };
  }
  if (status === 504) return { status, message: 'XHS provider timed out.' };
  if (status >= 500) return { status, message: `XHS provider ${operation} failed upstream.` };
  return { status, message: 'XHS provider request failed.' };
}

function xhsErrorHeaders(requestId: string, publicError: PublicXhsError): Headers {
  const headers = new Headers({
    'Cache-Control': 'no-store',
    'X-Request-Id': requestId,
  });
  if (publicError.retryAfterSeconds !== undefined) {
    headers.set('Retry-After', String(publicError.retryAfterSeconds));
  }
  return headers;
}

function resolverEndpoint(runtime: XhsResolverRuntime): string | null {
  const raw = runtime.XHS_RESOLVER_URL?.trim();
  if (!raw) return null;

  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    return null;
  }
  if (!['http:', 'https:'].includes(parsed.protocol)) return null;
  if (parsed.username || parsed.password) return null;

  const normalized = parsed.toString().replace(/\/$/, '');
  return normalized.endsWith('/xhs/detail')
    ? normalized
    : `${normalized}/xhs/detail`;
}

export function xhsResolverConfigured(runtime: XhsResolverRuntime): boolean {
  return resolverEndpoint(runtime) !== null;
}

export function xhsResolverMode(runtime: XhsResolverRuntime): 'fallback' | 'prefer' {
  return runtime.XHS_RESOLVER_MODE?.trim().toLowerCase() === 'prefer'
    ? 'prefer'
    : 'fallback';
}

export function isXhsSourceUrl(value: string | null | undefined): boolean {
  if (!value) return false;
  try {
    const host = new URL(value).hostname.toLowerCase().replace(/\.$/, '');
    return host === 'xiaohongshu.com'
      || host.endsWith('.xiaohongshu.com')
      || host === 'xhslink.com'
      || host.endsWith('.xhslink.com');
  } catch {
    return false;
  }
}

function mediaHostSuffixes(runtime: XhsResolverRuntime): string[] {
  const configured = runtime.XHS_MEDIA_HOST_SUFFIXES
    ?.split(',')
    .map((value) => value.trim().toLowerCase().replace(/^\.+/, '').replace(/\.$/, ''))
    .filter(Boolean);
  return configured?.length ? configured : DEFAULT_MEDIA_HOST_SUFFIXES;
}

function hostMatchesSuffix(host: string, suffix: string): boolean {
  return host === suffix || host.endsWith(`.${suffix}`);
}

export function isAllowedXhsMediaUrl(value: string, runtime: XhsResolverRuntime = {}): boolean {
  try {
    const parsed = new URL(value);
    if (!['http:', 'https:'].includes(parsed.protocol)) return false;
    if (parsed.username || parsed.password) return false;
    const host = parsed.hostname.toLowerCase().replace(/\.$/, '');
    if (!host || host === 'localhost' || host.endsWith('.local')) return false;
    if (/^(?:127\.|10\.|192\.168\.|169\.254\.)/.test(host)) return false;
    if (/^172\.(?:1[6-9]|2\d|3[01])\./.test(host)) return false;
    if (host === '::1' || host.startsWith('fc') || host.startsWith('fd') || host.startsWith('fe80:')) return false;
    return mediaHostSuffixes(runtime).some((suffix) => hostMatchesSuffix(host, suffix));
  } catch {
    return false;
  }
}

export function detectXhsDetailSchema(detail: JsonObject): XhsDetailSchema {
  if (Array.isArray(detail['媒体'])) return 'media-v1';
  if (Array.isArray(detail['下载地址']) || stringValue(detail['下载地址'])) return 'download-address-v1';
  return 'unknown';
}

function parseStructuredMedia(detail: JsonObject): XhsMediaItem[] {
  const rawMedia = Array.isArray(detail['媒体']) ? detail['媒体'] : [];
  const output: XhsMediaItem[] = [];

  for (const [position, rawItem] of rawMedia.entries()) {
    const item = asObject(rawItem);
    if (!item) continue;
    const url = stringValue(item['地址']);
    const kind = stringValue(item['类型']);
    if (!url || !kind) continue;

    const rawIndex = typeof item['序号'] === 'number' ? item['序号'] : Number(item['序号']);
    const index = Number.isFinite(rawIndex) && rawIndex > 0 ? Math.trunc(rawIndex) : position + 1;
    const rawSuffix = stringValue(item['扩展名']).toLowerCase().replace(/^\./, '');
    const suffix = /^[a-z0-9]{2,8}$/.test(rawSuffix)
      ? rawSuffix
      : suffixFromUrl(url, kind === '视频' ? 'mp4' : 'jpg');

    output.push({
      index,
      kind,
      url,
      suffix,
      previewUrl: stringValue(item['预览地址']) || null,
    });
  }

  return output;
}

function parseDownloadAddressMedia(detail: JsonObject): XhsMediaItem[] {
  const urls = stringArray(detail['下载地址']);
  if (!urls.length) return [];

  const workType = stringValue(detail['作品类型']);
  const isVideo = workType === '视频';
  return urls.map((url, position) => ({
    index: position + 1,
    kind: isVideo ? '视频' : '图片',
    url,
    suffix: suffixFromUrl(url, isVideo ? 'mp4' : 'jpg'),
    previewUrl: null,
  }));
}

function parseMedia(detail: JsonObject): XhsMediaItem[] {
  const structured = parseStructuredMedia(detail);
  return structured.length ? structured : parseDownloadAddressMedia(detail);
}

async function readResolverJson(response: Response): Promise<JsonObject> {
  const text = await response.text();
  if (text.length > MAX_RESOLVER_RESPONSE_CHARS) {
    throw new XhsResolverError('XHS resolver returned an unexpectedly large response');
  }
  let payload: unknown;
  try {
    payload = JSON.parse(text);
  } catch {
    throw new XhsResolverError('XHS resolver returned invalid JSON');
  }
  const object = asObject(payload);
  if (!object) throw new XhsResolverError('XHS resolver returned an invalid payload');
  return object;
}

export async function fetchXhsDetail(sourceUrl: string, runtime: XhsResolverRuntime): Promise<JsonObject> {
  const endpoint = resolverEndpoint(runtime);
  if (!endpoint) throw new XhsResolverError('XHS resolver is not configured', 503);

  beginResolverAttempt(runtime);
  const controller = new AbortController();
  const timeout = setTimeout(
    () => controller.abort(),
    positiveInteger(runtime.XHS_RESOLVER_TIMEOUT_MS, DEFAULT_TIMEOUT_MS),
  );

  const headers = new Headers({
    Accept: 'application/json',
    'Content-Type': 'application/json',
  });
  const token = runtime.XHS_RESOLVER_TOKEN?.trim();
  if (token) headers.set('Authorization', `Bearer ${token}`);

  try {
    const response = await fetch(endpoint, {
      method: 'POST',
      headers,
      body: JSON.stringify({ url: sourceUrl, download: false }),
      signal: controller.signal,
      redirect: 'error',
    });
    const payload = await readResolverJson(response);
    if (!response.ok) {
      const message = stringValue(payload.message) || stringValue(payload.error) || `HTTP ${response.status}`;
      throw new XhsResolverError(`XHS resolver failed: ${message}`, response.status >= 500 ? 502 : response.status);
    }
    const detail = asObject(payload.data);
    if (!detail) throw new XhsResolverError('XHS resolver did not return work detail');
    markResolverHealthy();
    return detail;
  } catch (error) {
    let normalized: XhsResolverError;
    if (error instanceof XhsResolverError) {
      normalized = error;
    } else if (error instanceof DOMException && error.name === 'AbortError') {
      normalized = new XhsResolverError('XHS resolver timed out', 504);
    } else {
      normalized = new XhsResolverError(`XHS resolver request failed: ${error instanceof Error ? error.message : String(error)}`);
    }

    if (isInfrastructureFailure(normalized.status)) {
      markResolverInfrastructureFailure(runtime);
    } else {
      // A reachable resolver that returns a client/content error is healthy
      // infrastructure and should not remain penalized by old network failures.
      markResolverHealthy();
    }
    throw normalized;
  } finally {
    clearTimeout(timeout);
  }
}

function sourceDownloadUrl(origin: string, sourceUrl: string, mediaType: 'video' | 'audio'): string {
  const output = new URL('/api/download', origin);
  output.searchParams.set('url', sourceUrl);
  output.searchParams.set('type', mediaType);
  output.searchParams.set('quality', 'best');
  return output.toString();
}

export function normalizeXhsDetail(detail: JsonObject, sourceUrl: string, origin: string): JsonObject {
  const media = parseMedia(detail);
  const videos = media.filter((item) => item.kind === '视频');
  const images = media.filter((item) => item.kind === '图片' || item.kind === '动态图片');
  const firstVideo = videos[0] || null;
  const firstImage = images[0] || null;

  if (!firstVideo && images.length === 0) {
    throw new XhsResolverError('XHS resolver returned no downloadable media', 404);
  }

  const title = stringValue(detail['作品标题']) || 'Xiaohongshu media';
  const description = stringValue(detail['作品描述']);
  const cover = firstVideo?.previewUrl || firstImage?.url || null;
  const author = asObject(detail['作者']);
  const authorName = (author ? stringValue(author['作者昵称']) : '') || stringValue(detail['作者昵称']);
  const videoDownloadUrl = firstVideo ? sourceDownloadUrl(origin, sourceUrl, 'video') : null;

  const common: JsonObject = {
    title,
    desc: description,
    textContent: description || undefined,
    cover,
    platform: 'xiaohongshu',
    url: sourceUrl,
    duration: undefined,
    author: authorName || undefined,
    originDownloadAudioUrl: null,
    subtitles: [],
    resolverSchema: detectXhsDetailSchema(detail),
  };

  if (firstVideo && (stringValue(detail['作品类型']) === '视频' || images.length === 0)) {
    return {
      ...common,
      downloadAudioUrl: null,
      downloadVideoUrl: videoDownloadUrl,
      originDownloadVideoUrl: null,
      videoAudioMode: 'muxed',
      mediaActions: {
        video: 'direct-download',
        audio: 'extract-audio',
      },
      qualityOptions: [{
        quality: 'best',
        label: `Original · ${firstVideo.suffix.toUpperCase()}`,
        ext: firstVideo.suffix,
        downloadUrl: videoDownloadUrl,
      }],
      noteType: 'video',
      kind: 'video',
      images: images.map((item) => ({ index: item.index, url: item.url, downloadUrl: item.url })),
    };
  }

  return {
    ...common,
    downloadAudioUrl: null,
    downloadVideoUrl: null,
    originDownloadVideoUrl: null,
    videoAudioMode: 'not_applicable',
    mediaActions: {
      video: 'hide',
      audio: 'hide',
    },
    qualityOptions: [],
    noteType: 'image',
    kind: 'image',
    images: images.map((item) => ({
      index: item.index,
      url: item.url,
      downloadUrl: item.url,
    })),
  };
}

export async function xhsParseResponse(
  request: Request,
  sourceUrl: string,
  runtime: XhsResolverRuntime,
  requestId: string,
): Promise<Response> {
  try {
    const detail = await fetchXhsDetail(sourceUrl, runtime);
    const data = normalizeXhsDetail(detail, sourceUrl, new URL(request.url).origin);
    return Response.json(
      { success: true, data, requestId, details: { provider: 'xhs-resolver', schema: detectXhsDetailSchema(detail) } },
      { headers: { 'X-Request-Id': requestId } },
    );
  } catch (error) {
    const publicError = publicXhsError(error, runtime, 'parsing');
    return Response.json(
      {
        success: false,
        code: 'PARSE_FAILED',
        status: publicError.status,
        error: publicError.message,
        requestId,
        details: { provider: 'xhs-resolver' },
      },
      {
        status: publicError.status,
        headers: xhsErrorHeaders(requestId, publicError),
      },
    );
  }
}

function maxStreamBytes(runtime: XhsResolverRuntime): number {
  return positiveInteger(runtime.XHS_MAX_STREAM_BYTES, DEFAULT_MAX_STREAM_BYTES);
}

export function limitStreamBytes(body: ReadableStream<Uint8Array>, limit: number): ReadableStream<Uint8Array> {
  let streamedBytes = 0;
  return body.pipeThrough(new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, controller) {
      streamedBytes += chunk.byteLength;
      if (streamedBytes > limit) {
        controller.error(new Error(`XHS media exceeded the ${limit} byte stream limit`));
        return;
      }
      controller.enqueue(chunk);
    },
  }));
}

async function fetchXhsMedia(
  mediaUrl: string,
  sourceUrl: string,
  request: Request,
  runtime: XhsResolverRuntime,
): Promise<Response> {
  let currentUrl = mediaUrl;
  const userAgent = runtime.YTDLP_USER_AGENT?.trim() || DEFAULT_USER_AGENT;

  for (let redirect = 0; redirect <= 4; redirect += 1) {
    if (!isAllowedXhsMediaUrl(currentUrl, runtime)) {
      throw new XhsResolverError('XHS resolver returned a media host that is not allowlisted', 502);
    }

    const headers = new Headers({
      Accept: '*/*',
      Referer: sourceUrl,
      'User-Agent': userAgent,
    });
    const range = request.headers.get('range');
    if (range) headers.set('Range', range);

    const response = await fetch(currentUrl, {
      method: 'GET',
      headers,
      redirect: 'manual',
    });

    if (!REDIRECT_STATUSES.has(response.status)) return response;
    const location = response.headers.get('location');
    void response.body?.cancel();
    if (!location) throw new XhsResolverError('XHS media redirect did not include a location');
    currentUrl = new URL(location, currentUrl).toString();
  }

  throw new XhsResolverError('XHS media exceeded the redirect limit');
}

export async function xhsDownloadResponse(
  request: Request,
  sourceUrl: string,
  runtime: XhsResolverRuntime,
  requestId: string,
): Promise<Response | null> {
  const url = new URL(request.url);
  const mediaType = (url.searchParams.get('type') || 'video').toLowerCase();
  if (mediaType !== 'video') return null;

  if (request.method === 'HEAD') {
    return Response.json(
      { success: true, ready: true, requestId, details: { provider: 'xhs-resolver' } },
      { headers: { 'X-Request-Id': requestId } },
    );
  }

  try {
    const detail = await fetchXhsDetail(sourceUrl, runtime);
    const video = parseMedia(detail).find((item) => item.kind === '视频');
    if (!video) throw new XhsResolverError('XHS work does not contain a video', 404);

    const upstream = await fetchXhsMedia(video.url, sourceUrl, request, runtime);
    if (!upstream.ok && upstream.status !== 206) {
      const status = upstream.status;
      void upstream.body?.cancel();
      throw new XhsResolverError(`XHS media upstream returned HTTP ${status}`, 502);
    }

    const streamLimit = maxStreamBytes(runtime);
    const contentLength = Number.parseInt(upstream.headers.get('content-length') || '', 10);
    if (Number.isFinite(contentLength) && contentLength > streamLimit) {
      void upstream.body?.cancel();
      throw new XhsResolverError(`XHS media exceeds the ${streamLimit} byte stream limit`, 413);
    }

    const headers = new Headers();
    for (const name of ['content-type', 'content-length', 'content-range', 'accept-ranges', 'etag', 'last-modified']) {
      const value = upstream.headers.get(name);
      if (value) headers.set(name, value);
    }
    if (!headers.has('content-type')) headers.set('Content-Type', video.suffix === 'mp4' ? 'video/mp4' : 'application/octet-stream');
    headers.set('Content-Disposition', `attachment; filename="xiaohongshu.${video.suffix}"`);
    headers.set('Cache-Control', 'private, no-store');
    headers.set('X-Request-Id', requestId);
    headers.set('X-Galaxy-Provider', 'xhs-resolver');
    headers.set('X-Max-Stream-Bytes', String(streamLimit));

    const body = upstream.body ? limitStreamBytes(upstream.body, streamLimit) : null;
    return new Response(body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers,
    });
  } catch (error) {
    const publicError = publicXhsError(error, runtime, 'download');
    return Response.json(
      {
        success: false,
        code: 'UPSTREAM_ERROR',
        status: publicError.status,
        error: publicError.message,
        requestId,
        details: { provider: 'xhs-resolver' },
      },
      {
        status: publicError.status,
        headers: xhsErrorHeaders(requestId, publicError),
      },
    );
  }
}
