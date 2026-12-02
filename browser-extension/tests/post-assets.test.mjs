import test from "node:test";
import assert from "node:assert/strict";
import "../post-assets.js";
const {extract}=globalThis.GalaxyPostAssets;
test("matched post only, keep signed original",()=>{
 const result=extract("https://www.douyin.com/note/123",[{posts:[{aweme_id:"999",images:[{url:"https://p1.douyinpic.com/wrong"}]},{aweme_id:"123",desc:"hello\n#tag",images:[{originalUrl:"https://p1.douyinpic.com/original?sig=abc",url:"https://p1.douyinpic.com/preview"},{url:"https://evil.example.com/img"}]}]}]);
 assert.deepEqual(result.images,["https://p1.douyinpic.com/original?sig=abc"]);assert.equal(result.caption,"hello\n#tag");
});
test("XHS original supplied by current note only",()=>{
 assert.equal(extract("https://www.xiaohongshu.com/explore/abc",[{noteId:"other",imageList:[{urlDefault:"https://img.xhscdn.com/one"}]}]),null);
 assert.deepEqual(extract("https://www.xiaohongshu.com/explore/abc",[{noteId:"abc",imageList:[{urlDefault:"https://img.xhscdn.com/one",urlPre:"https://img.xhscdn.com/preview"}]}]).images,["https://img.xhscdn.com/one"]);
});

test("XHS single hydration assignment with undefined and nested current note",()=>{
  const raw='window.__INITIAL_STATE__ = {"note":{"noteDetailMap":{"abc":{"note":{"noteId":"abc","desc":"undefined in a string","imageList":[{"originalUrl":"https://img.xhscdn.com/source?sig=123","infoList":[{"imageScene":"WB_DFT","url":"https://img.xhscdn.com/default"}]}],"optional":undefined}}}}};';
  const doc={querySelectorAll:()=>[{textContent:raw}]};
  const result=globalThis.GalaxyPostAssets.fromPage(doc,"https://www.xiaohongshu.com/explore/abc");
  assert.equal(result.caption,"undefined in a string");
  assert.deepEqual(result.images,["https://img.xhscdn.com/source?sig=123"]);
});
test("hydration parser rejects arbitrary JS after assignment",()=>{
  const doc={querySelectorAll:()=>[{textContent:'window.__INITIAL_STATE__={"noteId":"abc","desc":"x"};alert(1)'}]};
  assert.equal(globalThis.GalaxyPostAssets.fromPage(doc,"https://www.xiaohongshu.com/explore/abc"),null);
});
