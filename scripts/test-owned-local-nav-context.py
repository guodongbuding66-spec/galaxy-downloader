"""Actual local workbench navigation context, not a simulated router. Click each
of the eleven real sidebar controls, test cross-feature transitions and alternate
real controls, check title/subtitle and unique current/visible route. Desktop
subtitle is visible; compact CSS may intentionally hide it, but DOM context must
still match. Only owned silent PCM media and self-authored text, no provider
calls or downloads, no fake events/API responses/DOM navigation changes.
"""
from __future__ import annotations
import argparse,hashlib,importlib.util,json,os,re,sys,tempfile,threading,time,traceback,wave
from pathlib import Path
from urllib.parse import urlsplit

TOKEN='owned-r142-navigation-context'
SUPPORT_SHA='22411261886e4ab4f724773c60b49fc1c462358da63ea0754b0fa33800fb0f31'
MEDIA='Owned Navigation Media Ω Original';TRACK='Owned Music Title Ω Original';ARTIST='Owned Artist Original';COURSE='Owned Course Ω Original';CAPTION='Owned original caption Ω / 原文保留'
# Semantic groups refer to built-in route descriptions, never user content.
ROUTES={
 'dashboard':('[data-view="dashboard"]','dashboardView',('快速下载',),(('链接','媒体'),('下载','引擎','解析'))),
 'downloads':('[data-view="downloads"]','downloadsView',('下载队列',),(('任务','队列'),('进度','暂停','控制','管理'))),
 'library':('[data-view="library"]','libraryView',('媒体库',),(('媒体','文件'),('本地','检索','同步','可用'))),
 'transcript':('[data-view="transcript"]','transcriptView',('字幕与转写',),(('字幕',),('转写','导出','整理'))),
 'music':('[data-music-view="music"]','musicView',('音乐库','音乐'),(('音乐','音频','曲目'),('播放','收藏','队列'))),
 'learning':('[data-learning-view="learning"]','learningView',('学习中心','课程学习'),(('课程','课时'),('学习','进度','笔记','续播'))),
 'ai':('[data-ops-view="ai"]','aiView',('AI 工具','AI工具'),(('AI','模型'),('任务','提示词','模型'))),
 'subscriptions':('[data-ops-view="subscriptions"]','subscriptionsView',('订阅监控',),(('频道','播放列表','订阅'),('跟踪','监控','规则','筛选','新内容'))),
 'gallery':('[data-gallery-view="gallery-dl"]','galleryDlView',('原图 / 图集','原图/图集','原图与图集','图集'),(('图集','原图'),('抓取','下载','归档','续传'))),
 'plugins':('[data-plugin-view="plugins"]','pluginsView',('插件',),(('插件',),('管理','权限','更新','能力'))),
 'settings':('[data-settings-view="settings"]','settingsView',('设置',),(('本地引擎','设置','配置'),('状态','安全','模块','连接'))),
}

def sha(x):return hashlib.sha256(x).hexdigest()
def redact(x):return str(x).replace(TOKEN,'<fixture-token>')
class Blocked(RuntimeError):pass

OBSERVE="""(()=>{const events=[];Object.defineProperty(window,'__r142ActualClicks',{value:()=>events.slice(),writable:false,configurable:false});document.addEventListener('click',e=>{const el=e.target instanceof Element?e.target.closest('.sidebar .nav-item,[data-view-jump],[data-media-transcript],#quickOpenGallery'):null;if(!el)return;const attrs=['data-view','data-ops-view','data-music-view','data-learning-view','data-gallery-view','data-plugin-view','data-settings-view','data-view-jump','data-media-transcript'];const data={};for(const a of attrs)if(el.hasAttribute(a))data[a]=el.getAttribute(a);events.push({trusted:e.isTrusted,id:el.id||'',data,text:el.textContent.trim(),at:performance.now()});},true);})();"""

def run(args):
    source=args.source.resolve();p=source/'scripts/test-local-headless-active-playback-failure.py';assert sha(p.read_bytes())==SUPPORT_SHA;spec=importlib.util.spec_from_file_location('r134_test_support',p);common=importlib.util.module_from_spec(spec);spec.loader.exec_module(common)
    before=common.identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True},before;support=common.own_support(source);sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')];out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    report={'scope':__doc__,'sourceBefore':before,'viewport':[args.width,args.height],'checks':{},'routes':{},'transitions':[],'screenshots':[],'pageErrors':[],'cspErrors':[],'network':{k:[] for k in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses','ownedResponses')},'passed':False};net=report['network']
    def ck(n,v):assert n not in report['checks'],n;report['checks'][n]=bool(v);print('PASS' if v else 'FAIL',n,flush=True);return bool(v)
    def req(n,v):
        if not ck(n,v):raise Blocked(n)
    try:
      with tempfile.TemporaryDirectory(prefix='owned-r142-nav-context-') as d:
        root=Path(d);from native_test_runtime import isolated_runtime
        os.environ.update(isolated_runtime(root/'runtime'))
        for k,n in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','home-data'),('XDG_STATE_HOME','home-state'),('XDG_RUNTIME_DIR','xdg-runtime')):
            p=root/n;p.mkdir(mode=0o700);os.environ[k]=str(p)
        os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')});os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
        dl,st,pr,data=(root/x for x in ('downloads','state','program','data'))
        for p in (dl,st,pr,data):p.mkdir()
        file=dl/(MEDIA+'.wav')
        with wave.open(str(file),'wb') as w:w.setparams((1,1,8000,0,'NONE','not compressed'));w.writeframes(b'\x80'*(8000*3))
        with wave.open(str(file),'rb') as w:assert w.getnframes()==24000 and w.readframes(24000)==b'\x80'*24000
        original_sha=sha(file.read_bytes());report['fixture']={'ownedSilentPcmSha256':original_sha,'size':file.stat().st_size,'mediaTitle':MEDIA,'musicTitle':TRACK,'artist':ARTIST,'course':COURSE,'caption':CAPTION}
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw,support.LocalOnly() as guard:
          from headless_api import GalaxyApiServer
          from headless_service import HeadlessRuntime
          from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
          from headless_transcript_api import HeadlessTranscriptApi,HeadlessTranscriptContext
          from headless_learning_api import HeadlessLearningApi,HeadlessLearningContext
          from headless_music_api import HeadlessMusicApi,HeadlessMusicContext
          from headless_subscription_api import HeadlessSubscriptionApi,HeadlessSubscriptionContext
          from media_library import sync_media_library,list_media_items
          from ai_workspace import transcript_path
          import headless_web_dashboard
          assert headless_web_dashboard._DASHBOARD_ROOT.resolve()==source/'local-engine/web-dashboard'
          mc=HeadlessMediaContext(pr,st,dl);tc=HeadlessTranscriptContext(pr,data,st,dl);lc=HeadlessLearningContext(pr,data,st,dl);music_ctx=HeadlessMusicContext(pr,data,st,dl)
          assert sync_media_library(mc,[{'state':'completed','filePath':str(file),'fileName':file.name,'label':MEDIA,'durationSeconds':3}])==1;mid=list_media_items(mc)[0]['id'];trans=HeadlessTranscriptApi(dl,context=tc);transcript_path(tc,mid).write_text(f'1\n00:00:00,000 --> 00:00:02,000\n{CAPTION}\n',encoding='utf-8');trans.index(mid)
          learning=HeadlessLearningApi(dl,context=lc);course=learning.create_course({'name':COURSE})['course']['id'];item=learning.add_item(course,{'mediaId':mid})['item']['id'];music=HeadlessMusicApi(dl,context=music_ctx);music.sync();music.update_metadata(mid,{'title':TRACK,'artist':ARTIST});assert not music.player()['player']['currentMediaId'];report['fixture'].update(mediaId=mid,courseId=course,courseItemId=item)
          # Use the same real, isolated subscription service as production. No network or subscription worker is started.
          subscription=HeadlessSubscriptionApi(context=HeadlessSubscriptionContext(pr,st));assert subscription.list_subscriptions()=={'subscriptions':[],'total':0}
          runtime=HeadlessRuntime(dl,max_queue_size=2);guard.phase='server';server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',HeadlessMediaApi(dl,context=mc),trans,subscription_api=subscription,learning_api=learning,music_api=music);guard.port=server.server_port;guard.phase='runtime';origin=f'http://127.0.0.1:{server.server_port}';worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
          launch={'headless':True,'chromium_sandbox':True,'args':['--disable-background-networking','--disable-sync','--disable-component-update','--disable-domain-reliability','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:9','--proxy-bypass-list=<-loopback>;'+urlsplit(origin).netloc]}
          if args.chromium:launch['executable_path']=str(args.chromium.resolve())
          try:
            browser=pw.chromium.launch(**launch)
            try:
              context=browser.new_context(viewport={'width':args.width,'height':args.height},locale='zh-CN',device_scale_factor=1,color_scheme='light',reduced_motion='reduce',service_workers='block');page=context.new_page();page.set_default_timeout(9000)
              def external(url):u=urlsplit(url);return u.scheme!='data' and f'{u.scheme}://{u.netloc}'!=origin
              def rr_guard(rr):
                q=rr.request;u=urlsplit(q.url)
                if not external(q.url) and q.method in ('GET','HEAD'):rr.continue_()
                else:net['blocked'].append({'method':q.method,'origin':u.netloc,'path':redact(u.path)});rr.abort()
              context.route('**/*',rr_guard);context.add_init_script(f"sessionStorage.setItem('galaxy.headless.token',{json.dumps(TOKEN)})");context.add_init_script(OBSERVE)
              context.add_init_script("""(()=>{const owned=OWNED,helper=HELPER,original=window.fetch.bind(window),probes=[],unexpected=[];Object.defineProperty(window,'__r142Network',{value:()=>({probes:probes.slice(),unexpected:unexpected.slice()}),configurable:false,writable:false});window.fetch=function(input,init){const req=input instanceof Request?input:null;const u=new URL(req?req.url:String(input),location.href);if(u.origin===owned||u.protocol==='data:')return original(input,init);const method=String(init?.method??req?.method??'GET').toUpperCase(),h=new Headers(init?.headers??req?.headers??{});const d={origin:u.origin,path:u.pathname,query:!!u.search,hash:!!u.hash,method,headerNames:[...h.keys()],preview:h.get('x-galaxy-preview'),cache:init?.cache??req?.cache??null,frame:location.pathname};if(u.origin===helper&&u.pathname==='/health'&&!u.search&&!u.hash&&method==='GET'&&h.get('x-galaxy-preview')==='1'&&d.headerNames.length===1&&d.cache==='no-store'&&init?.body==null){probes.push({...d,stack:String(new Error().stack||'')});return Promise.reject(new TypeError('Fixture local preview helper intentionally offline'))}unexpected.push(d);return Promise.reject(new TypeError('Fixture rejected non-owned fetch'));};})();""".replace('OWNED',json.dumps(origin)).replace('HELPER',json.dumps(common.HELPER)))
              cdp=context.new_cdp_session(page);cdp.send('Network.enable');cdp.send('Network.setBlockedURLs',{'urls':[common.HELPER+'/*']})
              def response(r):
                u=urlsplit(r.url)
                if external(r.url):net['externalResponses'].append({'origin':u.netloc,'status':r.status})
                elif u.path.startswith('/v1/'):net['ownedResponses'].append({'path':redact(u.path),'method':r.request.method,'status':r.status})
              page.on('response',response);page.on('requestfailed',lambda q:net['externalFailures'].append({'origin':urlsplit(q.url).netloc,'failure':q.failure}) if external(q.url) else None);page.on('pageerror',lambda e:report['pageErrors'].append(redact(e)));page.on('console',lambda m:report['cspErrors'].append(redact(m.text)) if m.type=='error' and 'Content Security Policy' in m.text else None);cdp.on('Network.requestWillBeSent',lambda e:net['cdpExternalRequests'].append({'path':redact(urlsplit(e['request']['url']).path),'origin':urlsplit(e['request']['url']).netloc}) if external(e['request']['url']) else None);cdp.on('Network.responseReceived',lambda e:net['cdpExternalResponses'].append({'origin':urlsplit(e['response']['url']).netloc,'status':e['response']['status']}) if external(e['response']['url']) else None)
              def loc(s):return page.locator(s)
              def wait(p,seconds=10):
                until=time.monotonic()+seconds
                while time.monotonic()<until:
                    if p():return True
                    page.wait_for_timeout(60)
                return False
              def events():return page.evaluate('window.__r142ActualClicks()')
              def read():return page.evaluate("""()=>{const R=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return {left:r.left,top:r.top,right:r.right,bottom:r.bottom,width:r.width,height:r.height,display:s.display,visibility:s.visibility,scrollWidth:e.scrollWidth,clientWidth:e.clientWidth,scrollHeight:e.scrollHeight,clientHeight:e.clientHeight}};const visible=e=>!e.hidden&&getComputedStyle(e).display!=='none'&&getComputedStyle(e).visibility!=='hidden'&&e.getClientRects().length>0;const attrs=['data-view','data-ops-view','data-music-view','data-learning-view','data-gallery-view','data-plugin-view','data-settings-view'];const nav=[...document.querySelectorAll('.sidebar .nav-item')].map(e=>({keys:Object.fromEntries(attrs.filter(a=>e.hasAttribute(a)).map(a=>[a,e.getAttribute(a)])),label:e.textContent.trim(),ariaLabel:e.getAttribute('aria-label'),ariaCurrent:e.getAttribute('aria-current'),active:e.classList.contains('is-active'),visible:visible(e)}));const v=[...document.querySelectorAll('main.main > .view')].map(e=>({id:e.id,visible:visible(e),classHidden:e.classList.contains('is-hidden'),bounds:R(e)}));const title=document.getElementById('viewTitle'),sub=document.getElementById('pageSubtitle'),bar=document.querySelector('.topbar');return {title:title.textContent.trim(),subtitle:sub.textContent.trim(),titleVisible:visible(title),subtitleVisible:visible(sub),bounds:{title:R(title),subtitle:R(sub),bar:R(bar)},nav,views:v,shownViews:v.filter(x=>x.visible).map(x=>x.id),navActive:nav.filter(x=>x.active),navCurrent:nav.filter(x=>x.ariaCurrent==='page'),width:innerWidth,height:innerHeight};}""")
              def target_match(nav,selector):
                at,val=re.fullmatch(r'\[([^=]+)="([^"]+)"\]',selector).groups();return nav['keys'].get(at)==val
              def inspect(label,target,control=None):
                selector,view_id,titles,groups=ROUTES[target];start=len(events());previous=read()
                if control is not None:
                    button=loc(control);req(label+'_actual_control_reachable',button.count()==1 and button.is_visible() and button.is_enabled());button.click()
                # Require the actual target view to appear, not a correct
                # subtitle. Read after the real route's scheduled frame and
                # accessibility observer; never rewrite visibility or labels.
                target_seen=wait(lambda:loc('#'+view_id).is_visible(),6)
                page.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve())))')
                current=read();clicks=events()[start:];report['transitions'].append({'label':label,'target':target,'control':control,'before':{k:previous[k] for k in ('title','subtitle','shownViews','navActive','navCurrent')},'actual':current,'clicks':clicks});report['routes'].setdefault(target,[]).append({'label':label,'title':current['title'],'subtitle':current['subtitle'],'visible':current['subtitleVisible']})
                ck(label+'_actual_target_view_visible',target_seen and view_id in current['shownViews'])
                if control is not None:ck(label+'_trusted_user_control_click',any(e['trusted'] for e in clicks))
                ck(label+'_only_expected_view_visible',current['shownViews']==[view_id])
                matching=[n for n in current['nav'] if target_match(n,selector)];ck(label+'_exact_active_sidebar_identity',len(current['navActive'])==1 and len(matching)==1 and matching[0]['active'])
                ck(label+'_unique_aria_current_page',len(current['navCurrent'])==1 and len(matching)==1 and matching[0]['ariaCurrent']=='page' and all(n['ariaCurrent'] is None for n in current['nav'] if not target_match(n,selector)))
                ck(label+'_actual_title_context',current['title'] in titles and current['titleVisible'])
                ck(label+'_actual_subtitle_context',bool(current['subtitle']) and all(any(t in current['subtitle'] for t in g) for g in groups))
                if target!='dashboard':ck(label+'_not_quick_download_subtitle',current['subtitle']!=report.get('quickSubtitle'))
                if control is not None and previous['shownViews']!=[view_id]:ck(label+'_subtitle_changed_from_prior_view',current['subtitle']!=previous['subtitle'])
                visible=current['subtitleVisible'];b=current['bounds'];title=b['title'];sub=b['subtitle'];bar=b['bar'];contained=lambda x:x['left']>=bar['left']-1 and x['right']<=bar['right']+1 and x['top']>=bar['top']-1 and x['bottom']<=bar['bottom']+1 and x['scrollWidth']<=x['clientWidth']+1 and x['scrollHeight']<=x['clientHeight']+1
                # Compact design intentionally hides subtitle, so report its
                # real visibility separately. Wide screen must render it.
                ck(label+'_topbar_actual_title_and_subtitle_bounds',current['titleVisible'] and contained(title) and (visible or args.width<=1120) and (not visible or contained(sub)))
                s=f'{len(report["transitions"]):02}-{label}.png';loc('.topbar').scroll_into_view_if_needed();page.screenshot(path=str(out/s),timeout=12000);report['screenshots'].append(s)
                return current
              try:
                r=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000);req('unchanged_actual_CSP',r.headers.get('content-security-policy','')==common.CSP);page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline'&&document.querySelector('#metricEngine')?.textContent==='在线'",timeout=13000)
                req('all_eleven_actual_sidebar_controls',wait(lambda:all(loc(v[0]).count()==1 and loc(v[0]).is_visible() for v in ROUTES.values()),12));nav0=read()['nav'];ck('sidebar_coverage_no_unaccounted_route_buttons',len(nav0)==len(ROUTES) and all(sum(target_match(n,v[0]) for n in nav0)==1 for v in ROUTES.values()));report['quickSubtitle']=read()['subtitle'];inspect('initial_quick','dashboard')
                for target in ('downloads','library','transcript','music','learning','ai','subscriptions','gallery','music','plugins','music','settings','music','gallery','learning','plugins','learning','settings','learning','dashboard','music','dashboard','learning','dashboard'):
                    label=f'{len(report["transitions"]):02}_sidebar_{target}';inspect(label,target,ROUTES[target][0])
                    if target=='library':req(label+'_user_owned_media_visible',wait(lambda:loc(f'[data-media-transcript="{mid}"]').count()==1));ck(label+'_original_library_title',loc('#libraryBody tr').filter(has=loc(f'[data-media-transcript="{mid}"]')).locator('.title-primary').inner_text()==MEDIA)
                    if target=='music':req(label+'_actual_music_user_track_visible',wait(lambda:loc(f'[data-music-song-row="{mid}"]').count()==1));ck(label+'_original_track_artist_text',loc(f'[data-music-play="{mid}"] strong').inner_text()==TRACK and ARTIST in loc(f'[data-music-play="{mid}"] span').inner_text())
                    if target=='learning':req(label+'_actual_course_user_content_visible',wait(lambda:loc(f'[data-learning-course="{course}"] strong').count()==1 and loc('#learningDetailTitle').inner_text()==COURSE));ck(label+'_original_course_title',loc(f'[data-learning-course="{course}"] strong').inner_text()==COURSE)
                # Alternative real product controls must update context just
                # like the sidebar, including the library-to-transcript entry.
                inspect('quick_view_all_downloads','downloads','#dashboardView [data-view-jump="downloads"]')
                inspect('library_before_inline_transcript','library',ROUTES['library'][0]);req('actual_owned_library_transcript_button_loaded',wait(lambda:loc(f'[data-media-transcript="{mid}"]').count()==1));inspect('library_inline_transcript','transcript',f'[data-media-transcript="{mid}"]');req('actual_owned_caption_loaded_after_inline_jump',wait(lambda:CAPTION in loc('#transcriptResults').inner_text()));ck('inline_route_user_caption_original',CAPTION in loc('#transcriptResults').inner_text())
                inspect('quick_before_gallery_button','dashboard',ROUTES['dashboard'][0]);inspect('quick_open_gallery_button','gallery','#quickOpenGallery');inspect('return_quick','dashboard',ROUTES['dashboard'][0])
                for route,visits in report['routes'].items():ck('same_route_context_is_independent_of_previous_'+route,len({(x['title'],x['subtitle']) for x in visits})==1)
                for route,prefix in [('downloads','/v1/jobs'),('library','/v1/media'),('transcript','/v1/transcript'),('music','/v1/music/songs'),('learning','/v1/learning/courses'),('ai','/v1/ai/providers'),('subscriptions','/v1/subscriptions'),('gallery','/v1/gallery-dl/status'),('plugins','/v1/plugins/status'),('settings','/v1/settings')]:
                    ck('actual_owned_route_HTTP_read_'+route,any(x['path'].startswith(prefix) and x['method']=='GET' and x['status']==200 for x in net['ownedResponses']))
                ck('no_generated_playback_or_provider_action',not any(x['method']!='GET' and x['method']!='HEAD' for x in net['ownedResponses']) and not music.player()['player']['currentMediaId']);report['finalNav']=read()
              except Blocked as e:report['blockedPrecondition']=str(e)
              except BaseException:report['exception']=redact(traceback.format_exc());ck('harness_completed_without_exception',False)
              finally:
                try:report['finalClickTrace']=events();report['preNativeNetwork']=page.evaluate('window.__r142Network()');report['finalNav']=read()
                except Exception as e:report['finalReadbackError']=redact(e)
                probes=report.get('preNativeNetwork',{}).get('probes',[]);ck('exact_helper_attempt_pre_native_only',len(probes)==1 and probes[0]['origin']==common.HELPER and probes[0]['path']=='/health' and 'helperHealth' in probes[0]['stack'] and not report.get('preNativeNetwork',{}).get('unexpected'));ck('zero_external_browser_records_and_no_write_POST',not any(net[k] for k in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses')));ck('no_page_or_CSP_errors',not report['pageErrors'] and not report['cspErrors']);context.close()
            finally:browser.close()
            ck('no_unexpected_Python_IO',not guard.denied);report['pythonIsolation']=guard.report();ck('owned_media_bytes_unchanged',sha(file.read_bytes())==original_sha);ck('no_real_download_jobs',not runtime.list_jobs())
          finally:runtime.stop();server.shutdown();server.server_close();worker.join(timeout=4)
      report['sourceAfter']=common.identity(source);ck('exact_source_clean_unchanged',before==report['sourceAfter']);report['passed']=all(report['checks'].values()) and not report.get('blockedPrecondition') and not report.get('exception')
    except BaseException:report['exception']=redact(traceback.format_exc());raise
    finally:
      (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False),flush=True)
    return 0 if report['passed'] else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);raise SystemExit(run(p.parse_args()))
