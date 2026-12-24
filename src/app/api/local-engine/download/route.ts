import { NextResponse } from 'next/server';
import { normalizeSingleByteRange, validPartialRange } from '@/lib/http-range';

import {
  LOCAL_ENGINE_GITHUB_URL,
  LOCAL_ENGINE_REQUIRED_VERSION,
} from '@/lib/local-engine';

const DOWNLOAD_NAME = 'GalaxyLocalEngine-Windows.zip';

export const dynamic = 'force-dynamic';

const ZIP_CONTENT_TYPES = new Set(['application/zip', 'application/x-zip-compressed', 'application/octet-stream']);

export async function GET(request: Request) {
  const requestedVersion = new URL(request.url).searchParams.get('version')?.trim()
    || LOCAL_ENGINE_REQUIRED_VERSION;

  if (requestedVersion !== LOCAL_ENGINE_REQUIRED_VERSION) {
    return NextResponse.json(
      { success: false, error: `This website build requires Galaxy Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION}.`, requiredVersion: LOCAL_ENGINE_REQUIRED_VERSION },
      { status: 400, headers: { 'Cache-Control': 'no-store' } },
    );
  }

  let range: string | null;
  try {
    range = normalizeSingleByteRange(request.headers.get('range'));
  } catch {
    return NextResponse.json({ success: false, error: 'Range must be a single valid bytes range.' }, {
      status: 400, headers: { 'Cache-Control': 'no-store' },
    });
  }

  const ifRange = range ? request.headers.get('if-range') : null;
  if (ifRange && ifRange.length > 256) {
    return NextResponse.json({ success: false, error: 'If-Range header is too long.' }, {
      status: 400, headers: { 'Cache-Control': 'no-store' },
    });
  }

  const fail = (error: string) => NextResponse.json({
    success: false,
    error,
    requiredVersion: LOCAL_ENGINE_REQUIRED_VERSION,
    fallback: LOCAL_ENGINE_GITHUB_URL,
  }, { status: 502, headers: { 'Cache-Control': 'no-store' } });

  try {
    const upstreamHeaders = new Headers({
      Accept: 'application/zip, application/octet-stream',
      'User-Agent': 'Galaxy-Downloader-Release-Proxy/1.0',
    });
    if (range) {
      upstreamHeaders.set('Range', range);
      if (ifRange) upstreamHeaders.set('If-Range', ifRange);
    }
    const upstream = await fetch(LOCAL_ENGINE_GITHUB_URL, {
      redirect: 'follow',
      cache: 'no-store',
      headers: upstreamHeaders,
      signal: request.signal,
    });
    const contentRange = upstream.headers.get('content-range');
    if (range && upstream.status === 416) {
      void upstream.body?.cancel().catch(() => undefined);
      const headers = new Headers({ 'Cache-Control': 'no-store', 'Accept-Ranges': 'bytes' });
      if (contentRange && /^bytes \*\/\d+$/i.test(contentRange)) headers.set('Content-Range', contentRange);
      return new Response(null, { status: 416, headers });
    }
    if (![200, 206].includes(upstream.status) || !upstream.body) {
      void upstream.body?.cancel().catch(() => undefined);
      return fail(`Local Engine ${LOCAL_ENGINE_REQUIRED_VERSION} package upstream returned HTTP ${upstream.status}`);
    }
    const type = upstream.headers.get('content-type')?.split(';')[0].trim().toLowerCase();
    if (!type || !ZIP_CONTENT_TYPES.has(type) || upstream.headers.get('content-length') === '0') {
      void upstream.body.cancel().catch(() => undefined);
      return fail('The official installer origin returned a non-ZIP response.');
    }
    if (upstream.status === 206 && (!range || !validPartialRange(range, contentRange, upstream.headers.get('content-length')))) {
      void upstream.body.cancel().catch(() => undefined);
      return fail('The official installer origin returned an invalid partial response.');
    }

    const headers = new Headers({
      'Content-Type': 'application/zip',
      'Content-Disposition': `attachment; filename="${DOWNLOAD_NAME}"`,
      'Cache-Control': 'no-store, no-cache, must-revalidate, max-age=0',
      Pragma: 'no-cache',
      Expires: '0',
      'X-Content-Type-Options': 'nosniff',
      'X-Galaxy-Download-Source': 'official-site-proxy',
      'X-Galaxy-Local-Engine-Version': LOCAL_ENGINE_REQUIRED_VERSION,
    });
    for (const name of ['content-length', 'etag', 'last-modified', 'accept-ranges']) {
      const value = upstream.headers.get(name);
      if (value) headers.set(name, value);
    }
    if (upstream.status === 206 && contentRange) {
      headers.set('Content-Range', contentRange);
      headers.set('Accept-Ranges', 'bytes');
    }
    return new Response(upstream.body, { status: upstream.status, headers });
  } catch {
    return fail('The official installer origin could not be reached.');
  }
}
