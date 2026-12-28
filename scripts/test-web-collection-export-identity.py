"""Real website/browser export: selected Bilibili multipart page versus season.
Parser-shaped metadata and all media are explicitly owned fixtures; no public
provider is contacted. Serve a frozen existing website dist, preserve its
actual JS/WASM, use real selection and browser export controls, save the real
browser-generated file, then probe/fully decode it independently. The fixture
never fabricates export progress, FFmpeg, player events or success.
"""
from __future__ import annotations
import argparse,array,hashlib,json,os,re,subprocess,sys,tempfile,time,traceback
from pathlib import Path
from urllib.parse import parse_qs,urlsplit,unquote,urlencode

SOURCE='https://www.bilibili.com/video/BV1R143OWNED/'
CDN='https://r143-fixtures.example.invalid'
COLLECTION='Owned Collection R143'
ITEMS={
 'p1':{'title':'Owned P1 Red','size':(64,48),'color':'red','rate':8000},
 'p2':{'title':'Owned P2 Green','size':(96,64),'color':'green','rate':16000},
 's1':{'title':'Owned Season 1 Blue','size':(112,80),'color':'blue','rate':24000},
 's2':{'title':'Owned Season 2 Yellow','size':(128,96),'color':'yellow','rate':32000},
}
CASES={'standalone-p2':'p2','both-page2':'p2','both-season2':'s2','both-page2-missing-video':'p2','both-page2-wrong-source-job':'p2','nonbili-page2':'p2'}
MISSING='both-page2-missing-video'
WRONG_JOB='both-page2-wrong-source-job'
GENERIC_PAGE='nonbili-page2'
GENERIC_SOURCE='https://r143-fixtures.example.invalid/article'
PAGE2_SOURCE=SOURCE+'?p=2'
SEASON2_SOURCE='https://www.bilibili.com/video/BV1S2OWNED12/'
CORS={'Access-Control-Allow-Origin':'*','Cross-Origin-Resource-Policy':'cross-origin','Access-Control-Expose-Headers':'Content-Length, Content-Range, Content-Encoding','Cache-Control':'no-store'}

class Blocked(RuntimeError):pass

def sha(b):return hashlib.sha256(b).hexdigest()
def command(*args):return subprocess.check_output(args,timeout=35,stderr=subprocess.PIPE)
def git(source,*args):return command('git','-C',str(source),*args).decode().strip()
def identity(source):return {'commit':git(source,'rev-parse','HEAD'),'tree':git(source,'rev-parse','HEAD^{tree}'),'cleanTracked':not git(source,'status','--porcelain','--untracked-files=no')}
def media_url(item,kind):return f'{CDN}/{item}-{kind}.'+('mp4' if kind=='video' else 'm4a')
def probe(p):return json.loads(command('ffprobe','-v','error','-show_streams','-show_format','-of','json',str(p)))
def video_hash(p):return command('ffmpeg','-nostdin','-v','error','-xerror','-i',str(p),'-map','0:v:0','-an','-f','hash','-hash','sha256','-').decode().strip()
def video_first_rgb(p):
    b=command('ffmpeg','-nostdin','-v','error','-xerror','-i',str(p),'-map','0:v:0','-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-')
    return {'bytes':len(b),'sha256':sha(b),'rgb':list(b[:3])}
def audio_pcm(p):
    b=command('ffmpeg','-nostdin','-v','error','-xerror','-i',str(p),'-map','0:a:0','-ac','1','-c:a','pcm_s16le','-f','s16le','-')
    pcm=array.array('h');pcm.frombytes(b)
    if sys.byteorder!='little':pcm.byteswap()
    return {'bytes':len(b),'sha256':sha(b),'peak':max((abs(v) for v in pcm),default=0)}
def stream_meta(p,kind):
    info=probe(p);s=[x for x in info['streams'] if x['codec_type']==kind];assert len(s)==1
    out={'size':p.stat().st_size,'sha256':sha(p.read_bytes()),'codec':s[0]['codec_name'],'duration':float(s[0]['duration'])}
    if kind=='video':out.update(width=s[0]['width'],height=s[0]['height'],decodedHash=video_hash(p),firstRgb=video_first_rgb(p),frames=int(s[0]['nb_frames']))
    else:out.update(sampleRate=int(s[0]['sample_rate']),pcm=audio_pcm(p))
    return out

def fixtures(root):
    files={};metadata={}
    for key,item in ITEMS.items():
        w,h=item['size'];v=root/f'{key}-video.mp4';a=root/f'{key}-audio.m4a'
        command('ffmpeg','-nostdin','-v','error','-f','lavfi','-i',f"color=c={item['color']}:s={w}x{h}:r=8",'-t','3','-an','-c:v','libx264','-threads','1','-pix_fmt','yuv420p','-movflags','+faststart',str(v))
        command('ffmpeg','-nostdin','-v','error','-f','lavfi','-i',f"anullsrc=r={item['rate']}:cl=mono",'-t','3','-vn','-c:a','aac','-threads','1','-movflags','+faststart',str(a))
        files[media_url(key,'video')]=(key,'video',v.read_bytes())
        files[media_url(key,'audio')]=(key,'audio',a.read_bytes())
        metadata[key]={'video':stream_meta(v,'video'),'audio':stream_meta(a,'audio')}
        assert metadata[key]['video']['frames']==24 and metadata[key]['video']['duration']==3 and metadata[key]['audio']['sampleRate']==item['rate'] and metadata[key]['audio']['pcm']['peak']<=1
    assert len({v['video']['decodedHash'] for v in metadata.values()})==4 and len({v['audio']['sampleRate'] for v in metadata.values()})==4
    return files,metadata

def source_for_case(case):return GENERIC_SOURCE if case==GENERIC_PAGE else SOURCE

def raw_item(key):return {'duration':3,'videoAudioMode':'separate','downloadVideoUrl':media_url(key,'video'),'downloadAudioUrl':media_url(key,'audio')}
def payload(case):
    parent={'url':source_for_case(case),'platform':'generic' if case==GENERIC_PAGE else 'bili','kind':'video','noteType':'video','title':ITEMS['p2']['title'] if case=='standalone-p2' else COLLECTION,**raw_item('p2' if case=='standalone-p2' else 'p1'),'mediaActions':{'video':'merge-then-download','audio':'direct-download'}}
    if case=='standalone-p2':return {'success':True,'data':parent}
    parent.update(kind='picker',isMultiPart=True,currentPage=1,currentItemId='BV1S1OWNED12',pages=[{'page':i,'cid':f'owned-cid-{i}','part':ITEMS[key]['title'],**raw_item(key)} for i,key in enumerate(('p1','p2'),1)],videos=[{'id':f'BV1S{i}OWNED12','title':ITEMS[key]['title'],**raw_item(key),'mediaActions':{'video':'merge-then-download','audio':'direct-download'}} for i,key in enumerate(('s1','s2'),1)])
    if case==MISSING:parent['pages'][1]['downloadVideoUrl']=None
    if case==WRONG_JOB:parent['pages'][1]['downloadVideoUrl']='/api/download?'+urlencode({'url':SOURCE+'?p=1','type':'video','quality':'best'})
    if case==GENERIC_PAGE:
        del parent['videos'];del parent['currentItemId']
    return {'success':True,'data':parent}

OBSERVE="""(()=>{const hits=[];Object.defineProperty(window,'__r143OwnedClicks',{value:()=>hits.slice()});document.addEventListener('click',e=>{const b=e.target instanceof Element?e.target.closest('button'):null;if(b)hits.push({trusted:e.isTrusted,name:b.getAttribute('aria-label')||b.textContent.trim(),at:performance.now()})},true);})();"""

def run(args):
    source=args.source.resolve();dist=source/'dist/client';before=identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'cleanTracked':True},before
    info=json.loads((dist/'build-info.json').read_text());assert info['commit']==before['commit'] and info['tree']==before['tree'] and info['trackedChanges'] is False,info
    origin=args.origin.rstrip('/');u=urlsplit(origin);assert u.scheme=='http' and u.hostname in ('127.0.0.1','localhost') and u.port and not u.path and not u.query and not u.fragment and not u.username and not u.password,origin
    asset_map={'/'+p.relative_to(dist).as_posix():p for p in dist.rglob('*') if p.is_file()}
    chosen=[(name,path) for name,path in asset_map.items() if name.startswith('/assets/') and name.endswith('.js') and '浏览器备用下载'.encode() in path.read_bytes()]
    assert len(chosen)==1,[(n,p.name) for n,p in chosen]
    chunk_path,chunk=chosen[0];chunk_sha=sha(chunk.read_bytes());build_sha=sha((dist/'build-info.json').read_bytes())
    product_files=['src/components/downloader/AdvancedDownloadOptions.tsx','src/components/downloader/VideoResultPanel.tsx','src/components/downloader/SinglePartButtons.tsx','src/components/downloader/collection-download-scope.ts','src/components/downloader/LocalEngineDownloadCard.tsx','src/lib/final-media-export.ts','src/lib/final-media-export-local.ts']
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False);report={'scope':__doc__,'sourceBefore':before,'build':info,'localBuildInfoSha256':build_sha,'servedExportChunk':{'path':chunk_path,'sha256':chunk_sha},'productBlobs':{p:git(source,'rev-parse','HEAD:'+p) for p in product_files},'viewport':[args.width,args.height],'cases':{},'checks':{},'passed':False}
    def ck(case,name,value):
        n=f'{case}/{name}';assert n not in report['checks'];report['checks'][n]=bool(value);print('PASS' if value else 'FAIL',n,flush=True);return bool(value)
    def req(case,name,value):
        if not ck(case,name,value):raise Blocked(case+'/'+name)
    try:
      with tempfile.TemporaryDirectory(prefix='owned-r143-collection-') as td:
        root=Path(td);files,metadata=fixtures(root);report['ownedFixture']=metadata
        # Isolated browser profile/proxy. All actual network continuations are
        # restricted to the supplied frozen app's loopback HTML and assets.
        os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')});os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
          launch={'headless':True,'chromium_sandbox':True,'args':['--disable-dev-shm-usage','--disable-background-networking','--disable-component-update','--disable-domain-reliability','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:9','--proxy-bypass-list=<-loopback>;'+u.netloc]}
          if args.chromium:launch['executable_path']=str(args.chromium.resolve())
          browser=pw.chromium.launch(**launch)
          report['browserVersion']=browser.version
          try:
            for case in args.cases.split(','):
              expected=CASES[case];case_source=source_for_case(case);scene={'expectedItem':expected,'checks':{},'continued':[],'fixtureParser':[],'fixtureMedia':[],'attemptedResolvers':[],'selectedResolverRefusals':[],'selectedResolverResolution':[],'blockedOther':[],'blockedOptional':[],'blockedOwnedParseStats':[],'cdpRequests':[],'browserResponses':[],'pageErrors':[],'consoleErrors':[],'screenshots':[]};report['cases'][case]=scene
              phase=['setup'];downloads=[];responses=[];context=browser.new_context(viewport={'width':args.width,'height':args.height},locale='zh-CN',service_workers='block',accept_downloads=True,reduced_motion='reduce');context.add_init_script(OBSERVE);page=context.new_page();page.set_default_timeout(15000)
              def route(rr):
                q=rr.request;url=urlsplit(q.url);host=f'{url.scheme}://{url.netloc}';query=parse_qs(url.query);method=q.method;row={'origin':host,'path':url.path,'method':method,'resourceType':q.resource_type,'phase':phase[0]}
                if host==origin and method in ('GET','HEAD') and (url.path in ('/zh','/zh.rsc') or url.path in asset_map):
                    scene['continued'].append(row);return rr.continue_()
                if host==origin and url.path in ('/api/web-document','/api/local-parse') and method=='GET' and query.get('url')==[case_source]:
                    scene['fixtureParser'].append({**row,'status':422});return rr.fulfill(status=422,json={'success':False,'code':'UNSUPPORTED_PLATFORM'},headers=CORS)
                if host in (origin,'https://downloader-api.bhwa233.com') and url.path=='/api/parse' and query.get('url')==[case_source] and method=='GET':
                    scene['fixtureParser'].append({**row,'status':200,'metadataFixture':True});return rr.fulfill(json=payload(case),headers=CORS)
                if host in (origin,'https://downloader-api.bhwa233.com') and url.path=='/api/parse' and method=='OPTIONS':
                    scene['fixtureParser'].append({**row,'status':204});return rr.fulfill(status=204,headers={**CORS,'Access-Control-Allow-Methods':'GET, OPTIONS','Access-Control-Allow-Headers':'*'})
                if q.url in files and method in ('GET','HEAD'):
                    item,kind,body=files[q.url];length=len(body);start=0;end=length-1;status=200;headers={**CORS,'Content-Type':('video/mp4' if kind=='video' else 'audio/mp4'),'Accept-Ranges':'bytes'};rng=q.headers.get('range')
                    if rng:
                        match=re.fullmatch(r'bytes=(\d+)-(\d*)',rng)
                        if not match or int(match[1])>=length:return rr.fulfill(status=416,headers={**headers,'Content-Range':f'bytes */{length}'})
                        start=int(match[1]);end=min(end,int(match[2])) if match[2] else end
                        if end<start:return rr.fulfill(status=416,headers={**headers,'Content-Range':f'bytes */{length}'})
                        status=206;headers['Content-Range']=f'bytes {start}-{end}/{length}'
                    data=body[start:end+1];headers['Content-Length']=str(len(data));scene['fixtureMedia'].append({**row,'item':item,'kind':kind,'status':status,'range':rng,'bytes':len(data) if method=='GET' else 0,'bodySha256':sha(data) if method=='GET' else None,'fullSourceSha256':sha(body)});return rr.fulfill(status=status,headers=headers,body=data if method=='GET' else b'')
                # Missing selected track: the only permissible resolver is
                # the real request for that exact selected page. Return a
                # controlled missing-media response; never resolve to parent
                # or other collection bytes and never contact a provider.
                if case==MISSING and phase[0]=='export' and host in (origin,'https://downloader-api.bhwa233.com') and url.path=='/api/download' and query=={'url':[PAGE2_SOURCE],'type':['video'],'quality':['best']} and method in ('HEAD','GET'):
                    status=405 if method=='HEAD' else 404;scene['selectedResolverRefusals'].append({**row,'sourceUrl':query['url'][0],'type':query['type'][0],'status':status})
                    return rr.fulfill(status=status,headers=CORS,body=b'') if method=='HEAD' else rr.fulfill(status=status,headers=CORS,json={'success':False,'code':'NOT_FOUND','message':'Owned selected page has no video'})
                # A stale parser video job names P1, but the chosen P2 may
                # resolve afresh only through the exact source of that page.
                # This synthetic resolver returns its own real CDN fixture;
                # the browser still must perform both real media fetches and
                # decode/merge/save the complete selected media itself.
                if case==WRONG_JOB and phase[0]=='export' and host in (origin,'https://downloader-api.bhwa233.com') and url.path=='/api/download' and query=={'url':[PAGE2_SOURCE],'type':['video'],'quality':['best']} and method in ('HEAD','GET'):
                    status=405 if method=='HEAD' else 200;scene['selectedResolverResolution'].append({**row,'sourceUrl':query['url'][0],'type':query['type'][0],'status':status})
                    return rr.fulfill(status=status,headers=CORS,body=b'') if method=='HEAD' else rr.fulfill(status=status,headers=CORS,json={'success':True,'url':media_url('p2','video')})
                if url.path in ('/api/download','/api/play','/download','/download-batch'):
                    # No new resolution job or native handoff is necessary for
                    # these exact parser-selected direct tracks. Never simulate
                    # a successful desktop/remote download.
                    scene['attemptedResolvers'].append({**row,'type':query.get('type'),'selectedItem':query.get('item'),'sourceUrl':query.get('url')});return rr.abort()
                # Real app records its own successful parse statistics once.
                # This owned, bodyless, parse-phase request is still aborted,
                # never forwarded to the worker or an external stats service.
                # A duplicate or any changed path/body/method stays forbidden.
                if host==origin and url.path=='/api/site-stats' and not url.query and not url.fragment and method=='POST' and phase[0]=='parse' and q.post_data is None and not scene['blockedOwnedParseStats'] and sum(1 for x in scene['fixtureParser'] if x.get('metadataFixture'))==1:
                    scene['blockedOwnedParseStats'].append({**row,'bodyAbsent':True,'forwarded':False});return rr.abort()
                if (url.hostname in ('localhost','127.0.0.1') and url.port in (17836,17837) and url.path in ('/status','/health') and method=='GET') or (host==origin and url.path=='/api/site-stats' and method=='GET'):
                    scene['blockedOptional'].append(row);return rr.abort()
                scene['blockedOther'].append(row);return rr.abort()
              context.route('**/*',route);page.on('download',lambda d:downloads.append(d));page.on('pageerror',lambda e:scene['pageErrors'].append(str(e)));page.on('console',lambda m:scene['consoleErrors'].append(m.text) if m.type=='error' else None)
              def response(r):
                  x=urlsplit(r.url);scene['browserResponses'].append({'origin':f'{x.scheme}://{x.netloc}','path':x.path,'status':r.status,'method':r.request.method,'phase':phase[0]})
                  if f'{x.scheme}://{x.netloc}'==origin and x.path==chunk_path:responses.append(r)
              page.on('response',response);cdp=context.new_cdp_session(page);cdp.send('Network.enable');cdp.on('Network.requestWillBeSent',lambda e:scene['cdpRequests'].append({'origin':f"{urlsplit(e['request']['url']).scheme}://{urlsplit(e['request']['url']).netloc}",'path':urlsplit(e['request']['url']).path,'method':e['request']['method']}))
              def shot(name):
                  f=f'{case}-{name}.png';page.screenshot(path=str(out/f),timeout=12000);scene['screenshots'].append(f)
              try:
                # This API-client read is confined to the validated owned
                # origin and does not follow redirects. Also compare the real
                # loaded browser export bundle against the frozen file hash.
                b=context.request.get(origin+'/build-info.json',max_redirects=0,timeout=10000);req(case,'real_served_build_identity',b.status==200 and b.json()==info and sha(b.body())==build_sha)
                page.goto(origin+'/zh',wait_until='domcontentloaded',timeout=40000);phase[0]='parse';inp=page.locator('#url');inp.fill(case_source);page.locator('form').filter(has=inp).locator('button[type=submit]').click();start=page.get_by_role('button',name='浏览器备用下载',exact=True);start.wait_for(state='visible',timeout=35000)
                req(case,'actual_control_and_exact_parser_fixture',start.count()==1 and start.is_enabled() and any(r['status']==200 and r.get('metadataFixture') for r in scene['fixtureParser']))
                phase[0]='selection';title=page.locator('[data-result-title]');req(case,'actual_result_title_present',title.count()==1 and title.is_visible())
                if case!='standalone-p2':
                    if case=='both-season2':
                        all_mode=page.get_by_role('button',name='整个合集',exact=True);req(case,'real_page_collection_controls_available',all_mode.count()==1 and all_mode.is_enabled());all_mode.click();req(case,'real_previous_all_mode_selected',all_mode.get_attribute('aria-pressed')=='true')
                        all_skip=page.locator('label').filter(has_text='跳过已下载内容').locator('input[type="checkbox"]')
                        skip=page.locator('[data-download-settings] label').filter(has_text='跳过已下载内容').locator('input[type="checkbox"]')
                        scene['localSkipControl']={'allMatchingCheckboxes':all_skip.count(),'currentDownloadSettingsMatches':skip.count(),'visible':skip.count()==1 and skip.is_visible(),'enabled':skip.count()==1 and skip.is_enabled()}
                        req(case,'real_other_local_setting_reachable',skip.count()==1 and skip.is_visible() and skip.is_enabled());skip.scroll_into_view_if_needed();skip.check();req(case,'real_other_local_setting_changed',skip.is_checked());shot('local-settings-changed')
                        tab=page.get_by_role('button',name='共 2 个视频',exact=True);req(case,'real_season_tab_reachable',tab.count()==1 and tab.is_enabled());tab.click();req(case,'real_season_tab_selected',tab.get_attribute('aria-pressed')=='true')
                    elif case==GENERIC_PAGE:
                        req(case,'generic_page_initial_no_parent_local_handoff',page.locator('[data-download-settings] [data-local-engine-header]').count()==0 and page.get_by_role('button',name='整个合集',exact=True).count()==0)
                    else:
                        tab=page.get_by_role('button',name='共 2 个分P',exact=True);req(case,'real_multipart_tab_selected',tab.count()==1 and tab.get_attribute('aria-pressed')=='true')
                    label='播放音频: '+ITEMS[expected]['title'];select=page.get_by_role('button',name=label,exact=True);req(case,'real_other_item_control_reachable',select.count()==1 and select.is_enabled());row=page.locator('[aria-current="true"]').filter(has=select);req(case,'selection_before_click_is_not_target',row.count()==0);select.click();row.wait_for(state='visible',timeout=8000);req(case,'actual_selected_target_row',row.count()==1 and ITEMS[expected]['title'] in row.inner_text());req(case,'actual_selected_user_click_trusted',any(e['trusted'] and e['name']==label for e in page.evaluate('window.__r143OwnedClicks()')));shot('selected')
                    if case=='both-season2':
                        ck(case,'actual_season_never_exposes_parent_page_batch',page.get_by_role('button',name='整个合集',exact=True).count()==0 and page.get_by_role('button',name='选择部分',exact=True).count()==0);ck(case,'same_other_local_setting_kept_on_season',skip.count()==1 and skip.is_checked())
                    if case==GENERIC_PAGE:
                        ck(case,'generic_selected_page_no_parent_local_handoff',page.locator('[data-download-settings] [data-local-engine-header]').count()==0 and page.get_by_role('button',name='整个合集',exact=True).count()==0)
                expected_title=ITEMS[expected]['title'] if case=='standalone-p2' else COLLECTION+' · '+ITEMS[expected]['title'];page.wait_for_function('(s)=>document.querySelector("[data-result-title]")?.textContent===s',arg=expected_title,timeout=8000);req(case,'actual_result_title_is_selected_item',title.inner_text()==expected_title)
                req(case,'real_export_js_loaded_exact_bytes',bool(responses) and any(r.status==200 and sha(r.body())==chunk_sha for r in responses));start.scroll_into_view_if_needed();shot('before');phase[0]='export';start.click()
                until=time.monotonic()+args.export_timeout
                while time.monotonic()<until and not downloads:
                    if page.get_by_role('alert').filter(has_text=re.compile('生成最终视频失败|已停止|引擎未能启动|无法访问媒体')).count():break
                    page.wait_for_timeout(120)
                page.wait_for_timeout(400);scene['clicks']=page.evaluate('window.__r143OwnedClicks()');scene['actualVisibleStatus']=page.locator('[data-result-card-header]').inner_text()+'\n'+page.locator('body').inner_text()[-6000:]
                ck(case,'real_export_click_trusted',any(e['trusted'] and e['name']=='浏览器备用下载' for e in scene['clicks']));export_media=[x for x in scene['fixtureMedia'] if x['phase']=='export' and x['method']=='GET' and x['resourceType']!='media'];scene['actualExportMedia']=export_media
                if case==MISSING:
                    selected=scene['selectedResolverRefusals'];scene['downloadCount']=len(downloads)
                    ck(case,'missing_selected_video_resolves_exact_page_only',[(x['method'],x['sourceUrl'],x['type'],x['status']) for x in selected]==[('HEAD',PAGE2_SOURCE,'video',405),('GET',PAGE2_SOURCE,'video',404)] and not any(x['phase']=='export' for x in scene['attemptedResolvers']))
                    ck(case,'missing_selected_track_never_fetches_parent_or_other_media',not export_media)
                    ck(case,'missing_selected_video_visible_failure_and_user_retry',page.get_by_role('alert').filter(has_text='生成最终视频失败').count()>=1 and start.is_visible() and start.is_enabled())
                    ck(case,'missing_selected_video_never_publishes_or_claims_success',not downloads and not page.get_by_text('100%',exact=True).count())
                    scene['missingSelectedVideoNoArtifact']=not downloads
                    if downloads:
                        # Preserve actual unexpected output for root, rather
                        # than only an assertion. It must never count as green.
                        d=downloads[0];file=out/f'{case}-unexpected-output.mp4';d.save_as(str(file));scene['actualName']=d.suggested_filename;scene['actualFileSha256']=sha(file.read_bytes());scene['actualProbe']={'video':stream_meta(file,'video'),'audio':stream_meta(file,'audio')}
                else:
                    ck(case,'real_export_fetches_selected_video_and_audio_only',len(export_media)==2 and {(x['item'],x['kind'],x['status'],x['range']) for x in export_media}=={(expected,'video',200,None),(expected,'audio',200,None)} and all(x['bodySha256']==metadata[expected][x['kind']]['sha256'] for x in export_media))
                    ck(case,'no_remote_or_desktop_resolution_attempt',not any(x['phase']=='export' for x in scene['attemptedResolvers']))
                    if case==WRONG_JOB:
                        ck(case,'stale_parser_job_only_resolves_exact_selected_page',[(x['method'],x['sourceUrl'],x['type'],x['status']) for x in scene['selectedResolverResolution']]==[('HEAD',PAGE2_SOURCE,'video',405),('GET',PAGE2_SOURCE,'video',200)] and not any(x['phase']=='export' for x in scene['attemptedResolvers']))
                    scene['downloadCount']=len(downloads);ck(case,'actual_one_browser_download',len(downloads)==1)
                    if len(downloads)==1:
                        d=downloads[0];file=out/f'{case}-actual-output.mp4';d.save_as(str(file));scene['actualName']=d.suggested_filename;scene['actualFileSha256']=sha(file.read_bytes());scene['actualFileSize']=file.stat().st_size;v=stream_meta(file,'video');a=stream_meta(file,'audio');scene['actualProbe']={'video':v,'audio':a};scene['actualDecodedIdentityMatches']=[k for k,m in metadata.items() if v['decodedHash']==m['video']['decodedHash'] and a['sampleRate']==m['audio']['sampleRate']];ff=probe(file);ck(case,'actual_two_streams_and_complete_duration',len(ff['streams'])==2 and v['codec']=='h264' and a['codec']=='aac' and v['frames']==24 and abs(v['duration']-3)<.1 and abs(a['duration']-3)<.1 and a['pcm']['peak']<=1)
                        ck(case,'actual_download_filename_matches_selected_title',scene['actualName']==ITEMS[expected]['title']+'.mp4')
                        ck(case,'actual_decoded_video_and_audio_identity_is_selected_item',scene['actualDecodedIdentityMatches']==[expected] and (v['width'],v['height'])==ITEMS[expected]['size'] and v['firstRgb']==metadata[expected]['video']['firstRgb'])
                        ck(case,'real_completed_100_percent',page.get_by_text('100%',exact=True).count()==1)
                        expected_source=None if case==GENERIC_PAGE else SOURCE if case=='standalone-p2' else SEASON2_SOURCE if case=='both-season2' else PAGE2_SOURCE;scene['actualSourceComment']=ff['format'].get('tags',{}).get('comment')
                        if case==GENERIC_PAGE:ck(case,'actual_export_metadata_source_is_selected_identity',scene['actualSourceComment'] is None)
                        else:ck(case,'actual_export_metadata_source_is_selected_identity',scene['actualSourceComment']=='Source: '+expected_source)
                    else:
                        scene['noCompletedArtifact']=True;ck(case,'actual_two_streams_and_complete_duration',False);ck(case,'actual_download_filename_matches_selected_title',False);ck(case,'actual_decoded_video_and_audio_identity_is_selected_item',False);ck(case,'real_completed_100_percent',False)
                        ck(case,'actual_export_metadata_source_is_selected_identity',False)
                if case==GENERIC_PAGE:
                    ck(case,'generic_unresolved_scope_never_attempts_native_handoff',not any(x['path'] in ('/download','/download-batch') or x['method']=='POST' for x in scene['attemptedResolvers']))
                shot('after')
                if case=='both-season2':
                    phase[0]='scope-return';back=page.get_by_role('button',name='共 2 个分P',exact=True);req(case,'real_return_page_tab_reachable',back.count()==1 and back.is_enabled());back.click();current_mode=page.get_by_role('button',name='当前一项',exact=True);current_mode.wait_for(state='visible',timeout=8000);ck(case,'return_page_batch_reset_to_current_not_old_all',current_mode.get_attribute('aria-pressed')=='true' and page.get_by_role('button',name='整个合集',exact=True).get_attribute('aria-pressed')=='false');ck(case,'other_local_setting_kept_when_returning',skip.count()==1 and skip.is_checked());shot('scope-returned')
              except Blocked as error:scene['blockedPrecondition']=str(error);shot('blocked')
              except BaseException:scene['exception']=traceback.format_exc();ck(case,'completed_without_harness_exception',False)
              finally:
                # Background UI integrations may make logical attempts which
                # are blocked before transport. Keep that trace; do not claim
                # zero browser logical requests when serving fixture URLs.
                ck(case,'all_actual_network_continuations_owned_app_assets',bool(scene['continued']) and all(x['origin']==origin and (x['path'] in ('/zh','/zh.rsc') or x['path'] in asset_map) for x in scene['continued']))
                ck(case,'exact_bodyless_owned_parse_stats_attempt_blocked_not_forwarded',len(scene['blockedOwnedParseStats'])==1 and scene['blockedOwnedParseStats'][0]['origin']==origin and scene['blockedOwnedParseStats'][0]['path']=='/api/site-stats' and scene['blockedOwnedParseStats'][0]['method']=='POST' and scene['blockedOwnedParseStats'][0]['phase']=='parse' and scene['blockedOwnedParseStats'][0]['bodyAbsent'] is True and scene['blockedOwnedParseStats'][0]['forwarded'] is False and not any(x['path']=='/api/site-stats' and x['method']=='POST' for x in scene['continued']));ck(case,'no_browser_page_errors',not scene['pageErrors']);scene['forbiddenMutatingAttempts']=[x for x in scene['blockedOther'] if x['method'] not in ('GET','HEAD','OPTIONS')];ck(case,'no_nonfixture_mutating_requests',not scene['forbiddenMutatingAttempts']);context.close()
          finally:browser.close()
      report['sourceAfter']=identity(source);ck('scope','frozen_source_build_unchanged',report['sourceAfter']==before and sha(chunk.read_bytes())==chunk_sha and sha((dist/'build-info.json').read_bytes())==build_sha);report['passed']=len(report['cases'])==len(args.cases.split(',')) and all(report['checks'].values()) and not any(s.get('exception') or s.get('blockedPrecondition') for s in report['cases'].values())
    except BaseException:report['exception']=traceback.format_exc();raise
    finally:
      (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failures':[k for k,v in report['checks'].items() if not v],'actualDecodedIdentities':{k:v.get('actualDecodedIdentityMatches') for k,v in report['cases'].items()}},ensure_ascii=False),flush=True)
    return 0 if report['passed'] else 1

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--source',type=Path,required=True);ap.add_argument('--expect-commit',required=True);ap.add_argument('--expect-tree',required=True);ap.add_argument('--origin',required=True);ap.add_argument('--out',type=Path,required=True);ap.add_argument('--chromium',type=Path);ap.add_argument('--width',type=int,default=1440);ap.add_argument('--height',type=int,default=900);ap.add_argument('--export-timeout',type=int,default=100);ap.add_argument('--cases',default=','.join(CASES));a=ap.parse_args();assert a.cases and len(set(a.cases.split(',')))==len(a.cases.split(',')) and set(a.cases.split(','))<=CASES.keys();raise SystemExit(run(a))
