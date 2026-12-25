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

const PRODUCT_ID="700380885", OTHER="700380884";
const PAGE="https://www.homedepot.com/p/fixture/"+PRODUCT_ID+"#overlay";
const asset=(n,size)=>"https://images.thdstatic.com/productImages/item-"+n+"/svn/fixture-"+n+"_"+size+".jpg";
const HEADING="Weatherproof garden storage shed test";
function productFixture(opts={}){
  const same={itemId:PRODUCT_ID,identifiers:{itemId:PRODUCT_ID,productLabel:HEADING},media:{images:Array.from({length:10},(_,i)=>({url:asset(i,"<SIZE>"),sizes:["100","600","1000"]}))}};
  const item=opts.item||same;
  const state={["base-catalog-"+PRODUCT_ID]:item,["base-catalog-"+OTHER]:{itemId:OTHER,identifiers:{itemId:OTHER,productLabel:"Another product"},media:{images:[{url:asset(99,1000)}]}}};
  const ld={"@type":"Product",productID:PRODUCT_ID,name:"Brand "+HEADING+" model",description:"Public description",image:[asset(0,100)],offers:{url:PAGE},...opts.ld};
  const scripts=[{textContent:"window.__APOLLO_STATE__="+JSON.stringify(state)+";window.unrelated={};",getAttribute:()=>""},{textContent:JSON.stringify(ld),getAttribute:()=>"application/ld+json"}];
  const visible=()=>[{}];
  const doc={
    title:opts.title||HEADING,body:{innerText:opts.body||HEADING},
    querySelector:s=>s==='link[rel="canonical"]'?{href:opts.canonical||PAGE}:null,
    querySelectorAll:s=>s==="h1"?[{innerText:opts.heading||HEADING,getClientRects:opts.hidden?()=>[]:visible}]
      :s==="img"?[{currentSrc:opts.visibleAsset||asset(0,600),naturalWidth:opts.unloaded?0:600,naturalHeight:600,getClientRects:visible}]
      :s==='script:not([src])'?opts.scripts||scripts
      :s.startsWith("dialog,")?opts.accessNodes||[]:[]
  };
  return doc;
}
test("public Home Depot product capture is scoped to current displayed item and listed highest renditions",()=>{
  const result=globalThis.GalaxyPostAssets.fromPage(productFixture(),PAGE);
  assert.equal(result.platform,"homedepot");assert.equal(result.pageProductId,PRODUCT_ID);assert.equal(result.caption,"Public description");assert.deepEqual(result.images,Array.from({length:10},(_,i)=>asset(i,1000)));
});
test("Home Depot capture fails closed for hidden/replaced/denied/unloaded documents",()=>{
  const wrongID=PAGE.replace(PRODUCT_ID,OTHER);
  const cases=[{title:"Access Denied"},{body:"Verify you are human"},{canonical:wrongID},{heading:"Unrelated / insufficiently bound listing"},{hidden:true},{unloaded:true},{visibleAsset:asset(99,1000)}];
  for(const opts of cases)assert.equal(globalThis.GalaxyPostAssets.fromPage(productFixture(opts),PAGE),null);
  assert.equal(globalThis.GalaxyPostAssets.fromPage(productFixture(),wrongID),null);
});
test("matched public low resolution fallback does not invent bigger URLs or follow wrong hosts",()=>{
  const same={itemId:PRODUCT_ID,identifiers:{itemId:PRODUCT_ID,productLabel:HEADING},media:{images:[
    {url:asset(0,"<SIZE>"),sizes:["invalid","1000000","600"]},
    {url:asset(1,"<SIZE>"),sizes:["1000000"]},
    {url:"https://images.thdstatic.com.example.com/productImages/evil/svn/asset_1000.jpg"},
    {url:"http://images.thdstatic.com/productImages/evil/svn/asset_1000.jpg"}
  ]}};
  const result=globalThis.GalaxyPostAssets.fromPage(productFixture({item:same}),PAGE);
  assert.deepEqual(result.images,[asset(0,600)]);
});
test("Home Depot JSON-LD only accepts matched heading and ID, requires a visible matching image, and preserves URL query",()=>{
  const ld={"@type":"Product",productID:PRODUCT_ID,name:HEADING,description:"Summary",image:[asset(0,100)+"?signature=ABC",asset(1,600)],offers:{url:PAGE}};
  const script={getAttribute:()=>"application/ld+json",textContent:JSON.stringify(ld)};
  const result=globalThis.GalaxyPostAssets.fromPage(productFixture({scripts:[script]}),PAGE);
  assert.deepEqual(result.images,[asset(0,100)+"?signature=ABC",asset(1,600)]);
  const other={...ld,offers:{url:PAGE.replace(PRODUCT_ID,OTHER)}};
  assert.equal(globalThis.GalaxyPostAssets.fromPage(productFixture({scripts:[{...script,textContent:JSON.stringify(other)}]}),PAGE),null);
});
test("Home Depot malformed or executable state is never evaluated",()=>{
  const doc=productFixture({scripts:[{getAttribute:()=>"",textContent:"window.__APOLLO_STATE__=dangerousFunction()"}]});
  assert.equal(globalThis.GalaxyPostAssets.fromPage(doc,PAGE),null);
});


test("public product capture rejects late body challenges, explicit security checks and an unscannable body",()=>{
  for(const body of [
    "Legitimate description ".repeat(200)+"Verify you are human",
    "Legitimate description ".repeat(200)+"Please complete the security check to continue",
    "Legitimate description ".repeat(200)+"Your request has been blocked",
    "a".repeat(1000001)
  ])assert.equal(globalThis.GalaxyPostAssets.fromPage(productFixture({body}),PAGE),null);
});
function accessNode({innerText="",hidden=false,attributes={}}={}){
  return {innerText,getClientRects:()=>hidden?[]:[{}],getAttribute:key=>attributes[key]||""};
}
test("visible dialog, form or cross-origin captcha iframe blocks capture even when body text is absent",()=>{
  for(const node of [
    accessNode({innerText:"Please complete the security check to continue"}),
    accessNode({attributes:{"aria-label":"Verify that you are a human"}}),
    accessNode({attributes:{action:"/security-check"}}),
    accessNode({attributes:{src:"https://captcha.example.invalid/challenge"}})
  ])assert.equal(globalThis.GalaxyPostAssets.fromPage(productFixture({accessNodes:[node]}),PAGE),null);
  assert.ok(globalThis.GalaxyPostAssets.fromPage(productFixture({accessNodes:[accessNode({innerText:"Verify you are human",hidden:true})]}),PAGE));
});
test("same URL gallery eligibility is re-evaluated per image; new challenge, missing rendition or different SKU ends the batch",()=>{
  const doc=productFixture();
  const image=globalThis.GalaxyPostAssets.fromPage(doc,PAGE).images[0];
  const other=globalThis.GalaxyPostAssets.fromPage(doc,PAGE).images[1];
  const sent=[];
  for(const url of [image,other]){
    if(!globalThis.GalaxyPostAssets.confirmProductImage(doc,PAGE,PRODUCT_ID,url))break;
    sent.push(url);doc.body.innerText+=" Test product details ".repeat(200)+"Verify you are human";
  }
  assert.deepEqual(sent,[image]);
  assert.equal(globalThis.GalaxyPostAssets.confirmProductImage(productFixture(),PAGE,PRODUCT_ID,asset(99,1000)),false);
  assert.equal(globalThis.GalaxyPostAssets.confirmProductImage(productFixture(),PAGE.replace(PRODUCT_ID,OTHER),PRODUCT_ID,image),false);
});
