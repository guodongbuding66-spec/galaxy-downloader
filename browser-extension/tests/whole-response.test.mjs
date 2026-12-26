import test from "node:test";
import assert from "node:assert/strict";
import {readLimited} from "../download-center-core.js";
import {collectStream} from "../stream-core.js";

const playlist="#EXTM3U\n#EXTINF:2,\nclip.ts\n#EXT-X-ENDLIST";
const base="https://example.test/master.m3u8";
const bytes=new Uint8Array([1,2]);
for (const entry of ["direct","manifest","segment"]) {
  async function read(status,headers,body) {
    const response=new Response(body,{status,headers});
    if(entry==="direct")return readLimited(response);
    return collectStream(base,undefined,()=>{},async url=>url===base
      ? (entry==="manifest"?response:new Response(playlist)) : (entry==="segment"?response:new Response(bytes)));
  }
  const data=entry==="manifest"?playlist:bytes;
  const n=entry==="manifest"?Buffer.byteLength(data):data.length;
  for (const [caseName,status,extra] of [
    ["unsolicited prefix",206,{"content-range":`bytes 0-${n-1}/${n+20}`}],
    ["missing range",206,{}],
    ["unknown total",206,{"content-range":`bytes 0-${n-1}/*`}],
    ["suffix",206,{"content-range":`bytes 1-${n}/${n+1}`}],
    ["200 bearing a range",200,{"content-range":`bytes 0-${n-1}/${n+20}`}],
    ["contradictory wire length",206,{"content-range":`bytes 0-${n-1}/${n}`,"content-length":String(n+1)}],
    ["body too short",206,{"content-range":`bytes 0-${n}/${n+1}`}],
    ["body too long",206,{"content-range":`bytes 0-${n-2}/${n-1}`}],
    ["encoded range",206,{"content-range":`bytes 0-${n-1}/${n}`,"content-encoding":"gzip"}],
    ["multipart",200,{"content-type":"multipart/byteranges; boundary=foo"}],
    ["short identity body",200,{"content-length":String(n+1)}],
  ])test(`${entry} rejects ${caseName}`,async()=>{
    await assert.rejects(read(status,{"content-type":"application/octet-stream",...extra},data),/完整/);
  });
  test(`${entry} accepts entire proven 206, full 200 and decoded 200`,async()=>{
    for(const [status,extra] of [[206,{"content-range":`bytes 0-${n-1}/${n}`}],[200,{}],[200,{"content-encoding":"gzip","content-length":"1"}]]) {
      const result=await read(status,{"content-type":"application/octet-stream",...extra},data);
      assert.deepEqual(entry==="direct"?result:result[0].data,bytes);
    }
  });
}
