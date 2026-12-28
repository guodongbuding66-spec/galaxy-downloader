"""Actual Chromium Skin Studio modal keyboard continuity on the local dashboard.

No GUI is started by importing this module. Run only under the root's exclusive
browser slot on the exact frozen source. Uses actual browser mouse clicks and
keyboard input, no programmatic focus, synthetic key events, or product edits.
Fixtures are empty owned local directories and the real authorized dashboard API.
The unrelated preview helper is rejected before native fetch; the helper itself
is not under test. Windows and mobile hardware are not under test.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlsplit

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self' http://127.0.0.1:17837; "
       "img-src 'self' data: https:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
TOKEN = 'owned-r131-skin-modal-fixture'
HELPER = 'http://127.0.0.1:17837'

# Independent library Tab-order contract from actual shipped markup. Every item
# is traversed by real input, not enumerated from product trapFocus().
LIBRARY_ORDER = [
    'id:skinUndoButton', 'close',
    *('tab:' + v for v in ('library','customize','background','share')),
    *('filter:' + v for v in ('all','neutral','green','blue','warm','purple','mono')),
    *('preset:' + v for v in ('workbench-light','studio-graphite','obsidian-jade',
                              'titanium-fog','carbon-copper','plum-ink',
                              'arctic-ink','moss-studio','mono-pro')),
]
ENTRIES = {
    'top': ('#skinStudioButton', 'skinStudioButton', '外观', 'dashboardView'),
    'settings': ('#openSkinStudioSettings','openSkinStudioSettings','打开皮肤工作室','settingsView'),
}

def identity(source):
    def git(*args): return subprocess.check_output(['git','-C',str(source),*args],text=True).strip()
    return {'commit':git('rev-parse','HEAD'),'tree':git('rev-parse','HEAD^{tree}'),'clean':not bool(git('status','--porcelain'))}


def install_isolation(context, page, origin, net):
    """R129-proven pre-fetch isolation; the helper is explicitly not tested."""
    def route_owned(route):
        req=route.request;u=urlsplit(req.url)
        if (f'{u.scheme}://{u.netloc}'==origin and req.method in ('GET','HEAD')) or u.scheme=='data':route.continue_()
        else:
            net['blockedRoutes'].append({'method':req.method,'origin':f'{u.scheme}://{u.netloc}','path':u.path});route.abort()
    context.route('**/*',route_owned)
    context.add_init_script(f"sessionStorage.setItem('galaxy.headless.token',{json.dumps(TOKEN)})")
    context.add_init_script("""(() => {
      const owned=OWNED_ORIGIN,helper=HELPER_ORIGIN,originalFetch=window.fetch.bind(window);
      const probeAttempts=[],unexpectedAttempts=[];
      Object.defineProperty(window,'__r130FixtureNetworkReadback',{value:()=>({probeAttempts:probeAttempts.slice(),unexpectedAttempts:unexpectedAttempts.slice()}),configurable:false,writable:false});
      window.fetch=function(input,init){
        const req=input instanceof Request?input:null;let u;
        try{u=new URL(req?req.url:String(input),location.href)}catch{unexpectedAttempts.push({reason:'invalid fetch URL'});return Promise.reject(new TypeError('Fixture network guard rejected invalid URL'));}
        if(u.origin===owned||u.protocol==='data:')return originalFetch(input,init);
        const method=String(init?.method??req?.method??'GET').toUpperCase(),headers=new Headers(init?.headers??req?.headers??{});
        const detail={origin:u.origin,path:u.pathname,hasQuery:!!u.search,hasHash:!!u.hash,method,previewHeader:headers.get('x-galaxy-preview'),headerNames:[...headers.keys()],cache:init?.cache??req?.cache??null,framePath:location.pathname};
        const exact=u.origin===helper&&u.pathname==='/health'&&!u.search&&!u.hash&&method==='GET'&&headers.get('x-galaxy-preview')==='1'&&detail.headerNames.length===1&&detail.cache==='no-store'&&init?.body==null;
        if(exact){probeAttempts.push({...detail,interceptedBeforeNativeFetch:true,stack:String(new Error().stack||'')});return Promise.reject(new TypeError('Fixture local preview helper intentionally offline'));}
        unexpectedAttempts.push(detail);return Promise.reject(new TypeError('Fixture network guard rejected non-owned fetch'));
      };
    })();""".replace('OWNED_ORIGIN',json.dumps(origin)).replace('HELPER_ORIGIN',json.dumps(HELPER)))
    def request_failed(req):
        u=urlsplit(req.url)
        if f'{u.scheme}://{u.netloc}'!=origin and u.scheme!='data':net['nonOwnedFailures'].append({'method':req.method,'origin':f'{u.scheme}://{u.netloc}','path':u.path,'failure':req.failure})
    page.on('requestfailed',request_failed)
    def response(res):
        u=urlsplit(res.url)
        if f'{u.scheme}://{u.netloc}'==origin and u.path.startswith('/v1/'):net['apiReads'].append({'path':u.path,'status':res.status})
        elif f'{u.scheme}://{u.netloc}'!=origin and u.scheme!='data':net['nonOwnedResponses'].append({'origin':f'{u.scheme}://{u.netloc}','path':u.path,'status':res.status})
    page.on('response',response)
    cdp=context.new_cdp_session(page);cdp.send('Network.enable')
    # Fail before navigation rather than use a weaker fallback.
    cdp.send('Network.setBlockedURLs',{'urls':[HELPER+'/*']})
    nonowned={}
    def cdp_request(event):
        req=event['request'];u=urlsplit(req['url'])
        if f'{u.scheme}://{u.netloc}'==origin or u.scheme=='data':return
        item={'method':req.get('method'),'origin':f'{u.scheme}://{u.netloc}','path':u.path,'type':event.get('initiator',{}).get('type')}
        nonowned[event['requestId']]=item;net['cdpNonOwnedRequests'].append(item)
    def cdp_response(event):
        res=event['response'];u=urlsplit(res['url'])
        if f'{u.scheme}://{u.netloc}'!=origin and u.scheme!='data':net['cdpNonOwnedResponses'].append({'origin':f'{u.scheme}://{u.netloc}','path':u.path,'status':res['status']})
    def cdp_failure(event):
        if event.get('requestId') in nonowned:net['cdpNonOwnedFailures'].append({**nonowned[event['requestId']],'error':event.get('errorText')})
    cdp.on('Network.requestWillBeSent',cdp_request);cdp.on('Network.responseReceived',cdp_response);cdp.on('Network.loadingFailed',cdp_failure)
    return cdp



# Read-only DOM observations and input telemetry: no event dispatch, no focus(),
# no product function invocation, no mocked click/keydown, no style mutation.
OBSERVE_INPUT = """() => {
  const trace=[];
  const keyOf=n=>{
    if(!n)return '<none>';
    if(n.id)return 'id:'+n.id;
    if(n.matches?.('button[data-skin-close]'))return 'close';
    for(const k of ['tab','filter','preset','background'])
      if(n.hasAttribute?.('data-skin-'+k))return k+':'+n.getAttribute('data-skin-'+k);
    return (n.tagName||'<none>').toLowerCase();
  };
  document.addEventListener('focusin',e=>{
    trace.push({kind:'focusin',target:keyOf(e.target),trusted:e.isTrusted});
  },{capture:true,passive:true});
  document.addEventListener('keydown',e=>{
    const item={kind:'keydown',key:e.key,ctrl:e.ctrlKey,shift:e.shiftKey,
      meta:e.metaKey,target:keyOf(e.target),trusted:e.isTrusted};
    trace.push(item);
    queueMicrotask(()=>{item.defaultPrevented=e.defaultPrevented});
  },{capture:true,passive:true});
  document.addEventListener('click',e=>{
    trace.push({kind:'click',target:keyOf(e.target.closest?.('button')||e.target),trusted:e.isTrusted});
  },{capture:true,passive:true});
  Object.defineProperty(window,'__r131ModalTelemetry',{value:()=>trace.slice(),writable:false,configurable:false});
}"""

READ_WIDGET = """() => {
  const root=document.querySelector('#skinStudioRoot');
  const modal=root?.querySelector('[role=dialog]');
  const active=document.activeElement;
  const visible=n=>!!n&&n.getClientRects().length>0&&getComputedStyle(n).visibility==='visible'&&getComputedStyle(n).display!=='none';
  const keyOf=n=>{
    if(!n)return '<none>';
    if(n.id)return 'id:'+n.id;
    if(n.matches?.('button[data-skin-close]'))return 'close';
    for(const k of ['tab','filter','preset','background'])
      if(n.hasAttribute?.('data-skin-'+k))return k+':'+n.getAttribute('data-skin-'+k);
    return (n.tagName||'<none>').toLowerCase();
  };
  const r=active?.getBoundingClientRect(),dr=modal?.getBoundingClientRect();
  return {
    open:root?.classList.contains('is-open')??false,rootHidden:root?.getAttribute('aria-hidden')??null,
    modalVisible:visible(modal),ariaModal:modal?.getAttribute('aria-modal')??null,
    label:document.getElementById(modal?.getAttribute('aria-labelledby'))?.textContent?.trim()??null,
    bodyOpen:document.body.classList.contains('skin-drawer-open'),
    focus:keyOf(active),focusInside:!!modal?.contains(active),focusVisible:visible(active),
    activeRect:r?{x:r.x,y:r.y,w:r.width,h:r.height}:null,
    modalRect:dr?{x:dr.x,y:dr.y,w:dr.width,h:dr.height}:null,
    activeTab:modal?.querySelector('.skin-tab.is-active')?.getAttribute('data-skin-tab')??null,
    viewTitle:document.getElementById('viewTitle')?.textContent?.trim()??null,
    dashboardVisible:visible(document.getElementById('dashboardView')),
    settingsVisible:visible(document.getElementById('settingsView')),
    activeNav:[...document.querySelectorAll('.sidebar nav .nav-item.is-active')].map(n=>n.textContent.trim()),
    pathname:location.pathname,search:location.search,hash:location.hash,
    viewport:[innerWidth,innerHeight],
  };
}"""


def run(args):
    source=args.source.resolve()
    before=identity(source)
    assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True},before
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    report={'scope':__doc__,'sourceBefore':before,'viewport':[args.width,args.height],
            'checks':{},'scenarios':{},'screenshots':[],'pageErrors':[],'cspErrors':[],
            'mainFrameNavigations':[],'popupCount':0,'passed':False}
    net={k:[] for k in ('blockedRoutes','nonOwnedFailures','nonOwnedResponses','cdpNonOwnedRequests',
                         'cdpNonOwnedResponses','cdpNonOwnedFailures','apiReads')}
    report['network']=net

    def check(name, condition):
        assert name not in report['checks'],name
        report['checks'][name]=bool(condition)
        print('PASS' if condition else 'FAIL',name,flush=True)

    def save(name,data):
        (out/name).write_bytes(data)
        report['screenshots'].append({'name':name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})

    def same_view(before,after):
        return all(before[k]==after[k] for k in ('viewTitle','dashboardVisible','settingsVisible',
                                                  'activeNav','pathname','search','hash'))

    def is_open(obs):
        return obs['open'] and obs['rootHidden']=='false' and obs['modalVisible'] and obs['ariaModal']=='true' and obs['label']=='皮肤工作室' and obs['bodyOpen']

    def inside(obs):
        return obs['focusInside'] and obs['focusVisible']

    def is_closed(obs):
        return not obs['open'] and obs['rootHidden']=='true' and not obs['modalVisible'] and not obs['bodyOpen']

    def trusted(trace, key, ctrl=False, shift=False):
        return sum(1 for e in trace if e['kind']=='keydown' and e['key'].lower()==key.lower()
                   and e['ctrl']==ctrl and e['shift']==shift and not e['meta'] and e['trusted'])

    try:
        with tempfile.TemporaryDirectory(prefix='owned-r131-skin-modal-') as tmp:
            base=Path(tmp)
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base/'runtime'))
            for key,name in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),
                             ('XDG_DATA_HOME','data-home'),('XDG_STATE_HOME','state-home'),('XDG_RUNTIME_DIR','xdg-runtime')):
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
            runtime=HeadlessRuntime(downloads,max_queue_size=2)
            media=HeadlessMediaApi(downloads,context=HeadlessMediaContext(program,state,downloads))
            server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',media)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            origin=f'http://127.0.0.1:{server.server_port}'
            net['ownedOrigin']=origin;net['helperScope']='exact logical GET/health rejected before native fetch; not a real helper test'
            from playwright.sync_api import sync_playwright
            try:
                with sync_playwright() as pw:
                    proxy='http://127.0.0.1:9';bypass='<-loopback>;'+urlsplit(origin).netloc
                    launch={'headless':True,'chromium_sandbox':True,
                            'args':['--disable-background-networking','--disable-sync','--disable-component-update',
                                    '--disable-domain-reliability','--no-first-run',
                                    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1',
                                    '--proxy-server='+proxy,'--proxy-bypass-list='+bypass]}
                    if args.chromium:launch['executable_path']=str(args.chromium.resolve())
                    browser=pw.chromium.launch(**launch)
                    context=browser.new_context(viewport={'width':args.width,'height':args.height},device_scale_factor=1,
                                                color_scheme='light',reduced_motion='reduce',service_workers='block')
                    page=context.new_page();page.set_default_timeout(8000)
                    cdp=install_isolation(context,page,origin,net)
                    page.on('pageerror',lambda e:report['pageErrors'].append(str(e).replace(TOKEN,'<fixture-token>')))
                    def console(msg):
                        if msg.type=='error' and 'Content Security Policy' in msg.text:
                            report['cspErrors'].append({'text':msg.text.replace(TOKEN,'<fixture-token>')[:600],'location':msg.location})
                    page.on('console',console)
                    def nav(frame):
                        if frame==page.main_frame:report['mainFrameNavigations'].append(frame.url)
                    page.on('framenavigated',nav)
                    def popup(window):
                        report['popupCount']+=1;window.close()
                    page.on('popup',popup)

                    def ui():return page.evaluate(READ_WIDGET)
                    def trace():return page.evaluate('window.__r131ModalTelemetry()')
                    def settle():
                        # Shipped drawer schedules initial focus in a 20ms timer;
                        # allow it and the Ctrl+L requestAnimationFrame to settle,
                        # without waiting for the expected/pass condition.
                        page.wait_for_timeout(120)
                        page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
                    def key(value):
                        page.keyboard.press(value);settle();return ui()
                    def shot(name):save(name,page.screenshot(timeout=12000))

                    def go(entry):
                        # Intentional physical navigation only between scenarios,
                        # including after a failing shortcut that changed the view.
                        selector='[data-view="dashboard"]' if entry=='top' else '[data-settings-view="settings"]'
                        wanted='#'+ENTRIES[entry][3]
                        page.locator(selector).click()
                        page.locator(wanted).wait_for(state='visible')
                        settle()
                        return ui()

                    def open_entry(entry,prefix):
                        selector,id_,label,view=ENTRIES[entry]
                        pre=go(entry)
                        action=page.locator(selector)
                        check(prefix+'_entry_role_name_visible',
                              page.get_by_role('button',name=label,exact=True).count()==1 and action.is_visible()
                              and (pre['dashboardVisible'] if entry=='top' else pre['settingsVisible']))
                        mark=len(trace())
                        action.click();settle();opened=ui()
                        e={'before':pre,'opened':opened,'openInput':trace()[mark:]}
                        report['scenarios'][prefix]=e
                        check(prefix+'_trusted_actual_entry_click',any(t['kind']=='click' and t['target']=='id:'+id_ and t['trusted'] for t in e['openInput']))
                        check(prefix+'_opens_named_visible_modal_without_view_change',is_open(opened) and same_view(pre,opened))
                        check(prefix+'_real_initial_focus_inside_active_library',inside(opened) and opened['activeTab']=='library' and opened['focus'] in LIBRARY_ORDER)
                        return pre,e

                    def close_and_check(prefix,entry,pre,e,method):
                        mark=len(trace())
                        if method=='button':
                            page.get_by_role('button',name='关闭',exact=True).and_(page.locator('#skinStudioRoot button[data-skin-close]')).click()
                            settle();closed=ui()
                            input_trace=trace()[mark:]
                            actual=any(t['kind']=='click' and t['target']=='close' and t['trusted'] for t in input_trace)
                        else:
                            closed=key('Escape');input_trace=trace()[mark:];actual=trusted(input_trace,'Escape')==1
                        e['closed']=closed;e['closeInput']=input_trace;e['closeMethod']=method
                        check(prefix+'_trusted_actual_close_input',actual)
                        check(prefix+'_close_really_hides_modal',is_closed(closed))
                        # Exact original element, not merely some arbitrary
                        # button or a stale hidden node inside the closed drawer.
                        check(prefix+'_close_restores_exact_origin',closed['focus']=='id:'+ENTRIES[entry][1] and closed['focusVisible'] and not closed['focusInside'])
                        check(prefix+'_close_preserves_origin_view',same_view(pre,closed))
                        shot(prefix+'-closed.png')

                    try:
                        response=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000)
                        report['dashboardCsp']=response.headers.get('content-security-policy','')
                        check('actual_strict_production_csp_unchanged',report['dashboardCsp']==CSP)
                        page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline' && document.querySelector('#metricEngine')?.textContent==='在线'",timeout=12000)
                        page.evaluate('document.fonts.ready')
                        page.locator('#skinStudioButton').wait_for(state='visible')
                        page.evaluate(OBSERVE_INPUT)
                        check('actual_dashboard_reads_authorized_fixture_api',all(any(r['path']==p and r['status']==200 for r in net['apiReads']) for p in ('/v1/status','/v1/jobs')))
                        check('fresh_modal_is_closed',is_closed(ui()))
                        for entry in ('top','settings'):
                            # Scenario 1: full visible theme-library cycle in
                            # each direction, actual pointer close.
                            prefix=entry+'-tab-cycle'
                            pre,e=open_entry(entry,prefix);shot(prefix+'-open.png')
                            start=e['opened']['focus']
                            i=LIBRARY_ORDER.index(start) if start in LIBRARY_ORDER else -1
                            mark=len(trace());forward=[]
                            for _ in LIBRARY_ORDER:forward.append(key('Tab'))
                            forward_trace=trace()[mark:]
                            end=forward[-1]['focus'];j=LIBRARY_ORDER.index(end) if end in LIBRARY_ORDER else -1
                            mark=len(trace());reverse=[]
                            for _ in LIBRARY_ORDER:reverse.append(key('Shift+Tab'))
                            reverse_trace=trace()[mark:]
                            e['forward']=forward;e['reverse']=reverse;e['forwardInput']=forward_trace;e['reverseInput']=reverse_trace
                            want_forward=[LIBRARY_ORDER[(i+k)%len(LIBRARY_ORDER)] for k in range(1,len(LIBRARY_ORDER)+1)]
                            want_reverse=[LIBRARY_ORDER[(j-k)%len(LIBRARY_ORDER)] for k in range(1,len(LIBRARY_ORDER)+1)]
                            check(prefix+'_trusted_full_tab_sequence',trusted(forward_trace,'Tab')==len(LIBRARY_ORDER))
                            check(prefix+'_forward_focus_stays_inside_and_full_order_wraps',i>=0 and [x['focus'] for x in forward]==want_forward and all(is_open(x) and inside(x) and same_view(pre,x) for x in forward))
                            check(prefix+'_trusted_full_shift_tab_sequence',trusted(reverse_trace,'Tab',shift=True)==len(LIBRARY_ORDER))
                            check(prefix+'_reverse_focus_stays_inside_and_full_order_wraps',j>=0 and [x['focus'] for x in reverse]==want_reverse and all(is_open(x) and inside(x) and same_view(pre,x) for x in reverse))
                            shot(prefix+'-after-keyboard.png')
                            close_and_check(prefix,entry,pre,e,'button')

                            # Scenario 2: actual repeated global shortcut from
                            # a modal-owned control. Idempotence is judged by
                            # one open modal, focus containment and origin
                            # preservation on Escape, not an assumed toggle UX.
                            prefix=entry+'-repeat-shortcut'
                            pre,e=open_entry(entry,prefix)
                            mark=len(trace());tabbed=key('Tab')
                            e['beforeRepeat']=tabbed;e['preRepeatInput']=trace()[mark:]
                            check(prefix+'_repeat_precondition_actual_interior_focus',inside(tabbed) and is_open(tabbed) and trusted(e['preRepeatInput'],'Tab')==1)
                            mark=len(trace());first=key('Control+Shift+P');second=key('Control+Shift+P')
                            e['repeatStates']=[first,second];e['repeatInput']=trace()[mark:]
                            check(prefix+'_trusted_two_ctrl_shift_p_keys',trusted(e['repeatInput'],'p',ctrl=True,shift=True)==2)
                            check(prefix+'_repeated_open_keeps_one_modal_focus_and_view',
                                  page.locator('#skinStudioRoot').count()==1 and all(is_open(x) and inside(x) and same_view(pre,x) for x in (first,second)))
                            shot(prefix+'-repeated.png')
                            close_and_check(prefix,entry,pre,e,'escape')

                            # Scenario 3: global quick-entry shortcut must not
                            # move focus or switch the underlying Settings
                            # view while the explicitly modal drawer is open.
                            prefix=entry+'-ctrl-l'
                            pre,e=open_entry(entry,prefix)
                            mark=len(trace());after=key('Control+l')
                            e['afterCtrlL']=after;e['ctrlLInput']=trace()[mark:]
                            check(prefix+'_trusted_ctrl_l_key',trusted(e['ctrlLInput'],'l',ctrl=True)==1)
                            check(prefix+'_ctrl_l_does_not_escape_modal_focus',is_open(after) and inside(after))
                            check(prefix+'_ctrl_l_does_not_navigate_underlying_view',same_view(pre,after))
                            shot(prefix+'-after-key.png')
                            # This deliberately attempts Escape from wherever the
                            # real shortcut left focus, exposing a stale opener.
                            close_and_check(prefix,entry,pre,e,'escape')

                        # Positive control: the application's established Ctrl+L
                        # shortcut remains useful with the modal closed.
                        pre=go('settings');mark=len(trace());after=key('Control+l')
                        report['scenarios']['closed-ctrl-l-control']={'before':pre,'after':after,'input':trace()[mark:]}
                        check('closed_ctrl_l_trusted_control',trusted(report['scenarios']['closed-ctrl-l-control']['input'],'l',ctrl=True)==1)
                        check('closed_ctrl_l_preserves_original_quick_entry',is_closed(after) and after['dashboardVisible'] and not after['settingsVisible'] and after['focus']=='id:quickSourceUrl' and after['focusVisible'])
                        shot('closed-ctrl-l-control.png')
                        check('same_owned_document_no_navigation_or_popup',report['mainFrameNavigations']==[origin+'/dashboard/'] and page.url==origin+'/dashboard/' and report['popupCount']==0)
                        net['preNativeFetchIsolation']=page.evaluate('window.__r130FixtureNetworkReadback()')
                        net['offlineHelperState']={'state':page.locator('#previewHelperState').get_attribute('data-state'),'text':page.locator('#previewHelperState').inner_text()}
                        report['inputTelemetry']=trace()
                    finally:
                        context.close();browser.close()
                observed=net['preNativeFetchIsolation'];attempts=observed['probeAttempts']
                expect={'method':'GET','origin':HELPER,'path':'/health','hasQuery':False,'hasHash':False,
                        'previewHeader':'1','headerNames':['x-galaxy-preview'],'cache':'no-store','framePath':'/dashboard/','interceptedBeforeNativeFetch':True}
                check('exact_helper_logical_attempt_stopped_before_native_fetch',len(attempts)==1 and {k:v for k,v in attempts[0].items() if k!='stack'}==expect and 'helperHealth' in attempts[0]['stack'] and '/dashboard/galaxy-v16.js' in attempts[0]['stack'] and net['offlineHelperState']=={'state':'offline','text':'解析服务未启动'})
                check('zero_nonfixture_browser_network_or_mutations',not observed['unexpectedAttempts'] and not any(net[k] for k in ('blockedRoutes','nonOwnedFailures','nonOwnedResponses','cdpNonOwnedRequests','cdpNonOwnedResponses','cdpNonOwnedFailures')) and not runtime.list_jobs() and not list(downloads.iterdir()))
                check('no_browser_page_errors',not report['pageErrors'])
                check('no_style_src_csp_violations_after_boot_and_keyboard_paths',not report['cspErrors'])
            finally:
                runtime.stop();server.shutdown();server.server_close();thread.join(timeout=4)
        report['sourceAfter']=identity(source);check('source_unchanged',report['sourceAfter']==before)
        report['passed']=all(report['checks'].values())
    except BaseException:
        import traceback
        report['exception']=traceback.format_exc()
        raise
    finally:
        if 'sourceAfter' not in report:
            report['sourceAfter']=identity(source)
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),
                          'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--chromium',type=Path)
    p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900)
    raise SystemExit(run(p.parse_args()))
