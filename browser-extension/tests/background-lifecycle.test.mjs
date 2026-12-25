import assert from "node:assert/strict";
import test from "node:test";

// Exercise actual background listener wiring with a cold MV3 worker, delayed
// storage I/O and deterministic download IDs. No network requests are made.
const SETTINGS = "galaxyMediaCaptureSettings";
const HISTORY = "galaxyDownloadCenterIds";
async function worker(initial = {}) {
  let tabUrl="https://sample.invalid/";
  let listener, webListener, finish, seq = 0;
  const storage = { ...initial };
  const gate = new Promise(resolve => { finish = resolve; });
  const event = {addListener() {}};
  globalThis.chrome = {
    storage: {onChanged:event, local:{
      async get(key) { if (key === SETTINGS) await gate; return {[key]:structuredClone(storage[key])}; },
      async set(value) { await new Promise(r => setImmediate(r)); Object.assign(storage,value); },
    }},
    runtime: {getURL: file => 'chrome-extension://self/'+file, onMessage:{addListener(fn){listener=fn;}}},
    downloads:{async download(){return ++seq;}},
    tabs:{onRemoved:event,onUpdated:event,async get(id){return {id,url:tabUrl}}},
    webRequest:{onHeadersReceived:{addListener(fn){webListener=fn;}}},
    action:{onClicked:event, async setBadgeText(){},async setBadgeBackgroundColor(){}},
  };
  await import(`../background.js?test=${++worker.serial}`);
  const sender={tab:{id:4,url:'https://sample.invalid/'}};
  function message(msg, from=sender) {
    return new Promise((resolve,reject) => {
      let answered=false;
      const async = listener(msg,from,value=>{answered=true;resolve(value);});
      if (!answered && !async) reject(Error("closed message port"));
    });
  }
  return {finish,message,storage,webListener,setTabUrl(value){tabUrl=value;}};
}
worker.serial=0;
test("first response on cold start reflects stored discovery policy",async()=>{
  const h=await worker({[SETTINGS]:{ignoredDomains:["sample.invalid"],minImageWidth:400}});
  const settings=h.message({type:"galaxy:get-settings"});
  const result=h.message({type:"galaxy:candidate-batch",candidates:[{url:"https://sample.invalid/fixture.png"}]});
  h.finish();
  assert.deepEqual((await settings).settings.ignoredDomains,["sample.invalid"]);
  assert.equal((await result).count,0);
});
test("capture, batch and options downloads share a bounded lossless ID journal",async()=>{
  const h=await worker({[HISTORY]:[99]}); h.finish();
  const source=i=>({url:`https://sample.invalid/fixture-${i}.png`});
  const [a,b]=await Promise.all([0,1].map(i=>h.message({type:"galaxy:download-observed",candidate:source(i)})));
  assert.ok(a.ok && b.ok);
  assert.deepEqual(new Set(h.storage[HISTORY]),new Set([1,2,99]));
  const batch=await h.message({type:"galaxy:get-candidates"});
  const ids=batch.candidates.map(x=>x.id);
  assert.equal((await h.message({type:"galaxy:download-candidates",ids})).started,2);
  assert.deepEqual(new Set(h.storage[HISTORY]),new Set([1,2,3,4,99]));
  const optionSender={url:chrome.runtime.getURL("options.html")+"#download-center"};
  await Promise.all(Array.from({length:55},(_,i)=>h.message({type:"galaxy:remember-download",id:100+i},optionSender)));
  assert.equal(h.storage[HISTORY].length,50);
  assert.deepEqual(new Set(h.storage[HISTORY]), new Set(Array.from({length:50},(_,i)=>105+i)));
  assert.equal((await h.message({type:"galaxy:remember-download",id:777})).ok,false);
  assert.equal(h.storage[HISTORY].includes(777),false);
});

test("network-only media after worker restart respects its real top-level page",async()=>{
  for (const ignored of [true,false]) {
    const h=await worker({[SETTINGS]:{ignoredDomains:ignored?["sample.invalid"]:[]}});
    h.webListener({tabId:4,url:"https://assets.invalid/art.png",responseHeaders:[{name:"Content-Type",value:"image/png"}]});
    h.finish(); await new Promise(r=>setImmediate(r));
    const result=await h.message({type:"galaxy:get-candidates"});
    assert.equal(result.count,ignored?0:1);
  }
});

test("explicit product capture only admits current top frame and same SKU, and rechecks active tab before download",async()=>{
  const h=await worker();h.finish();
  const id="700380885",page="https://www.homedepot.com/p/shed/"+id+"#overlay";
  const sender={frameId:0,url:page,tab:{id:4,url:page}};
  const msg={type:"galaxy:download-observed",pageUrl:page,pageProductId:id,candidate:{url:"https://images.thdstatic.com/productImages/test/svn/item_1000.jpg",mediaKind:"image"}};
  h.setTabUrl(page);
  assert.equal((await h.message(msg,sender)).ok,true);
  for(const from of [{...sender,frameId:1},{...sender,url:page.replace(id,"700380884")},{...sender,tab:{id:4,url:"https://other.example/"}}])assert.equal((await h.message(msg,from)).ok,false);
  for(const url of ["https://evil.invalid/productImages/test/svn/item_1000.jpg","https://images.thdstatic.com/payment.png"])
    assert.equal((await h.message({...msg,candidate:{...msg.candidate,url}},sender)).ok,false);
  h.setTabUrl(page.replace(id,"700380884"));
  assert.equal((await h.message(msg,sender)).ok,false);
  assert.deepEqual(h.storage[HISTORY],[1]);
});
