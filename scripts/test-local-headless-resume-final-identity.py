"""Real Headless HTTP pause-after-publication and final identity at resume.

The real yt-dlp worker downloads only two generated silent MP4 fixtures. A
barrier at the already-existing terminal call permits an actual HTTP pause;
while the real worker waits in paused state, an owned final path is kept,
replaced, or aliased. Actual HTTP resume must not invent verified completion.
No production policy changes, external network, GUI, or user files.
"""
from __future__ import annotations

import argparse
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from urllib.parse import urlsplit
from unittest.mock import patch

TOKEN='owned-r129-headless-resume-fixture'


def source_identity(source):
    def git(*args):return subprocess.check_output(['git','-C',str(source),*args],text=True).strip()
    return {'commit':git('rev-parse','HEAD'),'tree':git('rev-parse','HEAD^{tree}'),'clean':not bool(git('status','--porcelain'))}


def browser_terminal_readback(args, origin, runtime, downloads, report, check, mp4s):
    """Real browser reading the same four completed API fixtures; no fake rows."""
    from playwright.sync_api import sync_playwright
    import headless_web_dashboard
    assert headless_web_dashboard._DASHBOARD_ROOT.resolve()==(args.source.resolve()/'local-engine/web-dashboard').resolve()
    initial_jobs=runtime.list_jobs();initial_files=mp4s(downloads)
    before_requests=len(report['fixtureRequests'])
    browser_report={'viewport':[args.width,args.height],'theme':args.theme,'apiReads':[],
                    'blockedRequests':[],'blockedRequestFailures':[],'blockedRequestInitiators':[],
                    'nonOwnedResponses':[],'cdpNonOwnedResponses':[],'cdpNonOwnedFailures':[],
                    'cspConsoleErrors':[],'pageErrors':[],
                    'rows':{},'details':{},'screenshots':[]}
    report['browser']=browser_report
    expected={}
    for case,result in report['cases'].items():
        names=[r['file']['name'] for r in result['terminalProposal']['publications']
               if case=='intact' or (case=='partial' and r['file']['sha256']==report['assets']['B']['sha256'])]
        expected[case]={'id':result['terminal']['id'],'state':'completed' if case=='intact' else 'failed',
                        'progress':100 if case=='intact' else 50 if case=='partial' else 0,'fileName':names[0] if names else '',
                        'verifiedCount':len(names),'expectedCount':2 if case=='partial' else 1,
                        'descriptionPrefix':'completed: 1 verified final file(s)' if case=='intact' else
                        'partial: 1 verified final file(s);' if case=='partial' else 'no confirmed final output'}
    browser_report['expected']=expected
    labels={'completed':'已完成','failed':'失败'}
    # Defense in depth only: Chromium's earlier CORS preflight emitted a
    # non-fixture response despite route.abort and these proxy flags. This
    # regression must stop the known helper probe before it even enters the
    # browser network stack, never contact or test another local service.
    proxy='http://127.0.0.1:9';bypass='<-loopback>;'+urlsplit(origin).netloc
    helper='http://127.0.0.1:17837'
    browser_report['transportIsolation']={'denyProxy':proxy,'onlyDirectBypass':bypass,'ownedOrigin':origin,
        'helperScope':'test-only rejection of exact boot GET /health before fetch; helper service not tested',
        'cdpBackupBlock':helper+'/*'}
    with sync_playwright() as pw:
        launch={'headless':True,'chromium_sandbox':True,'args':['--disable-background-networking','--disable-sync',
                '--disable-component-update','--disable-domain-reliability','--no-first-run',
                '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1',
                '--proxy-server='+proxy,'--proxy-bypass-list='+bypass]}
        if args.chromium:launch['executable_path']=str(args.chromium.resolve())
        browser=pw.chromium.launch(**launch)
        context=browser.new_context(viewport={'width':args.width,'height':args.height},color_scheme=args.theme,
                                    reduced_motion='reduce',service_workers='block')
        def route_owned(route):
            req=route.request;u=urlsplit(req.url)
            if (f'{u.scheme}://{u.netloc}'==origin and req.method in ('GET','HEAD')) or u.scheme=='data':
                route.continue_()
            else:
                # No non-owned request is expected to reach this stage. Any
                # one that does is still rejected and fails the isolation gate.
                browser_report['blockedRequests'].append({'method':req.method,'origin':f'{u.scheme}://{u.netloc}',
                    'path':u.path,'hasQuery':bool(u.query),'resourceType':req.resource_type,
                    'previewHeader':req.headers.get('x-galaxy-preview',''),'framePath':urlsplit(req.frame.url).path,
                    'abortedBeforeContinue':True})
                route.abort()
        context.route('**/*',route_owned)
        context.add_init_script(f"sessionStorage.setItem('galaxy.headless.token',{json.dumps(TOKEN)})")
        # The page's own app.js captures window.fetch at boot. Interpose
        # before its scripts run, so the exact read-only preview health probe
        # simulates a local helper being offline without an actual GET or
        # CORS preflight. No response is fabricated. Pass the owned server's
        # real requests through unchanged. Other non-owned fetch attempts are
        # fail-closed and explicitly unexpected, not silently considered good.
        context.add_init_script("""(() => {
            const owned=OWNED_ORIGIN,helper=HELPER_ORIGIN,originalFetch=window.fetch.bind(window);
            const probeAttempts=[],unexpectedAttempts=[];
            Object.defineProperty(window,'__r129FixtureNetworkReadback',{
                value:()=>({probeAttempts:probeAttempts.slice(),unexpectedAttempts:unexpectedAttempts.slice()}),
                configurable:false,writable:false});
            window.fetch=function(input,init){
                const req=input instanceof Request?input:null;
                let u;
                try{u=new URL(req?req.url:String(input),location.href)}catch{
                    unexpectedAttempts.push({reason:'invalid fetch URL'});
                    return Promise.reject(new TypeError('Fixture network guard rejected invalid URL'));
                }
                if(u.origin===owned||u.protocol==='data:')return originalFetch(input,init);
                const method=String(init?.method??req?.method??'GET').toUpperCase();
                const headers=new Headers(init?.headers??req?.headers??{});
                const detail={origin:u.origin,path:u.pathname,hasQuery:!!u.search,hasHash:!!u.hash,method,
                    previewHeader:headers.get('x-galaxy-preview'),headerNames:[...headers.keys()],
                    cache:init?.cache??req?.cache??null,framePath:location.pathname};
                const isExactProbe=u.origin===helper&&u.pathname==='/health'&&!u.search&&!u.hash
                    &&method==='GET'&&headers.get('x-galaxy-preview')==='1'&&detail.headerNames.length===1
                    &&detail.cache==='no-store'&&init?.body==null;
                if(isExactProbe){
                    probeAttempts.push({...detail,interceptedBeforeNativeFetch:true,stack:String(new Error().stack||'')});
                    return Promise.reject(new TypeError('Fixture local preview helper is intentionally offline'));
                }
                unexpectedAttempts.push(detail);
                return Promise.reject(new TypeError('Fixture network guard rejected non-owned fetch'));
            };
        })();""".replace('OWNED_ORIGIN',json.dumps(origin)).replace('HELPER_ORIGIN',json.dumps(helper)))
        page=context.new_page();page.set_default_timeout(8000)
        page.on('pageerror',lambda e:browser_report['pageErrors'].append(str(e).replace(TOKEN,'<fixture-token>')))
        def console_message(message):
            if message.type=='error' and 'Content Security Policy' in message.text:
                browser_report['cspConsoleErrors'].append(message.text.replace(TOKEN,'<fixture-token>')[:500])
        page.on('console',console_message)
        def receive(response):
            u=urlsplit(response.url)
            if f'{u.scheme}://{u.netloc}'==origin and u.path.startswith('/v1/'):
                browser_report['apiReads'].append({'path':u.path,'status':response.status})
            elif f'{u.scheme}://{u.netloc}'!=origin and u.scheme!='data':
                browser_report['nonOwnedResponses'].append({'origin':f'{u.scheme}://{u.netloc}','path':u.path,'status':response.status})
        page.on('response',receive)
        def failed_request(req):
            u=urlsplit(req.url)
            if f'{u.scheme}://{u.netloc}'!=origin and u.scheme!='data':
                browser_report['blockedRequestFailures'].append({'origin':f'{u.scheme}://{u.netloc}','path':u.path,
                                                                'method':req.method,'failure':req.failure})
        page.on('requestfailed',failed_request)
        cdp=context.new_cdp_session(page)
        cdp.send('Network.enable')
        # Fail closed before navigation if this additional transport guard is
        # unavailable. It is deliberately redundant with the pre-fetch hook.
        cdp.send('Network.setBlockedURLs',{'urls':[helper+'/*']})
        non_owned_ids={}
        def request_initiator(event):
            req=event['request'];u=urlsplit(req['url'])
            if f'{u.scheme}://{u.netloc}'==origin or u.scheme=='data':return
            initiator=event.get('initiator',{});frames=initiator.get('stack',{}).get('callFrames',[])
            identity={'origin':f'{u.scheme}://{u.netloc}','path':u.path,'method':req.get('method')}
            non_owned_ids[event['requestId']]=identity
            browser_report['blockedRequestInitiators'].append({**identity,'type':initiator.get('type'),'frames':[
                    {'function':frame.get('functionName',''),'path':urlsplit(frame.get('url','')).path,
                     'line':frame.get('lineNumber',-1)+1,'column':frame.get('columnNumber',-1)+1} for frame in frames]})
        def cdp_failure(event):
            if event.get('requestId') in non_owned_ids:
                browser_report['cdpNonOwnedFailures'].append({**non_owned_ids[event['requestId']],
                    'error':event.get('errorText'),'blockedReason':event.get('blockedReason'),'canceled':event.get('canceled')})
        def cdp_response(event):
            response=event['response'];u=urlsplit(response['url'])
            if f'{u.scheme}://{u.netloc}'!=origin and u.scheme!='data':
                browser_report['cdpNonOwnedResponses'].append({'origin':f'{u.scheme}://{u.netloc}','path':u.path,'status':response['status']})
        cdp.on('Network.requestWillBeSent',request_initiator)
        cdp.on('Network.loadingFailed',cdp_failure)
        cdp.on('Network.responseReceived',cdp_response)
        def shot(label):
            name=f'{label}.png';page.screenshot(path=str(args.out/name),full_page=True,timeout=12000)
            browser_report['screenshots'].append(name)
        def progress(node):
            # A style attribute can exist while CSP rejects its use. Measure
            # actual on-screen track/fill geometry, not the supplied string.
            deadline=time.monotonic()+2;detached=0
            while True:
                geometry=node.evaluate("""async n=>{
                    const track=n.querySelector('.progress-track'),bar=track.querySelector('.progress-bar');
                    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
                    const animations=bar.getAnimations();
                    if(animations.length)await Promise.race([Promise.allSettled(animations.map(a=>a.finished)),new Promise(r=>setTimeout(r,500))]);
                    if(!n.isConnected)return {connected:false};
                    const rect=x=>{const r=x.getBoundingClientRect(),style=getComputedStyle(x);return {
                        x:r.x,y:r.y,w:r.width,h:r.height,background:style.backgroundColor,
                        display:style.display,visibility:style.visibility,opacity:style.opacity,computedWidth:style.width}};
                    const t=rect(track),b=rect(bar),container=rect(n);
                    return {connected:true,track:t,fill:b,container,ratio:t.w?b.w/t.w:null,inlineWidth:bar.style.width,
                        inlineAttribute:bar.getAttribute('style'),animationsRemaining:bar.getAnimations().length,
                        aria:n.getAttribute('aria-valuenow'),text:n.querySelector('.progress-number').innerText,
                        visible:container.w>0&&container.h>0&&container.visibility==='visible'&&container.display!=='none'};
                }""")
                if geometry['connected']:
                    geometry['detachedRefreshRetries']=detached;return geometry
                # An actual SSE refresh may replace the recent-row node while
                # awaiting paint. Reselect only explicitly detached nodes,
                # never a connected node with an incorrect rendered width.
                detached+=1
                if time.monotonic()>=deadline:raise AssertionError('progress node kept detaching during real refresh')
        def exact_progress(observed,value):
            t,b=observed['track'],observed['fill']
            # At most a single CSS-pixel rounding error. The real track must
            # be visible and nontrivial; 0% really needs an empty fill and a
            # 50% fill must occupy half even in the compact layout.
            return (observed['aria']==str(value) and observed['text']==f'{value:.1f}%' and observed['visible']
                    and t['w']>=16 and t['h']>=5 and t['display']!='none' and t['visibility']=='visible'
                    and float(t['opacity'])>0 and t['background'] not in ('transparent','rgba(0, 0, 0, 0)')
                    and abs(b['w']-t['w']*value/100)<=1 and abs(b['x']-t['x'])<=1 and abs(b['y']-t['y'])<=1
                    and abs(b['h']-t['h'])<=1 and not observed['animationsRemaining']
                    and (value==0 or (b['display']!='none' and b['visibility']=='visible' and float(b['opacity'])>0
                                      and b['background'] not in ('transparent','rgba(0, 0, 0, 0)',t['background']))))
        def badge(node):
            # Diagnostic only: measure the same actual DOM badge atomically.
            # Never retry a connected badge with absent/nontrivial text rects.
            # Keep the original result shape and all original gate expressions.
            deadline=time.monotonic()+2; attempts=[]
            while True:
                sampled=node.evaluate("""n=>{
                    const connectedBefore=n.isConnected;
                    const r=document.createRange();r.selectNodeContents(n);
                    const rect=x=>({x:x.x,y:x.y,width:x.width,height:x.height});
                    const rangeRects=Array.from(r.getClientRects()).map(rect);
                    const b=n.getBoundingClientRect(),style=getComputedStyle(n);
                    const parent=n.closest('.recent-row,[data-job-row],#downloadDetailState')||n.parentElement;
                    const state=n.getAttribute('data-state'),text=n.innerText.trim();
                    return {connectedBefore,connected:n.isConnected,atMs:performance.now(),fonts:document.fonts.status,
                        readyState:document.readyState,dom:{tag:n.tagName,className:n.className,
                            parentTag:parent?.tagName||null,parentClass:parent?.className||null,
                            parentId:parent?.id||null,jobId:parent?.getAttribute('data-job-row')||null,
                            rowIndex:parent?.parentElement?Array.from(parent.parentElement.children).indexOf(parent):-1,
                            title:parent?.querySelector('.title-primary,[data-job-detail] strong')?.textContent||null,
                            aria:parent?.querySelector('[role=progressbar]')?.getAttribute('aria-valuenow')||null},
                        rangeRects,elementRect:rect(b),display:style.display,visibility:style.visibility,opacity:style.opacity,
                        state,text,visible:b.width>0&&b.height>0&&style.visibility!=='hidden'&&style.visibility!=='collapse'&&style.display!=='none',
                        measured:rangeRects.some(x=>x.width>0&&x.height>0)};
                }""",timeout=max(1,int((deadline-time.monotonic())*1000)))
                attempts.append(sampled)
                # Only a positively observed detached node permits reselection.
                if sampled['connectedBefore'] and sampled['connected']:
                    browser_report.setdefault('atomicBadgeSamples',[]).append({'attempts':attempts,'detachedRefreshRetries':len(attempts)-1})
                    return {k:sampled[k] for k in ('state','text','visible','measured')}
                if time.monotonic()>=deadline:
                    browser_report.setdefault('atomicBadgeSamples',[]).append({'attempts':attempts,'detachedRefreshRetries':len(attempts)-1})
                    raise AssertionError('badge node kept detaching during real refresh')
        try:
            navigation=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000)
            csp=navigation.headers.get('content-security-policy','')
            browser_report['dashboardCsp']=csp
            check('browser_unchanged_strict_dashboard_content_security_policy',csp=="default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self' http://127.0.0.1:17837; img-src 'self' data: https:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            page.wait_for_function("document.querySelectorAll('#downloadsBody [data-job-row]').length===4",timeout=12000)
            page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline'",timeout=12000)
            browser_report['simulatedOfflineHelper']={'state':page.locator('#previewHelperState').get_attribute('data-state'),
                'text':page.locator('#previewHelperState').inner_text()}
            page.evaluate('document.fonts.ready')
            if args.theme=='dark':
                page.locator('#skinStudioButton').click()
                page.locator('[data-skin-preset="studio-graphite"]').click()
                page.wait_for_function("document.documentElement.dataset.gleTone==='dark'")
                page.locator('button[data-skin-close]').click()
            skin=page.evaluate("()=>({tone:document.documentElement.dataset.gleTone,scheme:getComputedStyle(document.documentElement).colorScheme})")
            browser_report['skin']=skin
            check('browser_actual_app_theme_matches_requested',skin=={'tone':args.theme,'scheme':args.theme})
            check('browser_actual_http_status_and_jobs_reads',all(any(r['path']==path and r['status']==200 for r in browser_report['apiReads'])
                                                                 for path in ('/v1/jobs','/v1/status')))
            metrics={name:page.locator('#metric'+name).inner_text() for name in ('Completed','Failed','Active','Queued')}
            browser_report['metrics']=metrics
            check('browser_actual_summary_only_one_complete_three_failed',metrics=={'Completed':'1','Failed':'3','Active':'0','Queued':'0'}
                  and page.locator('#metricCompleted').is_visible() and page.locator('#metricFailed').is_visible())
            recent=page.locator('#recentJobs .recent-row');recent_observed=[]
            for i in range(recent.count()):
                row=recent.nth(i);recent_observed.append({'badge':badge(row.locator('.queue-state')),
                                                         'progress':progress(row.locator('[role="progressbar"]'))})
            browser_report['recent']=recent_observed
            # Existing compact recent summary deliberately hides all children
            # from the third onward (progress/time) at every current profile.
            # Do not manufacture visible geometry; the queue/details below
            # independently require the actual user-visible rendered bars.
            check('browser_overview_recent_progress_deliberately_hidden_values_ready',len(recent_observed)==4
                  and sorted((r['badge']['state'],r['progress']['aria']) for r in recent_observed)==[
                      ('completed','100'),('failed','0'),('failed','0'),('failed','50')]
                  and all(r['badge']['visible'] and r['badge']['measured']
                          and r['progress']['container']['display']=='none' and not r['progress']['visible']
                          and all(r['progress'][part][d]==0 for part in ('container','track','fill') for d in ('w','h'))
                          and r['progress']['text']==f'{int(r["progress"]["aria"]):.1f}%'
                          and r['progress']['inlineWidth']==r['progress']['aria']+'%' for r in recent_observed))
            shot('01-actual-overview')
            page.locator('[data-view="downloads"]').click()
            rows=page.locator('#downloadsBody [data-job-row]')
            check('browser_four_actual_row_ids_in_selected_download_view',page.locator('#downloadsView').is_visible()
                  and set(rows.evaluate_all('ns=>ns.map(n=>n.dataset.jobRow)'))=={e['id'] for e in expected.values()})
            shot('02-actual-downloads')
            for case,e in expected.items():
                row=page.locator(f'[data-job-row="{e["id"]}"]');button=row.locator('[data-job-detail]')
                b=badge(row.locator('.queue-state'));pr=progress(row.locator('[role="progressbar"]'))
                row_data={'badge':b,'progress':pr,'title':button.locator('strong').inner_text(),
                          'summary':button.locator('small').inner_text(),'actions':row.locator('[data-action]').evaluate_all('ns=>ns.map(n=>({name:n.dataset.action,disabled:n.disabled,text:n.textContent.trim()}))')}
                browser_report['rows'][case]=row_data
                check(f'browser_{case}_real_row_badge_and_progress',b=={'state':e['state'],'text':labels[e['state']],'visible':True,'measured':True}
                      and exact_progress(pr,e['progress']))
                check(f'browser_{case}_real_row_filename_and_retry_eligibility',row_data['title']==(e['fileName'] or '127.0.0.1')
                      and row_data['actions']==([] if case=='intact' else [{'name':'retry','disabled':False,'text':'重试'}]))
                button.click()
                panel=page.locator('#downloadDetailsPanel');panel.wait_for(state='visible')
                disclosure=page.locator('#downloadFilenameDisclosure');disclosure.locator('summary').click()
                detail={'badge':badge(page.locator('#downloadDetailState .queue-state')),
                        'progress':progress(page.locator('#downloadDetailProgress [role="progressbar"]')),
                        'title':page.locator('#downloadDetailTitle').inner_text(),
                        'hint':page.locator('#downloadDetailNameHint').inner_text(),
                        'fullFilename':page.locator('#downloadFullFilename').input_value(),
                        'id':page.locator('#downloadFullId').input_value(),
                        'copyFilenameEnabled':page.locator('#downloadCopyFilename').is_enabled(),
                        'attempt':page.locator('#downloadDetailAttempt').inner_text(),
                        'message':page.locator('#downloadDetailMessage').inner_text(),
                        'messageVisible':page.locator('#downloadDetailMessage').is_visible(),
                        'filenameVisible':page.locator('#downloadFullFilename').is_visible(),
                        'rowExpanded':button.get_attribute('aria-expanded')}
                browser_report['details'][case]=detail
                check(f'browser_{case}_actual_selected_detail_status_progress_and_identity',detail['badge']==b
                      and exact_progress(detail['progress'],e['progress'])
                      and detail['progress']['aria']==pr['aria'] and detail['progress']['text']==pr['text']
                      and detail['title']==(e['fileName'] or '127.0.0.1') and detail['id']==e['id'] and detail['attempt']=='1'
                      and detail['rowExpanded']=='true')
                check(f'browser_{case}_actual_full_filename_never_claims_replacement_or_alias',detail['fullFilename']==e['fileName']
                      and detail['filenameVisible'] and detail['copyFilenameEnabled']==bool(e['fileName'])
                      and detail['hint']==('引擎报告的文件名' if e['fileName'] else '引擎尚未报告文件名'))
                check(f'browser_{case}_actual_verified_count_explanation_and_no_false_success',detail['messageVisible']
                      and detail['message']==row_data['summary']==report['cases'][case]['terminal']['detail']
                      and detail['message'].startswith(e['descriptionPrefix'])
                      and (case=='intact' or 'final output identity changed before completion' in detail['message']))
                shot(f'03-{case}-actual-detail')
                page.locator('#downloadDetailClose').click();panel.wait_for(state='hidden')
                check(f'browser_{case}_actual_close_uses_originating_row',button.get_attribute('aria-expanded')=='false'
                      and button.evaluate('n=>document.activeElement===n'))
            browser_report['preNativeFetchIsolation']=page.evaluate('window.__r129FixtureNetworkReadback()')
        finally:
            context.close();browser.close()
    observed=browser_report['preNativeFetchIsolation'];attempts=observed['probeAttempts']
    expected_probe={'method':'GET','origin':helper,'path':'/health','hasQuery':False,'hasHash':False,
                    'previewHeader':'1','headerNames':['x-galaxy-preview'],'cache':'no-store',
                    'framePath':'/dashboard/','interceptedBeforeNativeFetch':True}
    known_probe=(len(attempts)==1 and {k:v for k,v in attempts[0].items() if k!='stack'}==expected_probe
                 and 'helperHealth' in attempts[0]['stack'] and '/dashboard/galaxy-v16.js' in attempts[0]['stack']
                 and browser_report['simulatedOfflineHelper']=={'state':'offline','text':'解析服务未启动'})
    # The single logical helper attempt is deliberately simulated offline.
    # No GET or CORS preflight may enter CDP, even as a blocked request; the
    # backup CDP rule and route are only defense in depth, not fake success.
    no_non_owned_network=not any(browser_report[name] for name in ('blockedRequests','blockedRequestFailures',
        'blockedRequestInitiators','nonOwnedResponses','cdpNonOwnedResponses','cdpNonOwnedFailures'))
    check('browser_existing_readonly_local_helper_probe_aborted_before_network',known_probe and no_non_owned_network)
    check('browser_no_external_or_mutating_requests_and_no_page_errors',known_probe and no_non_owned_network
          and not observed['unexpectedAttempts'] and not browser_report['pageErrors'])
    check('browser_readback_no_new_source_requests_jobs_or_files_changed',runtime.list_jobs()==initial_jobs and mp4s(downloads)==initial_files
          and len(report['fixtureRequests'])==before_requests)


def run(args):
    source=args.source.resolve();before=source_identity(source)
    assert before['clean'] and before['commit']==args.expect_commit and before['tree']==args.expect_tree
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False);sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    report={'scope':__doc__,'sourceBefore':before,'checks':{},'cases':{},'assets':{},'fixtureRequests':[],
            'forbiddenNetwork':[],'passed':False}
    def check(name,value):report['checks'][name]=bool(value);print('PASS' if value else 'FAIL',name,flush=True)
    def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
    def entry(path):
        st=path.lstat()
        if path.is_symlink():return {'name':path.name,'symlink':os.readlink(path),'ino':st.st_ino,'dev':st.st_dev}
        assert path.is_file();return {'name':path.name,'sha256':sha(path),'bytes':st.st_size,'ino':st.st_ino,'dev':st.st_dev}
    def mp4s(downloads):return {p.name:entry(p) for p in sorted(downloads.glob('*.mp4'))}
    try:
        with tempfile.TemporaryDirectory(prefix='owned-r129-headless-resume-') as tmp:
            base=Path(tmp);downloads=base/'downloads';assets=base/'assets';state=base/'state';program=base/'program';backup=base/'backups'
            for p in (downloads,assets,state,program,backup):p.mkdir()
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base/'runtime'))
            for key,name in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),
                             ('XDG_DATA_HOME','data-home'),('XDG_STATE_HOME','state-home')):
                path=base/name;path.mkdir();os.environ[key]=str(path)
            os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')})
            os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
            ffmpeg,ffprobe=shutil.which('ffmpeg'),shutil.which('ffprobe');assert ffmpeg and ffprobe
            clips={}
            for key,flt in (('A','testsrc2=size=112x80:rate=8'),('B','color=blue:size=112x80:rate=8')):
                path=assets/f'{key}.mp4'
                subprocess.run([ffmpeg,'-nostdin','-hide_banner','-loglevel','error','-f','lavfi','-i',flt,
                                '-t','1.5','-an','-c:v','libx264','-threads','1','-movflags','+faststart',str(path)],check=True,timeout=15)
                probe=json.loads(subprocess.check_output([ffprobe,'-v','error','-show_entries','stream=codec_type,codec_name,width,height:format=duration','-of','json',str(path)],timeout=8))
                clips[key]=path.read_bytes();report['assets'][key]={'sha256':sha(path),'bytes':path.stat().st_size,'probe':probe}
            hashes={k:v['sha256'] for k,v in report['assets'].items()}
            check('two_owned_distinct_silent_actual_mp4s',len(set(hashes.values()))==2 and all(
                  [s['codec_type'] for s in v['probe']['streams']]==['video'] and abs(float(v['probe']['format']['duration'])-1.5)<.1
                  for v in report['assets'].values()))
            guard=downloads/'owned-alias-target.mp4';shutil.copyfile(assets/'B.mp4',guard);guard_before=entry(guard)
            unrelated=downloads/'owned-unrelated.txt';unrelated.write_text('untouched owned file\n',encoding='utf-8');unrelated_before=entry(unrelated)
            html=b'<!doctype html><html><head><title>Owned Resume Collection</title></head><body><video controls src="/collection/one.mp4"></video><video controls src="/collection/two.mp4"></video></body></html>'
            paths={f'/{case}.mp4':(clips['A'],'video/mp4') for case in ('intact','replaced','alias')}
            paths.update({'/collection/index.html':(html,'text/html; charset=utf-8'),'/collection/one.mp4':(clips['A'],'video/mp4'),'/collection/two.mp4':(clips['B'],'video/mp4')})
            lock=threading.Lock()
            class Fixture(BaseHTTPRequestHandler):
                def log_message(self,*_):pass
                def serve(self,body):
                    path=urlsplit(self.path).path
                    if path not in paths:self.send_error(404);return
                    payload,ctype=paths[path];total=len(payload);start,end=0,total-1;header=self.headers.get('Range')
                    if header:
                        try:
                            a,b=header.removeprefix('bytes=').split('-',1);start=int(a);end=min(end,int(b)) if b else end
                        except (ValueError,IndexError):self.send_error(416);return
                        if start<0 or start>end:self.send_error(416);return
                    data=payload[start:end+1]
                    with lock:report['fixtureRequests'].append({'path':path,'method':self.command,'range':header,'bytes':len(data) if body else 0})
                    self.send_response(206 if header else 200);self.send_header('Content-Type',ctype)
                    self.send_header('Content-Length',str(len(data)));self.send_header('Accept-Ranges','bytes')
                    if header:self.send_header('Content-Range',f'bytes {start}-{end}/{total}')
                    self.end_headers()
                    if body:
                        try:self.wfile.write(data)
                        except OSError:pass
                def do_GET(self):self.serve(True)
                def do_HEAD(self):self.serve(False)
            fixture=ThreadingHTTPServer(('127.0.0.1',0),Fixture);fixture_thread=threading.Thread(target=fixture.serve_forever,daemon=True);fixture_thread.start()
            fixture_origin=f'http://127.0.0.1:{fixture.server_port}'
            urls={n:fixture_origin+f'/{n}.mp4' for n in ('intact','replaced','alias')};urls['partial']=fixture_origin+'/collection/index.html'
            import headless_service as hs
            from headless_api import GalaxyApiServer
            from headless_media_api import HeadlessMediaContext,HeadlessMediaApi
            from url_policy import validated_public_http_url
            runtime=hs.HeadlessRuntime(downloads,max_queue_size=2)
            media=HeadlessMediaApi(downloads,context=HeadlessMediaContext(program,state,downloads))
            server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',media)
            api_thread=threading.Thread(target=server.serve_forever,daemon=True);api_thread.start()
            origin=f'http://127.0.0.1:{server.server_port}';allowed_ports={fixture.server_port,server.server_port}
            real_connect,real_connect_ex,real_getaddrinfo=socket.socket.connect,socket.socket.connect_ex,socket.getaddrinfo
            def verify_addr(address):
                if not isinstance(address,tuple) or len(address)<2 or address[0] not in ('127.0.0.1','localhost') or address[1] not in allowed_ports:
                    report['forbiddenNetwork'].append('non-owned socket blocked');raise AssertionError('Only owned loopback sockets')
            def guard_connect(sock,address):verify_addr(address);return real_connect(sock,address)
            def guard_connect_ex(sock,address):verify_addr(address);return real_connect_ex(sock,address)
            def guard_getaddrinfo(host,port,*aa,**kw):
                verify_addr((host,int(port)));return real_getaddrinfo(host,port,*aa,**kw)
            def fixture_validate(value):return value if value in urls.values() else validated_public_http_url(value)
            def api(path,method='GET',payload=None):
                headers={'Authorization':'Bearer '+TOKEN,'Accept':'application/json'}
                if payload is not None:headers['Content-Type']='application/json'
                request=Request(origin+path,method=method,headers=headers,data=json.dumps(payload).encode() if payload is not None else None)
                try:
                    with urlopen(request,timeout=7) as r:return r.status,json.load(r)
                except HTTPError as e:
                    with e:return e.code,json.load(e)
            def job(job_id):
                code,data=api('/v1/jobs/'+job_id);assert code==200,data;return data['job']
            def wait_state(job_id,wanted):
                end=time.monotonic()+15
                while time.monotonic()<end:
                    row=job(job_id)
                    if row['state'] in wanted:return row
                    time.sleep(.035)
                raise AssertionError(f'expected {wanted}, observed {row}')
            # Barrier forwards every real terminal argument, including the
            # immutable R128 publication evidence. It does not change state.
            real_terminal=runtime._commit_terminal;gate={};entered=threading.Event();release=threading.Event()
            def terminal_boundary(task,finish_state,detail,file_name='',**kw):
                if gate.get('armed') and finish_state=='completed':
                    gate['armed']=False
                    actual=[]
                    for receipt,index in kw.get('publications',()):
                        p=receipt.path;assert p.is_relative_to(downloads) and receipt.current_folder() is not None
                        actual.append({'file':entry(p),'index':index,'verifiedFolder':str(receipt.current_folder().relative_to(downloads))})
                    gate['proof']={'jobId':task.job_id,'generation':task.generation,'proposedState':finish_state,
                                   'proposedDetail':detail,'fileName':file_name,'publications':actual}
                    entered.set()
                    if not release.wait(12):raise AssertionError('real pause request not received at terminal boundary')
                return real_terminal(task,finish_state,detail,file_name,**kw)
            try:
                with (patch.object(socket.socket,'connect',guard_connect),patch.object(socket.socket,'connect_ex',guard_connect_ex),
                      patch.object(socket,'getaddrinfo',guard_getaddrinfo)):
                    code,denied=api('/v1/download','POST',{'sourceUrl':urls['intact'],'browser':'none','includeAudio':False})
                    check('production_url_admission_unmodified_outside_fixture_hook',code>=400 and not report['fixtureRequests'] and not runtime.list_jobs())
                    with (patch.object(hs,'validated_public_http_url',side_effect=fixture_validate),patch.object(runtime,'_commit_terminal',terminal_boundary)):
                        for case,url in urls.items():
                            initial=mp4s(downloads);gate.clear();gate['armed']=True;entered.clear();release.clear()
                            payload={'sourceUrl':url,'browser':'none','includeAudio':False,'collectionMode':'selected' if case=='partial' else 'single'}
                            if case=='partial':payload['selectedItems']=[1,2]
                            code,accepted=api('/v1/download','POST',payload);assert code==202,accepted;job_id=accepted['job']['id']
                            assert entered.wait(15),job(job_id);proof=gate['proof'];assert proof['jobId']==job_id
                            published=proof['publications'];expected=2 if case=='partial' else 1
                            before_pause=job(job_id);on_disk=mp4s(downloads);actual_names=[r['file']['name'] for r in published]
                            check(case+'_real_final_publications_before_pause',len(published)==expected and before_pause['state']=='running'
                                  and all(r['file']==on_disk[r['file']['name']] and r['file']['name'] not in initial for r in published)
                                  and {r['file']['sha256']for r in published}==({hashes['A'],hashes['B']} if expected==2 else {hashes['A']}))
                            generation=runtime.get(job_id).generation;assert proof['generation']==generation
                            pcode,pause=api('/v1/jobs/'+job_id+'/pause','POST');assert pcode==200 and pause['job']['state']=='pausing'
                            release.set();paused=wait_state(job_id,{'paused'})
                            check(case+'_actual_pause_waits_without_completion',paused['state']=='paused' and paused['progress']<100
                                  and paused['attempt']==1 and runtime.get(job_id).generation==generation and 'resume' in paused['detail'])
                            moved=None;target=None;replacement=None
                            if case!='intact':
                                victim=next(r['file'] for r in published if r['file']['sha256']==hashes['A'])
                                target=downloads/victim['name'];moved=backup/(case+'-original.mp4');target.rename(moved)
                                if case=='alias':target.symlink_to(guard.name)
                                else:
                                    staged=backup/(case+'-replacement.mp4');shutil.copyfile(assets/'B.mp4',staged);os.replace(staged,target)
                                replacement=entry(target);original=entry(moved)
                                check(case+'_owned_original_retained_and_replacement_identity_differs',original['sha256']==victim['sha256']
                                      and original['ino']==victim['ino'] and replacement['ino']!=victim['ino']
                                      and (replacement.get('symlink')==guard.name if case=='alias' else replacement['sha256']==hashes['B']))
                            paused_files=mp4s(downloads);request_count=len(report['fixtureRequests'])
                            rcode,resume=api('/v1/jobs/'+job_id+'/resume','POST')
                            assert rcode==200 and resume['job']['id']==job_id and resume['job']['attempt']==1,resume
                            terminal=wait_state(job_id,hs.TERMINAL_STATES);after=mp4s(downloads)
                            code,listed=api('/v1/jobs');assert code==200;code,status=api('/v1/status');assert code==200
                            actual_list=next(r for r in listed['jobs'] if r['id']==job_id);actual_status=next(r for r in status['jobs'] if r['id']==job_id)
                            report['cases'][case]={'beforePause':before_pause,'terminalProposal':proof,'pauseHttpCode':pcode,'pauseReceipt':pause['job'],
                                'paused':paused,'actualFilesDuringPause':paused_files,'resumeHttpCode':rcode,'resumeReceipt':resume['job'],
                                'terminal':terminal,'actualFilesAfterResume':after,'listed':actual_list,'statusListed':actual_status,
                                'movedOriginal':entry(moved) if moved else None,'replacement':replacement,'generationBefore':generation,
                                'generationAfter':runtime.get(job_id).generation,'newSourceRequests':len(report['fixtureRequests'])-request_count}
                            check(case+'_actual_resume_same_generation_no_second_download',runtime.get(job_id).generation==generation
                                  and terminal['attempt']==1 and len(report['fixtureRequests'])==request_count)
                            check(case+'_resume_preserves_every_owned_file_and_replacement',after==paused_files and entry(guard)==guard_before
                                  and entry(unrelated)==unrelated_before and (moved is None or entry(moved)==original)
                                  and all(after[n]==r for n,r in initial.items()))
                            check(case+'_all_http_snapshots_consistent_and_no_private_path',actual_list==terminal==actual_status
                                  and str(base) not in json.dumps(terminal) and TOKEN not in json.dumps(terminal))
                            if case=='intact':
                                check('intact_resume_completes_verified_exact_original',terminal['state']=='completed' and terminal['outputOutcome']=='complete'
                                      and terminal['progress']==100 and terminal['verifiedOutputCount']==terminal['verifiedItemCount']==terminal['expectedItemCount']==1
                                      and terminal['fileName']==actual_names[0])
                            else:
                                survivor_count=1 if case=='partial' else 0
                                survivor_names=[n for n in actual_names if n!=target.name]
                                check(case+'_resume_does_not_falsely_complete_invalidated_final',terminal['state']=='failed'
                                      and terminal['outputOutcome']!='complete' and terminal['progress']<100 and not terminal['detail'].startswith('completed'))
                                check(case+'_receipt_counts_only_surviving_accounted_finals',terminal['verifiedOutputCount']==survivor_count
                                      and terminal['verifiedItemCount']==survivor_count and terminal['expectedItemCount']==expected)
                                check(case+'_final_filename_never_alias_or_replaced_entry',terminal['fileName']==(survivor_names[0] if survivor_names else ''))
                                check(case+'_exact_terminal_outcome_progress_and_explanation',terminal['outputOutcome']==('partial' if survivor_count else 'no-output')
                                      and terminal['progress']==(50 if survivor_count else 0)
                                      and terminal['detail'].startswith('partial: 1 verified final file(s);' if survivor_count else 'no confirmed final output')
                                      and 'final output identity changed before completion' in terminal['detail']
                                      and 'existing files preserved' in terminal['detail'])
                check('no_non_fixture_network_connected_or_attempted',not report['forbiddenNetwork'])
                if args.browser:
                    browser_terminal_readback(args,origin,runtime,downloads,report,check,mp4s)
            finally:
                release.set();runtime.stop();server.shutdown();server.server_close();api_thread.join(timeout=4)
                fixture.shutdown();fixture.server_close();fixture_thread.join(timeout=4)
        report['sourceAfter']=source_identity(source);check('source_unchanged',report['sourceAfter']==before);report['passed']=all(report['checks'].values())
    except BaseException:
        import traceback
        report['exception']=traceback.format_exc();raise
    finally:
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),
                          'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--browser',action='store_true',help='Also read the four actual terminal jobs in the production local dashboard')
    p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);p.add_argument('--theme',choices=('light','dark'),default='light')
    raise SystemExit(run(p.parse_args()))
