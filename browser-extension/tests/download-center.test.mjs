import test from "node:test";
import assert from "node:assert/strict";
import {httpUrl,directFilename,outputArgs,readLimited,INPUT_LIMIT} from "../download-center-core.js";
test("only safe HTTP(S) URLs and file names",()=>{for(const url of ["file:///tmp/x","javascript:alert(1)","https://u:p@example.com/x.mp4"])assert.throws(()=>httpUrl(url));assert.equal(directFilename("https://example.com/a%20b.mp4?x=1"),"a b.mp4");for(const url of ["https://example.com/page","https://example.com/x.m3u8","https://example.com/x.html"])assert.throws(()=>directFilename(url));});
test("FFmpeg options are allowlisted",()=>{assert.ok(outputArgs("mp3").includes("libmp3lame"));assert.throws(()=>outputArgs("arbitrary"));});
test("bounded media reads",async()=>{assert.deepEqual(await readLimited(new Response(new Uint8Array([1,2]))),new Uint8Array([1,2]));await assert.rejects(readLimited(new Response("x",{headers:{"content-length":String(INPUT_LIMIT+1)}})));await assert.rejects(readLimited(new Response("<html>",{headers:{"content-type":"text/html"}})));});

test("PNG frame extraction validates timestamp",()=>{assert.deepEqual(outputArgs("png",1.25),["-ss","1.25","-map","0:v:0","-frames:v","1","-c:v","png"]);for(const n of [-1,Infinity,86401,"bad"])assert.throws(()=>outputArgs("png",n));});
