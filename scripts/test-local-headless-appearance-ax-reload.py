"""Actual local Appearance Studio AX semantics and immediate real reload.

Two independent real Chromium scenes on an empty owned Headless API. The AX
scene queries CDP's actual accessibility nodes after real user interaction;
this is not a real screen reader or device claim. The reload scene observes
an actual click in the same event turn and calls real location.reload without
writing or faking any product localStorage. The previously validated fixture
network guard rejects the unrelated preview helper before native fetch.
"""
from __future__ import annotations
import argparse, importlib.util, json, os, sys, tempfile, threading
from pathlib import Path
from urllib.parse import urlsplit

COLORS={'accent':'强调色','canvas':'背景色','surface':'面板色','text':'正文色','brand':'品牌点缀'}
PANELS=['library','customize','background','share']
FILTERS=['all','neutral','green','blue','warm','purple','mono']
PRESETS=['workbench-light','studio-graphite','obsidian-jade','titanium-fog','carbon-copper','plum-ink','arctic-ink','moss-studio','mono-pro']
BACKGROUND_IDS=['none','sumi','mineral','ember','aurora','linen']
RELOAD_MARKER='__R132_ACTUAL_RELOAD_ACTION__:'
HIDE_MARKER='__R132_ACTUAL_PAGEHIDE__:'


def import_guard(source):
    spec=importlib.util.spec_from_file_location('r130_skin_guard',source/'scripts/test-local-headless-skin-preview-csp.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    assert callable(mod.install_isolation) and mod.HELPER=='http://127.0.0.1:17837'
    return mod


def run(args):
    sys.dont_write_bytecode=True;source=args.source.resolve();sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    guard=import_guard(source);before=guard.identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True}
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    report={'scope':__doc__,'sourceBefore':before,'viewport':[args.width,args.height],'scenes':{},'checks':{},'passed':False}
    def check(scene,name,value):
        full=scene+'_'+name;report['checks'][full]=bool(value);report['scenes'][scene]['checks'][name]=bool(value);print('PASS' if value else 'FAIL',full,flush=True)
    def shot(scene,page,name):
        rel=scene+'-'+name+'.png';page.screenshot(path=str(out/rel),timeout=10000);report['scenes'][scene]['screenshots'].append(rel)
    def assert_fixture_guard_record(doc):
        attempts=doc['probeAttempts'];expected={'method':'GET','origin':guard.HELPER,'path':'/health','hasQuery':False,'hasHash':False,'previewHeader':'1','headerNames':['x-galaxy-preview'],'cache':'no-store','framePath':'/dashboard/','interceptedBeforeNativeFetch':True}
        return (len(attempts)==1 and {k:v for k,v in attempts[0].items() if k!='stack'}==expected and 'helperHealth' in attempts[0]['stack'] and '/dashboard/galaxy-v16.js' in attempts[0]['stack'] and not doc['unexpectedAttempts'])
    try:
        with tempfile.TemporaryDirectory(prefix='owned-r132-appearance-ax-reload-') as tmp:
            base=Path(tmp)
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base/'runtime'))
            for key,name in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','data-home'),('XDG_STATE_HOME','state-home'),('XDG_RUNTIME_DIR','xdg-runtime')):
                path=base/name;path.mkdir(mode=0o700);os.environ[key]=str(path)
            os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')});os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
            downloads,program,state=(base/x for x in ('downloads','program','state'))
            for d in (downloads,program,state):d.mkdir()
            from headless_api import GalaxyApiServer
            from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
            from headless_service import HeadlessRuntime
            import headless_web_dashboard
            assert headless_web_dashboard._DASHBOARD_ROOT.resolve()==(source/'local-engine/web-dashboard').resolve()
            runtime=HeadlessRuntime(downloads,max_queue_size=2);media=HeadlessMediaApi(downloads,context=HeadlessMediaContext(program,state,downloads))
            server=GalaxyApiServer(('127.0.0.1',0),runtime,guard.TOKEN,'127.0.0.1',media);server_thread=threading.Thread(target=server.serve_forever,daemon=True);server_thread.start()
            origin=f'http://127.0.0.1:{server.server_port}'
            from playwright.sync_api import sync_playwright
            try:
                with sync_playwright() as pw:
                    proxy='http://127.0.0.1:9';bypass='<-loopback>;'+urlsplit(origin).netloc
                    launch={'headless':True,'chromium_sandbox':True,'args':['--disable-background-networking','--disable-sync','--disable-component-update','--disable-domain-reliability','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--proxy-server='+proxy,'--proxy-bypass-list='+bypass]}
                    if args.chromium:launch['executable_path']=str(args.chromium.resolve())
                    browser=pw.chromium.launch(**launch)
                    try:
                        for scene in ('ax','reload') if args.scene=='both' else (args.scene,):
                            net={k:[] for k in ('blockedRoutes','nonOwnedFailures','nonOwnedResponses','cdpNonOwnedRequests','cdpNonOwnedResponses','cdpNonOwnedFailures','apiReads')}
                            net['ownedOrigin']=origin;net['helperScope']='exact logical /health request only rejected before native fetch; helper is NOT tested';net['documents']=[]
                            data={'checks':{},'screenshots':[],'network':net,'pageErrors':[],'cspErrors':[],'reloadActionObservations':[],'pagehideObservations':[]};report['scenes'][scene]=data
                            context=browser.new_context(viewport={'width':args.width,'height':args.height},device_scale_factor=1,color_scheme='light',reduced_motion='reduce',service_workers='block')
                            page=context.new_page();page.set_default_timeout(8000);cdp=guard.install_isolation(context,page,origin,net)
                            page.on('pageerror',lambda e:data['pageErrors'].append(str(e).replace(guard.TOKEN,'<fixture-token>')))
                            def console(msg):
                                if msg.text.startswith(RELOAD_MARKER):data['reloadActionObservations'].append(json.loads(msg.text[len(RELOAD_MARKER):]))
                                elif msg.text.startswith(HIDE_MARKER):data['pagehideObservations'].append(json.loads(msg.text[len(HIDE_MARKER):]))
                                elif msg.type=='error' and 'Content Security Policy' in msg.text:data['cspErrors'].append({'text':msg.text.replace(guard.TOKEN,'<fixture-token>')[:600],'location':msg.location})
                            page.on('console',console)
                            def ready(response=None):
                                if response is not None:check(scene,'strict_actual_csp_'+str(len(net['documents'])),response.headers.get('content-security-policy','')==guard.CSP)
                                page.wait_for_function("window.GalaxySkin && document.querySelector('#previewHelperState')?.dataset.state==='offline' && document.querySelector('#metricEngine')?.textContent==='在线'",timeout=12000);page.evaluate('document.fonts.ready')
                            def document_record():
                                doc=page.evaluate('window.__r130FixtureNetworkReadback()');net['documents'].append(doc)
                                check(scene,'exact_logical_helper_pre_native_guard_doc'+str(len(net['documents'])),assert_fixture_guard_record(doc))
                            def open_drawer():
                                page.locator('#skinStudioButton').click();page.wait_for_function("document.querySelector('#skinStudioRoot')?.getAttribute('aria-hidden')==='false'")
                            def tab(name):
                                page.locator(f'[data-skin-tab="{name}"]').click();page.locator(f'[data-skin-pane="{name}"]').wait_for(state='visible')
                            def preset(name):page.locator(f'[data-skin-preset="{name}"]').click()
                            def state_snapshot():
                                return page.evaluate("""()=>{const root=document.documentElement,s=getComputedStyle(root),wall=getComputedStyle(document.body,'::before');const keys=['--gle-canvas','--gle-surface','--gle-accent','--gle-text','--gle-brand','--gle-radius','--gle-font-scale','--gle-sidebar-width','--gle-font-family','--gle-wallpaper-image','--gle-wallpaper-size','--gle-wallpaper-repeat','--gle-wallpaper-position','--gle-wallpaper-opacity','--gle-wallpaper-blur'];return {state:window.GalaxySkin.getState(),appearance:{dataset:{skin:root.dataset.gleSkin,theme:root.dataset.gleTheme,tone:root.dataset.gleTone,density:root.dataset.gleDensity,font:root.dataset.gleFont},scheme:s.colorScheme,vars:Object.fromEntries(keys.map(k=>[k,s.getPropertyValue(k).trim()])),wall:{image:wall.backgroundImage,size:wall.backgroundSize,repeat:wall.backgroundRepeat,position:wall.backgroundPosition,opacity:wall.opacity,filter:wall.filter},controls:Object.fromEntries(['skinRadius','skinSurfaceOpacity','skinBlur','skinFontScale','skinSidebarWidth','skinWallpaperOpacity','skinWallpaperBlur','skinWallpaperZoom','skinFontFamily','skinWallpaperPosition'].map(id=>[id,document.getElementById(id).value])),selectedPresets:[...document.querySelectorAll('[data-skin-preset].is-selected')].map(n=>n.dataset.skinPreset),selectedBackgrounds:[...document.querySelectorAll('[data-skin-background].is-selected')].map(n=>n.dataset.skinBackground),selectedDensity:[...document.querySelectorAll('#skinDensity [data-value].is-active')].map(n=>n.dataset.value)}}} """)
                            def stored_state():return page.evaluate("()=>{try{return JSON.parse(localStorage.getItem('galaxy.skin.v1'))}catch{return null}}")
                            def wait_saved(expected):
                                page.wait_for_function("""expected=>{function canon(v){return Array.isArray(v)?v.map(canon):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,canon(v[k])])):v}try{return JSON.stringify(canon(JSON.parse(localStorage.getItem('galaxy.skin.v1'))))===JSON.stringify(canon(expected))}catch{return false}}""",arg=expected,timeout=6000)
                                return stored_state()
                            try:
                                ready(page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000))
                                check(scene,'actual_authorized_owned_status_jobs',all(any(r['path']==p and r['status']==200 for r in net['apiReads']) for p in ('/v1/status','/v1/jobs')))
                                if scene=='ax':
                                    cdp.send('DOM.enable');cdp.send('Accessibility.enable');data['axEvidence']={}
                                    def ax(selector):
                                        doc_id=cdp.send('DOM.getDocument',{'depth':0})['root']['nodeId'];node_id=cdp.send('DOM.querySelector',{'nodeId':doc_id,'selector':selector})['nodeId'];assert node_id,selector
                                        backend=cdp.send('DOM.describeNode',{'nodeId':node_id})['node']['backendNodeId'];nodes=cdp.send('Accessibility.getPartialAXTree',{'backendNodeId':backend,'fetchRelatives':False})['nodes'];assert nodes,selector
                                        n=next((n for n in nodes if n.get('backendDOMNodeId')==backend),nodes[0]);return {'ignored':n.get('ignored',False),'role':n.get('role',{}).get('value'),'name':n.get('name',{}).get('value',''),'properties':{p['name']:p.get('value',{}).get('value') for p in n.get('properties',[])},'ignoredReasons':[q.get('name') for q in n.get('ignoredReasons',[])]}
                                    def ax_pressed(value):return value is True or value=='true'
                                    def ax_unpressed(value):return value is False or value=='false'
                                    def rows(selector,attr,cssclass):
                                        base_rows=page.locator(selector).evaluate_all("(ns,o)=>ns.map(n=>({id:n.getAttribute(o.attr),pressed:n.getAttribute('aria-pressed'),controls:n.getAttribute('aria-controls'),visual:n.classList.contains(o.cls),tag:n.tagName.toLowerCase()}))",{'attr':attr,'cls':cssclass})
                                        for item in base_rows:
                                            loc=f'{selector}[{attr}="{item["id"]}"]' if selector.startswith('#') or selector.startswith('.') else f'[{attr}="{item["id"]}"]'
                                            # Actual IDs for density buttons are
                                            # scoped by their containing group.
                                            if attr=='data-value':loc=f'#skinDensity [data-value="{item["id"]}"]'
                                            item['ax']=ax(loc)
                                        return base_rows
                                    def pressed_group(label,selector,attr,cssclass,ids,wanted):
                                        found=rows(selector,attr,cssclass);data['axEvidence'][label]=found
                                        check(scene,label+'_actual_ids_and_visual_state', [r['id'] for r in found]==ids and [r['id'] for r in found if r['visual']]==wanted)
                                        check(scene,label+'_actual_ax_pressed_state_exact',all(not r['ax']['ignored'] and r['ax']['role']=='button' and bool(r['ax']['name']) and r['pressed'] in ('true','false') and ((r['pressed']=='true' and ax_pressed(r['ax']['properties'].get('pressed'))) if r['id'] in wanted else (r['pressed']=='false' and ax_unpressed(r['ax']['properties'].get('pressed')))) for r in found))
                                    def panel(label,active):
                                        pressed_group('panel_'+label,'[data-skin-tab]','data-skin-tab','is-active',PANELS,[active]);tabs=data['axEvidence']['panel_'+label]
                                        panes=page.locator('[data-skin-pane]').evaluate_all("ns=>ns.map(n=>({id:n.id,name:n.dataset.skinPane,visible:!n.classList.contains('is-hidden')&&getComputedStyle(n).display!=='none'&&!n.hidden}))")
                                        data['axEvidence']['panes_'+label]=panes
                                        check(scene,'panel_'+label+'_actual_visible_panel_exact',[p['name'] for p in panes if p['visible']]==[active])
                                        check(scene,'panel_'+label+'_actual_controls_reference_unique_panes',len({p['id'] for p in panes})==4 and all(p['id'] and next(r for r in tabs if r['id']==p['name'])['controls']==p['id'] for p in panes))
                                    def themes(label,ids,wanted):pressed_group(label,'[data-skin-preset]','data-skin-preset','is-selected',ids,wanted)
                                    def filters(label,wanted):pressed_group(label,'[data-skin-filter]','data-skin-filter','is-active',FILTERS,wanted)
                                    def backgrounds(label,wanted):pressed_group(label,'[data-skin-background]','data-skin-background','is-selected',BACKGROUND_IDS,wanted)
                                    def density(label,wanted):pressed_group(label,'#skinDensity [data-value]','data-value','is-active',['compact','standard','spacious'],wanted)
                                    open_drawer();panel('initial','library');filters('initial_filter',['all']);themes('initial_theme',PRESETS,['workbench-light']);shot(scene,page,'01-initial-library')
                                    page.locator('[data-skin-filter="green"]').click();filters('green_filter',['green']);themes('green_rebuild',['obsidian-jade','moss-studio'],[])
                                    preset('obsidian-jade');themes('jade_filtered_theme',['obsidian-jade','moss-studio'],['obsidian-jade'])
                                    page.locator('[data-skin-filter="all"]').click();filters('all_filter',['all']);themes('jade_after_all_rebuild',PRESETS,['obsidian-jade']);shot(scene,page,'02-real-filter-and-theme')
                                    tab('customize');panel('customize','customize');density('jade_density',['standard'])
                                    for key,label in COLORS.items():
                                        native=ax(f'[data-skin-color="{key}"]');hex_node=ax(f'[data-skin-hex="{key}"]');data['axEvidence']['color_'+key]={'native':native,'hex':hex_node}
                                        check(scene,'native_color_'+key+'_actual_ax_readable_name',not native['ignored'] and label in native['name'])
                                        readable=hex_node['name'];check(scene,'hex_color_'+key+'_actual_ax_independent_readable_name',not hex_node['ignored'] and hex_node['role']=='textbox' and label in readable and readable!=native['name'] and any(x in readable.casefold() for x in ('hex','十六进制','色号','颜色代码')))
                                    density_ax=ax('#skinDensity');data['axEvidence']['densityGroup']=density_ax
                                    check(scene,'actual_ax_density_group_named',not density_ax['ignored'] and density_ax['role']=='group' and '信息密度' in density_ax['name'])
                                    undo_ax=ax('#skinUndoButton');data['axEvidence']['undoButton']=undo_ax;check(scene,'actual_undo_button_existing_ax_name',undo_ax['role']=='button' and '撤销' in undo_ax['name'])
                                    page.locator('#skinDensity [data-value="spacious"]').click();density('changed_density',['spacious']);data['afterDensity']=state_snapshot();check(scene,'actual_density_change_marks_custom',data['afterDensity']['state']['id']=='custom');shot(scene,page,'03-real-custom-fields')
                                    tab('library');themes('theme_after_custom_density',PRESETS,[])
                                    page.locator('#skinUndoButton').click();themes('theme_after_density_undo',PRESETS,['obsidian-jade'])
                                    preset('workbench-light');tab('background');panel('background','background');backgrounds('initial_background',['none'])
                                    upload_ax=ax('#skinUploadZone');data['axEvidence']['uploadZone']=upload_ax
                                    check(scene,'actual_ax_upload_focusable_named_button',not upload_ax['ignored'] and upload_ax['role']=='button' and any(word in upload_ax['name'] for word in ('图片','背景','选择')) and upload_ax['properties'].get('focusable') is True)
                                    page.locator('[data-skin-background="mineral"]').click();backgrounds('mineral_background',['mineral']);custom_bg=state_snapshot();data['actualCustomBackground']=custom_bg
                                    check(scene,'actual_changed_background_marks_custom_and_not_original_preset',custom_bg['state']['id']=='custom' and not custom_bg['appearance']['selectedPresets'])
                                    shot(scene,page,'04-real-background-selected')
                                    tab('library');themes('theme_after_custom_background',PRESETS,[])
                                    page.locator('#skinUndoButton').click();themes('theme_after_background_undo',PRESETS,['workbench-light'])
                                    tab('share');panel('share','share');shot(scene,page,'05-real-share-panel')
                                    page.locator('button[data-skin-close]').click();page.wait_for_function("document.querySelector('#skinStudioRoot')?.getAttribute('aria-hidden')==='true'")
                                    check(scene,'actual_close_restores_originating_focus',page.locator('#skinStudioButton').evaluate('n=>document.activeElement===n'));document_record()
                                else:
                                    # First prove the ordinary awaited save and
                                    # normal reload control works, then test
                                    # immediate navigation with no storage edits.
                                    open_drawer();preset('obsidian-jade');stable=state_snapshot();data['normalSavedState']=stable;stable_store=wait_saved(stable['state'])
                                    check(scene,'normal_waited_save_actual_full_state',stable_store==stable['state']);page.locator('button[data-skin-close]').click();document_record();shot(scene,page,'01-normal-saved-skin')
                                    ready(page.reload(wait_until='domcontentloaded',timeout=20000));normal=state_snapshot();data['normalReloadState']=normal
                                    check(scene,'normal_reload_actual_full_state_render_and_saved_value',normal==stable and stored_state()==stable['state']);shot(scene,page,'02-normal-reload')
                                    open_drawer();preset('workbench-light');baseline=state_snapshot();baseline_store=wait_saved(baseline['state']);data['immediateBefore']=baseline
                                    check(scene,'immediate_fixture_distinct_saved_light_precondition',baseline['state']['id']=='workbench-light' and baseline_store==baseline['state']);document_record()
                                    # Test listener runs after genuine delegated
                                    # UI click (document bubble, then microtask),
                                    # observes real product memory and storage,
                                    # and navigates immediately. It never sets or
                                    # removes any localStorage key or timer.
                                    page.evaluate("""([actionMarker,hideMarker])=>{
                                      const snapshot=()=>{let saved=null;try{saved=JSON.parse(localStorage.getItem('galaxy.skin.v1'))}catch{}return {state:window.GalaxySkin.getState(),saved,epoch:performance.timeOrigin+performance.now(),url:location.pathname}};
                                      window.addEventListener('pagehide',()=>console.log(hideMarker+JSON.stringify(snapshot())),{once:true});
                                      function listener(e){const card=e.target.closest?.('[data-skin-preset="studio-graphite"]');if(!card)return;document.removeEventListener('click',listener);const trusted=e.isTrusted;
                                        queueMicrotask(()=>{console.log(actionMarker+JSON.stringify({...snapshot(),trusted}));location.reload()})}document.addEventListener('click',listener);
                                    }""",[RELOAD_MARKER,HIDE_MARKER])
                                    with page.expect_navigation(wait_until='domcontentloaded',timeout=20000) as navigation:
                                        preset('studio-graphite')
                                    response=navigation.value;ready(response);reloaded=state_snapshot();data['immediateReloadActual']=reloaded;data['immediateReloadStorage']=stored_state()
                                    nav=page.evaluate("()=>({type:performance.getEntriesByType('navigation')[0]?.type,epoch:performance.timeOrigin,location:location.pathname})");data['immediateNavigation']=nav
                                    actions=data['reloadActionObservations'];hides=data['pagehideObservations'];obs=actions[0] if len(actions)==1 else None
                                    if obs:data['immediateNavigationDeltaMs']=nav['epoch']-obs['epoch']
                                    check(scene,'actual_trusted_edit_observed_and_real_immediate_reload',bool(obs and obs['trusted'] and obs['state']['id']=='studio-graphite' and nav['type']=='reload' and -2<=data['immediateNavigationDeltaMs']<80))
                                    # A correct implementation can save either
                                    # immediately or on real pagehide; do not
                                    # require a stale value as a pass condition.
                                    check(scene,'actual_immediate_reload_recovers_exact_last_visible_state',bool(obs and reloaded['state']==obs['state'] and stored_state()==obs['state']))
                                    check(scene,'actual_immediate_reload_recovers_graphite_visual_controls',reloaded['appearance']['dataset']['skin']=='studio-graphite' and reloaded['appearance']['dataset']['tone']=='dark' and reloaded['appearance']['scheme']=='dark' and reloaded['appearance']['vars']['--gle-canvas']=='#121315' and reloaded['appearance']['vars']['--gle-accent']=='#6F8FFF' and reloaded['appearance']['selectedPresets']==['studio-graphite'])
                                    data['pagehideEvidenceScope']='Actual pagehide observer only; it does not mutate storage or simulate a lifecycle event.'
                                    if hides:data['pagehideSawLatestStateAndStored']=bool(obs and hides[-1]['state']==obs['state'] and hides[-1]['saved']==obs['state'])
                                    shot(scene,page,'03-immediate-reload-actual-result');document_record()
                                check(scene,'zero_nonfixture_requests_failures_responses_or_jobs',not any(net[k] for k in ('blockedRoutes','nonOwnedFailures','nonOwnedResponses','cdpNonOwnedRequests','cdpNonOwnedResponses','cdpNonOwnedFailures')) and not runtime.list_jobs() and not list(downloads.iterdir()))
                                check(scene,'no_csp_or_page_errors',not data['pageErrors'] and not data['cspErrors'])
                            finally:context.close()
                    finally:browser.close()
            finally:runtime.stop();server.shutdown();server.server_close();server_thread.join(timeout=4)
        report['sourceAfter']=guard.identity(source);assert before==report['sourceAfter'];report['passed']=all(report['checks'].values())
    except BaseException:
        import traceback;report['exception']=traceback.format_exc();raise
    finally:
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);p.add_argument('--scene',choices=('both','ax','reload'),default='both');raise SystemExit(run(p.parse_args()))
