"""Actual local dashboard appearance one-edit undo on an owned fixture.

Each scene explicitly chooses Light then Obsidian Jade via actual controls,
so the prior historical skin and the immediate pre-edit skin are distinct.
Change one real control, verify the entire state except the intended setting
and existing custom identity metadata, then click the actual Undo button.
Compare every state field, displayed controls, CSS values and persisted state.
No GUI/browser example is simulated; the unrelated helper is intentionally
rejected before fetch using the already-tested R130 isolation guard.
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from urllib.parse import urlsplit

JADE = {
    'id':'obsidian-jade','name':'Obsidian Jade','subtitle':'黑曜石 · 青瓷','category':'green','base':'obsidian',
    'accent':'#8FB9AD','canvas':'#0D0E0F','surface':'#16181A','text':'#F2F0EA','brand':'#C6B58A',
    'radius':9,'density':'standard','surfaceOpacity':.96,'blur':18,'fontScale':1,'sidebarWidth':232,'fontFamily':'system',
    'background':{'type':'gradient','value':'radial-gradient(circle at 68% 14%, rgba(92,129,116,.16), transparent 36%), linear-gradient(145deg, #0d0e0f 0%, #101312 62%, #0d0e0f 100%)','opacity':.42,'blur':0,'zoom':100,'position':'center'},
    'customName':'黑曜石 · 青瓷','version':1,
}
# name, tab, selector, action, required one-field state change, new value,
# exact displayed control, CSS var/property, expected CSS value
CASES = [
    ('radius','customize','#skinRadius','ArrowRight','radius',10,'10','--gle-radius','10px'),
    ('surface-opacity','customize','#skinSurfaceOpacity','ArrowLeft','surfaceOpacity',.95,'95','--gle-surface-glass','rgba(22, 24, 26, 0.95)'),
    ('glass-blur','customize','#skinBlur','ArrowRight','blur',19,'19','--gle-chrome-blur','19px'),
    ('font-scale','customize','#skinFontScale','ArrowRight','fontScale',1.01,'101','--gle-font-scale','1.01'),
    ('sidebar-width','customize','#skinSidebarWidth','ArrowRight','sidebarWidth',234,'234','--gle-sidebar-width','234px'),
    ('wallpaper-opacity','background','#skinWallpaperOpacity','ArrowRight','background.opacity',.43,'43','--gle-wallpaper-opacity','0.43'),
    ('wallpaper-blur','background','#skinWallpaperBlur','ArrowRight','background.blur',1,'1','--gle-wallpaper-blur','1px'),
    ('wallpaper-zoom','background','#skinWallpaperZoom','ArrowRight','background.zoom',101,'101','--gle-wallpaper-size','101%'),
    ('density','customize','#skinDensity [data-value="spacious"]','click','density','spacious','spacious','dataset.gleDensity','spacious'),
    ('font-family','customize','#skinFontFamily','select','fontFamily','mono','mono','dataset.gleFont','mono'),
    ('hex-accent','customize','[data-skin-hex="accent"]','keyboard-text','accent','#C45D31','#C45D31','--gle-accent','#C45D31'),
    ('native-brand','customize','#skinBrand','native-color-dom-fill','brand','#4966AA','#4966aa','--gle-brand','#4966AA'),
    ('wallpaper-position','background','#skinWallpaperPosition','select','background.position','right','right','--gle-wallpaper-position','right'),
]


def load_guard(source):
    ref=source/'scripts/test-local-headless-skin-preview-csp.py'
    spec=importlib.util.spec_from_file_location('r130_skin_guard',ref);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    assert callable(mod.install_isolation) and mod.HELPER=='http://127.0.0.1:17837'
    return mod


def get_path(data,path):
    for part in path.split('.'):data=data[part]
    return data


def set_path(data,path,value):
    parts=path.split('.');target=data
    for part in parts[:-1]:target=target[part]
    target[parts[-1]]=value


def differences(a,b,prefix=''):
    if isinstance(a,dict) and isinstance(b,dict):
        out={}
        for k in sorted(set(a)|set(b)):
            p=f'{prefix}.{k}' if prefix else k
            if k not in a or k not in b:out[p]={'expected':a.get(k,'<missing>'),'actual':b.get(k,'<missing>')}
            else:out.update(differences(a[k],b[k],p))
        return out
    return {} if a==b else {prefix:{'expected':a,'actual':b}}


def run(args):
    sys.dont_write_bytecode=True
    source=args.source.resolve();sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    guard=load_guard(source);before=guard.identity(source)
    assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True}
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    report={'scope':__doc__,'sourceBefore':before,'viewport':[args.width,args.height],'checks':{},'scenes':{},'screenshots':[],
            'pageErrors':[],'cspErrors':[],'passed':False}
    net={k:[] for k in ('blockedRoutes','nonOwnedFailures','nonOwnedResponses','cdpNonOwnedRequests','cdpNonOwnedResponses','cdpNonOwnedFailures','apiReads')};report['network']=net
    def check(name,value):report['checks'][name]=bool(value);print('PASS' if value else 'FAIL',name,flush=True)
    def shot(page,name):page.screenshot(path=str(out/name),timeout=12000);report['screenshots'].append(name)
    try:
        with tempfile.TemporaryDirectory(prefix='owned-r131-skin-undo-') as tmp:
            base=Path(tmp)
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base/'runtime'))
            for key,name in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','data-home'),('XDG_STATE_HOME','state-home'),('XDG_RUNTIME_DIR','xdg-runtime')):
                path=base/name;path.mkdir(mode=0o700);os.environ[key]=str(path)
            os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')})
            os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
            downloads,program,state=(base/x for x in ('downloads','program','state'))
            for d in (downloads,program,state):d.mkdir()
            from headless_api import GalaxyApiServer
            from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
            from headless_service import HeadlessRuntime
            import headless_web_dashboard
            assert headless_web_dashboard._DASHBOARD_ROOT.resolve()==(source/'local-engine/web-dashboard').resolve()
            runtime=HeadlessRuntime(downloads,max_queue_size=2);media=HeadlessMediaApi(downloads,context=HeadlessMediaContext(program,state,downloads))
            server=GalaxyApiServer(('127.0.0.1',0),runtime,guard.TOKEN,'127.0.0.1',media);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            origin=f'http://127.0.0.1:{server.server_port}';net['ownedOrigin']=origin;net['helperScope']='same R130 exact logical attempt rejected before native fetch; helper is not tested'
            from playwright.sync_api import sync_playwright
            try:
                with sync_playwright() as pw:
                    proxy='http://127.0.0.1:9';bypass='<-loopback>;'+urlsplit(origin).netloc
                    launch={'headless':True,'chromium_sandbox':True,'args':['--disable-background-networking','--disable-sync','--disable-component-update','--disable-domain-reliability','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--proxy-server='+proxy,'--proxy-bypass-list='+bypass]}
                    if args.chromium:launch['executable_path']=str(args.chromium.resolve())
                    browser=pw.chromium.launch(**launch);context=browser.new_context(viewport={'width':args.width,'height':args.height},device_scale_factor=1,color_scheme='light',reduced_motion='reduce',service_workers='block')
                    page=context.new_page();page.set_default_timeout(8000);cdp=guard.install_isolation(context,page,origin,net)
                    page.on('pageerror',lambda e:report['pageErrors'].append(str(e).replace(guard.TOKEN,'<fixture-token>')))
                    def console(msg):
                        if msg.type=='error' and 'Content Security Policy' in msg.text:report['cspErrors'].append({'text':msg.text.replace(guard.TOKEN,'<fixture-token>')[:600],'location':msg.location})
                    page.on('console',console)
                    def snapshot():
                        return page.evaluate("""()=>{const root=document.documentElement,s=getComputedStyle(root),wall=getComputedStyle(document.body,'::before');
                          const keys=['--gle-canvas','--gle-sidebar','--gle-surface','--gle-surface-2','--gle-surface-3','--gle-field','--gle-border','--gle-border-strong','--gle-text','--gle-text-2','--gle-text-3','--gle-muted','--gle-accent','--gle-accent-hover','--gle-accent-ink','--gle-accent-soft','--gle-accent-line','--gle-brand','--gle-brand-soft','--gle-radius','--gle-radius-sm','--gle-surface-glass','--gle-sidebar-glass','--gle-chrome-blur','--gle-font-scale','--gle-sidebar-width','--gle-font-family','--gle-wallpaper-opacity','--gle-wallpaper-blur','--gle-wallpaper-size','--gle-wallpaper-repeat','--gle-wallpaper-position','--gle-wallpaper-image'];
                          const controlIds=['skinRadius','skinSurfaceOpacity','skinBlur','skinFontScale','skinSidebarWidth','skinWallpaperOpacity','skinWallpaperBlur','skinWallpaperZoom','skinFontFamily','skinWallpaperPosition'];
                          const controls=Object.fromEntries(controlIds.map(id=>{const n=document.getElementById(id);return [id,{value:n.value,output:n.parentElement.querySelector('output')?.textContent??null}]}));
                          for(const key of ['accent','canvas','surface','text','brand'])controls[key]={color:document.querySelector(`[data-skin-color="${key}"]`).value,hex:document.querySelector(`[data-skin-hex="${key}"]`).value};
                          return {state:window.GalaxySkin.getState(),appearance:{dataset:{gleSkin:root.dataset.gleSkin,gleTheme:root.dataset.gleTheme,gleTone:root.dataset.gleTone,gleDensity:root.dataset.gleDensity,gleFont:root.dataset.gleFont},scheme:s.colorScheme,
                            vars:Object.fromEntries(keys.map(k=>[k,s.getPropertyValue(k).trim()])),controls,
                            wall:{image:wall.backgroundImage,size:wall.backgroundSize,repeat:wall.backgroundRepeat,position:wall.backgroundPosition,opacity:wall.opacity,filter:wall.filter},
                            selectedPresets:[...document.querySelectorAll('[data-skin-preset].is-selected')].map(n=>n.dataset.skinPreset),selectedBackgrounds:[...document.querySelectorAll('[data-skin-background].is-selected')].map(n=>n.dataset.skinBackground),
                            selectedDensity:[...document.querySelectorAll('#skinDensity [data-value].is-active')].map(n=>n.dataset.value),currentLabel:document.getElementById('skinCurrentLabel').textContent,contrast:document.getElementById('skinContrastMeta').textContent,contrastBadge:document.getElementById('skinContrastBadge').textContent}}} """)
                    def persisted(expected):
                        # Wait for the product's real scheduled write of the
                        # observed state, not a desired restoration that may fail.
                        page.wait_for_function("""expected=>{function canonical(v){return Array.isArray(v)?v.map(canonical):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical(v[k])])):v}try{return JSON.stringify(canonical(JSON.parse(localStorage.getItem('galaxy.skin.v1'))))===JSON.stringify(canonical(expected))}catch{return false}}""",arg=expected,timeout=6000)
                        return page.evaluate("()=>JSON.parse(localStorage.getItem('galaxy.skin.v1'))")
                    def select_tab(tab):
                        page.locator(f'[data-skin-tab="{tab}"]').click();page.locator(f'[data-skin-pane="{tab}"]').wait_for(state='visible')
                    def prep_baseline(tab):
                        # Real clicks reset only via the ordinary user feature.
                        # Undo's previous snapshot is definitely not Jade.
                        select_tab('library');page.locator('[data-skin-preset="workbench-light"]').click();light=snapshot()
                        page.locator('[data-skin-preset="obsidian-jade"]').click();jade=snapshot();saved=persisted(jade['state'])
                        select_tab(tab);return light,jade,saved
                    def action_events():return page.evaluate('()=>window.__r131AppearanceEvents.slice()')
                    def clear_events():page.evaluate('()=>{window.__r131AppearanceEvents.length=0}')
                    def actual_value(snap,name,path):
                        c=snap['appearance']['controls']
                        if name=='density':return snap['appearance']['selectedDensity'][0] if len(snap['appearance']['selectedDensity'])==1 else None
                        if name=='hex-accent':return c['accent']['hex']
                        if name=='native-brand':return c['brand']['color']
                        selector=next(x[2] for x in CASES if x[0]==name);return c[selector[1:]]['value']
                    def expected_control_output(snap,name,path,display):
                        if name=='hex-accent':return snap['appearance']['controls']['accent']['color']==display.lower()
                        if name=='native-brand':return snap['appearance']['controls']['brand']['hex']==display.upper()
                        units={'radius':'px','surface-opacity':'%','glass-blur':'px','font-scale':'%','sidebar-width':'px','wallpaper-opacity':'%','wallpaper-blur':'px','wallpaper-zoom':'%'}
                        if name in units:
                            selector=next(x[2] for x in CASES if x[0]==name);return snap['appearance']['controls'][selector[1:]]['output']==display+units[name]
                        return True
                    def observed_css(snap,key):
                        return snap['appearance']['dataset'][key.split('.',1)[1]] if key.startswith('dataset.') else snap['appearance']['vars'][key]
                    def action_ok(events,action,selector):
                        if action.startswith('Arrow'):return any(e['type']=='keydown' and e['key']==action and e['trusted'] and '#'+e['id']==selector for e in events) and any(e['type']=='input' and '#'+e['id']==selector for e in events)
                        if action=='click':return any(e['type']=='click' and e['dataValue']=='spacious' and e['trusted'] for e in events)
                        if action=='select':return any(e['type']=='change' and '#'+e['id']==selector for e in events)
                        if action=='keyboard-text':return any(e['type']=='input' and e['skinHex']=='accent' and e['trusted'] for e in events) and any(e['type']=='change' and e['skinHex']=='accent' for e in events)
                        if action=='native-color-dom-fill':return any(e['type']=='input' and e['id']=='skinBrand' for e in events)
                        return False
                    try:
                        response=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000);report['dashboardCsp']=response.headers.get('content-security-policy','')
                        check('actual_strict_production_csp_unchanged',report['dashboardCsp']==guard.CSP)
                        page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline' && document.querySelector('#metricEngine')?.textContent==='在线'",timeout=12000)
                        page.evaluate('document.fonts.ready')
                        check('actual_dashboard_reads_authorized_fixture_api',all(any(r['path']==p and r['status']==200 for r in net['apiReads']) for p in ('/v1/status','/v1/jobs')))
                        page.locator('#skinStudioButton').click();page.wait_for_function("document.querySelector('#skinStudioRoot')?.getAttribute('aria-hidden')==='false'")
                        page.evaluate("""()=>{window.__r131AppearanceEvents=[];for(const type of ['keydown','keyup','input','change','click','pointerdown','pointerup','pointercancel','blur'])document.addEventListener(type,e=>{const n=e.target.closest?.('button,input,select');if(!n||!n.closest('#skinStudioRoot'))return;window.__r131AppearanceEvents.push({type:e.type,id:n.id||'',key:e.key||'',trusted:e.isTrusted,pointerId:e.pointerId??null,buttons:e.buttons??null,repeat:e.repeat??false,value:n.value??null,dataValue:n.dataset.value??null,skinHex:n.dataset.skinHex??null,skinColor:n.dataset.skinColor??null})},true)}""")
                        for name,tab,selector,action,path,new,display,css_key,css_expected in CASES:
                            light,prior,prior_saved=prep_baseline(tab)
                            check(name+'_actual_distinct_prior_preset_and_immediate_baseline',light['state']['id']=='workbench-light' and light['state']!=prior['state'] and prior['state']==JADE and prior_saved==prior['state'])
                            control=page.locator(selector);control.scroll_into_view_if_needed();assert control.is_visible() and control.is_enabled(),selector
                            clear_events()
                            if action.startswith('Arrow'):control.focus();control.press(action)
                            elif action=='click':control.click()
                            elif action=='select':control.select_option(new)
                            elif action=='keyboard-text':
                                control.focus();control.press('Control+a');control.press_sequentially(new);control.press('Tab')
                            elif action=='native-color-dom-fill':
                                # Supported actual browser form-control fill;
                                # this is not a physical OS color picker claim.
                                control.fill(new.lower())
                            else:raise AssertionError(action)
                            changed=snapshot();changed_events=action_events();changed_saved=persisted(changed['state'])
                            expected=copy.deepcopy(prior['state']);set_path(expected,path,new);expected['id']='custom'
                            if name!='wallpaper-position':expected['customName']='自定义皮肤'
                            target_pass=(get_path(changed['state'],path)==new and changed['state']==expected)
                            check(name+'_actual_single_control_changed_only_expected_state',target_pass)
                            check(name+'_actual_control_event_observed',action_ok(changed_events,action,selector))
                            check(name+'_actual_control_value_and_css_applied',actual_value(changed,name,path)==display and observed_css(changed,css_key)==css_expected and expected_control_output(changed,name,path,display))
                            check(name+'_actual_changed_state_persisted',changed_saved==changed['state'] and changed_saved==expected)
                            shot(page,f'{name}-actual-changed.png')
                            clear_events();page.locator('#skinUndoButton').click();restored=snapshot();undo_events=action_events();restored_saved=persisted(restored['state'])
                            check(name+'_actual_undo_button_clicked',any(e['type']=='click' and e['id']=='skinUndoButton' and e['trusted'] for e in undo_events))
                            check(name+'_actual_undo_restores_exact_immediate_whole_state',restored['state']==prior['state'])
                            check(name+'_actual_undo_restores_all_rendered_appearance_and_controls',restored['appearance']==prior['appearance'])
                            check(name+'_actual_undo_persists_exact_immediate_whole_state',restored_saved==prior_saved==prior['state'])
                            shot(page,f'{name}-actual-undo.png')
                            report['scenes'][name]={'target':{'selector':selector,'path':path,'action':action,'expected':new,'display':display,'cssKey':css_key,'cssExpected':css_expected},
                                'actualEarlierPreset':light,'immediateBefore':prior,'immediateBeforePersisted':prior_saved,'afterChange':changed,'afterChangePersisted':changed_saved,'expectedAfterChange':expected,'changeEvents':changed_events,
                                'afterUndo':restored,'afterUndoPersisted':restored_saved,'undoEvents':undo_events,'unexpectedChangeDiff':differences(expected,changed['state']),
                                'undoStateDiff':differences(prior['state'],restored['state']),'undoAppearanceDiff':differences(prior['appearance'],restored['appearance']),
                                'undoWasStaleEarlierPreset':restored['state']==light['state']}
                        # Real pointer drag must be one undo gesture, not many
                        # snapshots of individual input events. The native
                        # track is measured and the pointer actually moves.
                        light,prior,prior_saved=prep_baseline('customize')
                        radius=page.locator('#skinRadius');radius.scroll_into_view_if_needed();box=radius.bounding_box();assert box and box['width']>=100
                        min_value,max_value=int(radius.get_attribute('min')),int(radius.get_attribute('max'))
                        start_value=int(radius.input_value());assert (min_value,max_value,start_value)==(4,24,9)
                        # Native Chromium range thumb center, accounting for
                        # its ordinary ~16px track end insets. Use the actual
                        # pointer events and input sequence below as the gate.
                        start_x=box['x']+8+(box['width']-16)*(start_value-min_value)/(max_value-min_value)
                        end_x=box['x']+box['width']-9;y=box['y']+box['height']/2
                        clear_events();page.mouse.move(start_x,y);page.mouse.down();page.mouse.move(end_x,y,steps=12);page.mouse.up()
                        dragged=snapshot();drag_events=action_events();drag_saved=persisted(dragged['state'])
                        inputs=[e for e in drag_events if e['id']=='skinRadius' and e['type']=='input'];downs=[e for e in drag_events if e['id']=='skinRadius' and e['type']=='pointerdown'];ups=[e for e in drag_events if e['id']=='skinRadius' and e['type']=='pointerup']
                        final=int(radius.input_value());expected=copy.deepcopy(prior['state']);expected.update(radius=final,id='custom',customName='自定义皮肤')
                        check('drag_actual_one_trusted_pointer_gesture_multiple_distinct_input_values',len(downs)==len(ups)==1 and downs[0]['trusted'] and ups[0]['trusted']
                              and downs[0]['pointerId']==ups[0]['pointerId'] and len({e['value'] for e in inputs})>=4 and all(e['trusted'] for e in inputs)
                              and any(e['id']=='skinRadius' and e['type']=='change' for e in drag_events) and final>=20)
                        check('drag_actual_final_state_only_radius_changed_and_persisted',dragged['state']==expected==drag_saved
                              and dragged['appearance']['vars']['--gle-radius']==f'{final}px' and dragged['appearance']['controls']['skinRadius']['output']==f'{final}px')
                        shot(page,'drag-actual-changed.png');clear_events();page.locator('#skinUndoButton').click();drag_undo=snapshot();drag_undo_events=action_events();drag_undo_saved=persisted(drag_undo['state'])
                        check('drag_actual_undo_restores_entire_pre_gesture_state',drag_undo['state']==prior['state'] and any(e['type']=='click' and e['id']=='skinUndoButton' and e['trusted'] for e in drag_undo_events))
                        check('drag_actual_undo_restores_all_pre_gesture_appearance_and_persistence',drag_undo['appearance']==prior['appearance'] and drag_undo_saved==prior_saved==prior['state'])
                        shot(page,'drag-actual-undo.png');report['dragScene']={'box':box,'pointerStart':[start_x,y],'pointerEnd':[end_x,y],'before':prior,'after':dragged,'events':drag_events,'afterUndo':drag_undo,'undoEvents':drag_undo_events,'undoPersisted':drag_undo_saved,'undoStateDiff':differences(prior['state'],drag_undo['state'])}

                        # Independent keyboard changes are two separate edits;
                        # a no-op key at the range bound must not erase the
                        # last meaningful change's single undo snapshot.
                        light,prior,prior_saved=prep_baseline('customize');radius=page.locator('#skinRadius');radius.focus();clear_events();radius.press('ArrowRight');step_one=snapshot();persisted(step_one['state']);radius.press('ArrowRight');step_two=snapshot();step_events=action_events();persisted(step_two['state'])
                        first=copy.deepcopy(prior['state']);first.update(radius=10,id='custom',customName='自定义皮肤');second=copy.deepcopy(first);second['radius']=11
                        check('keyboard_actual_two_independent_trusted_steps',step_one['state']==first and step_two['state']==second and len([e for e in step_events if e['type']=='keydown' and e['id']=='skinRadius' and e['key']=='ArrowRight' and e['trusted']])==2)
                        page.locator('#skinUndoButton').click();step_undo=snapshot();step_undo_saved=persisted(step_undo['state'])
                        check('keyboard_actual_undo_restores_first_step_not_older_preset',step_undo['state']==step_one['state'] and step_undo['appearance']==step_one['appearance'] and step_undo_saved==step_one['state'])
                        radius.focus();radius.press('End');bound=snapshot();bound_saved=persisted(bound['state']);clear_events();radius.press('End');no_op_bound=snapshot();bound_events=action_events()
                        check('keyboard_noop_at_bound_preserves_exact_current_state',bound['state']['radius']==24 and no_op_bound==bound and any(e['type']=='keydown' and e['id']=='skinRadius' and e['key']=='End' and e['trusted'] for e in bound_events) and not any(e['type']=='input' and e['id']=='skinRadius' for e in bound_events))
                        page.locator('#skinUndoButton').click();bound_undo=snapshot();bound_undo_saved=persisted(bound_undo['state'])
                        check('keyboard_noop_at_bound_does_not_consume_last_meaningful_undo',bound_undo['state']==step_one['state'] and bound_undo['appearance']==step_one['appearance'] and bound_undo_saved==step_one['state'])
                        report['keyboardScene']={'before':prior,'first':step_one,'second':step_two,'events':step_events,'afterUndo':step_undo,'bound':bound,'boundPersisted':bound_saved,'boundNoop':no_op_bound,'boundEvents':bound_events,'boundUndo':bound_undo}

                        # An explicitly attempted invalid or identical edit
                        # must not overwrite an unrelated previously valid
                        # edit's undo snapshot.
                        light,prior,prior_saved=prep_baseline('customize');page.locator('#skinDensity [data-value="spacious"]').click();meaningful=snapshot();meaningful_saved=persisted(meaningful['state']);no_op_evidence=[]
                        def observe_noop(label,operation,event_predicate):
                            clear_events();operation();observed=snapshot();events=action_events();saved=persisted(observed['state'])
                            no_op_evidence.append({'name':label,'state':observed,'events':events,'persisted':saved})
                            check(f'noop_{label}_actual_operation_and_entire_state_unchanged',event_predicate(events) and observed==meaningful and saved==meaningful_saved)
                        observe_noop('selected_density',lambda:page.locator('#skinDensity [data-value="spacious"]').click(),lambda ev:any(e['type']=='click' and e['trusted'] and e['dataValue']=='spacious' for e in ev))
                        def type_hex(value):
                            control=page.locator('[data-skin-hex="accent"]');control.focus();control.press('Control+a');control.press_sequentially(value);control.press('Tab')
                        observe_noop('invalid_hex',lambda:type_hex('nothex'),lambda ev:any(e['skinHex']=='accent' and e['type']=='change' and e['trusted'] for e in ev))
                        # Same color expressed with lower-case hex: real change
                        # event, same normalized product value.
                        observe_noop('identical_hex',lambda:type_hex(meaningful['state']['accent'].lower()),lambda ev:any(e['skinHex']=='accent' and e['type']=='change' and e['trusted'] for e in ev))
                        observe_noop('identical_native_color',lambda:page.locator('#skinBrand').fill(meaningful['state']['brand'].lower()),lambda ev:any(e['id']=='skinBrand' and e['type']=='input' for e in ev))
                        observe_noop('identical_font',lambda:page.locator('#skinFontFamily').select_option(meaningful['state']['fontFamily']),lambda ev:any(e['id']=='skinFontFamily' and e['type']=='change' for e in ev))
                        select_tab('background');observe_noop('identical_position',lambda:page.locator('#skinWallpaperPosition').select_option(meaningful['state']['background']['position']),lambda ev:any(e['id']=='skinWallpaperPosition' and e['type']=='change' for e in ev))
                        page.locator('#skinUndoButton').click();noops_undo=snapshot();noops_saved=persisted(noops_undo['state'])
                        check('noop_invalid_identical_operations_preserve_last_meaningful_undo',meaningful['state']['density']=='spacious' and noops_undo['state']==prior['state'] and noops_undo['appearance']==prior['appearance'] and noops_saved==prior_saved==prior['state'])
                        shot(page,'noop-invalid-actual-undo.png');report['noOpScene']={'before':prior,'meaningful':meaningful,'evidence':no_op_evidence,'afterUndo':noops_undo,'afterUndoPersisted':noops_saved}
                        page.locator('button[data-skin-close]').click();page.wait_for_function("document.querySelector('#skinStudioRoot')?.getAttribute('aria-hidden')==='true'")
                        check('actual_close_restores_originating_focus',page.locator('#skinStudioButton').evaluate('n=>document.activeElement===n'))
                        # Read isolated helper diagnostic before closing context.
                        net['preNativeFetchIsolation']=page.evaluate('window.__r130FixtureNetworkReadback()')
                        net['offlineHelperState']={'state':page.locator('#previewHelperState').get_attribute('data-state'),'text':page.locator('#previewHelperState').inner_text()}
                    finally:
                        context.close();browser.close()
                obs=net['preNativeFetchIsolation'];attempts=obs['probeAttempts']
                expected_probe={'method':'GET','origin':guard.HELPER,'path':'/health','hasQuery':False,'hasHash':False,'previewHeader':'1','headerNames':['x-galaxy-preview'],'cache':'no-store','framePath':'/dashboard/','interceptedBeforeNativeFetch':True}
                check('exact_helper_logical_attempt_stopped_before_native_fetch',len(attempts)==1 and {k:v for k,v in attempts[0].items() if k!='stack'}==expected_probe and 'helperHealth' in attempts[0]['stack'] and '/dashboard/galaxy-v16.js' in attempts[0]['stack'] and net['offlineHelperState']=={'state':'offline','text':'解析服务未启动'})
                check('zero_nonfixture_browser_network_or_mutations',not obs['unexpectedAttempts'] and not any(net[k] for k in ('blockedRoutes','nonOwnedFailures','nonOwnedResponses','cdpNonOwnedRequests','cdpNonOwnedResponses','cdpNonOwnedFailures')) and not runtime.list_jobs() and not list(downloads.iterdir()))
                check('no_browser_page_errors',not report['pageErrors'])
                check('no_csp_violations',not report['cspErrors'])
            finally:
                runtime.stop();server.shutdown();server.server_close();thread.join(timeout=4)
        report['sourceAfter']=guard.identity(source);check('source_unchanged',report['sourceAfter']==before);report['passed']=all(report['checks'].values())
    except BaseException:
        import traceback;report['exception']=traceback.format_exc();raise
    finally:
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);raise SystemExit(run(p.parse_args()))
