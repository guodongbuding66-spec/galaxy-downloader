"""Actual local dashboard skin cards under the unchanged production CSP.

Inspect the nine bundled themes, 36 palette swatches and six backgrounds in
real Chromium, including rendered screenshot pixels and actual filter/button
interactions. The unrelated preview helper is rejected before native fetch;
no helper service, external site, user file, or provider download is accessed.
The default first-background opacity is separately observed, not a CSP gate.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlsplit
import zlib

# Independently explicit contract, not read from the app's rendered data.
PRESETS = {
    'workbench-light': ('#EEF1F4','#FCFDFE','#2455B5','#182331','neutral'),
    'studio-graphite': ('#121315','#161719','#6F8FFF','#F1F2F4','neutral'),
    'obsidian-jade': ('#0D0E0F','#16181A','#8FB9AD','#F2F0EA','green'),
    'titanium-fog': ('#0E1013','#171A1F','#94A8BF','#F1F3F5','blue'),
    'carbon-copper': ('#0D0C0B','#181614','#B99072','#F2EEE8','warm'),
    'plum-ink': ('#0D0B10','#17141A','#A795AF','#F1EEF2','purple'),
    'arctic-ink': ('#091013','#121A1E','#88B5BE','#EFF4F4','blue'),
    'moss-studio': ('#0D0F0C','#161A15','#91A681','#F0F1EC','green'),
    'mono-pro': ('#090A0A','#131515','#D6D8D7','#F4F4F2','mono'),
}
BACKGROUNDS = {
    'none': '#111315',
    'sumi': 'radial-gradient(circle at 72% 12%, rgba(128,138,133,.16), transparent 38%), radial-gradient(circle at 22% 78%, rgba(83,95,91,.10), transparent 32%), linear-gradient(145deg, #0b0c0d, #101312 58%, #0a0b0c)',
    'mineral': 'radial-gradient(circle at 78% 10%, rgba(106,139,132,.22), transparent 40%), radial-gradient(circle at 18% 80%, rgba(71,91,88,.12), transparent 34%), linear-gradient(145deg, #0a0d0d, #101514 58%, #0a0c0c)',
    'ember': 'radial-gradient(circle at 74% 12%, rgba(175,103,64,.19), transparent 36%), radial-gradient(circle at 15% 82%, rgba(102,63,47,.12), transparent 32%), linear-gradient(145deg, #0d0b0a, #16110f 60%, #0c0b0a)',
    'aurora': 'radial-gradient(circle at 76% 8%, rgba(77,136,151,.20), transparent 38%), radial-gradient(circle at 32% 86%, rgba(117,82,136,.14), transparent 34%), linear-gradient(145deg, #090d11, #10151b 58%, #0b0d12)',
    'linen': 'linear-gradient(135deg, rgba(255,255,255,.025) 25%, transparent 25%) 0 0/18px 18px, linear-gradient(315deg, rgba(255,255,255,.018) 25%, transparent 25%) 0 0/18px 18px, #0e0f10',
}
# Expected wallpaper image-only layers for the preserved bundled shorthand.
LINEN_IMAGE = ('linear-gradient(135deg, rgba(255,255,255,.025) 25%, transparent 25%), '
               'linear-gradient(315deg, rgba(255,255,255,.018) 25%, transparent 25%), '
               'linear-gradient(#0e0f10, #0e0f10)')
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self' http://127.0.0.1:17837; "
       "img-src 'self' data: https:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
TOKEN='owned-r130-skin-preview-fixture'
HELPER='http://127.0.0.1:17837'


def identity(source):
    def git(*args): return subprocess.check_output(['git','-C',str(source),*args],text=True).strip()
    return {'commit':git('rev-parse','HEAD'),'tree':git('rev-parse','HEAD^{tree}'),'clean':not bool(git('status','--porcelain'))}


def hex_rgb(value): return tuple(int(value[i:i+2],16) for i in (1,3,5))
def rgb_css(value): return 'rgb('+', '.join(map(str,hex_rgb(value)))+')'
def pixel_matches(actual,expected,tolerance=3): return max(abs(a-b) for a,b in zip(actual,expected))<=tolerance


def screenshot_png(data):
    """Decode only our own Chromium 8-bit RGB/RGBA non-interlaced PNG screenshot."""
    assert data[:8]==b'\x89PNG\r\n\x1a\n'; pos=8; idat=[]; header=None
    while pos<len(data):
        size=struct.unpack_from('>I',data,pos)[0];kind=data[pos+4:pos+8];chunk=data[pos+8:pos+8+size];pos+=12+size
        if kind==b'IHDR':header=struct.unpack('>IIBBBBB',chunk)
        elif kind==b'IDAT':idat.append(chunk)
        elif kind==b'IEND':break
    w,h,depth,kind,compression,filter_method,interlace=header
    assert 1<=w<=4000 and 1<=h<=4000 and depth==8 and kind in (2,6) and compression==filter_method==interlace==0
    ch=3 if kind==2 else 4;stride=w*ch;raw=zlib.decompress(b''.join(idat));assert len(raw)==h*(stride+1)
    rows=[];prev=bytearray(stride)
    for row in range(h):
        start=row*(stride+1);mode=raw[start];line=bytearray(raw[start+1:start+1+stride]);assert mode in range(5)
        if mode:
            for i in range(stride):
                a=line[i-ch] if i>=ch else 0;b=prev[i];c=prev[i-ch] if i>=ch else 0
                if mode==1:x=a
                elif mode==2:x=b
                elif mode==3:x=(a+b)//2
                else:
                    p=a+b-c;pa,pb,pc=abs(p-a),abs(p-b),abs(p-c);x=a if pa<=pb and pa<=pc else b if pb<=pc else c
                line[i]=(line[i]+x)&255
        rows.append(line);prev=line
    def pixel(x,y):
        assert 0<=x<w and 0<=y<h,(x,y,w,h)
        return tuple(rows[y][x*ch:x*ch+3])
    return w,h,pixel


def rendered_samples(data,box,points):
    w,h,pixel=screenshot_png(data);samples={}
    for name,rect,xf,yf in points:
        x=round((rect['x']+rect['w']*xf-box['x'])/box['w']*w-.5)
        y=round((rect['y']+rect['h']*yf-box['y'])/box['h']*h-.5)
        assert 1<=x<w-1 and 1<=y<h-1,(name,x,y,w,h)
        nearby=[pixel(x+dx,y+dy) for dx in (-1,0,1) for dy in (-1,0,1)]
        median=[sorted(p[i] for p in nearby)[4] for i in range(3)]
        samples[name]={'xy':[x,y],'rgb':median}
    return {'size':[w,h],'points':samples}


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


def run(args):
    source=args.source.resolve();before=identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True}
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False);sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    report={'scope':__doc__,'sourceBefore':before,'viewport':[args.width,args.height],'checks':{},'cardEvidence':{},'filterEvidence':{},'backgroundEvidence':{},'screenshots':[],'pageErrors':[],'cspErrors':[],'passed':False}
    net={k:[] for k in ('blockedRoutes','nonOwnedFailures','nonOwnedResponses','cdpNonOwnedRequests','cdpNonOwnedResponses','cdpNonOwnedFailures','apiReads')};report['network']=net
    def check(name,condition):report['checks'][name]=bool(condition);print('PASS' if condition else 'FAIL',name,flush=True)
    def save(name,bytes_):
        (out/name).write_bytes(bytes_);report['screenshots'].append(name)
    try:
        with tempfile.TemporaryDirectory(prefix='owned-r130-skin-preview-') as tmp:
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
            server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',media);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            origin=f'http://127.0.0.1:{server.server_port}';net['ownedOrigin']=origin;net['helperScope']='exact logical GET/health rejected before native fetch; not a real helper test'
            from playwright.sync_api import sync_playwright
            try:
                with sync_playwright() as pw:
                    proxy='http://127.0.0.1:9';bypass='<-loopback>;'+urlsplit(origin).netloc
                    launch={'headless':True,'chromium_sandbox':True,'args':['--disable-background-networking','--disable-sync','--disable-component-update','--disable-domain-reliability','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--proxy-server='+proxy,'--proxy-bypass-list='+bypass]}
                    if args.chromium:launch['executable_path']=str(args.chromium.resolve())
                    browser=pw.chromium.launch(**launch);context=browser.new_context(viewport={'width':args.width,'height':args.height},device_scale_factor=1,color_scheme='light',reduced_motion='reduce',service_workers='block')
                    page=context.new_page();page.set_default_timeout(8000);cdp=install_isolation(context,page,origin,net)
                    page.on('pageerror',lambda e:report['pageErrors'].append(str(e).replace(TOKEN,'<fixture-token>')))
                    def console(msg):
                        if msg.type=='error' and 'Content Security Policy' in msg.text:report['cspErrors'].append({'text':msg.text.replace(TOKEN,'<fixture-token>')[:600],'location':msg.location})
                    page.on('console',console)
                    def shot(name):save(name,page.screenshot(timeout=12000))
                    def ui_state():
                        return page.evaluate("""()=>{const root=document.documentElement,s=getComputedStyle(root),wall=getComputedStyle(document.body,'::before');return {skin:root.dataset.gleSkin,tone:root.dataset.gleTone,scheme:s.colorScheme,palette:['--gle-canvas','--gle-surface','--gle-accent','--gle-text'].map(x=>s.getPropertyValue(x).trim()),background:window.GalaxySkin.getState().background,wallImage:wall.backgroundImage,wallOpacity:wall.opacity,wallSize:wall.backgroundSize,wallRepeat:wall.backgroundRepeat,wallPosition:wall.backgroundPosition,wallFilter:wall.filter,selectedPresets:[...document.querySelectorAll('[data-skin-preset].is-selected')].map(n=>n.dataset.skinPreset),selectedBackgrounds:[...document.querySelectorAll('[data-skin-background].is-selected')].map(n=>n.dataset.skinBackground)}}""")
                    def expected_linen_geometry(tile,position='center'):
                        # Canonicalize independent fixed image/size/repeat
                        # literals in this real browser. The reference is
                        # hidden and never becomes app wallpaper or pixels.
                        return page.evaluate("""([image,tile,position])=>{const ref=document.createElement('span');ref.hidden=true;
                            ref.style.backgroundImage=image;ref.style.backgroundSize=`${tile} ${tile}, ${tile} ${tile}, 100% auto`;
                            ref.style.backgroundRepeat='repeat, repeat, no-repeat';ref.style.backgroundPosition=position;document.body.append(ref);
                            const css=getComputedStyle(ref);const result={wallImage:css.backgroundImage,wallSize:css.backgroundSize,
                                wallRepeat:css.backgroundRepeat,wallPosition:css.backgroundPosition};ref.remove();return result;}""",[LINEN_IMAGE,tile,position])
                    def exact_linen_geometry(observed,tile,position='center'):
                        expected=expected_linen_geometry(tile,position)
                        return (observed['background']['type']=='gradient' and observed['background']['value']==BACKGROUNDS['linen']
                                and observed['selectedBackgrounds']==['linen'] and expected['wallImage']!='none'
                                and expected['wallImage'].count('linear-gradient(')==3
                                and all(observed[k]==v for k,v in expected.items()))
                    def cards():return page.locator('#skinLibraryGrid [data-skin-preset]')
                    def ids():return cards().evaluate_all('nodes=>nodes.map(n=>n.dataset.skinPreset)')
                    def card_data(pid,pixels=False):
                        card=page.locator(f'[data-skin-preset="{pid}"]');card.scroll_into_view_if_needed()
                        data=card.evaluate("""n=>{const p=n.querySelector('.skin-preset-preview'),s=getComputedStyle(p),rect=x=>{const r=x.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height}};const child=x=>({rect:rect(x),color:getComputedStyle(x).backgroundColor});return {id:n.dataset.skinPreset,card:rect(n),preview:rect(p),vars:['--p-bg','--p-surface','--p-accent','--p-text'].map(x=>s.getPropertyValue(x).trim()),canvas:s.backgroundColor,before:getComputedStyle(p,'::before').backgroundColor,after:getComputedStyle(p,'::after').backgroundColor,icon:child(p.querySelector('i')),text:child(p.querySelector('b')),accent2:child(p.querySelector('em')),dots:[...n.querySelectorAll('.skin-palette-dots i')].map(child),viewport:{w:innerWidth,h:innerHeight}}}""")
                        if pixels:
                            png=card.screenshot(timeout=10000);name=f'card-{pid}.png';save(name,png)
                            pts=[('canvas',data['preview'],.25,.50),('surface',data['preview'],.76,.25),('accent',data['icon']['rect'],.5,.5)]
                            pts.extend((f'dot{i}',d['rect'],.5,.5) for i,d in enumerate(data['dots']))
                            data['pixels']=rendered_samples(png,data['card'],pts);data['screenshot']=name
                        return data
                    def good_preview(data,pid):
                        canvas,surface,accent,text,_=PRESETS[pid]
                        r=data['preview'];v=data['viewport'];visible=(r['w']>=40 and r['h']>=30 and r['x']+r['w']>0 and r['y']+r['h']>0 and r['x']<v['w'] and r['y']<v['h'])
                        return (visible and data['vars']==[canvas,surface,accent,text] and data['canvas']==rgb_css(canvas)
                                and data['before'] not in ('transparent','rgba(0, 0, 0, 0)') and data['after']==rgb_css(surface)
                                and data['icon']['color']==rgb_css(accent) and data['text']['color']==rgb_css(text) and data['accent2']['color']==rgb_css(accent))
                    def good_dots(data,pid):
                        return (len(data['dots'])==4 and [d['color'] for d in data['dots']]==[rgb_css(c) for c in PRESETS[pid][:4]]
                                and all(d['rect']['w']>=6 and d['rect']['h']>=6 for d in data['dots']))
                    def pixel_gate(data,pid,palette=False):
                        canvas,surface,accent,text,_=PRESETS[pid];pts=data['pixels']['points']
                        wanted={f'dot{i}':c for i,c in enumerate((canvas,surface,accent,text))} if palette else {'canvas':canvas,'surface':surface,'accent':accent}
                        return all(pixel_matches(pts[k]['rgb'],hex_rgb(c)) for k,c in wanted.items())
                    try:
                        response=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000)
                        report['dashboardCsp']=response.headers.get('content-security-policy','');check('actual_strict_production_csp_unchanged',report['dashboardCsp']==CSP)
                        page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline' && document.querySelector('#metricEngine')?.textContent==='在线'",timeout=12000)
                        page.evaluate('document.fonts.ready')
                        check('actual_dashboard_reads_authorized_fixture_api',all(any(r['path']==p and r['status']==200 for r in net['apiReads']) for p in ('/v1/status','/v1/jobs')))
                        initial=ui_state();report['initialSkin']=initial;check('actual_fresh_default_light_skin',initial['skin']=='workbench-light' and initial['tone']==initial['scheme']=='light' and initial['palette']==list(PRESETS['workbench-light'][:4]))
                        page.locator('#skinStudioButton').click();page.wait_for_function("document.querySelector('#skinStudioRoot')?.getAttribute('aria-hidden')==='false'&&document.querySelector('[data-skin-pane=library]:not(.is-hidden)')")
                        check('actual_theme_library_open_and_nine_stable_ids',ids()==list(PRESETS) and page.locator('[data-skin-pane="library"]').is_visible())
                        shot('01-actual-theme-library-top.png')
                        for pid in PRESETS:
                            data=card_data(pid,True);report['cardEvidence'][pid]=data
                            check(f'{pid}_actual_preview_cssom',good_preview(data,pid))
                            check(f'{pid}_actual_four_swatch_cssom',good_dots(data,pid))
                            check(f'{pid}_actual_rendered_canvas_surface_accent_pixels',pixel_gate(data,pid))
                            check(f'{pid}_actual_four_rendered_swatch_pixels',pixel_gate(data,pid,True))
                        shot('02-actual-theme-library-bottom.png')
                        for category in ('neutral','green','blue','warm','purple','mono','all'):
                            control=page.locator(f'[data-skin-filter="{category}"]');control.click()
                            wanted=[pid for pid,p in PRESETS.items() if category=='all' or p[-1]==category]
                            page.wait_for_function("wanted=>[...document.querySelectorAll('#skinLibraryGrid [data-skin-preset]')].map(n=>n.dataset.skinPreset).join(',')===wanted.join(',')",arg=wanted)
                            evidence={pid:card_data(pid) for pid in wanted};report['filterEvidence'][category]=evidence
                            check(f'actual_filter_{category}_exact_ids_and_active',ids()==wanted and 'is-active' in (control.get_attribute('class') or ''))
                            check(f'actual_filter_{category}_rebuilt_preview_and_all_swatch_cssom',all(good_preview(d,pid) and good_dots(d,pid) for pid,d in evidence.items()))
                            if category=='green':shot('03-actual-green-filter.png')
                        page.locator('[data-skin-tab="background"]').click();pane=page.locator('[data-skin-pane="background"]');pane.wait_for(state='visible')
                        bg_cards=page.locator('#skinBackgroundGrid [data-skin-background]')
                        check('actual_background_tab_six_stable_ids',bg_cards.evaluate_all('ns=>ns.map(n=>n.dataset.skinBackground)')==list(BACKGROUNDS))
                        shot('04-actual-background-library.png')
                        for bid,value in BACKGROUNDS.items():
                            card=page.locator(f'[data-skin-background="{bid}"]');card.scroll_into_view_if_needed()
                            data=card.evaluate("""(n,value)=>{const preview=n.querySelector('span'),s=getComputedStyle(preview),rect=x=>{const r=x.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height}};const ref=document.createElement('span');ref.hidden=true;ref.style.background=value;document.body.append(ref);const expected=getComputedStyle(ref);const output={card:rect(n),preview:rect(preview),color:s.backgroundColor,image:s.backgroundImage,expectedColor:expected.backgroundColor,expectedImage:expected.backgroundImage,parentColor:getComputedStyle(n).backgroundColor};ref.remove();return output}""",value)
                            png=card.screenshot(timeout=10000);name=f'background-{bid}.png';save(name,png);data['pixels']=rendered_samples(png,data['card'],[('center',data['preview'],.5,.5),('upperLeft',data['preview'],.25,.25),('lowerRight',data['preview'],.75,.75)])
                            report['backgroundEvidence'][bid]=data
                            check(f'{bid}_actual_background_preview_cssom',data['preview']['w']>=20 and data['preview']['h']>=35 and data['color']==data['expectedColor'] and data['image']==data['expectedImage'] and ((bid=='none')==(data['image']=='none')))
                            colors=[p['rgb'] for p in data['pixels']['points'].values()]
                            # All shipped background tiles are intentionally dark.
                            # On the fresh light theme a transparent preview is
                            # visibly light, unlike every owned bundled tile.
                            check(f'{bid}_actual_background_rendered_dark_pixels',all(max(c)<=120 for c in colors) and (bid!='none' or pixel_matches(colors[0],hex_rgb(value))))
                        # Separate diagnostic only: initial default opacity may
                        # be zero even when the actual chosen background is set.
                        before_bg=ui_state();page.locator('[data-skin-background="mineral"]').click();after_bg=ui_state()
                        report['firstBuiltInBackgroundDiagnostic']={'before':before_bg,'after':after_bg,'visibleByOpacity':float(after_bg['wallOpacity'])>0 and after_bg['wallImage']!='none','scope':'independent background choice behavior; not a CSP check'}
                        check('actual_background_choice_updates_real_state_and_selection',after_bg['background']['type']=='gradient' and after_bg['background']['value']==BACKGROUNDS['mineral'] and after_bg['selectedBackgrounds']==['mineral'] and after_bg['wallImage']!='none')
                        slider=page.locator('#skinWallpaperOpacity')
                        check('background_first_builtin_from_empty_zero_uses_visible_existing_default',before_bg['background']['type']=='none'
                              and before_bg['background']['opacity']==0 and after_bg['background']['opacity']==.18
                              and after_bg['wallOpacity']=='0.18' and after_bg['wallImage']!='none' and slider.input_value()=='18')
                        shot('07-actual-first-background-default.png')
                        slider.focus();slider.press('End');page.wait_for_function("document.querySelector('#skinWallpaperOpacity').value==='85'")
                        applied=ui_state();report['explicitBackgroundOpacity']=applied;check('actual_background_keyboard_opacity_control',applied['background']['opacity']==.85 and applied['wallOpacity']=='0.85' and applied['selectedBackgrounds']==['mineral'])
                        shot('05-actual-background-selected.png')
                        # A correct thumbnail is not proof the actual wallpaper
                        # renders. The formerly failing computed image must
                        # contain all three legitimate layers; no claim about
                        # unoccluded full-page pixels is made from this check.
                        page.locator('[data-skin-background="linen"]').click();linen_actual=ui_state()
                        report['linenActualApplicationDiagnostic']={'before':applied,'after':linen_actual,
                            'actualImageVisibleByOpacity':linen_actual['wallImage']!='none' and float(linen_actual['wallOpacity'])>0,
                            'scope':'actual computed wallpaper layer; full-page pixel occlusion not assessed'}
                        check('linen_actual_wallpaper_three_images_original_value_and_opacity',exact_linen_geometry(linen_actual,'18px')
                              and linen_actual['background']['opacity']==.85 and linen_actual['wallOpacity']=='0.85'
                              and linen_actual['background']['zoom']==100 and linen_actual['background']['position']=='center')
                        shot('08-actual-linen-application.png')
                        zoom=page.locator('#skinWallpaperZoom');zoom.focus();zoom.press('End');page.wait_for_function("document.querySelector('#skinWallpaperZoom').value==='180'")
                        linen_zoom=ui_state();report['linenActualZoom']=linen_zoom
                        check('linen_actual_zoom_scales_both18px_tiles',exact_linen_geometry(linen_zoom,'32.4px')
                              and linen_zoom['background']['zoom']==180 and linen_zoom['wallOpacity']=='0.85')
                        page.locator('#skinWallpaperPosition').select_option('right');linen_position=ui_state();report['linenActualPosition']=linen_position
                        check('linen_actual_position_applied_to_all_layers',exact_linen_geometry(linen_position,'32.4px','right')
                              and linen_position['background']['position']=='right' and linen_position['background']['zoom']==180
                              and linen_position['wallOpacity']=='0.85')
                        blur=page.locator('#skinWallpaperBlur');blur.focus();blur.press('End');page.wait_for_function("document.querySelector('#skinWallpaperBlur').value==='28'")
                        linen_blur=ui_state();report['linenActualBlur']=linen_blur
                        check('linen_actual_blur_preserves_tiles_position_opacity',exact_linen_geometry(linen_blur,'32.4px','right')
                              and linen_blur['background']['blur']==28 and linen_blur['wallFilter']=='blur(28px)' and linen_blur['wallOpacity']=='0.85')
                        page.wait_for_function("expected=>{try{const actual=JSON.parse(localStorage.getItem('galaxy.skin.v1')).background;return Object.keys(expected).every(key=>actual[key]===expected[key])}catch{return false}}",arg=linen_blur['background'])
                        persisted=page.evaluate("()=>JSON.parse(localStorage.getItem('galaxy.skin.v1')).background");report['linenPersistedBackground']=persisted
                        check('linen_actual_persisted_value_remains_exact_legacy_shorthand',persisted==linen_blur['background'] and persisted['value']==BACKGROUNDS['linen'])
                        shot('09-actual-linen-zoom-position-blur.png')
                        # The corrected one-edit Undo restores the immediately
                        # preceding position state, not the older mineral
                        # choice across three subsequent actual edits.
                        page.locator('#skinUndoButton').click();last_blur_undo=ui_state()
                        report['linenLastBlurUndo']=last_blur_undo
                        check('linen_actual_last_blur_undo_restores_immediate_position_state',last_blur_undo==linen_position)
                        # Rebuild the exact earlier mineral/85 state through
                        # ordinary visible user controls. Select linen once,
                        # then Undo immediately, keeping the original R130
                        # wallpaper-choice/ordinary-size restoration gate.
                        page.locator('[data-skin-tab="library"]').click();page.locator('[data-skin-preset="workbench-light"]').click()
                        page.locator('[data-skin-tab="background"]').click();page.locator('[data-skin-background="mineral"]').click()
                        slider.focus();slider.press('End');page.wait_for_function("document.querySelector('#skinWallpaperOpacity').value==='85'")
                        rebuilt_mineral=ui_state();report['linenUndoRebuiltMineral']=rebuilt_mineral
                        assert rebuilt_mineral==applied, 'real mineral/85 precondition did not reproduce the original applied state'
                        page.locator('[data-skin-background="linen"]').click();report['linenUndoImmediateChoice']=ui_state()
                        page.locator('#skinUndoButton').click();positive_restored=ui_state()
                        check('background_positive_choice_undo_restores_exact_prior_state',positive_restored['background']==applied['background']
                              and positive_restored['wallImage']==applied['wallImage'] and positive_restored['wallOpacity']==applied['wallOpacity']
                              and positive_restored['selectedBackgrounds']==['mineral'])
                        check('linen_undo_restores_ordinary_repeat_size_position_blur',all(positive_restored[k]==applied[k] for k in ('wallRepeat','wallSize','wallPosition','wallFilter'))
                              and all(part.strip()=='no-repeat' for part in positive_restored['wallRepeat'].split(',')))
                        page.locator('[data-skin-background="linen"]').click();linen_again=ui_state()
                        check('linen_actual_reselect_uses_stable_legacy_value_and_original_tiles',exact_linen_geometry(linen_again,'18px')
                              and linen_again['background']['zoom']==100 and linen_again['background']['position']=='center'
                              and linen_again['background']['blur']==applied['background']['blur'] and linen_again['wallOpacity']=='0.85')
                        page.locator('#skinUndoButton').click()
                        page.locator('[data-skin-background="ember"]').click();positive_swap=ui_state()
                        check('background_active_positive_swap_keeps_explicit_intensity',positive_swap['background']['value']==BACKGROUNDS['ember']
                              and positive_swap['background']['opacity']==.85 and positive_swap['wallOpacity']=='0.85' and positive_swap['selectedBackgrounds']==['ember'])
                        page.locator('#skinUndoButton').click()
                        slider.focus();slider.press('Home');page.wait_for_function("document.querySelector('#skinWallpaperOpacity').value==='0'")
                        zero=ui_state();report['explicitActiveZero']=zero
                        check('background_active_user_can_intentionally_set_zero',zero['background']['type']=='gradient'
                              and zero['background']['value']==BACKGROUNDS['mineral'] and zero['background']['opacity']==0
                              and zero['wallOpacity']=='0' and zero['selectedBackgrounds']==['mineral'])
                        page.locator('[data-skin-background="ember"]').click();zero_swap=ui_state();report['activeZeroSwap']=zero_swap
                        check('background_active_zero_swap_preserves_user_zero',zero_swap['background']['value']==BACKGROUNDS['ember']
                              and zero_swap['background']['opacity']==0 and zero_swap['wallOpacity']=='0'
                              and zero_swap['selectedBackgrounds']==['ember'] and slider.input_value()=='0')
                        page.locator('#skinUndoButton').click();zero_restored=ui_state()
                        check('background_undo_restores_exact_active_zero',zero_restored['background']==zero['background']
                              and zero_restored['wallImage']==zero['wallImage'] and zero_restored['wallOpacity']=='0' and zero_restored['selectedBackgrounds']==['mineral'])
                        page.locator('[data-skin-background="none"]').click();none_zero=ui_state()
                        check('background_select_none_keeps_zero_and_removes_image',none_zero['background']['type']=='none'
                              and none_zero['background']['opacity']==0 and none_zero['wallImage']=='none' and none_zero['selectedBackgrounds']==['none'])
                        page.locator('#skinUndoButton').click();none_undo=ui_state()
                        check('background_undo_none_restores_exact_active_zero',none_undo['background']==zero['background']
                              and none_undo['wallImage']==zero['wallImage'] and none_undo['wallOpacity']=='0' and none_undo['selectedBackgrounds']==['mineral'])
                        page.locator('#skinRemoveWallpaper').click();delete_zero=ui_state()
                        check('background_remove_explicit_zero_keeps_zero_and_removes_image',delete_zero['background']['type']=='none'
                              and delete_zero['background']['opacity']==0 and delete_zero['wallImage']=='none' and delete_zero['selectedBackgrounds']==['none'])
                        page.locator('#skinUndoButton').click();delete_undo=ui_state()
                        check('background_undo_delete_restores_exact_active_zero',delete_undo['background']==zero['background']
                              and delete_undo['wallImage']==zero['wallImage'] and delete_undo['wallOpacity']=='0' and delete_undo['selectedBackgrounds']==['mineral'])
                        slider.focus();slider.press('End');page.wait_for_function("document.querySelector('#skinWallpaperOpacity').value==='85'")
                        page.locator('#skinRemoveWallpaper').click();removed=ui_state();check('actual_remove_background_keeps_existing_transition',removed['background']['type']=='none' and removed['wallImage']=='none' and removed['selectedBackgrounds']==['none'])
                        page.locator('[data-skin-background="ember"]').click();reselected=ui_state()
                        check('background_reselect_from_none_nonzero_preserves_intensity',removed['background']['opacity']==.85
                              and reselected['background']['opacity']==.85 and reselected['wallOpacity']=='0.85' and reselected['selectedBackgrounds']==['ember'])
                        page.locator('#skinUndoButton').click();reselect_undo=ui_state()
                        check('background_undo_reselect_restores_none_with_saved_intensity',reselect_undo['background']==removed['background']
                              and reselect_undo['wallImage']=='none' and reselect_undo['selectedBackgrounds']==['none'])
                        page.locator('[data-skin-tab="library"]').click();page.locator('[data-skin-preset="workbench-light"]').click()
                        page.locator('[data-skin-preset="studio-graphite"]').click();dark=ui_state();report['actualGraphite']=dark
                        check('actual_graphite_selection_applies_original_palette',dark['skin']=='studio-graphite' and dark['tone']==dark['scheme']=='dark' and dark['palette']==list(PRESETS['studio-graphite'][:4]) and dark['selectedPresets']==['studio-graphite'])
                        shot('06-actual-graphite-selected.png')
                        page.locator('#skinUndoButton').click();restored=ui_state();report['restoredSkin']=restored
                        check('actual_skin_undo_restores_original_light_palette',restored['skin']=='workbench-light' and restored['tone']==restored['scheme']=='light' and restored['palette']==list(PRESETS['workbench-light'][:4]) and restored['selectedPresets']==['workbench-light'])
                        page.locator('button[data-skin-close]').click();page.wait_for_function("document.querySelector('#skinStudioRoot')?.getAttribute('aria-hidden')==='true'")
                        check('actual_drawer_close_restores_originating_focus',page.locator('#skinStudioButton').evaluate('n=>document.activeElement===n'))
                        net['preNativeFetchIsolation']=page.evaluate('window.__r130FixtureNetworkReadback()')
                        net['offlineHelperState']={'state':page.locator('#previewHelperState').get_attribute('data-state'),'text':page.locator('#previewHelperState').inner_text()}
                    finally:
                        context.close();browser.close()
                observed=net['preNativeFetchIsolation'];attempts=observed['probeAttempts']
                expect={'method':'GET','origin':HELPER,'path':'/health','hasQuery':False,'hasHash':False,'previewHeader':'1','headerNames':['x-galaxy-preview'],'cache':'no-store','framePath':'/dashboard/','interceptedBeforeNativeFetch':True}
                check('exact_helper_logical_attempt_stopped_before_native_fetch',len(attempts)==1 and {k:v for k,v in attempts[0].items() if k!='stack'}==expect and 'helperHealth' in attempts[0]['stack'] and '/dashboard/galaxy-v16.js' in attempts[0]['stack'] and net['offlineHelperState']=={'state':'offline','text':'解析服务未启动'})
                check('zero_nonfixture_browser_network_or_mutations',not observed['unexpectedAttempts'] and not any(net[k] for k in ('blockedRoutes','nonOwnedFailures','nonOwnedResponses','cdpNonOwnedRequests','cdpNonOwnedResponses','cdpNonOwnedFailures')) and not runtime.list_jobs() and not list(downloads.iterdir()))
                check('no_browser_page_errors',not report['pageErrors'])
                check('no_style_src_csp_violations_after_boot_and_filter_rebuild',not report['cspErrors'])
            finally:
                runtime.stop();server.shutdown();server.server_close();thread.join(timeout=4)
        report['sourceAfter']=identity(source);check('source_unchanged',report['sourceAfter']==before);report['passed']=all(report['checks'].values())
    except BaseException:
        import traceback;report['exception']=traceback.format_exc();raise
    finally:
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);raise SystemExit(run(p.parse_args()))
