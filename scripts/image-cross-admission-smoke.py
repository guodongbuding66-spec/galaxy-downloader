"""Local fixture: distinct ZIP/CBZ/single controls cannot race a pending bridge ACK."""
import argparse, asyncio, base64, json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.async_api import async_playwright, expect

SOURCE='https://fixture.invalid/gallery'
IMAGES=['https://fixture.invalid/1.png','https://fixture.invalid/2.png']
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGM0jKlgYGBgYmBgOKfcDwAPXgKJsfKCcAAAAABJRU5ErkJggg==')
PAYLOAD={'success':True,'data':{'title':'Static local fixture','url':SOURCE,'platform':'generic','kind':'image','noteType':'image','cover':IMAGES[0],'images':[{'index':i+1,'url':u,'downloadUrl':u} for i,u in enumerate(IMAGES)],'downloadAudioUrl':None,'downloadVideoUrl':None,'originDownloadVideoUrl':None,'mediaActions':{'video':'hide','audio':'hide'},'videos':[]}}

async def run(origin,chromium):
    async with async_playwright() as p:
        args=['--disable-dev-shm-usage','--disable-background-networking','--disable-component-update','--disable-domain-reliability','--disable-sync','--disable-default-apps','--metrics-recording-only','--no-first-run','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1']
        b=await p.chromium.launch(**({'executable_path':chromium} if chromium else {}),args=args)
        try:
            for lang,width,cbzname in [('en',1280,'Export CBZ'),('zh',320,'导出 CBZ')]:
                d=json.loads((Path(__file__).resolve().parents[1]/'src/lib/i18n/dictionaries'/f'{lang}.json').read_text())
                ctx=await b.new_context(viewport={'width':width,'height':850},has_touch=width==320,service_workers='block',accept_downloads=True)
                posts=[]; web_saves=[]; downloads=[]; errors=[]
                gate=asyncio.Event(); entered=asyncio.Event()
                cors={'access-control-allow-origin':origin,'access-control-allow-headers':'content-type','access-control-allow-methods':'GET, POST, OPTIONS','access-control-allow-private-network':'true'}
                async def route(r):
                    req=r.request;u=urlsplit(req.url)
                    if u.hostname in ('localhost','127.0.0.1') and u.port==17837:
                        if req.method=='OPTIONS':await r.fulfill(status=204,headers=cors);return
                        if u.path=='/status':await r.fulfill(status=200,headers=cors,json={'ok':True,'version':'0.15.2','imageDownloads':True,'mediaDownloads':True});return
                        if u.path=='/download-images':
                            assert req.method=='POST'
                            posts.append(req.post_data_json)
                            if len(posts)==1:
                                entered.set()
                                await gate.wait()
                            await r.fulfill(status=202,headers=cors,json={'accepted':True});return
                        await r.abort();return
                    if not req.url.startswith(origin+'/'):
                        await r.abort();return
                    if u.path=='/api/web-document':await r.fulfill(json=PAYLOAD);return
                    if u.path=='/api/proxy-image':
                        if 'mode=download' in u.query:web_saves.append(req.url)
                        await r.fulfill(status=200,content_type='image/png',body=PNG);return
                    if u.path.startswith('/api/') or req.resource_type=='media':await r.abort();return
                    await r.continue_()
                await ctx.route('**/*',route)
                page=await ctx.new_page();page.on('download',lambda x:downloads.append(x));page.on('pageerror',lambda e:errors.append(str(e)))
                try:
                    await page.goto(origin+'/'+lang,wait_until='domcontentloaded')
                    await page.locator('#url').fill(SOURCE,timeout=30000);await page.locator('button[type=submit]').first.click()
                    package=page.get_by_role('button',name=d['result']['packageDownload'],exact=True)
                    cbz=page.get_by_role('button',name=cbzname,exact=True)
                    await expect(package).to_be_visible(timeout=30000);await expect(cbz).to_be_visible(timeout=30000)
                    # Ensure both controls have settled and are accessible before
                    # starting the real, bounded 1600ms bridge acknowledgement.
                    assert await package.is_enabled() and await cbz.is_enabled()
                    await package.click()
                    await asyncio.wait_for(entered.wait(),timeout=10)
                    # Trigger a distinct user-selected archive action before the
                    # original local engine has acknowledged the first request.
                    await cbz.click()
                    await expect(cbz.locator('..').get_by_role('status')).to_have_text(d['errors']['localImageBusy'],timeout=1000)
                    assert len(posts)==1 and not web_saves and not downloads
                    gate.set()
                    await expect(package).to_be_enabled(timeout=5000)
                    await cbz.click()
                    for _ in range(100):
                        if len(posts)==2 and await cbz.is_enabled():break
                        await asyncio.sleep(.05)
                    assert len(posts)==2 and posts[0]['package'] and posts[1]['archiveFormat']=='cbz',posts
                    assert not web_saves and not downloads and not errors
                    assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    print(json.dumps({'locale':lang,'width':width,'parallelBridgePosts':1,'laterDeliberateCBZ':1,'webFallback':0,'errors':errors},ensure_ascii=False),flush=True)
                finally:
                    gate.set();await ctx.close()
        finally:await b.close()
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium');a=p.parse_args();u=urlsplit(a.origin)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.query or u.fragment or u.username or u.password: p.error('Local loopback required')
    asyncio.run(run(a.origin.rstrip('/'),a.chromium))
