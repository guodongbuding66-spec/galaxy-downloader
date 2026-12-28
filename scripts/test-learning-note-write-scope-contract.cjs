'use strict'
// Isolated state-machine contract only: no browser, network or real media.
// The real product functions run in a VM with deferred owned fixture responses.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict')
const source=fs.readFileSync(process.argv[2],'utf8')
const end='})()\n';assert(source.endsWith(end))
const testSource=source.slice(0,-end.length)+`\n  Object.assign(globalThis, { qa: { state, currentNoteScope, sameNoteScope, adoptSelectedCourse, refreshCurrent, renderNotes, syncControls, saveNote, deleteNote, activeSeconds } })\n`+end
const ca='a'.repeat(32),cb='b'.repeat(32),ia='c'.repeat(32),ib='d'.repeat(32),na='e'.repeat(32),nb='f'.repeat(32),nc='1'.repeat(32)
const aNote={id:na,body:'A original',timestampSeconds:2.5},bNote={id:nb,body:'B original',timestampSeconds:4.25}
class NodeStub {
 constructor(){this.dataset={};this.children=[];this.disabled=false;this.value='';this._text=''}
 set textContent(v){this._text=String(v);this.children=[]} get textContent(){return this._text}
 appendChild(n){this.children.push(n);return n} append(...ns){this.children.push(...ns)}
 setAttribute(){} focus(){} addEventListener(){}
 querySelectorAll(q){const key=q.includes('delete')?'learningNoteDelete':'learningNoteSeek';const walk=n=>[...(n.dataset[key]!==undefined?[n]:[]),...n.children.flatMap(walk)];return walk(this)}
}
const ids=new Map(['learningCourseDetail','learningNotesPanel','learningNotesStatus','learningNotesList','learningNotesCount','learningNoteBody','learningNoteSave','learningNoteTimestamp'].map(k=>[k,new NodeStub()]))
let selected=ca;const requests=[];const document={getElementById:id=>ids.get(id)||null,querySelector:q=>q==='[data-learning-course].is-selected'?{dataset:{learningCourse:selected}}:null,createElement:()=>new NodeStub(),addEventListener(){}}
const context=vm.createContext({document,window:{addEventListener(){},clearTimeout(){},setTimeout(){}},sessionStorage:{getItem:()=>''},HTMLMediaElement:class {},Element:NodeStub,fetch:(path,opts)=>new Promise((resolve,reject)=>requests.push({path,opts,resolve,reject}))})
vm.runInContext(testSource,context)
const q=context.qa,$=id=>ids.get(id),draft=$('learningNoteBody'),save=$('learningNoteSave'),status=$('learningNotesStatus'),list=$('learningNotesList')
const tick=()=>new Promise(resolve=>setImmediate(resolve))
function pop(path,method='GET'){assert(requests.length);const r=requests.shift();assert.equal(r.path,path);assert.equal(r.opts.method||'GET',method);return r}
function send(r,payload){r.resolve({status:200,ok:true,json:async()=>payload})}
async function resume(course,item,seconds,notes){const pending=q.refreshCurrent();send(pop(`/v1/learning/courses/${course}/resume`),{resume:{state:'resume',item:{id:item},progressSeconds:seconds}});await tick();assert.equal(q.currentNoteScope(),null);assert(save.disabled);send(pop(`/v1/learning/items/${item}/notes?limit=1000`),{itemId:item,notes});await pending;assert.equal(q.currentNoteScope().itemId,item);assert.equal(q.activeSeconds(),seconds);assert(!save.disabled)}
const checks=[];function ck(name,b){assert(b,name);checks.push(name);console.log('PASS',name)}
;(async()=>{
 await resume(ca,ia,6.5,[aNote]);const original=q.currentNoteScope();ck('A loaded and old controls active',!draft.disabled&&!save.disabled&&list.querySelectorAll('[data-learning-note-delete]')[0].dataset.learningNoteItemId===ia)
 selected=cb;draft.value='keep pending B draft';await q.saveNote();await q.deleteNote(na,ia);ck('pre-adoption scope mismatch blocks both mutation endpoints and preserves draft',requests.length===0&&draft.value==='keep pending B draft'&&status.dataset.tone==='error'&&save.disabled)
 q.adoptSelectedCourse(cb);ck('course adoption immediately clears stale item/list and invalidates generation without deleting draft',q.state.itemId===''&&q.state.notesItemId===''&&q.state.notes.length===0&&list.querySelectorAll('[data-learning-note-delete]').length===0&&save.disabled&&draft.disabled&&!q.sameNoteScope(original)&&draft.value==='keep pending B draft')
 await resume(cb,ib,13.25,[bNote]);ck('valid B scope restores controls with actual item identity and exact numeric resume',q.currentNoteScope().courseId===cb&&list.querySelectorAll('[data-learning-note-delete]')[0].dataset.learningNoteItemId===ib&&!save.disabled&&q.activeSeconds()===13.25)
 await q.deleteNote(na,ia);await q.deleteNote(na,ib);ck('mismatched delete owner or nonmember note never dispatches',requests.length===0&&status.dataset.tone==='error')
 draft.value='new B note';let task=q.saveNote();let r=pop(`/v1/learning/items/${ib}/notes`,'POST');ck('healthy B save sends exact current item/time/body',JSON.stringify(JSON.parse(r.opts.body))===JSON.stringify({timestampSeconds:13.25,body:'new B note'}));send(r,{note:{id:nc,timestampSeconds:13.25,body:'new B note'}});await tick();send(pop(`/v1/learning/items/${ib}/notes?limit=1000`),{itemId:ib,notes:[bNote,{id:nc,timestampSeconds:13.25,body:'new B note'}]});await task;ck('healthy B save accepted and controls restored',draft.value===''&&!save.disabled&&q.state.notes.length===2&&status.dataset.tone==='success')
 let deletion=q.deleteNote(nc,ib);send(pop(`/v1/learning/notes/${nc}/delete`,'POST'),{noteId:nc,deleted:true});await tick();send(pop(`/v1/learning/items/${ib}/notes?limit=1000`),{itemId:ib,notes:[bNote]});await deletion;ck('healthy same-owner B deletion accepted',q.state.notes.length===1&&q.state.notes[0].id===nb&&!save.disabled&&status.dataset.tone==='success')
 draft.value='old accepted B note';let oldTask=q.saveNote();const oldRequest=pop(`/v1/learning/items/${ib}/notes`,'POST');const old=q.currentNoteScope();selected=ca;q.adoptSelectedCourse(ca);await resume(ca,ia,6.5,[aNote]);selected=cb;q.adoptSelectedCourse(cb);await resume(cb,ib,13.25,[bNote]);ck('B to A to B same public IDs do not revalidate old generation',!q.sameNoteScope(old));draft.value='new B draft';const currentTask=q.saveNote();const currentRequest=pop(`/v1/learning/items/${ib}/notes`,'POST');send(oldRequest,{note:{id:nc,timestampSeconds:13.25,body:'old accepted B note'}});await oldTask;ck('late accepted old receipt cannot clear new draft, list, loading or status',draft.value==='new B draft'&&q.state.loading&&save.disabled&&status.textContent==='正在保存时间点笔记…'&&requests.length===0);send(currentRequest,{note:{id:nc,timestampSeconds:13.25,body:'new B draft'}});await tick();send(pop(`/v1/learning/items/${ib}/notes?limit=1000`),{itemId:ib,notes:[bNote,{id:nc,timestampSeconds:13.25,body:'new B draft'}]});await currentTask;ck('new generation healthy receipt independently succeeds',!save.disabled&&draft.value===''&&q.state.notes.length===2)
 selected=ca;q.adoptSelectedCourse(ca);const failure=q.refreshCurrent();send(pop(`/v1/learning/courses/${ca}/resume`),{resume:{state:'resume',item:{id:ia},progressSeconds:6.5}});await tick();send(pop(`/v1/learning/items/${ia}/notes?limit=1000`),{itemId:ib,notes:[bNote]});await failure;ck('wrong item list response leaves no mutation authority and visible error',q.currentNoteScope()===null&&q.state.itemId===''&&save.disabled&&status.dataset.tone==='error');ck('no extra deferred network calls',requests.length===0)
 console.log(JSON.stringify({passed:checks.length,checks,scope:'isolated VM contract only'}))
})().catch(e=>{console.error(e);process.exitCode=1})
