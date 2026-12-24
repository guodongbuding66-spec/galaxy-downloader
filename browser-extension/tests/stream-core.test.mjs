import test from "node:test";
import assert from "node:assert/strict";
import {parseHls,collectStream,muxArgs} from "../stream-core.js";
const base="https://example.com/a/master.m3u8";
test("select highest muxed variant",()=>{
  const p=parseHls("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100\nlow.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=900\nhigh.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=1000,AUDIO=\"alt\"\nseparate.m3u8",base);
  assert.equal(p.url,"https://example.com/a/high.m3u8");
});
test("HLS TS and fMP4 initialization",()=>{
  assert.deepEqual(parseHls("#EXTM3U\n#EXTINF:4,\na.ts\n#EXT-X-ENDLIST",base).tracks[0].urls,["https://example.com/a/a.ts"]);
  const p=parseHls('#EXTM3U\n#EXT-X-MAP:URI="init.mp4"\n#EXTINF:4,\na.m4s\n#EXT-X-ENDLIST',base);
  assert.equal(p.tracks[0].extension,"mp4");assert.equal(p.tracks[0].urls.length,2);
});
test("reject encryption, live, byte range, downgrade and discontinuity",()=>{
  for(const body of ['#EXT-X-KEY:METHOD=AES-128,URI="key"\na.ts\n#EXT-X-ENDLIST','a.ts','#EXT-X-BYTERANGE:10@0\na.ts\n#EXT-X-ENDLIST','http://example.com/x.ts\n#EXT-X-ENDLIST','a.ts\n#EXT-X-DISCONTINUITY\nb.ts\n#EXT-X-ENDLIST'])assert.throws(()=>parseHls("#EXTM3U\n"+body,base));
});
test("bounded stream fetch collects in playlist order without credentials",async()=>{
  const fetcher=async(url,options)=>{assert.equal(options.credentials,"omit");return url.endsWith(".m3u8")?new Response("#EXTM3U\n#EXTINF:1,\na.ts\n#EXTINF:1,\nb.ts\n#EXT-X-ENDLIST"):new Response(new Uint8Array([url.endsWith("a.ts")?1:2]));};
  const p=await collectStream(base,undefined,()=>{},fetcher);
  assert.deepEqual([...p[0].data],[1,2]);assert.deepEqual(muxArgs(p),["-i","stream-0.ts","-c","copy","-movflags","+faststart","galaxy-stream.mp4"]);
});
test("DASH audio video mapping",()=>assert.deepEqual(muxArgs([{kind:"video",extension:"mp4"},{kind:"audio",extension:"mp4"}]),["-i","stream-0.mp4","-i","stream-1.mp4","-map","0:v:0","-map","1:a:0","-c","copy","-movflags","+faststart","galaxy-stream.mp4"]));

test("reject text and structured responses even when named like media segments",async()=>{
  for(const contentType of ["text/vnd.trolltech.linguist","text/html","application/json","application/xml","application/dash+xml","application/vnd.apple.mpegurl"]){
    const fetcher=async url=>url.endsWith(".m3u8")
      ? new Response("#EXTM3U\n#EXTINF:1,\na.ts\n#EXT-X-ENDLIST")
      : new Response(new Uint8Array([0x47,0,0,0]),{headers:{"Content-Type":contentType}});
    await assert.rejects(collectStream(base,undefined,()=>{},fetcher),/分段返回了非媒体内容/);
  }
});
