import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { createHash } from 'node:crypto';
import { IncompleteMediaError } from '../src/lib/whole-media-response';
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest';

import { createFinalMediaFile, VideoSourceTypeError } from '../src/lib/final-media-export';
import { createFinalMediaFile as createLocalFirstFinalMediaFile } from '../src/lib/final-media-export-local';

type ProbeStream = { codec_type: string; codec_name?: string; width?: number; height?: number; nb_frames?: string; disposition?: {attached_pic?: number} };
const output = vi.hoisted(() => ({
  files: [] as { blob: Blob; filename: string }[],
  commands: [] as string[][],
  streams: [] as ProbeStream[],
  restoreSelf: () => {},
}));

// The transport and save sink are isolated, but FFmpeg runs the actual pinned
// WebAssembly core against the fixture bytes, not a mocked success status.
// The browser package deliberately has a Node stub; the mount adapter uses
// the actual browser enum value alongside the actual WASM core.
vi.mock('@ffmpeg/ffmpeg', () => ({FFFSType:{WORKERFS:'WORKERFS'}}));
vi.mock('@/lib/ffmpeg', async () => {
  type Core = {
    FS: {
      writeFile(name: string, bytes: Uint8Array): void;
      readFile(name: string, options?: {encoding: string}): Uint8Array | string;
      unlink(name: string): void;
      mkdir(name: string): void;
      rmdir(name: string): void;
    };
    exec(...args: string[]): number;
    ffprobe(...args: string[]): number;
    reset(): void;
  };
  const require = createRequire(import.meta.url);
  const createCore = require('@ffmpeg/core') as (options: {wasmBinary: Uint8Array}) => Promise<Core>;
  const originalSelf = Object.getOwnPropertyDescriptor(globalThis, 'self');
  let corePromise: Promise<Core> | undefined;
  const getCore = () => {
    if (!corePromise) {
      if (typeof globalThis.self === 'undefined') {
        // Emscripten's worker-target module reads self.location for its base.
        Object.defineProperty(globalThis, 'self', { configurable: true, value: {location: {href: 'http://localhost/ffmpeg-core.js'}} });
        output.restoreSelf = () => {
          if (originalSelf) Object.defineProperty(globalThis, 'self', originalSelf);
          else Reflect.deleteProperty(globalThis, 'self');
        };
      }
      corePromise = createCore({ wasmBinary: readFileSync(require.resolve('@ffmpeg/core/wasm')) });
    }
    return corePromise;
  };
  return {
    withFFmpeg: async (_signal: AbortSignal | undefined, run: (ffmpeg: object) => Promise<void>) => {
      const core = await getCore();
      const mounted = new Map<string, string[]>();
      const command = async (args: string[]) => {
        output.commands.push([...args]);
        try { return core.exec(...args); }
        finally { core.reset(); }
      };
      await run({
        writeFile: async (name: string, bytes: Uint8Array) => { core.FS.writeFile(name, bytes); },
        readFile: async (name: string, encoding?: string) => core.FS.readFile(name, encoding ? {encoding} : undefined),
        deleteFile: async (name: string) => { core.FS.unlink(name); },
        createDir: async (name: string) => { core.FS.mkdir(name); },
        deleteDir: async (name: string) => { core.FS.rmdir(name); },
        // Node has no browser FileReaderSync/Worker. Represent the mounted
        // original File bytes in MEMFS for this actual-core contract check.
        // The real OPFS and WORKERFS browser path is a separate smoke gate.
        mount: async (_type: string, options: {files: File[]}, directory: string) => {
          const paths = [];
          for (const file of options.files) {
            const path = directory+'/'+file.name;
            core.FS.writeFile(path,new Uint8Array(await file.arrayBuffer()));
            paths.push(path);
          }
          mounted.set(directory,paths);
        },
        unmount: async (directory: string) => {
          for (const path of mounted.get(directory) || []) core.FS.unlink(path);
          mounted.delete(directory);
        },
        exec: command,
        ffprobe: async (args: string[]) => {
          try { return core.ffprobe(...args); }
          finally { core.reset(); }
        },
        on: () => undefined,
        off: () => undefined,
      });
      if (output.files.length) {
        const file = 'qa-finished.mp4', report = 'qa-finished.json';
        try {
          core.FS.writeFile(file, new Uint8Array(await output.files.at(-1)!.blob.arrayBuffer()));
          try {
            // Read the actual output stream inventory with the same WASM probe.
            const result = core.ffprobe('-v','error','-show_entries','stream=codec_type,codec_name,width,height,nb_frames:stream_disposition=attached_pic','-of','json',file,'-o',report);
            if (result !== 0 && result !== -1) throw new Error(`FFprobe failed (${result})`);
            output.streams = (JSON.parse(core.FS.readFile(report, {encoding:'utf8'}) as string) as {streams: ProbeStream[]}).streams;
          } finally { core.reset(); }
        } finally {
          for (const path of [file,report]) {
            try { core.FS.unlink(path); } catch { /* Probe may have failed before writing its report. */ }
          }
        }
      }
    },
    checkFFmpegExit: (code: number) => { if (code !== 0) throw new Error(`FFmpeg failed (${code})`); },
    downloadBlob: (blob: Blob, filename: string) => output.files.push({blob,filename}),
  };
});

const bytes = (filename: string) => new Uint8Array(readFileSync(new URL(`../fixtures/${filename}`, import.meta.url)));
const poster = bytes('video-source-poster.png');
const coverAudio = bytes('video-source-covered-silence.mp3');
const realVideo = bytes('media-queue-A.mp4');
const realSingleFrame = bytes('video-source-single-frame.mp4');
const url = 'https://owned.example.invalid/exact-media';

function serve(input: Uint8Array<ArrayBuffer>, mime: string) {
  return vi.stubGlobal('fetch', vi.fn(async () => new Response(input, { headers: {
    'content-type': mime, 'content-length': String(input.length),
  } })));
}

afterEach(() => {
  vi.unstubAllGlobals();
  output.files.length = 0;
  output.commands.length = 0;
  output.streams.length = 0;
});
afterAll(() => output.restoreSelf());

// Controlled storage API contract: return the bytes written to the staging
// handle, with a deliberately filename-derived type. Actual browser OPFS and
// browser WorkerFS are tested in the separate real smoke; this checks cleanup
// and original response MIME independently of File.type.
function stubStorage(storedType: string) {
  let chunks: BlobPart[] = [];
  const removed: string[] = [];
  const directory = {
    getFileHandle: async (name: string) => ({
      createWritable: async () => ({
        write: async (value: Uint8Array<ArrayBuffer> | ArrayBuffer) => { chunks.push(value); },
        close: async () => undefined,
        abort: async () => { chunks=[]; },
      }),
      getFile: async () => new File(chunks,name,{type:storedType}),
    }),
    removeEntry: async (key: string) => { removed.push(key); chunks=[]; },
  };
  vi.stubGlobal('navigator',{storage:{getDirectory:async()=>({getDirectoryHandle:async()=>directory})}});
  return removed;
}

describe('production local-first video entry with the actual pinned WASM core', () => {
  it('rejects a standalone PNG in the local-first download/storage facade', async () => {
    serve(poster,'video/mp4');
    await expect(createLocalFirstFinalMediaFile({title:'Owned local-first poster',videoUrl:url})).rejects.toBeInstanceOf(VideoSourceTypeError);
    expect(output.files).toHaveLength(0);
    expect(output.commands).toHaveLength(0);
  });
  it('removes the staged file on a raster mismatch, even if the OPFS File type is derived as video', async () => {
    const removed=stubStorage('video/mp4');
    serve(poster,'video/mp4');
    await expect(createLocalFirstFinalMediaFile({title:'Owned staged poster',videoUrl:url})).rejects.toBeInstanceOf(VideoSourceTypeError);
    expect(output.files).toHaveLength(0);
    expect(output.commands).toHaveLength(0);
    expect(removed).toHaveLength(1);
  });
  it('uses the original declared image MIME even when the storage handle reports video/mp4', async () => {
    // The existing original TIFF fixture is not one of sniffRasterType's
    // common signatures. An explicit image response still cannot be video.
    const removed=stubStorage('video/mp4');
    serve(bytes('filee-2.8.0-alpha.tiff'),'image/tiff');
    await expect(createLocalFirstFinalMediaFile({title:'Owned staged TIFF',videoUrl:url})).rejects.toBeInstanceOf(VideoSourceTypeError);
    expect(output.commands).toHaveLength(0);
    expect(removed).toHaveLength(1);
  });
  it('does not trust filename-derived OPFS MIME over valid unlabelled video bytes', async () => {
    const removed=stubStorage('image/jpeg');
    serve(realSingleFrame,'');
    await createLocalFirstFinalMediaFile({title:'Owned staged one-frame video',videoUrl:'https://owned.example.invalid/actual-video.jpg'});
    expect(output.files).toHaveLength(1);
    expect(output.streams).toEqual([expect.objectContaining({
      codec_type:'video',codec_name:'h264',nb_frames:'1',disposition:{attached_pic:0},
    })]);
    expect(removed).toHaveLength(1);
  });
  it('rejects an attached-cover audio file in the production local-first entry', async () => {
    serve(coverAudio,'application/octet-stream');
    await expect(createLocalFirstFinalMediaFile({title:'Owned local-first covered audio',videoUrl:url})).rejects.toThrow();
    expect(output.files).toHaveLength(0);
    expect(output.commands.at(-1)).toContain('0:V:0');
  });
  it('screens HLS assembled through the extensionless local-first source resolver', async () => {
    const segment='https://owned.example.invalid/album-cover.ts';
    const manifest='#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n'+segment+'\n#EXT-X-ENDLIST\n';
    vi.stubGlobal('fetch',vi.fn(async (input:string)=>{
      const candidate=new URL(input,'https://galaxy.invalid');
      if (candidate.href===url) return new Response(manifest,{headers:{'content-type':'application/vnd.apple.mpegurl'}});
      if (candidate.href===segment || candidate.searchParams.get('url')===segment) return new Response(poster,{headers:{'content-type':'video/mp2t','content-length':String(poster.length)}});
      throw new Error('Unexpected fixture request');
    }));
    await expect(createLocalFirstFinalMediaFile({title:'Owned extensionless HLS poster',videoUrl:url})).rejects.toBeInstanceOf(VideoSourceTypeError);
    expect(output.files).toHaveLength(0);
    expect(output.commands).toHaveLength(0);
  });
  it('retains the original genuine one-frame file in the local-first path', async () => {
    serve(realSingleFrame,'application/octet-stream');
    await createLocalFirstFinalMediaFile({title:'Owned one-frame local-first video',videoUrl:url});
    expect(output.files).toHaveLength(1);
    expect(output.streams).toEqual([expect.objectContaining({
      codec_type:'video',codec_name:'h264',width:96,height:64,nb_frames:'1',disposition:{attached_pic:0},
    })]);
  });
});

describe('final video export with the actual pinned WASM core', () => {
  it.each(['image/png','video/mp4','application/octet-stream',''])('refuses a complete static poster served as %s, never saves an MP4', async (mime) => {
    serve(poster,mime);
    await expect(createFinalMediaFile({title:'Owned poster-only result',videoUrl:url})).rejects.toBeInstanceOf(VideoSourceTypeError);
    expect(output.files).toHaveLength(0);
    expect(output.commands).toHaveLength(0);
  });
  it('rejects a poster masquerading as a segment of a video playlist before opening the media engine', async () => {
    const playlist='https://owned.example.invalid/poster-playlist.m3u8';
    const segment='https://owned.example.invalid/poster-segment.ts';
    const manifest='#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n'+segment+'\n#EXT-X-ENDLIST\n';
    vi.stubGlobal('fetch',vi.fn(async (input:string)=>{
      const candidate=new URL(input,'https://galaxy.invalid');
      if (candidate.href===playlist) return new Response(manifest,{headers:{'content-type':'application/vnd.apple.mpegurl'}});
      if (candidate.href===segment || candidate.searchParams.get('url')===segment) return new Response(poster,{headers:{'content-type':'video/mp2t','content-length':String(poster.length)}});
      throw new Error('Unexpected fixture request');
    }));
    await expect(createFinalMediaFile({title:'Owned poster playlist',videoUrl:playlist})).rejects.toBeInstanceOf(VideoSourceTypeError);
    expect(output.files).toHaveLength(0);
    expect(output.commands).toHaveLength(0);
  });
  it('rejects a complete audio stream with an attached poster masquerading as the requested video', async () => {
    serve(coverAudio,'application/octet-stream');
    await expect(createFinalMediaFile({title:'Owned audio-only result',videoUrl:url})).rejects.toThrow();
    expect(output.files).toHaveLength(0);
    expect(output.commands.at(-1)).toContain('0:V:0');
  });
  it('retains real silent H.264 from an extensionless generic binary endpoint', async () => {
    serve(realVideo,'application/octet-stream');
    await createFinalMediaFile({title:'Owned video',videoUrl:url});
    expect(output.files).toHaveLength(1);
    expect(output.files[0]?.filename).toBe('Owned video.mp4');
    expect(output.files[0]!.blob.size).toBeGreaterThan(1000);
    expect(output.files[0]!.blob.type).toBe('video/mp4');
    const data=await output.files[0]!.blob.arrayBuffer();
    expect(new TextDecoder().decode(data.slice(4,8))).toBe('ftyp');
    expect(output.streams).toEqual([expect.objectContaining({
      codec_type:'video',codec_name:'h264',width:96,height:64,nb_frames:'8',disposition:{attached_pic:0},
    })]);
  });
  it('retains real video from an ordinary video HLS playlist with a complete MPEG-TS segment', async () => {
    const playlist='https://owned.example.invalid/real-playlist.m3u8';
    const segment='https://owned.example.invalid/real-segment.ts';
    const manifest='#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n'+segment+'\n#EXT-X-ENDLIST\n';
    const realTs=bytes('video-source-real-hls.mpegts');
    vi.stubGlobal('fetch',vi.fn(async (input:string)=>{
      const candidate=new URL(input,'https://galaxy.invalid');
      if (candidate.href===playlist) return new Response(manifest,{headers:{'content-type':'application/vnd.apple.mpegurl'}});
      if (candidate.href===segment || candidate.searchParams.get('url')===segment) return new Response(realTs,{headers:{'content-type':'video/mp2t','content-length':String(realTs.length)}});
      throw new Error('Unexpected fixture request');
    }));
    await createFinalMediaFile({title:'Owned HLS video',videoUrl:playlist});
    expect(output.files).toHaveLength(1);
    expect(output.streams).toEqual([expect.objectContaining({
      codec_type:'video',codec_name:'h264',width:96,height:64,nb_frames:'8',disposition:{attached_pic:0},
    })]);
  });
  it('retains a genuine one-frame HLS video and an explicitly chosen separate cover', async () => {
    const playlist='https://owned.example.invalid/one-frame.m3u8';
    const segment='https://owned.example.invalid/one-frame.ts';
    const coverUrl='https://owned.example.invalid/poster.png';
    const manifest='#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:1\n#EXTINF:0.125,\n'+segment+'\n#EXT-X-ENDLIST\n';
    const realTs=bytes('video-source-one-frame-hls.mpegts');
    vi.stubGlobal('fetch',vi.fn(async (input:string)=>{
      const candidate=new URL(input,'https://galaxy.invalid');
      if (candidate.href===coverUrl) return new Response(poster,{headers:{'content-type':'image/png'}});
      if (candidate.href===playlist) return new Response(manifest,{headers:{'content-type':'application/vnd.apple.mpegurl'}});
      if (candidate.href===segment || candidate.searchParams.get('url')===segment) return new Response(realTs,{headers:{'content-type':'video/mp2t','content-length':String(realTs.length)}});
      throw new Error('Unexpected fixture request');
    }));
    await createFinalMediaFile({title:'Owned HLS video and separate cover',videoUrl:playlist,coverUrl});
    expect(output.files).toHaveLength(1);
    expect(output.streams).toEqual([
      expect.objectContaining({codec_type:'video',codec_name:'h264',width:96,height:64,nb_frames:'1',disposition:{attached_pic:0}}),
      expect.objectContaining({codec_type:'video',width:12,height:8,disposition:{attached_pic:1}}),
    ]);
  });
  it('retains a real one-frame H.264 video; the source suffix alone is not evidence of an image', async () => {
    const source = 'https://owned.example.invalid/non-authoritative.jpg';
    serve(realSingleFrame,'video/mp4');
    await createFinalMediaFile({title:'Owned one-frame video',videoUrl:source});
    expect(output.files).toHaveLength(1);
    expect(output.streams).toEqual([expect.objectContaining({
      codec_type:'video',codec_name:'h264',width:96,height:64,nb_frames:'1',disposition:{attached_pic:0},
    })]);
  });
  it('retains a real silent main video and embeds a separately chosen legitimate cover', async () => {
    const coverUrl = 'https://owned.example.invalid/cover.png';
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const [body,type] = input === coverUrl ? [poster,'image/png'] : [realVideo,'video/mp4'];
      return new Response(body, {headers:{'content-type':type,'content-length':String(body.length)}});
    }));
    await createFinalMediaFile({title:'Owned video with cover',videoUrl:url,coverUrl});
    expect(output.files).toHaveLength(1);
    expect(output.streams).toEqual([
      expect.objectContaining({codec_type:'video',codec_name:'h264',width:96,height:64,nb_frames:'8',disposition:{attached_pic:0}}),
      expect.objectContaining({codec_type:'video',width:12,height:8,disposition:{attached_pic:1}}),
    ]);
  });
});

// Original silent fixture: 30 MPEG-TS packets, eight H.264 frames. A valid
// prefix decodes too. HTTP integrity must be checked BEFORE accepting FFmpeg
// exit zero as evidence that the selected HLS item was saved in full.
describe('ordinary HLS and child playlists require whole responses', () => {
  const source = 'https://owned.example.invalid/master.m3u8';
  const child = 'https://owned.example.invalid/child.m3u8';
  const part = 'https://owned.example.invalid/part.ts';
  const sourceText = '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=200000\n'+child+'\n';
  const one = '#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n'+part+'\n';
  const playlist = one+'#EXT-X-ENDLIST\n';
  const full = bytes('video-source-real-hls.mpegts');
  const prefix = full.slice(0,17*188);
  const mediaHeaders = {'content-type':'video/mp2t'};
  const listHeaders = {'content-type':'application/vnd.apple.mpegurl'};
  function serveHls(list:()=>Response, segment:()=>Response) {
    const calls:string[]=[];
    vi.stubGlobal('fetch',vi.fn(async(raw:string,init?:RequestInit)=>{
      const u=new URL(raw,'https://galaxy.invalid');
      const target=u.searchParams.get('url') || u.href;
      calls.push(target);
      expect(new Headers(init?.headers).has('Range')).toBe(false);
      if (target===source) return new Response(sourceText,{headers:listHeaders});
      if (target===child) return list();
      if (target===part) return segment();
      throw new Error('Unexpected fixture request');
    }));
    return calls;
  }
  it.each(['segment-prefix','hidden-range','segment-wrong-length','child-prefix'])('refuses %s without saving/retrying', async (mode)=>{
    const calls=serveHls(()=>mode==='child-prefix' ? new Response(one,{status:206,headers:{...listHeaders,'content-range':`bytes 0-${one.length-1}/${one.length+75}`}}) : new Response(playlist,{headers:listHeaders}),
      ()=> mode==='child-prefix' ? new Response(full,{headers:mediaHeaders}) : new Response(prefix,{
        status:mode==='segment-wrong-length'?200:206,
        headers:{...mediaHeaders,...(mode==='segment-prefix'?{'content-range':`bytes 0-${prefix.length-1}/${full.length}`}:{}),
          'content-length':String(mode==='segment-wrong-length'?full.length:prefix.length)}
      }));
    const error=await createLocalFirstFinalMediaFile({title:'Owned ordinary HLS',videoUrl:source}).catch((e:unknown)=>e);
    const first=output.files[0];
    const saved=first && {bytes:first.blob.size,sha:createHash('sha256').update(new Uint8Array(await first.blob.arrayBuffer())).digest('hex'),streams:output.streams};
    expect(error,JSON.stringify({calls,saved})).toBeInstanceOf(IncompleteMediaError);
    expect(output.files).toHaveLength(0);
    expect(output.commands).toHaveLength(0);
    expect(calls).toEqual(mode==='child-prefix'?[source,child]:[source,child,part]);
  });
  it.each(['200','whole-206'])('retains all eight frames of a complete %s child and segment',async mode=>{
    const res=(body:Uint8Array<ArrayBuffer>|string,headers:Record<string,string>)=>{
      const n=typeof body==='string'?new TextEncoder().encode(body).length:body.length;
      return new Response(body,{status:mode==='200'?200:206, headers:mode==='200'?headers:{...headers,'content-range':`bytes 0-${n-1}/${n}`,'content-length':String(n)}});
    };
    const calls=serveHls(()=>res(playlist,listHeaders),()=>res(full,mediaHeaders));
    await createLocalFirstFinalMediaFile({title:'Owned ordinary HLS',videoUrl:source});
    expect(calls).toEqual([source,child,part]);
    expect(output.files).toHaveLength(1);
    expect(output.streams).toEqual([expect.objectContaining({codec_type:'video',codec_name:'h264',width:96,height:64,nb_frames:'8'})]);
  });
});

describe('external default HLS audio in a single unencrypted source', () => {
  const host = 'https://owned.example.invalid/';
  const audio = bytes('hls-external-silence-48k.mpegts'), video = bytes('video-source-real-hls.mpegts');
  const track = (name: string, isDefault: boolean) => `#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="primary",NAME="${name}",DEFAULT=${isDefault?'YES':'NO'},AUTOSELECT=YES,URI="${name}.m3u8"`;
  const media = (name:string) => '#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n#EXTINF:1,\n'+name+'\n#EXT-X-ENDLIST\n';
  function serveRenditions(mode: string) {
    const group = mode.startsWith('in-band-missing') ? ['#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="primary",NAME="Embedded",DEFAULT=YES,AUTOSELECT=YES'] : mode === 'ambiguous' ? [track('unselected',false), track('default',false)] : [track('unselected',false),track('default',true)];
    const master = ['#EXTM3U','#EXT-X-VERSION:3',...group,'#EXT-X-STREAM-INF:BANDWIDTH=300000,CODECS="avc1.64000a,mp4a.40.2",AUDIO="primary"','video.m3u8'].join('\n');
    const seen:string[]=[];
    vi.stubGlobal('fetch',vi.fn(async (path:string) => {
      const req = new URL(String(path),host);
      const resource = req.pathname === '/api/download' ? new URL(req.searchParams.get('url')!) : req;
      expect(resource.origin).toBe(host.slice(0,-1));
      const name = resource.pathname.slice(1); seen.push(name);
      const payload:Record<string,string|Uint8Array<ArrayBuffer>> = {
        'master.m3u8':master,'video.m3u8':media('video.ts'),'default.m3u8':media('audio.ts'),
        'video.ts':video,'audio.ts':audio,'explicit.ts':audio,
      };
      expect(Object.hasOwn(payload,name)).toBe(true);
      const data=payload[name];
      if (name==='default.m3u8' && mode==='denied') return new Response(null,{status:403});
      if (name==='audio.ts' && mode==='partial') return new Response(audio.slice(0,188),{status:206,headers:{'content-range':'bytes 0-187/'+audio.length}});
      if (name==='audio.ts' && mode==='missing-track') return new Response(video,{headers:{'content-type':'video/mp2t'}});
      return new Response(data,{headers:{'content-type':typeof data==='string'?'application/vnd.apple.mpegurl':'video/mp2t'}});
    }));
    return seen;
  }
  for (const mode of ['complete','explicit','opt-out','denied','partial','missing-track','ambiguous','in-band-missing','in-band-missing-off']) {
    it(mode+' does not drop audio or substitute an unselected track', async () => {
      const seen=serveRenditions(mode), input={title:'Owned external default audio',videoUrl:host+'master.m3u8',audioUrl:mode==='explicit'?host+'explicit.ts':undefined,allowHlsExternalAudio:mode!=='opt-out'&&mode!=='in-band-missing-off'};
      if (mode==='complete'||mode==='explicit'||mode==='opt-out') {
        await createLocalFirstFinalMediaFile(input);
        expect(output.files).toHaveLength(1);
        expect(output.streams).toEqual([
          expect.objectContaining({codec_type:'video',codec_name:'h264',width:96,height:64,nb_frames:'8'}),
          ...(mode==='opt-out'?[]:[expect.objectContaining({codec_type:'audio',codec_name:'aac',nb_frames:'49'})]),
        ]);
      } else {
        await expect(createLocalFirstFinalMediaFile(input)).rejects.toThrow();
        expect(output.files).toHaveLength(0);
      }
      const initial=['master.m3u8','video.m3u8','video.ts'];
      expect(seen).toEqual([...initial,...(mode==='explicit'?['explicit.ts']:(mode==='ambiguous'||mode==='opt-out'||mode.startsWith('in-band-missing'))?[]:mode==='denied'?['default.m3u8']:['default.m3u8','audio.ts'])]);
    });
  }
});
