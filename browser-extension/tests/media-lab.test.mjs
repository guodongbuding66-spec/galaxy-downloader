import test from "node:test";
import assert from "node:assert/strict";
import {sampleTimes,imageHash,distance,exportSegments} from "../media-lab-core.js";
test("sample bounds",()=>{const t=sampleTimes(10,5);assert.deepEqual(t,[1,3,5,7,9]);assert.throws(()=>sampleTimes(Infinity,5));assert.throws(()=>sampleTimes(10,61));});
test("perceptual hash",()=>{const flat=new Uint8Array(9*8*4);assert.equal(imageHash(flat),"0".repeat(64));assert.equal(distance("1".repeat(64),"0".repeat(64)),64);});
test("ASR exports",()=>{const s=[{startSeconds:1.25,endSeconds:2.5,text:"你好"}];assert.match(exportSegments(s,"srt"),/00:00:01,250 --> 00:00:02,500/);assert.match(exportSegments(s,"vtt"),/^WEBVTT/);assert.equal(exportSegments(s,"txt"),"你好\n");});
