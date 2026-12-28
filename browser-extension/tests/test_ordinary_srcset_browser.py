"""Real Chromium ordinary DOM discovery, never opening/refreshing recovery UI.

Original content and dynamic-scan scripts + real browser DOM/image loading,
controlled extension API/background module adapter (not installed MV3). Every
image is self-created, local fixture. Exact candidate URL identities are
observed from actual automatic candidate-batch messages, not reconstructed
from the extension's deliberately URL-free public snapshot.
"""
from __future__ import annotations
import argparse,base64,hashlib,html,json,os,struct,subprocess,tempfile,time,zlib
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from test_candidate_recovery_adapter_browser import JS,FILES
from test_download_lifecycle_adapter_browser import png
DATA="data:image/png;base64,"+base64.b64encode(png((4,25,89))).decode()
COMMA="/owned-with,comma.png"
QUERY="/owned-query.png?scale=1,2"
NORMAL={"/owned-plain.png","/owned-hi.png","/owned-3x.png"}
WIDTH={"/owned-width-240.png","/owned-width-480.png"}
SPACE={"/owned-space-1.png","/owned-space-2.png","/owned-space-3.png"}
IMPLICIT={"/owned-implicit.png","/owned-dense.png"}
DATA_VALID={"/owned-real.png"}
OLD={"/owned-old1.png","/owned-old2.png"}
NEW={"/owned-mut,comma.png","/owned-mut-hi.png"}
CASES=("normal-density","comma-url","data-url","picture-width-descriptors","whitespace","implicit-descriptor","dynamic-srcset")
ASSETS={urlsplit(path).path:png((31+i*7%200,17+i*11%220,63+i*13%180))
        for i,path in enumerate(sorted(NORMAL|WIDTH|SPACE|IMPLICIT|DATA_VALID|OLD|NEW|{COMMA,QUERY}))}
def sized_png(width,height,rgb):
    def chunk(kind,data):return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data))
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",width,height,8,2,0,0,0))+chunk(b"IDAT",zlib.compress((b"\0"+bytes(rgb)*width)*height))+chunk(b"IEND",b"")
# Width descriptors must describe physical source widths. A 96px PNG
# falsely labeled 240w would report a density-corrected smaller intrinsic
# width and hit the existing minimum-image-size policy, unrelated to parsing.
ASSETS["/owned-width-240.png"]=sized_png(240,160,(33,88,133))
ASSETS["/owned-width-480.png"]=sized_png(480,320,(143,67,26))
INSTRUMENT=JS.replace("messages.push(row);","row.urls=(msg.candidates||[]).map(c=>new URL(c.url,location.href).href);messages.push(row);")
FIXTURES={
 "normal-density":(", ".join((p+" "+str(i)+"x") for i,p in enumerate(sorted(NORMAL),1)),sorted(NORMAL)[0],NORMAL,False),
 "comma-url":(f"{COMMA} 1x, {QUERY} 2x",COMMA,{COMMA,QUERY},False),
 "data-url":(f"{DATA} 1x, /owned-real.png 2x","/owned-real.png",DATA_VALID,False),
 "picture-width-descriptors":("/owned-width-240.png 240w 160h, /owned-width-480.png 480w 320h","/owned-width-240.png",WIDTH,True),
 "whitespace":("\t /owned-space-1.png 1x ,\n /owned-space-2.png 2x,\r\n /owned-space-3.png 3x , , ","/owned-space-1.png",SPACE,False),
 "implicit-descriptor":("/owned-implicit.png, /owned-dense.png 2x","/owned-implicit.png",IMPLICIT,False),
 "dynamic-srcset":("/owned-old1.png 1x, /owned-old2.png 2x","/owned-old1.png",OLD,False),
}
def page_html(case):
    srcset,src,_,picture=FIXTURES[case]
    if picture:
        image=f'<picture><source type="image/png" sizes="96px" srcset="{html.escape(srcset,quote=True)}"><img id="owned-image" src="{html.escape(src,quote=True)}" width="96" height="96" alt="Owned source"></picture>'
    else:
        image=f'<img id="owned-image" src="{html.escape(src,quote=True)}" srcset="{html.escape(srcset,quote=True)}" width="96" height="96" alt="Owned source">'
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>Owned responsive image fixture</title>'
            '<style>body{font:20px system-ui;padding:32px;color:#1e293b;background:#f8fafc}img{width:300px;height:240px;object-fit:contain;background:white;border:1px solid #cbd5e1}h1{font-size:26px}</style></head><body>'
            f'<h1>Owned responsive image · {html.escape(case)}</h1>{image}<p>Original DOM and automatic discovery only.</p><script type="module" src="/adapter.js"></script></body></html>').encode()
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--source',type=Path,required=True)
    ap.add_argument('--expect-commit',required=True);ap.add_argument('--expect-tree',required=True);ap.add_argument('--chromium',type=Path,required=True);ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--case',action='append',choices=CASES);a=ap.parse_args();ext=a.source.resolve()/'browser-extension';out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    def fingerprint():
        c,t=subprocess.check_output(['git','-C',str(a.source),'rev-parse','HEAD','HEAD^{tree}'],text=True).splitlines()
        return {"commit":c,"tree":t,"clean":not subprocess.check_output(['git','-C',str(a.source),'diff','HEAD','--',*[f'browser-extension/{f}' for f in FILES]]),"sha256":{f:hashlib.sha256((ext/f).read_bytes()).hexdigest() for f in FILES}}
    before=fingerprint();assert(before['commit'],before['tree'],before['clean'])==(a.expect_commit,a.expect_tree,True)
    report={'source_before':before,'scope':'actual Chromium ordinary content discovery + real local responsive image selection; controlled extension API adapter, NOT MV3','metrics':{},'checks':{},'errors':[],'external_blocked':[],'requests':[]}
    def check(k,ok):report['checks'][k]=bool(ok);print('PASS' if ok else 'FAIL',k,flush=True)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            u=urlsplit(self.path);path=u.path;report['requests'].append(self.path)
            if path.startswith('/case/') and path.split('/')[-1] in FIXTURES:data,mime=page_html(path.split('/')[-1]),'text/html'
            elif path=='/adapter.js':data,mime=INSTRUMENT.encode(),'application/javascript'
            elif path in ASSETS:data,mime=ASSETS[path],'image/png'
            elif path.startswith('/source/') and Path(path).name in FILES:data,mime=(ext/Path(path).name).read_bytes(),'application/javascript'
            else:self.send_error(404);return
            self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
        def log_message(self,*_):pass
    with tempfile.TemporaryDirectory(prefix='galaxy-ordinary-srcset-owned-',dir='/tmp') as tmp,ThreadingHTTPServer(('127.0.0.1',0),Handler) as server,sync_playwright() as pw:
        base=Path(tmp)
        for k,v in (('HOME','home'),('TMPDIR','tmp'),('XDG_CONFIG_HOME','cfg'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','data'),('XDG_STATE_HOME','state'),('XDG_RUNTIME_DIR','run')):
            p=base/v;p.mkdir(mode=0o700);os.environ[k]=str(p)
        Thread(target=server.serve_forever,daemon=True).start();origin=f'http://127.0.0.1:{server.server_port}'
        browser=pw.chromium.launch(executable_path=str(a.chromium.resolve()),headless=True,chromium_sandbox=True,
            args=['--disable-background-networking','--disable-sync','--no-first-run','--disable-component-update','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost'])
        try:
            for case in a.case or CASES:
                ctx=browser.new_context(viewport={'width':1280,'height':760},device_scale_factor=1,service_workers='block')
                def route(r):
                    u=urlsplit(r.request.url)
                    if f'{u.scheme}://{u.netloc}'==origin:r.continue_()
                    elif u.scheme=='data':r.continue_()
                    else:report['external_blocked'].append(f'{u.scheme}://{u.netloc}');r.abort()
                ctx.route('**/*',route);page=ctx.new_page();page.set_default_timeout(6000);errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                def wait(fn,sec=5):
                    stop=time.monotonic()+sec
                    while time.monotonic()<stop:
                        if fn():return True
                        page.wait_for_timeout(30)
                    return False
                def shot(name):page.screenshot(path=str(out/f'{case}-{name}.png'))
                def state():
                    return page.evaluate("""async()=>({snapshot:await fixture.snapshot(),messages:fixture.messages.slice(),
                        current:document.getElementById('owned-image').currentSrc,
                        naturalWidth:document.getElementById('owned-image').naturalWidth,naturalHeight:document.getElementById('owned-image').naturalHeight,
                        downloads:fixture.downloads.slice(),handoffs:fixture.autoAttempts.slice()})""")
                def paths(st):
                    urls={url for row in st['messages'] if row['type']=='galaxy:candidate-batch' for url in row.get('urls',[])}
                    return {u.removeprefix(origin) if u.startswith(origin) else u for u in urls}
                try:
                    requests_before=len(report['requests'])
                    page.goto(origin+'/case/'+case,wait_until='load');assert wait(lambda:page.evaluate('()=>!!window.fixture?.ready'))
                    assert wait(lambda:any(x['type']=='galaxy:candidate-batch' for x in page.evaluate('()=>fixture.messages')))
                    page.wait_for_timeout(300)
                    initial=state();expected=set(FIXTURES[case][2])
                    if initial['current'].startswith(origin):expected.add(initial['current'].removeprefix(origin))
                    actual=paths(initial);shot('initial')
                    check(case+'_ordinary_current_image_decoded',initial['naturalWidth']>0 and initial['naturalHeight']>0)
                    check(case+'_exact_ordinary_automatic_srcset_candidates',actual==expected and initial['snapshot']['count']==len(expected))
                    final=initial
                    if case=='dynamic-srcset':
                        page.evaluate('value=>document.getElementById("owned-image").setAttribute("srcset",value)',f"{DATA} 1x, /owned-mut,comma.png 2x, /owned-mut-hi.png 3x")
                        assert wait(lambda:len([x for x in page.evaluate('()=>fixture.messages') if x['type']=='galaxy:candidate-batch'])>len([x for x in initial['messages'] if x['type']=='galaxy:candidate-batch']))
                        page.wait_for_timeout(400);final=state()
                        expected|=NEW
                        if final['current'].startswith(origin):expected.add(final['current'].removeprefix(origin))
                        check(case+'_ordinary_mutation_adds_only_current_legal_candidates',paths(final)==expected and final['snapshot']['count']==len(expected));shot('mutation')
                    check(case+'_no_explicit_recovery_called',not any(x['type']=='galaxy:rediscover-current-dom' for x in final['messages']))
                    check(case+'_no_automatic_download_or_handoff',not final['downloads'] and not final['handoffs'])
                    check(case+'_no_fake_candidate_request',all(urlsplit(p).path in ASSETS or p.startswith(('/case/','/source/')) or p=='/adapter.js' or p=='/favicon.ico' for p in report['requests'][requests_before:]))
                    check(case+'_no_page_error',not errors)
                    report['metrics'][case]={'initial':initial,'final':final,'expected':sorted(expected),'actual':sorted(paths(final)),'requests':report['requests'][requests_before:]}
                    print(case,json.dumps({'expected':sorted(expected),'actual':sorted(paths(final)),'count':final['snapshot']['count'],'current':final['current'][:128]},ensure_ascii=False),flush=True)
                except Exception as exc:
                    report['errors'].append({'case':case,'error':str(exc),'page_errors':errors});shot('error')
                finally:ctx.close()
        finally:browser.close();server.shutdown()
    report['source_after']=fingerprint();check('source_unchanged',report['source_after']==before);check('no_external_network',not report['external_blocked'])
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({'checks':len(report['checks']),'passed':sum(report['checks'].values()),'errors':report['errors']},ensure_ascii=False))
    raise SystemExit(0 if all(report['checks'].values()) and not report['errors'] else 1)
if __name__=='__main__':main()
