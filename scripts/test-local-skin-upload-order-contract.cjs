'use strict';
// R132 test-only contract: execute the exact production skin module from the
// frozen source in a Node VM. Its state/normalization/application/undo/toast,
// save scheduling and actual registered action handlers are NOT rewritten.
// Only compressImage (the asynchronous read/decode boundary) is substituted
// with explicitly controlled promise completion, and the browser environment
// is represented by tiny DOM/storage/timer stand-ins. No GUI, browser, actual
// decoder, real storage quota, networking, user file, or natural timing claim.
const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto');
const vm=require('node:vm');
const {execFileSync}=require('node:child_process');
const assert=require('node:assert/strict');

// Exact small self-authored R131 64x48 JPEGs from the real upload acceptance.
// They are only distinct successful completion values here, never decoded.
const IMAGE_A="data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/4gHYSUNDX1BST0ZJTEUAAQEAAAHIAAAAAAQwAABtbnRyUkdCIFhZWiAH4AABAAEAAAAAAABhY3NwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAA9tYAAQAAAADTLQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAlkZXNjAAAA8AAAACRyWFlaAAABFAAAABRnWFlaAAABKAAAABRiWFlaAAABPAAAABR3dHB0AAABUAAAABRyVFJDAAABZAAAAChnVFJDAAABZAAAAChiVFJDAAABZAAAAChjcHJ0AAABjAAAADxtbHVjAAAAAAAAAAEAAAAMZW5VUwAAAAgAAAAcAHMAUgBHAEJYWVogAAAAAAAAb6IAADj1AAADkFhZWiAAAAAAAABimQAAt4UAABjaWFlaIAAAAAAAACSgAAAPhAAAts9YWVogAAAAAAAA9tYAAQAAAADTLXBhcmEAAAAAAAQAAAACZmYAAPKnAAANWQAAE9AAAApbAAAAAAAAAABtbHVjAAAAAAAAAAEAAAAMZW5VUwAAACAAAAAcAEcAbwBvAGcAbABlACAASQBuAGMALgAgADIAMAAxADb/2wBDAAQDAwQDAwQEBAQFBQQFBwsHBwYGBw4KCggLEA4RERAOEA8SFBoWEhMYEw8QFh8XGBsbHR0dERYgIh8cIhocHRz/2wBDAQUFBQcGBw0HBw0cEhASHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBz/wAARCAAwAEADASIAAhEBAxEB/8QAGAABAAMBAAAAAAAAAAAAAAAAAAUGCAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAGgEBAAIDAQAAAAAAAAAAAAAAAAcIAwQGCf/EABoRAQADAQEBAAAAAAAAAAAAAAAXouJkFmP/2gAMAwEAAhEDEQA/AOZgOXWQAAX4BiUKAAUERIlmM+qm1m5R5L4SwiQjPqpslHkvh1QaWFdPXfG2UXx3000zSNLB6742yR3000wqAu+1gAG6gHnalUAB/9k=";
const IMAGE_B="data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/4gHYSUNDX1BST0ZJTEUAAQEAAAHIAAAAAAQwAABtbnRyUkdCIFhZWiAH4AABAAEAAAAAAABhY3NwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAA9tYAAQAAAADTLQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAlkZXNjAAAA8AAAACRyWFlaAAABFAAAABRnWFlaAAABKAAAABRiWFlaAAABPAAAABR3dHB0AAABUAAAABRyVFJDAAABZAAAAChnVFJDAAABZAAAAChiVFJDAAABZAAAAChjcHJ0AAABjAAAADxtbHVjAAAAAAAAAAEAAAAMZW5VUwAAAAgAAAAcAHMAUgBHAEJYWVogAAAAAAAAb6IAADj1AAADkFhZWiAAAAAAAABimQAAt4UAABjaWFlaIAAAAAAAACSgAAAPhAAAts9YWVogAAAAAAAA9tYAAQAAAADTLXBhcmEAAAAAAAQAAAACZmYAAPKnAAANWQAAE9AAAApbAAAAAAAAAABtbHVjAAAAAAAAAAEAAAAMZW5VUwAAACAAAAAcAEcAbwBvAGcAbABlACAASQBuAGMALgAgADIAMAAxADb/2wBDAAQDAwQDAwQEBAQFBQQFBwsHBwYGBw4KCggLEA4RERAOEA8SFBoWEhMYEw8QFh8XGBsbHR0dERYgIh8cIhocHRz/2wBDAQUFBQcGBw0HBw0cEhASHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBz/wAARCAAwAEADASIAAhEBAxEB/8QAGQABAAMBAQAAAAAAAAAAAAAAAAMFBwgG/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/EABgBAQEBAQEAAAAAAAAAAAAAAAAHCAYE/8QAIBEBAAAEBwEAAAAAAAAAAAAAABdkouEVFmJjoaPi4//aAAwDAQACEQMRAD8AugHcISAAowHnbbAAXgmE3iTK1+EVgxPdf0QiYIkytfggxPdf0edGMiuYbq4uoOZdqqzZhjIYbq4uZl2qrOiAGU3YgAOdwGwElAAf/9k=";
assert.notEqual(IMAGE_A,IMAGE_B);
const digest=s=>crypto.createHash('sha256').update(s).digest('hex');
const plain=x=>JSON.parse(JSON.stringify(x));
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);

function args(argv){const a={};for(let i=0;i<argv.length;i+=2){assert(argv[i].startsWith('--'));assert(argv[i+1]);a[argv[i].slice(2)]=argv[i+1];}for(const k of ['source','expect-commit','expect-tree','out'])assert(a[k],k);return a;}
function identity(source){const git=(...xs)=>execFileSync('git',['-C',source,...xs],{encoding:'utf8'}).trim();return {commit:git('rev-parse','HEAD'),tree:git('rev-parse','HEAD^{tree}'),clean:!git('status','--porcelain')};}

// Replace just the compression-function declaration, not surrounding product
// source. Locate its balanced body while ignoring comments/quoted strings.
// If the function boundary ever changes, fail loudly instead of silently
// trimming other code or replacing application state logic.
function endBrace(text,open){let depth=0,mode='',escape=false;for(let i=open;i<text.length;i++){
 const c=text[i],n=text[i+1];
 if(mode==='line'){if(c==='\n')mode='';continue;}
 if(mode==='block'){if(c==='*'&&n==='/'){mode='';i++;}continue;}
 if(mode){if(escape){escape=false;continue;}if(c==='\\'){escape=true;continue;}if(c===mode)mode='';continue;}
 if(c==='/'&&n==='/'){mode='line';i++;continue;}if(c==='/'&&n==='*'){mode='block';i++;continue;}
 if(c==='"'||c==="'"||c==='`'){mode=c;continue;}
 if(c==='{')depth++;if(c==='}'&&--depth===0)return i+1;
 }throw new Error('Unbalanced actual compression function');}
function instrument(file){const text=fs.readFileSync(file,'utf8');const marker='/* ===== galaxy-v14.js ===== */',next='/* ===== galaxy-v15.js ===== */';
 const start=text.indexOf(marker),end=text.indexOf(next,start);assert(start>=0&&end>start);
 const module=text.slice(start,end),needle='function compressImage(';const idx=module.indexOf(needle);assert(idx>=0&&module.indexOf(needle,idx+needle.length)<0);
 const open=module.indexOf('{',idx);assert(open>=0);const close=endBrace(module,open);const original=module.slice(idx,close);
 assert(original.includes('FileReader')&&original.includes('readAsDataURL'), 'Expected exact local image compression boundary');
 const replacement='function compressImage(...args){return __r132DeferredCompression(...args);}';
 let patched=module.slice(0,idx)+replacement+module.slice(close);
 const tail=patched.lastIndexOf('})();');assert(tail>0);
 // Expose otherwise private functions only in this test VM. Production code
 // remains byte-identical on disk. Action callbacks are installed using the
 // actual bindDrawer, not reimplemented in the test.
 const hook="\nwindow.__r132Contract={upload:handleWallpaperFile,attachDrawer:node=>{drawer=node;bindDrawer();},previous:()=>clone(previousState)};\n";
 patched=patched.slice(0,tail)+hook+patched.slice(tail);
 const calls={upload:'async function handleWallpaperFile(',builtIn:"event.target.closest('[data-skin-background]')",preset:"event.target.closest('[data-skin-preset]')",undo:"const undo=document.getElementById('skinUndoButton')",remove:"document.getElementById('skinRemoveWallpaper')?.addEventListener",reset:"document.getElementById('skinResetAll')?.addEventListener",url:"document.getElementById('skinApplyUrl')?.addEventListener",close:'function closeDrawer()',save:'function scheduleSave()'};
 const points=Object.fromEntries(Object.entries(calls).map(([k,v])=>{const i=text.indexOf(v,start);assert(i>=0&&i<end,k);return [k,{line:text.slice(0,i).split('\n').length,matched:v}];}));
 return {patched,sourceSha256:digest(text),actualModuleSha256:digest(module),replacedFunctionSha256:digest(original),staticCallPoints:points};
}

// Fully owned in-memory browser-environment stand-ins. Record actual product
// style and toast writes instead of substituting applyState/toast/undo.
function makeHarness(code){
 const controls=new Map(),messages=[],styles=new Map(),timers=new Map(),storage=new Map(),requests=[],plans=new Map();let timerId=0,clock=0;
 function node(id=''){let value='',text='',classes=new Set();const listeners=new Map();return {
  id,dataset:{},className:'',parentElement:{querySelector:()=>null},style:{setProperty(){}},hidden:false,
  classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x),toggle:(x,v)=>v===undefined?(classes.has(x)?classes.delete(x):classes.add(x)):v?classes.add(x):classes.delete(x)},
  get value(){return value;},set value(v){value=v;},get textContent(){return text;},set textContent(v){text=String(v);if(this.id==='skinToast')messages.push({text,tone:this.dataset.tone||'',step:++clock});},
  querySelector:()=>null,querySelectorAll:()=>[],setAttribute(){},focus(){},addEventListener(name,handler){assert.equal(typeof handler,'function');if(!listeners.has(name))listeners.set(name,[]);listeners.get(name).push(handler);},
  fire(name,event={}){const handlers=listeners.get(name)||[];assert(handlers.length,`actual handler absent ${this.id}:${name}`);for(const f of handlers)f(event);}
 };}
 for(const id of ['skinUndoButton','skinRemoveWallpaper','skinResetAll','skinApplyUrl','skinWallpaperUrl','skinShareStatus','skinWallpaperOpacity','skinWallpaperPosition','skinFontFamily'])controls.set(id,node(id));
 const root={dataset:{},style:{setProperty(k,v){styles.set(k,String(v));},colorScheme:''}};
 const document={readyState:'loading',documentElement:root,body:{append(n){controls.set(n.id,n);},classList:node().classList},activeElement:null,addEventListener(){},createElement:()=>node(),getElementById:id=>controls.get(id)||null,querySelector:()=>null};
 const localStorage={getItem:key=>storage.has(key)?storage.get(key):null,setItem:(key,value)=>storage.set(key,String(value))};
 const global={document,localStorage,TextEncoder,TextDecoder,URL,window:{addEventListener(){}},
   setTimeout(fn,delay){const id=++timerId;timers.set(id,{fn,delay});return id;},clearTimeout(id){timers.delete(id);},
   __r132DeferredCompression(file,...rest){const planned=plans.get(file.name);assert(planned,`unplanned actual compression: ${file.name}`);requests.push({name:file.name,step:++clock});return planned.promise;}
 };
 vm.createContext(global);new vm.Script(code,{filename:'frozen-galaxy-v14-skin-contract.js'}).runInContext(global,{timeout:1000});
 const hook=global.window.__r132Contract,skin=global.window.GalaxySkin;assert(hook&&skin);const drawer=node('skinStudioRoot');controls.set(drawer.id,drawer);hook.attachDrawer(drawer);
 const plan=(name,type='image/png',size=145)=>{assert(!plans.has(name));let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});promise.catch(()=>{});plans.set(name,{promise,resolve,reject});return {name,type,size};};
 const fireChoice=(kind,id)=>{const data=kind==='preset'?{skinPreset:id}:kind==='density'?{value:id}:{skinBackground:id};const selector=kind==='density'?'#skinDensity [data-value]':`[data-skin-${kind}]`;drawer.fire('click',{target:{closest(candidate){return candidate===selector?{dataset:data}:null;}}});};
 const button=id=>controls.get(id).fire('click');
 const prepare=(opacity=.42)=>{const p=plain(skin.presets.find(x=>x.id==='obsidian-jade'));p.background.opacity=opacity;skin.apply(p);flushSaves();return snapshot();};
 function flushSaves(){// Use the actual product save callback; no artificial persistence semantics.
  for(const [id,entry] of Array.from(timers))if(entry.delay===80){timers.delete(id);entry.fn();}}
 function snapshot(){return {state:plain(skin.getState()),previous:plain(hook.previous()),toast:messages.length?plain(messages.at(-1)):null,toastCount:messages.length,wallImage:styles.get('--gle-wallpaper-image')||null};}
 function stored(){flushSaves();const saved=storage.get('galaxy.skin.v1');return saved?JSON.parse(saved):null;}
 const settle=async()=>{for(let i=0;i<8;i++)await Promise.resolve();};
 return {plan,start:file=>Promise.resolve(hook.upload(file)),resolve:(name,value)=>plans.get(name).resolve(value),reject:(name,message)=>plans.get(name).reject(new Error(message)),
  snapshot,stored,prepare,button,fireChoice,skin,requests,messages,settle,controls,drawer};
}

async function run(config){const source=path.resolve(config.source),out=path.resolve(config.out),before=identity(source);
 assert.deepEqual(before,{commit:config['expect-commit'],tree:config['expect-tree'],clean:true});assert(!fs.existsSync(out));
 const file=path.join(source,'local-engine/web-dashboard/galaxy-v16.js');const extracted=instrument(file);
 const report={scope:'Exact frozen production Skin Studio module and actual registered handler functions in a Node VM. Only read/decode compression boundary is controlled; DOM/storage/timers are test environment stand-ins. No browser, natural event ordering, actual decoder or real storage quota claim.',sourceBefore:before,
 sourceSha256:extracted.sourceSha256,moduleSha256:extracted.actualModuleSha256,replacedFunctionSha256:extracted.replacedFunctionSha256,staticCallPoints:extracted.staticCallPoints,checks:{},scenarios:{},passed:false};
 const check=(k,v)=>{assert(!(k in report.checks),k);report.checks[k]=Boolean(v);console.log(`${v?'PASS':'FAIL'} ${k}`);};
 const scene=(name,h,details)=>{report.scenarios[name]={...details,actualCompressionRequests:plain(h.requests),actualToastTrace:plain(h.messages)};};
 const h=()=>makeHarness(extracted.patched);
 const imageIs=(s,image,opacity)=>s.state.background.type==='image'&&s.state.background.value===image&&(opacity===undefined||s.state.background.opacity===opacity)&&s.wallImage.includes(image);
 const exactEffects=(a,b)=>same(a.state,b.state)&&same(a.previous,b.previous)&&a.wallImage===b.wallImage;
 const noLaterToast=(a,b)=>same(a.toast,b.toast)&&a.toastCount===b.toastCount;
 const timeout=async(p)=>{let id;try{return await Promise.race([p,new Promise((_,reject)=>{id=setTimeout(()=>reject(new Error('Controlled promises did not finish')),1500);})]);}finally{clearTimeout(id);}};
 try {
  // Two file selections in real product order, completion order controlled.
  {const x=h(),initial=x.prepare(.42),a=x.start(x.plan('A')),b=x.start(x.plan('B'));
   x.resolve('B',IMAGE_B);await x.settle();const mid=x.snapshot();x.resolve('A',IMAGE_A);await timeout(Promise.all([a,b]));await x.settle();const final=x.snapshot(),durable=x.stored();
   check('reverse_success_latest_selected_image_owns_final_state_and_durable_state',imageIs(final,IMAGE_B,.42)&&same(durable,final.state));
   check('reverse_success_undo_snapshot_never_points_to_superseded_image',same(final.previous,initial.state));
   check('reverse_success_stale_completion_does_not_publish_second_success',x.messages.filter(m=>m.text==='本地背景已应用'&&m.tone==='ok').length===1);
   scene('reverse_success',x,{initial,afterNewerBoundary:mid,afterBoth:final,durable});}
  {const x=h(),initial=x.prepare(.42),a=x.start(x.plan('A')),b=x.start(x.plan('B'));
   x.reject('B','newer selected file unreadable');await x.settle();const mid=x.snapshot();x.resolve('A',IMAGE_A);await timeout(Promise.all([a,b]));await x.settle();const final=x.snapshot(),durable=x.stored();
   check('newer_failure_preserves_last_applied_image_not_older_pending_success',exactEffects(final,initial)&&same(durable,initial.state));
   check('newer_failure_receipt_remains_the_latest_intent',final.toast?.tone==='error'&&final.toast?.text.includes('newer selected file unreadable')&&x.messages.filter(m=>m.text==='本地背景已应用').length===0);
   scene('newer_failure_old_success',x,{initial,afterNewerBoundary:mid,afterBoth:final,durable});}
  {const x=h(),initial=x.prepare(.42),a=x.start(x.plan('A')),b=x.start(x.plan('B'));
   x.resolve('B',IMAGE_B);await x.settle();const mid=x.snapshot();x.reject('A','older selected file unreadable');await timeout(Promise.all([a,b]));await x.settle();const final=x.snapshot(),durable=x.stored();
   check('older_failure_does_not_corrupt_newer_successful_state',imageIs(final,IMAGE_B,.42)&&same(final.previous,initial.state)&&same(durable,final.state));
   check('older_failure_never_overwrites_latest_success_feedback',final.toast?.tone==='ok'&&final.toast?.text==='本地背景已应用'&&!x.messages.some(m=>m.text.includes('older selected file unreadable')));
   scene('newer_success_old_failure',x,{initial,afterNewerBoundary:mid,afterBoth:final,durable});}
  // Real ordinary successful order remains legal; Undo still restores A.
  {const x=h(),initial=x.prepare(.42),a=x.start(x.plan('A'));x.resolve('A',IMAGE_A);await timeout(a);const first=x.snapshot();
   const b=x.start(x.plan('B'));x.resolve('B',IMAGE_B);await timeout(b);const second=x.snapshot();const durable=x.stored();
   check('normal_two_completed_uploads_each_apply_and_snapshot',imageIs(first,IMAGE_A,.42)&&same(first.previous,initial.state)&&imageIs(second,IMAGE_B,.42)&&same(second.previous,first.state)&&same(durable,second.state));
   x.button('skinUndoButton');const undone=x.snapshot(),saved=x.stored();check('normal_real_undo_handler_restores_first_completed_image',imageIs(undone,IMAGE_A,.42)&&same(undone.state,first.state)&&same(saved,first.state));
   scene('normal_completed_uploads',x,{initial,first,second,undone,saved});}
  // Invalid newest file must be a superseding intent even before compression.
  for(const invalid of [{name:'invalid-type',type:'application/octet-stream',size:12},{name:'invalid-too-large',type:'image/png',size:18*1024*1024+1}]){
   const x=h(),initial=x.prepare(.42),a=x.start(x.plan('A'));const rejected=x.start(invalid);await timeout(rejected);const rejectedState=x.snapshot();x.resolve('A',IMAGE_A);await timeout(a);const final=x.snapshot();
   check(`${invalid.name}_does_not_start_compression_and_preserves_original`,x.requests.length===1&&x.requests[0].name==='A'&&exactEffects(final,initial)&&same(x.stored(),initial.state));
   check(`${invalid.name}_error_not_replaced_by_old_upload`,rejectedState.toast?.tone==='error'&&noLaterToast(rejectedState,final));
   scene(invalid.name,x,{initial,afterRejectedSelection:rejectedState,afterOldCompletion:final});}
  // Superseding actual production callbacks. These are handler-function
  // invocations with a minimal event surface, not actual browser clicks.
  for(const name of ['builtin','remove','undo','reset','preset','url']){
   const x=h(),initial=x.prepare(.42),a=x.start(x.plan('A'));
   if(name==='builtin')x.fireChoice('background','ember');
   else if(name==='preset')x.fireChoice('preset','studio-graphite');
   else if(name==='url'){x.controls.get('skinWallpaperUrl').value='https://fixture.invalid/authored-wallpaper.png';x.button('skinApplyUrl');}
   else x.button({remove:'skinRemoveWallpaper',undo:'skinUndoButton',reset:'skinResetAll'}[name]);
   const selected=x.snapshot(),selectedSaved=x.stored();
   // Confirm the actual callback changed the current state as intended before
   // judging the delayed old upload. CSS URL is a string in a stub; no fetch.
   const expected=name==='builtin'?selected.state.background.type==='gradient'&&selected.state.background.value===x.skin.backgrounds.find(y=>y.id==='ember').value:
    name==='remove'?selected.state.background.type==='none':name==='undo'?same(selected.state,initial.previous):name==='reset'?selected.state.id==='workbench-light'&&selected.state.background.type==='none':name==='preset'?selected.state.id==='studio-graphite':selected.state.background.type==='url'&&selected.state.background.value==='https://fixture.invalid/authored-wallpaper.png';
   check(`${name}_real_registered_handler_precondition`,expected&&same(selectedSaved,selected.state));
   x.resolve('A',IMAGE_A);await timeout(a);const final=x.snapshot(),durable=x.stored();
   check(`${name}_supersedes_old_pending_upload_and_undo_save`,exactEffects(final,selected)&&same(durable,selected.state));
   check(`${name}_late_completion_does_not_emit_false_success`,noLaterToast(selected,final));
   scene(name,x,{initial,afterExplicitChoice:selected,afterOldCompletion:final,durable});}
  // Current established foreground behavior: active 0 remains 0; none/0
  // first image takes the existing .18. A single failed decode preserves
  // both actual prior state and previous undo snapshot.
  {const x=h(),initial=x.prepare(0),a=x.start(x.plan('A'));x.resolve('A',IMAGE_A);await timeout(a);const applied=x.snapshot();check('existing_active_zero_stays_zero_and_keeps_correct_undo',imageIs(applied,IMAGE_A,0)&&same(applied.previous,initial.state));
   const b=x.start(x.plan('B'));x.reject('B','single bad image');await timeout(b);const failed=x.snapshot();check('single_failure_preserves_current_and_undo_snapshot',exactEffects(failed,applied)&&failed.toast?.tone==='error');scene('active_zero_control',x,{initial,applied,failed});}
  {const x=h();x.button('skinResetAll');const initial=x.snapshot();assert.equal(initial.state.background.type,'none');assert.equal(initial.state.background.opacity,0);const a=x.start(x.plan('A'));x.resolve('A',IMAGE_A);await timeout(a);const final=x.snapshot();check('first_image_from_none_zero_uses_existing_visible_default',imageIs(final,IMAGE_A,.18)&&same(final.previous,initial.state));scene('first_image_control',x,{initial,final});}
  // Additional controls: only distinct, explicit skin/background intent
  // supersedes a pending upload. Closing live preview and editing individual
  // visual parameters must not cancel or roll back the user's pending file.
  {const x=h(),initial=x.prepare(.42);x.skin.open();assert(x.drawer.classList.contains('is-open'));const a=x.start(x.plan('A'));
   x.drawer.fire('click',{target:{closest:s=>s==='[data-skin-close]'?{}:null}});check('close_live_drawer_actual_handler_closes_only',!x.drawer.classList.contains('is-open')&&same(x.snapshot().state,initial.state));
   x.resolve('A',IMAGE_A);await timeout(a);const final=x.snapshot();check('close_live_drawer_does_not_cancel_confirmed_pending_local_file',imageIs(final,IMAGE_A,.42)&&same(final.previous,initial.state)&&same(x.stored(),final.state));scene('close_does_not_cancel',x,{initial,final});}
  {const x=h(),initial=x.prepare(.42),a=x.start(x.plan('A'));x.fireChoice('density','compact');const afterDensity=x.snapshot();
   const font=x.controls.get('skinFontFamily');font.value='mono';font.fire('change');const afterFont=x.snapshot();
   const strength=x.controls.get('skinWallpaperOpacity');strength.value='25';strength.fire('input');strength.fire('change');const afterStrength=x.snapshot();
   const position=x.controls.get('skinWallpaperPosition');position.value='right';position.fire('change');const edited=x.snapshot();
   check('unrelated_real_handlers_change_only_intended_parameters',afterDensity.state.density==='compact'&&afterFont.state.fontFamily==='mono'&&afterStrength.state.background.opacity===.25&&edited.state.background.position==='right'&&edited.state.background.value===initial.state.background.value);
   x.resolve('A',IMAGE_A);await timeout(a);const final=x.snapshot();check('ordinary_visual_parameter_edits_do_not_cancel_pending_upload_or_lose_values',imageIs(final,IMAGE_A,.25)&&final.state.density==='compact'&&final.state.fontFamily==='mono'&&final.state.background.position==='right'&&same(final.previous,edited.state)&&same(x.stored(),final.state));scene('ordinary_edit_does_not_cancel',x,{initial,afterDensity,afterFont,afterStrength,edited,final});}
  // Accepted import/apply and explicit reset are full skin replacement
  // boundaries; rejected import/URL must not be treated as accepted choices.
  for(const name of ['accepted-import','public-apply','public-reset']){
   const x=h(),initial=x.prepare(.42),a=x.start(x.plan('A'));
   if(name==='accepted-import'){const p=plain(x.skin.presets.find(y=>y.id==='moss-studio'));p.schema='galaxy-skin';p.customName='Owned import fixture';x.skin.importPayload(p,'owned fixture');}
   else if(name==='public-apply')x.skin.apply(plain(x.skin.presets.find(y=>y.id==='studio-graphite')));
   else x.skin.reset();
   const accepted=x.snapshot(),expected=name==='accepted-import'?accepted.state.id==='custom'&&accepted.state.customName==='Owned import fixture':name==='public-apply'?accepted.state.id==='studio-graphite':accepted.state.id==='workbench-light';
   check(`${name}_actual_accepted_whole_skin_precondition`,expected&&same(x.stored(),accepted.state));
   x.resolve('A',IMAGE_A);await timeout(a);const final=x.snapshot();check(`${name}_older_pending_path_cannot_replace_accepted_skin`,exactEffects(final,accepted)&&noLaterToast(accepted,final)&&same(x.stored(),accepted.state));scene(name,x,{initial,accepted,final});}
  {const x=h(),initial=x.prepare(.42),a=x.start(x.plan('A'));let refused=false;
   try{x.skin.importPayload({schema:'not-galaxy-skin'},'invalid owned fixture');}catch(e){refused=String(e.message).includes('不支持的皮肤格式');}
   check('rejected_import_is_not_an_accepted_replacement',refused&&same(x.snapshot().state,initial.state)&&same(x.snapshot().previous,initial.previous));
   x.resolve('A',IMAGE_A);await timeout(a);const final=x.snapshot();check('rejected_import_does_not_cancel_existing_confirmed_local_file',imageIs(final,IMAGE_A,.42)&&same(final.previous,initial.state));scene('invalid_import',x,{initial,final});}
  {const x=h(),initial=x.prepare(.42),a=x.start(x.plan('A'));x.controls.get('skinWallpaperUrl').value='not-a-valid-https-url';x.button('skinApplyUrl');const rejected=x.snapshot();
   check('rejected_url_is_not_an_accepted_replacement',rejected.toast?.tone==='error'&&same(rejected.state,initial.state)&&same(rejected.previous,initial.previous));
   x.resolve('A',IMAGE_A);await timeout(a);const final=x.snapshot();check('rejected_url_does_not_cancel_existing_confirmed_local_file',imageIs(final,IMAGE_A,.42)&&same(final.previous,initial.state));scene('invalid_url',x,{initial,rejected,final});}
  {const x=h(),initial=x.snapshot();assert.equal(initial.previous,null);const a=x.start(x.plan('A'));x.button('skinUndoButton');const undone=x.snapshot();
   x.resolve('A',IMAGE_A);await timeout(a);const final=x.snapshot();check('undo_without_previous_snapshot_still_supersedes_pending_upload',undone.toast?.text==='暂无可撤销的皮肤调整'&&exactEffects(final,undone)&&noLaterToast(undone,final));scene('undo_without_previous',x,{initial,undone,final});}
  {const x=h();x.button('skinResetAll');const initial=x.snapshot(),a=x.start(x.plan('A'));x.fireChoice('background','none');const accepted=x.snapshot();
   x.resolve('A',IMAGE_A);await timeout(a);const final=x.snapshot();check('explicit_same_none_choice_still_supersedes_pending_upload',accepted.state.background.type==='none'&&exactEffects(final,accepted)&&noLaterToast(accepted,final)&&same(x.stored(),accepted.state));scene('same_none_choice',x,{initial,accepted,final});}
  {const x=h(),initial=x.prepare(.42),a=x.start(x.plan('A'));x.button('skinRemoveWallpaper');const accepted=x.snapshot();x.reject('A','late error after remove');await timeout(a);const final=x.snapshot();
   check('explicit_remove_suppresses_stale_decode_error_not_only_success',accepted.state.background.type==='none'&&exactEffects(final,accepted)&&noLaterToast(accepted,final)&&same(x.stored(),accepted.state));scene('remove_then_late_error',x,{initial,accepted,final});}
  report.sourceAfter=identity(source);check('source_exact_unchanged',same(report.sourceBefore,report.sourceAfter));report.passed=Object.values(report.checks).every(Boolean);
 }catch(err){report.exception=String(err.stack||err);console.error(err);}
 finally{report.total=Object.keys(report.checks).length;report.passCount=Object.values(report.checks).filter(Boolean).length;report.failed=Object.entries(report.checks).filter(([,v])=>!v).map(([k])=>k);fs.writeFileSync(out,JSON.stringify(report,null,2));console.log(JSON.stringify({passed:report.passed,passCount:report.passCount,total:report.total,failed:report.failed,exception:report.exception||null}));}
 return report.passed?0:1;
}
run(args(process.argv.slice(2))).then(code=>process.exitCode=code).catch(e=>{console.error(e);process.exitCode=2;});
