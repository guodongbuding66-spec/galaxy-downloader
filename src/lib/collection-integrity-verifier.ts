/// <reference types="vite/client" />
import type { CollectionLabels } from './collection-labels'
import type { Locale } from './i18n/config'
import {createArchiveSha256} from './collection-sha256'
import SHA_SOURCE from './collection-sha256.js?raw'

// The static JS module is embedded verbatim as a classic script (remove only
// its module export keyword). Locale text and manifest data remain in the DOM
// or user-selected files; no interpolation into executable source.
const CHECK_SCRIPT = String.raw`(function () {
  'use strict';
  const tool=document.getElementById('integrity-tool');
  const input=document.getElementById('integrity-folder');
  const verify=document.getElementById('integrity-start');
  const selection=document.getElementById('integrity-selection');
  const stop=document.getElementById('integrity-stop');
  const status=document.getElementById('integrity-status');
  const details=document.getElementById('integrity-results');
  const log=document.getElementById('integrity-log');
  const types=['Match','Missing','Size','Hash','ReadError','Unlisted'];
  const copy=key=>document.getElementById('copy-'+key).textContent;
  let cancelled=false, running=false, counts={}, selectedFiles=[];
  function clear() {
    counts={};
    types.forEach(key=>{counts[key]=0;document.getElementById('count-'+key).textContent='0';});
    log.replaceChildren();
    details.open=false;
  }
  function result(path,type) {
    document.getElementById('count-'+type).textContent=String(++counts[type]);
    const item=document.createElement('li');
    item.textContent=path+' · '+copy(type);
    log.appendChild(item);
  }
  function safePath(path) {
    return typeof path==='string' && path.length>0 && path.length<=180 &&
      /^[A-Za-z0-9._/-]+$/.test(path) && path.split('/').every(part=>part && part!=='.' && part!=='..');
  }
  function validManifest(m) {
    if(!m || m.schema!=='galaxy-archive-integrity-v1' || m.algorithm!=='SHA-256' || m.scope!=='listed-files-only' || m.zipContainerExcluded!==true ||
      !Array.isArray(m.excluded) || m.excluded.length!==2 || !m.excluded.includes('integrity.json') || !m.excluded.includes('SHA256SUMS') ||
      !Array.isArray(m.files) || m.files.length<1 || m.files.length>2048)return false;
    const paths=new Set();
    return m.files.every(f=>{
      if(!f || !safePath(f.path) || m.excluded.includes(f.path) || paths.has(f.path) ||
        !Number.isSafeInteger(f.bytes) || f.bytes<0 || typeof f.sha256!=='string' || !/^[a-f0-9]{64}$/.test(f.sha256))return false;
      paths.add(f.path);return true;
    });
  }
  async function fileDigest(file) {
    const sha=createArchiveSha256();
    const size=1024*1024;
    for(let p=0;p<file.size;p+=size) {
      if(cancelled)return null;
      const end=Math.min(file.size,p+size);
      const part=new Uint8Array(await file.slice(p,end).arrayBuffer());
      if(cancelled)return null;
      if(part.length!==end-p)throw new Error('File length changed');
      sha.update(part);
      // Yield even if the browser resolves local reads immediately.
      if(p && p%(4*size)===0)await new Promise(resolve=>setTimeout(resolve,0));
    }
    return Array.from(sha.digest(),b=>b.toString(16).padStart(2,'0')).join('');
  }
  input.addEventListener('change',()=>{
    if(running)return;
    clear();
    const count=input.files.length;
    // File references are snapshots. Clearing the native picker allows the
    // same directory to be selected again after files are changed on disk.
    selectedFiles=count<=4096?Array.from(input.files):[];
    input.value='';
    verify.disabled=!selectedFiles.length;
    selection.textContent=selectedFiles.length?(selectedFiles[0].webkitRelativePath.split('/')[0]+' · '+selectedFiles.length):'';
    status.textContent=count>4096?copy('Invalid'):selectedFiles.length?copy('Ready'):'';
  });
  stop.addEventListener('click',()=>{cancelled=true;stop.disabled=true;});
  verify.addEventListener('click',async()=>{
    if(running || !selectedFiles.length)return;
    running=true;cancelled=false;clear();input.disabled=true;verify.disabled=true;
    stop.disabled=false;stop.hidden=false;status.textContent=copy('Checking');
    try {
      const selected=new Map();
      let root=null;
      for(const file of selectedFiles) {
        const relative=file.webkitRelativePath || '';
        const slash=relative.indexOf('/');
        if(slash<1){status.textContent=copy('Invalid');return;}
        const folder=relative.slice(0,slash),path=relative.slice(slash+1);
        if(root===null)root=folder;
        if(folder!==root || !path || selected.has(path)){status.textContent=copy('Invalid');return;}
        selected.set(path,file);
      }
      const manifest=selected.get('integrity.json');
      if(!manifest){status.textContent=copy('NoManifest');return;}
      if(manifest.size>1024*1024){status.textContent=copy('Invalid');return;}
      let m;
      try{m=JSON.parse(await manifest.text());}catch{status.textContent=copy('Invalid');return;}
      if(cancelled){status.textContent=copy('Stopped');return;}
      if(!validManifest(m)){status.textContent=copy('Invalid');return;}
      const expected=new Set(m.files.map(f=>f.path));
      for(const path of selected.keys())if(!expected.has(path)&&!m.excluded.includes(path))result(path,'Unlisted');
      let done=0;
      status.textContent=copy('Checking')+' 0 / '+m.files.length;
      for(const entry of m.files) {
        if(cancelled)break;
        const file=selected.get(entry.path);
        if(!file)result(entry.path,'Missing');
        else if(file.size!==entry.bytes)result(entry.path,'Size');
        else {
          let digest;
          try{digest=await fileDigest(file);}catch{if(cancelled)break;result(entry.path,'ReadError');}
          if(cancelled || digest===null)break;
          if(digest!==undefined)result(entry.path,digest===entry.sha256?'Match':'Hash');
        }
        status.textContent=copy('Checking')+' '+(++done)+' / '+m.files.length;
      }
      status.textContent=(cancelled?copy('Stopped'):counts.Match===m.files.length?copy('AllMatch'):copy('Discrepancies'))+' '+done+' / '+m.files.length;
      details.open=counts.Match!==m.files.length || counts.Unlisted>0;
    } catch {
      status.textContent=copy('Invalid');
    } finally {
      running=false;input.disabled=false;verify.disabled=!selectedFiles.length;stop.hidden=true;
    }
  });
  if('webkitdirectory' in input)tool.hidden=false;
}());`

export const INTEGRITY_VERIFIER_SCRIPT = SHA_SOURCE.replace(/^export function createArchiveSha256/m,'function createArchiveSha256')+'\n'+CHECK_SCRIPT
const escape=(value:string)=>value.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]!))

export function buildIntegrityVerifier(locale:Locale,copy:CollectionLabels):string {
  const sha=createArchiveSha256()
  sha.update(new TextEncoder().encode(INTEGRITY_VERIFIER_SCRIPT))
  const digest=btoa(String.fromCharCode(...sha.digest()))
  const csp="default-src 'none'; script-src 'sha256-"+digest+"'; style-src 'unsafe-inline'; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'"
  const types=['Match','Missing','Size','Hash','ReadError','Unlisted'] as const
  const states=['Ready','Checking','NoManifest','Invalid','Stopped','AllMatch','Discrepancies'] as const
  const labels=types.map(type=>'<dt>'+escape(copy[`integrity${type}` as const])+'</dt><dd id="count-'+type+'">0</dd>').join('')
  const strings=[...types,...states].map(type=>'<span id="copy-'+type+'">'+escape(copy[`integrity${type}` as const])+'</span>').join('')
  return '<!doctype html><html lang="'+escape(locale)+'"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'+
    '<meta http-equiv="Content-Security-Policy" content="'+escape(csp)+'"><title>'+escape(copy.integrityTitle)+'</title>'+
    '<style>html{font:16px/1.6 ui-sans-serif,-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans","PingFang SC","Microsoft YaHei",Arial,sans-serif;color-scheme:light dark}body{max-width:55rem;margin:auto;padding:1rem;overflow-wrap:anywhere}a{color:LinkText}section{border:1px solid GrayText;border-radius:.5rem;padding:1rem}label,input{display:block;width:100%;box-sizing:border-box;min-width:0}input,button{font:inherit;min-height:44px;margin:.5rem 0}button{padding:.3rem .75rem}button:focus-visible,input:focus-visible,summary:focus-visible,a:focus-visible{outline:2px solid Highlight;outline-offset:2px}dl{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.4rem 1rem}dd{margin:0;font-weight:600}summary{cursor:pointer}code{font-family:ui-monospace,SFMono-Regular,Menlo,Monaco,Consolas,"Liberation Mono","Courier New",monospace;white-space:pre-wrap;overflow-wrap:anywhere}[hidden]{display:none!important}</style></head><body>'+
    '<h1>'+escape(copy.integrityTitle)+'</h1><p>'+escape(copy.integrityScope)+'</p><p><a href="index.html">'+escape(copy.offlineTitle)+'</a> · <a href="integrity.json">integrity.json</a> · <a href="SHA256SUMS">SHA256SUMS</a></p>'+
    '<section id="integrity-tool" hidden><label for="integrity-folder">'+escape(copy.integrityFolder)+'</label><input id="integrity-folder" type="file" webkitdirectory multiple><p id="integrity-selection"></p>'+
    '<button id="integrity-start" type="button" disabled>'+escape(copy.integrityVerify)+'</button> <button id="integrity-stop" type="button" hidden>'+escape(copy.integrityStop)+'</button>'+
    '<p id="integrity-status" role="status" aria-live="polite" aria-atomic="true"></p><dl>'+labels+'</dl>'+
    '<details id="integrity-results"><summary>'+escape(copy.integrityDetails)+'</summary><ol id="integrity-log"></ol></details></section>'+
    '<p>'+escape(copy.integrityCli)+'</p><code>sha256sum -c SHA256SUMS\nshasum -a 256 -c SHA256SUMS</code><div hidden>'+strings+'</div><script>'+INTEGRITY_VERIFIER_SCRIPT+'</script></body></html>'
}
