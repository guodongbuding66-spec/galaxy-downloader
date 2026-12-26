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
  const submissions=[]; let onDownload = async ()=>{};
  const gate = new Promise(resolve => { finish = resolve; });
  const event = {addListener() {}};
  globalThis.chrome = {
    storage: {onChanged:event, local:{
      async get(key) { if (key === SETTINGS) await gate; return {[key]:structuredClone(storage[key])}; },
      async set(value) { await new Promise(r => setImmediate(r)); Object.assign(storage,value); },
    }},
    runtime: {getURL: file => 'chrome-extension://self/'+file, onMessage:{addListener(fn){listener=fn;}}},
    downloads:{async download(spec){submissions.push(spec.url); await onDownload(spec); return ++seq;}},
    tabs:{onRemoved:event,onUpdated:event,async get(id){return {id,url:tabUrl}}},
    webRequest:{onHeadersReceived:{addListener(fn){webListener=fn;}}},
    action:{onClicked:event, async setBadgeText(){},async setBadgeBackgroundColor(){}},
  };
  await import(`../background.js?test=${++worker.serial}`);
  const sender={frameId:0,get url(){return tabUrl;},tab:{id:4,get url(){return tabUrl;}}};
  function message(msg, from=sender) {
    return new Promise((resolve,reject) => {
      let answered=false;
      const async = listener(msg,from,value=>{answered=true;resolve(value);});
      if (!answered && !async) reject(Error("closed message port"));
    });
  }
  return {finish,message,storage,webListener,submissions,blockDownload(fn){onDownload=fn;},setTabUrl(value){tabUrl=value;}};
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
  // Independent tabs may concurrently write their download IDs. The
  // same-tab admission lock is exercised separately.
  const other={frameId:0,url:"https://sample.invalid/",tab:{id:5,url:"https://sample.invalid/"}};
  const a=h.message({type:"galaxy:download-observed",candidate:source(0)});
  const b=h.message({type:"galaxy:download-observed",candidate:source(1)},other);
  assert.ok((await a).ok && (await b).ok);
  assert.deepEqual(new Set(h.storage[HISTORY]),new Set([1,2,99]));
  const first=await h.message({type:"galaxy:get-candidates"});
  const second=await h.message({type:"galaxy:get-candidates"},other);
  const batches=await Promise.all([
    h.message({type:"galaxy:download-candidates",ids:first.candidates.map(x=>x.id)}),
    h.message({type:"galaxy:download-candidates",ids:second.candidates.map(x=>x.id)},other),
  ]);
  assert.deepEqual(batches.map(x=>x.started),[1,1]);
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

async function publish(h,page,name) {
  h.setTabUrl(page);
  await h.message({type:"galaxy:candidate-batch",pageUrl:page,candidates:name.map(n=>({url:page+n+".png",label:n}))});
  return (await h.message({type:"galaxy:get-candidates"})).candidates.map(x=>x.id);
}
const pageA="https://sample.invalid/a/",pageB="https://sample.invalid/b/";
test("old selection must never target new page or a newly started worker",async()=>{
  const h=await worker();h.finish();
  const [old]=await publish(h,pageA,["old"]);
  // Before the first SPA reset, even a still-existing ID is stale.
  h.setTabUrl(pageB);
  assert.equal((await h.message({type:"galaxy:download-candidate",id:old})).ok,false);
  await h.message({type:"galaxy:page-reset",pageUrl:pageB});
  const [fresh]=await publish(h,pageB,["fresh"]);
  assert.notEqual(fresh,old);
  assert.equal((await h.message({type:"galaxy:download-candidate",id:old})).ok,false);
  assert.deepEqual(h.submissions,[]);
  assert.equal((await h.message({type:"galaxy:download-candidate",id:fresh})).ok,true);
  assert.deepEqual(h.submissions,[pageB+"fresh.png"]);
  const restart=await worker();restart.finish();
  const [newWorker]=await publish(restart,pageB,["fresh"]);
  assert.notEqual(newWorker,fresh);
  assert.equal((await restart.message({type:"galaxy:download-candidate",id:fresh})).ok,false);
  assert.deepEqual(restart.submissions,[]);
});
test("navigation during a batch stops remaining stale IDs without substituting new files",async()=>{
  const h=await worker();h.finish();
  const ids=await publish(h,pageA,["01","02"]);
  let entered,allow;
  const first=new Promise(r=>entered=r);
  const gate=new Promise(r=>allow=r);
  h.blockDownload(async()=>{entered();await gate;});
  const pending=h.message({type:"galaxy:download-candidates",ids});
  await first;
  try{
    await h.message({type:"galaxy:page-reset",pageUrl:pageB});
    await publish(h,pageB,["01","02"]);
  }finally{allow();}
  const response=await pending;
  assert.equal(response.started,1,response);
  assert.equal(response.rejected.length,1,response);
  assert.deepEqual(h.submissions,[pageA+"01.png"]);
});
test("batch cannot be submitted again while the browser is accepting it",async()=>{
  const h=await worker();h.finish();
  const ids=await publish(h,pageA,["01","02"]);
  let entered,allow;
  const first=new Promise(r=>entered=r);
  const gate=new Promise(r=>allow=r);
  h.blockDownload(async()=>{entered();await gate;});
  const pending=h.message({type:"galaxy:download-candidates",ids});
  await first;
  const repeat=h.message({type:"galaxy:download-candidates",ids});
  const single=h.message({type:"galaxy:download-candidate",id:ids[0]});
  allow();
  assert.equal((await repeat).ok,false);
  assert.equal((await single).ok,false);
  assert.equal((await pending).started,2);
  assert.deepEqual(h.submissions,[pageA+"01.png",pageA+"02.png"]);
  // Deliberate new attempt after the first receipt is allowed.
  assert.equal((await h.message({type:"galaxy:download-candidate",id:ids[0]})).ok,true);
});

test("stale stream source does not hand off after a navigation",async()=>{
  const h=await worker();h.finish();
  h.setTabUrl(pageA);
  await h.message({type:"galaxy:candidate-batch",pageUrl:pageA,candidates:[{url:pageA+"original.m3u8"}]});
  const [{id}]=(await h.message({type:"galaxy:get-candidates"})).candidates;
  assert.equal((await h.message({type:"galaxy:get-handoff-source",id})).url,pageA+"original.m3u8");
  h.setTabUrl(pageB);
  assert.equal((await h.message({type:"galaxy:get-handoff-source",id})).ok,false);
});

test("partial admission receipts identify only failed or rejected items for retry",async()=>{
  const h=await worker();h.finish();
  const ids=await publish(h,pageA,["01","02"]);
  h.blockDownload(async spec=>{if(spec.url.endsWith("02.png"))throw Error("Fixture admission refused");});
  const result=await h.message({type:"galaxy:download-candidates",ids:[...ids,"missing"]});
  assert.deepEqual(result.startedIds,[ids[0]]);
  assert.deepEqual(result.failedIds,[ids[1]]);
  assert.deepEqual(result.rejected,["missing"]);
  assert.deepEqual([result.started,result.failed],[1,1]);
});

test("current saved discovery restrictions checked before admitting queued IDs",async()=>{
  const h=await worker();h.finish();
  const [id]=await publish(h,pageA,["01"]);
  await h.message({type:"galaxy:save-settings",settings:{ignoredDomains:["sample.invalid"]}});
  assert.equal((await h.message({type:"galaxy:download-candidate",id})).ok,false);
  assert.deepEqual(h.submissions,[]);
});


test("observed sources cannot be rebound to a new top-level page",async()=>{
  const h=await worker();h.finish();h.setTabUrl(pageB);
  const stale={type:"galaxy:download-observed",pageUrl:pageA,
    candidate:{url:pageA+"old.png",pageUrl:pageA}};
  // Even a stale sender that still identifies A cannot admit it after the
  // real tab has moved to B.
  const before={frameId:0,url:pageA,tab:{id:4,url:pageA}};
  assert.equal((await h.message(stale,before)).ok,false);
  // Hover's old candidate cannot use B's current page URL as a new base.
  assert.equal((await h.message({...stale,pageUrl:pageB})).ok,false);
  const current={type:"galaxy:download-observed",pageUrl:pageB,
    candidate:{url:pageB+"current.png",pageUrl:pageB}};
  assert.equal((await h.message(current,{frameId:2,url:pageB,tab:{id:4,url:pageB}})).ok,false);
  assert.deepEqual(h.submissions,[]);
  assert.equal((await h.message(current)).ok,true);
  assert.deepEqual(h.submissions,[pageB+"current.png"]);
});

test("observed and candidate submissions share one per-tab admission lock",async()=>{
  const h=await worker();h.finish();
  const ids=await publish(h,pageA,["01","02"]);
  let entered,release;
  const first=new Promise(r=>entered=r);
  const gate=new Promise(r=>release=r);
  h.blockDownload(async()=>{entered();await gate;});
  const batch=h.message({type:"galaxy:download-candidates",ids});
  await first;
  const observed={type:"galaxy:download-observed",pageUrl:pageA,
    candidate:{url:pageA+"01.png",pageUrl:pageA}};
  assert.equal((await h.message(observed)).ok,false);
  assert.deepEqual(h.submissions,[pageA+"01.png"]);
  release();
  assert.equal((await batch).started,2);
  assert.deepEqual(h.submissions,[pageA+"01.png",pageA+"02.png"]);

  let entered2,release2;
  const first2=new Promise(r=>entered2=r);
  const gate2=new Promise(r=>release2=r);
  h.blockDownload(async()=>{entered2();await gate2;});
  const pending=h.message(observed);
  await first2;
  assert.equal((await h.message({type:"galaxy:download-candidates",ids})).ok,false);
  assert.equal((await h.message(observed)).ok,false);
  release2();
  assert.equal((await pending).ok,true);
});
