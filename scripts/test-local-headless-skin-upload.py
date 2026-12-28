"""R131 real Skin Studio local image upload, under unchanged dashboard CSP.

Only self-generated 64x48 RGB PNG and deliberately invalid PNG bytes are used.
Actual visible upload zone opens the real file input; Playwright supplies the
owned file, without replacing the handler, file API, Image, canvas or CSP.
A previously selected nonzero built-in isolates upload decoding from default
opacity. A separate fresh-none case tests that preview visibility explicitly.
The R130 test's strict prefetch/route/CDP isolation is reused unchanged. No
provider, real external helper, user file, network bypass or external media.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
from urllib.parse import urlsplit
import zlib

# Four simple self-authored broad color blocks; samples are deliberately far
# from JPEG block boundaries. No Pillow, downloaded asset or generated music.
WIDTH, HEIGHT = 64, 48
POINTS = [(12, 12, [216, 34, 45]), (50, 12, [32, 176, 71]),
          (12, 36, [48, 67, 220]), (50, 36, [239, 205, 35])]
REPLACEMENT_POINTS = [(12, 12, [38, 182, 203]), (50, 12, [216, 72, 180]),
                      (12, 36, [239, 118, 28]), (50, 36, [93, 48, 173])]


def owned_png(points=POINTS) -> bytes:
    def chunk(kind, payload):
        return struct.pack('>I',len(payload))+kind+payload+struct.pack('>I',zlib.crc32(kind+payload)&0xffffffff)
    rows = bytearray()
    for y in range(HEIGHT):
        rows.append(0)
        for x in range(WIDTH):
            rows.extend(points[(2 if y>=HEIGHT//2 else 0)+(1 if x>=WIDTH//2 else 0)][2])
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',WIDTH,HEIGHT,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(rows))+chunk(b'IEND',b'')


def large_owned_png():
    # Optional race observation only: a usual, legal-size compressed PNG
    # with a much larger genuine decode than the 64x48 replacement. No
    # artificial event delay, FileReader mock, decoder hook or product fake.
    width,height=4096,3072
    def chunk(kind,payload):
        return struct.pack('>I',len(payload))+kind+payload+struct.pack('>I',zlib.crc32(kind+payload)&0xffffffff)
    top=b'\0'+bytes(POINTS[0][2])*(width//2)+bytes(POINTS[1][2])*(width//2)
    bottom=b'\0'+bytes(POINTS[2][2])*(width//2)+bytes(POINTS[3][2])*(width//2)
    comp=zlib.compressobj();parts=[]
    for y in range(height):parts.append(comp.compress(top if y<height//2 else bottom))
    parts.append(comp.flush())
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,2,0,0,0))+chunk(b'IDAT',b''.join(parts))+chunk(b'IEND',b'')


def load_frozen_support(source):
    p=source/'scripts/test-local-headless-skin-preview-csp.py'
    assert p.is_file(), 'R130 actual browser isolation helper must be included in exact source'
    spec=importlib.util.spec_from_file_location('r130_skin_preview_support',p)
    support=importlib.util.module_from_spec(spec);spec.loader.exec_module(support)
    return support


# Pure observation only. Each actual input change has its own generation. The
# toast observer watches genuine DOM writes; it never opens a drawer, mutates
# style, invokes a product handler, fakes an upload or changes focus.
OBSERVERS = r"""(() => {
  const events={generation:0,changes:[],toasts:[],policy:[]};
  const read=()=>JSON.parse(JSON.stringify(events));
  Object.defineProperty(window,'__r131UploadReadback',{value:read,configurable:false,writable:false});
  document.addEventListener('change',e=>{
    const n=e.target;if(n?.id!=='skinWallpaperFile')return;
    events.generation++;
    const f=n.files?.[0];events.changes.push({generation:events.generation,time:performance.now(),name:f?.name||'',type:f?.type||'',size:f?.size||0,isTrusted:e.isTrusted});
  },true);
  document.addEventListener('securitypolicyviolation',e=>{
    events.policy.push({generation:events.generation,effectiveDirective:e.effectiveDirective,violatedDirective:e.violatedDirective,blockedURI:e.blockedURI,sourceFile:e.sourceFile,lineNumber:e.lineNumber,disposition:e.disposition});
  });
  const collect=()=>{const n=document.getElementById('skinToast');if(!n)return;
    const b=window.GalaxySkin?.getState()?.background,v=b?.value||'';
    events.toasts.push({generation:events.generation,time:performance.now(),text:n.textContent,tone:n.dataset.tone||'',visible:n.classList.contains('is-visible'),backgroundType:b?.type||'',valueLength:v.length,valueTail:v.slice(-64)});};
  const install=()=>new MutationObserver(records=>{
    if(records.some(r=>r.target?.id==='skinToast'||r.target?.parentElement?.id==='skinToast'||[...r.addedNodes].some(n=>n?.id==='skinToast')))collect();
  }).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['class','data-tone']});
  if(document.body)install();else document.addEventListener('DOMContentLoaded',install,{once:true});
})();"""


def run(args):
    source=args.source.resolve();sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    support=load_frozen_support(source);before=support.identity(source)
    assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True},before
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    report={'scope':__doc__,'sourceBefore':before,'viewport':[args.width,args.height],'checks':{},'scenes':{},'screenshots':[],
            'consoleCsp':[],'pageErrors':[],'navigationTrace':[],'passed':False}
    keys=('blockedRoutes','nonOwnedFailures','nonOwnedResponses','cdpNonOwnedRequests','cdpNonOwnedResponses','cdpNonOwnedFailures','apiReads')
    net={k:[] for k in keys};report['network']=net
    def check(name, condition):
        assert name not in report['checks'],name
        report['checks'][name]=bool(condition);print('PASS' if condition else 'FAIL',name,flush=True)
    def state(page):
        return page.evaluate("""()=>{const root=document.documentElement,wall=getComputedStyle(document.body,'::before'),s=getComputedStyle(root);return {
          state:window.GalaxySkin.getState(),skin:root.dataset.gleSkin,tone:root.dataset.gleTone,
          palette:['--gle-canvas','--gle-surface','--gle-accent','--gle-text'].map(x=>s.getPropertyValue(x).trim()),
          wallImage:wall.backgroundImage,wallOpacity:wall.opacity,wallSize:wall.backgroundSize,
          selectedBg:[...document.querySelectorAll('[data-skin-background].is-selected')].map(x=>x.dataset.skinBackground)}}""")
    def bag(page):return page.evaluate('window.__r131UploadReadback()')
    def screenshot(page, name):
        page.screenshot(path=str(out/name),timeout=12000);report['screenshots'].append(name)
    def decode_actual(page, chosen):
        bg=chosen['state']['background'];value=bg['value']
        if bg['type']!='image' or not value.startswith('data:image/jpeg;base64,'):
            return {'ok':False,'reason':'actual state is not an encoded local JPEG image'}
        try:
            raw=base64.b64decode(value.split(',',1)[1],validate=True)
        except (ValueError,IndexError) as exc:return {'ok':False,'reason':str(exc)}
        decoded=page.evaluate("""async ({value,points})=>await new Promise(resolve=>{
          const img=new Image(),timer=setTimeout(()=>resolve({ok:false,reason:'decode timeout'}),4000);
          img.onload=()=>{clearTimeout(timer);try {const c=document.createElement('canvas');c.width=img.naturalWidth;c.height=img.naturalHeight;const ctx=c.getContext('2d');ctx.drawImage(img,0,0);
            resolve({ok:true,width:c.width,height:c.height,pixels:points.map(([x,y])=>Array.from(ctx.getImageData(x,y,1,1).data).slice(0,3))});}
            catch(e){resolve({ok:false,reason:String(e)})}};img.onerror=()=>{clearTimeout(timer);resolve({ok:false,reason:'browser rejected encoded data URL'})};img.src=value;
        })""",{'value':value,'points':[[x,y] for x,y,_ in POINTS]})
        return {**decoded,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'jpegMagic':raw[:2]==b'\xff\xd8' and raw[-2:]==b'\xff\xd9'}
    def exact_pixels(decoded,points=POINTS):
        return (decoded.get('ok') and decoded.get('jpegMagic') and decoded.get('width')==WIDTH and decoded.get('height')==HEIGHT
                and len(decoded.get('pixels',[]))==len(points) and all(max(abs(a-b) for a,b in zip(actual,wanted))<=16
                    for actual,(_,_,wanted) in zip(decoded['pixels'],points)))
    def upload(page,name,path):
        before_choice=state(page);generation=bag(page)['generation'];zone=page.locator('#skinUploadZone');zone.scroll_into_view_if_needed()
        # Real normal click on the visible zone and actual attached browser
        # file chooser. No element.evaluate(...files=...), no handler fake.
        with page.expect_file_chooser(timeout=6000) as event:zone.click()
        chooser=event.value
        check(name+'_actual_file_chooser_is_wallpaper_input',chooser.element.get_attribute('id')=='skinWallpaperFile' and not chooser.is_multiple())
        chooser.set_files(str(path))
        page.wait_for_function("""old=>{const r=window.__r131UploadReadback();return r.generation===old+1&&r.toasts.some(t=>t.generation===old+1&&t.visible&&(t.text==='本地背景已应用'||t.text.startsWith('背景处理失败：')||t.text==='仅支持 JPG / PNG / WebP'||t.text==='图片超过 18 MB，请先压缩'));}""",arg=generation,timeout=8000)
        observed=bag(page);changes=[x for x in observed['changes'] if x['generation']==generation+1];toasts=[x for x in observed['toasts'] if x['generation']==generation+1]
        terminal=[x for x in toasts if x['visible'] and (x['text']=='本地背景已应用' or x['text'].startswith('背景处理失败：') or x['text'] in ('仅支持 JPG / PNG / WebP','图片超过 18 MB，请先压缩'))][-1]
        after=state(page);decoded=decode_actual(page,after)
        actual_toast=page.locator('#skinToast');rendered={'text':actual_toast.inner_text(),'tone':actual_toast.get_attribute('data-tone'),'visible':actual_toast.is_visible() and 'is-visible' in (actual_toast.get_attribute('class') or '')}
        check(name+'_actual_change_exact_fixture',len(changes)==1 and changes[0]['name']==path.name and changes[0]['type']=='image/png' and changes[0]['size']==path.stat().st_size)
        check(name+'_actual_terminal_toast_rendered',rendered=={'text':terminal['text'],'tone':terminal['tone'],'visible':True})
        screenshot(page,name+'-terminal.png')
        result={'before':before_choice,'after':after,'input':changes,'toasts':toasts,'terminal':terminal,'renderedToast':rendered,'decoded':decoded,
                'policy':[x for x in bag(page)['policy'] if x['generation']==generation+1]}
        report['scenes'][name]=result
        return result
    def uploaded_gate(name,result,expected_opacity=None,points=POINTS):
        after=result['after'];bg=after['state']['background'];value=bg['value']
        check(name+'_real_success_feedback_not_a_decode_error',result['terminal']['text']=='本地背景已应用' and result['terminal']['tone']=='ok')
        check(name+'_actual_local_image_selected_not_builtin',bg['type']=='image' and value.startswith('data:image/jpeg;base64,') and after['skin']=='custom' and after['selectedBg']==[])
        check(name+'_actual_css_wallpaper_matches_encoded_image',bg['type']=='image' and value.startswith('data:image/jpeg;base64,') and after['wallImage']!='none' and value in after['wallImage'])
        check(name+'_decoded_actual_pixels_and_dimensions',bool(exact_pixels(result['decoded'],points)))
        if expected_opacity is None:check(name+'_actual_first_upload_positive_opacity',bg['opacity']>0 and float(after['wallOpacity'])>0)
        else:check(name+'_actual_existing_opacity_preserved',bg['opacity']==expected_opacity and float(after['wallOpacity'])==expected_opacity)
    def actual_race_observation(page,large,replacement,known_second):
        # Normal real chooser twice, no artificial scheduling. A completed
        # large operation before the second choice is explicitly NOT overlap.
        # This diagnostic deliberately does not assert a particular scheduling
        # outcome: only a recorded newer success followed by the original
        # larger image can establish a stale-result product defect.
        old=bag(page)['generation'];zone=page.locator('#skinUploadZone');zone.scroll_into_view_if_needed()
        for path in (large,replacement):
            with page.expect_file_chooser(timeout=6000) as event:zone.click()
            assert event.value.element.get_attribute('id')=='skinWallpaperFile'
            event.value.set_files(str(path))
        page.wait_for_function('old=>window.__r131UploadReadback().generation===old+2',arg=old,timeout=4000)
        from playwright.sync_api import TimeoutError as BrowserTimeout
        timed_out=False
        try:
            page.wait_for_function("""old=>{const r=window.__r131UploadReadback(),done=r.toasts.filter(t=>t.generation>old&&t.visible&&(t.text==='本地背景已应用'||t.text.startsWith('背景处理失败：')));return new Set(done.map(t=>t.backgroundType+'|'+t.valueLength+'|'+t.valueTail+'|'+t.text)).size>=2;}""",arg=old,timeout=5000)
        except BrowserTimeout:timed_out=True
        actual=bag(page);inputs=[x for x in actual['changes'] if x['generation']>old]
        terminal=[x for x in actual['toasts'] if x['generation']>old and x['visible'] and (x['text']=='本地背景已应用' or x['text'].startswith('背景处理失败：'))]
        final=state(page);decoded=decode_actual(page,final);want=known_second['state']['background']['value'];target=(len(want),want[-64:])
        def tag(record):return record['valueLength'],record['valueTail']
        successes=[x for x in terminal if x['text']=='本地背景已应用']
        second_success=[x for x in successes if tag(x)==target and x['time']>=inputs[-1]['time']] if len(inputs)==2 else []
        first_success_before_second=[x for x in successes if tag(x)!=target and x['time']<inputs[-1]['time']] if len(inputs)==2 else []
        stale=(bool(second_success) and decoded.get('ok') and decoded.get('width')==2560 and decoded.get('height')==1920
               and any(tag(x)!=target and x['time']>second_success[0]['time'] for x in successes))
        report['raceDiagnostic']={'scope':'normal real chooser twice; no mocked timing or decoder; diagnostic, not gate',
          'inputs':inputs,'terminalTrace':terminal,'terminalWaitTimedOut':timed_out,'firstCompletedBeforeSecondChoice':bool(first_success_before_second),
          'staleOlderOverwroteAfterNewerSuccess':bool(stale),'finalMatchesKnownNewer':final['state']['background']['value']==want,
          'finalDecoded':decoded,'finalState':final, 'observation':('observed stale older success' if stale else 'older completed before second choice; no overlap' if first_success_before_second else 'no stale overwrite observed; not proof of all schedules')}
        screenshot(page,'optional-race-observation.png')

    def wait_saved(page, background):
        page.wait_for_function("""expected=>{try{const p=JSON.parse(localStorage.getItem('galaxy.skin.v1')||'null');return p&&JSON.stringify(p.background)===JSON.stringify(expected);}catch{return false}}""",arg=background,timeout=5000)
        return page.evaluate("JSON.parse(localStorage.getItem('galaxy.skin.v1'))")
    def nav_record(page):
        report['navigationTrace'].append({'preNativeFetchIsolation':page.evaluate('window.__r130FixtureNetworkReadback()'),
          'offlineHelperState':{'state':page.locator('#previewHelperState').get_attribute('data-state'),'text':page.locator('#previewHelperState').inner_text()},
          'observers':bag(page)})
    def wait_ready(page):
        page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline'&&document.querySelector('#metricEngine')?.textContent==='在线'&&window.GalaxySkin",timeout=12000)
        page.evaluate('document.fonts.ready')
    def open_background(page):
        page.locator('#skinStudioButton').click();page.locator('[data-skin-tab="background"]').click()
        page.locator('[data-skin-pane="background"]').wait_for(state='visible')
    try:
        with tempfile.TemporaryDirectory(prefix='owned-r131-skin-upload-') as tmp:
            base=Path(tmp);from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base/'runtime'))
            for key,name in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','data-home'),('XDG_STATE_HOME','state-home'),('XDG_RUNTIME_DIR','xdg-runtime')):
                path=base/name;path.mkdir(mode=0o700);os.environ[key]=str(path)
            os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')})
            os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
            downloads,program,workstate=(base/x for x in ('downloads','program','state'))
            for d in (downloads,program,workstate):d.mkdir()
            valid=base/'r131-owned-four-color.png';valid.write_bytes(owned_png())
            replacement=base/'r131-owned-different-four-color.png';replacement.write_bytes(owned_png(REPLACEMENT_POINTS))
            invalid=base/'r131-invalid-image.png';invalid.write_bytes(b'Not a PNG. Self-generated intentionally invalid bytes.\n')
            report['fixtures']={p.name:{'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size} for p in (valid,replacement,invalid)}
            report['expectedImage']={'width':WIDTH,'height':HEIGHT,'samplePoints':POINTS,'replacementSamplePoints':REPLACEMENT_POINTS}
            from headless_api import GalaxyApiServer
            from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
            from headless_service import HeadlessRuntime
            import headless_web_dashboard
            assert headless_web_dashboard._DASHBOARD_ROOT.resolve()==(source/'local-engine/web-dashboard').resolve()
            runtime=HeadlessRuntime(downloads,max_queue_size=2);media=HeadlessMediaApi(downloads,context=HeadlessMediaContext(program,workstate,downloads))
            server=GalaxyApiServer(('127.0.0.1',0),runtime,support.TOKEN,'127.0.0.1',media);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            origin=f'http://127.0.0.1:{server.server_port}';net['ownedOrigin']=origin
            from playwright.sync_api import sync_playwright
            try:
                with sync_playwright() as pw:
                    launch={'headless':True,'chromium_sandbox':True,'args':['--disable-background-networking','--disable-sync','--disable-component-update','--disable-domain-reliability','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:9','--proxy-bypass-list=<-loopback>;'+urlsplit(origin).netloc]}
                    if args.chromium:launch['executable_path']=str(args.chromium.resolve())
                    browser=pw.chromium.launch(**launch);context=browser.new_context(viewport={'width':args.width,'height':args.height},device_scale_factor=1,color_scheme='light',reduced_motion='reduce',service_workers='block')
                    page=context.new_page();page.set_default_timeout(8000);support.install_isolation(context,page,origin,net);context.add_init_script(OBSERVERS)
                    page.on('pageerror',lambda e:report['pageErrors'].append(str(e).replace(support.TOKEN,'<fixture-token>')))
                    def console(msg):
                        if msg.type=='error' and ('Content Security Policy' in msg.text or 'Content Security Policy' in str(msg.location)):
                            report['consoleCsp'].append({'text':msg.text.replace(support.TOKEN,'<fixture-token>')[:600],'location':msg.location})
                    page.on('console',console)
                    try:
                        response=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000)
                        report['dashboardCsp']=response.headers.get('content-security-policy','');check('unchanged_actual_strict_csp',report['dashboardCsp']==support.CSP)
                        wait_ready(page);check('real_authorized_dashboard_fixture_reads',all(any(r['path']==p and r['status']==200 for r in net['apiReads']) for p in ('/v1/status','/v1/jobs')))
                        open_background(page);page.locator('[data-skin-background="mineral"]').click()
                        slider=page.locator('#skinWallpaperOpacity');slider.press('End');page.wait_for_function("document.querySelector('#skinWallpaperOpacity').value==='85'")
                        original=state(page);check('actual_existing_nonzero_background_precondition',original['state']['background']['type']=='gradient' and original['state']['background']['opacity']==.85 and original['wallImage']!='none' and original['wallOpacity']=='0.85' and original['selectedBg']==['mineral'])
                        screenshot(page,'before-existing-wallpaper.png')
                        positive=upload(page,'valid-existing',valid);uploaded_gate('valid-existing',positive,.85)
                        invalid_result=upload(page,'invalid-png',invalid)
                        check('invalid_png_actual_explicit_error',invalid_result['terminal']['tone']=='error' and invalid_result['terminal']['text'].startswith('背景处理失败：'))
                        check('invalid_png_preserves_entire_previous_skin_and_actual_wallpaper',invalid_result['before']==positive['after'] and invalid_result['after']==positive['after'])
                        expected=positive['after'];saved=wait_saved(page,expected['state']['background']);report['persistedBeforeReload']=saved
                        check('local_storage_actually_saved_uploaded_image',saved['background']['type']=='image' and saved['background']==expected['state']['background'])
                        nav_record(page);page.locator('button[data-skin-close]').click()
                        reload_response=page.reload(wait_until='domcontentloaded',timeout=20000);check('reload_keeps_exact_csp',reload_response.headers.get('content-security-policy','')==support.CSP)
                        wait_ready(page);reloaded=state(page);decoded_reload=decode_actual(page,reloaded);report['reload']={'state':reloaded,'decoded':decoded_reload}
                        check('reload_restores_exact_actual_uploaded_image_and_css',expected['state']['background']['type']=='image' and reloaded==expected and bool(exact_pixels(decoded_reload)))
                        # Capture the genuine reload screen before opening a second scene.
                        screenshot(page,'after-reload.png');nav_record(page)
                        # Fresh none is separate from the existing nonzero case;
                        # use the actual user Reset button, not storage injection.
                        page.locator('#skinStudioButton').click();page.locator('[data-skin-tab="share"]').click();page.locator('#skinResetAll').click()
                        page.locator('[data-skin-tab="background"]').click();fresh=state(page)
                        check('fresh_none_from_actual_reset',fresh['skin']=='workbench-light' and fresh['state']['background']['type']=='none' and fresh['wallImage']=='none' and fresh['wallOpacity']=='0')
                        fresh_upload=upload(page,'valid-fresh-none',valid);uploaded_gate('valid-fresh-none',fresh_upload)
                        # A real active image may intentionally have zero strength.
                        # Different owned colors ensure replacement cannot pass by
                        # retaining the old encoded image, and invalid input must
                        # preserve both state and the previous valid undo snapshot.
                        slider=page.locator('#skinWallpaperOpacity');slider.press('Home');page.wait_for_function("document.querySelector('#skinWallpaperOpacity').value==='0'")
                        prior_zero=state(page);report['priorActiveZero']=prior_zero
                        check('active_local_image_explicit_zero_precondition',prior_zero['state']['background']['type']=='image' and prior_zero['state']['background']['opacity']==0 and prior_zero['wallOpacity']=='0' and bool(exact_pixels(decode_actual(page,prior_zero))))
                        zero_upload=upload(page,'valid-active-zero',replacement);uploaded_gate('valid-active-zero',zero_upload,0,REPLACEMENT_POINTS)
                        check('active_zero_replacement_is_different_owned_image',zero_upload['before']==prior_zero and zero_upload['after']['state']['background']['value']!=prior_zero['state']['background']['value'] and zero_upload['decoded'].get('sha256')!=fresh_upload['decoded'].get('sha256'))
                        bad_zero=upload(page,'invalid-active-zero',invalid)
                        check('invalid_active_zero_actual_explicit_error',bad_zero['terminal']['tone']=='error' and bad_zero['terminal']['text'].startswith('背景处理失败：'))
                        check('invalid_active_zero_preserves_new_image_and_explicit_zero',bad_zero['before']==zero_upload['after'] and bad_zero['after']==zero_upload['after'] and bool(exact_pixels(bad_zero['decoded'],REPLACEMENT_POINTS)))
                        page.locator('#skinUndoButton').click();undone=state(page);report['undoActiveZero']={'state':undone,'decoded':decode_actual(page,undone)}
                        check('undo_restores_exact_previous_active_zero_image_after_bad_input',undone==prior_zero and bool(exact_pixels(report['undoActiveZero']['decoded'])))
                        check('undo_active_zero_is_actually_saved',wait_saved(page,undone['state']['background'])['background']==prior_zero['state']['background'])
                        screenshot(page,'after-undo-active-zero.png')
                        if args.race_diagnostic:
                            large=base/'r131-owned-large-race.png';large.write_bytes(large_owned_png());assert large.stat().st_size<18*1024*1024
                            report['fixtures'][large.name]={'sha256':hashlib.sha256(large.read_bytes()).hexdigest(),'bytes':large.stat().st_size,'width':4096,'height':3072}
                            actual_race_observation(page,large,replacement,zero_upload['after'])
                        # Report this navigation only once, after all its actions.
                        report['navigationTrace'].pop();nav_record(page)
                    finally:context.close();browser.close()
                # Each document independently makes exactly one controlled
                # logical helper probe, rejected BEFORE native fetch. This is
                # not an external/local helper availability or download test.
                expected_probe={'method':'GET','origin':support.HELPER,'path':'/health','hasQuery':False,'hasHash':False,'previewHeader':'1','headerNames':['x-galaxy-preview'],'cache':'no-store','framePath':'/dashboard/','interceptedBeforeNativeFetch':True}
                traces=report['navigationTrace']
                check('exact_one_pre_native_helper_probe_per_document',len(traces)==2 and all(len(t['preNativeFetchIsolation']['probeAttempts'])==1 and {k:v for k,v in t['preNativeFetchIsolation']['probeAttempts'][0].items() if k!='stack'}==expected_probe and 'helperHealth' in t['preNativeFetchIsolation']['probeAttempts'][0]['stack'] and t['offlineHelperState']=={'state':'offline','text':'解析服务未启动'} for t in traces))
                check('zero_nonfixture_network_and_no_download_mutations',all(not t['preNativeFetchIsolation']['unexpectedAttempts'] for t in traces) and not any(net[k] for k in keys if k!='apiReads') and not runtime.list_jobs() and not list(downloads.iterdir()))
                check('no_page_errors',not report['pageErrors'])
                check('no_csp_violation_including_real_local_image_load',not report['consoleCsp'] and not any(t['observers']['policy'] for t in traces))
            finally:
                runtime.stop();server.shutdown();server.server_close();thread.join(timeout=4)
        report['sourceAfter']=support.identity(source);check('source_unchanged',before==report['sourceAfter']);report['passed']=all(report['checks'].values())
    except BaseException:
        import traceback;report['exception']=traceback.format_exc();raise
    finally:
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);p.add_argument('--race-diagnostic',action='store_true');raise SystemExit(run(p.parse_args()))
