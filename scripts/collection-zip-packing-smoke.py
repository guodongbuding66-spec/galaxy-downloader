"""Actual collection controls: cancel during ZIP generation and retry.
All images are generated static raster fixtures. No external fetches.
"""
import argparse, asyncio, hashlib, json, random, re, struct, time, zipfile, zlib
from urllib.parse import parse_qs, urlsplit
from playwright.async_api import async_playwright, expect

LABELS=[('en',1280,'Batch captions & media collection','Collect','Export ZIP','Stop','Packing ZIP','ZIP export stopped; no new ZIP was saved.'),('zh',320,'批量文案与图文采集','开始采集','整套 ZIP 归档','停止','正在打包 ZIP','ZIP 导出已停止，未保存新的压缩包。')]

def image():
    # Real 2048x2048 RGB PNG with ~12 MiB of deterministic synthetic pixels.
    width=height=2048; random_bytes=random.Random(2026).randbytes(width*height*3)
    scanlines=b''.join(b'\0'+random_bytes[i:i+width*3] for i in range(0,len(random_bytes),width*3))
    def chunk(kind,body):return struct.pack('>I',len(body))+kind+body+struct.pack('>I',zlib.crc32(kind+body))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>2I5B',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(scanlines,1))+chunk(b'IEND',b'')

async def run(origin,chromium,static):
    png=image(); sha=hashlib.sha256(png).hexdigest()
    article='https://fixture.invalid/article'; photos=['https://fixture.invalid/a.png','https://fixture.invalid/b.png']
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=chromium,args=['--disable-dev-shm-usage','--disable-background-networking','--disable-component-update','--disable-sync','--disable-domain-reliability','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
        try:
            for locale,width,heading,collect,export_label,stop_label,packing,stopped in LABELS:
                ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',accept_downloads=True)
                requests=[];errors=[];downloads=[];parse_requests=[]
                async def route(r):
                    u=urlsplit(r.request.url)
                    if not r.request.url.startswith(origin+'/'):return await r.abort()
                    if u.path=='/api/web-document':
                        assert parse_qs(u.query)['url']==[article];parse_requests.append(article)
                        await r.fulfill(json={'success':True,'data':{'platform':'generic','kind':'image','url':article,'title':'Synthetic archive','textContent':'Fixture','images':photos}})
                    elif u.path=='/api/proxy-image':
                        source=parse_qs(u.query)['url'][0];assert source in photos;requests.append(source)
                        await r.fulfill(status=200,content_type='image/png',body=png)
                    elif static and u.path in ('/en','/zh'):
                        await r.continue_(url=origin+'/index.html')
                    elif u.path.startswith('/api/') or r.request.resource_type=='media':await r.abort()
                    else:await r.continue_()
                await ctx.route('**/*',route)
                page=await ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)));page.on('download',lambda d:downloads.append(d))
                try:
                    await page.goto(origin+'/'+locale,wait_until='domcontentloaded')
                    work=page.locator('details').filter(has=page.get_by_text(heading,exact=True))
                    await page.get_by_text(heading,exact=True).click(timeout=30000)
                    await work.locator('#collection-links').fill(article)
                    await work.get_by_role('button',name=collect,exact=True).click()
                    export=work.get_by_role('button',name=export_label,exact=True);stop=work.get_by_role('button',name=stop_label,exact=True)
                    status=work.get_by_role('status');await expect(export).to_be_enabled(timeout=30000)
                    # Observe real React status, then click the existing control
                    # at the first actual ZIP-pack update (not during fetch).
                    # A MutationObserver makes the check independent of host
                    # CPU speed and never changes the packer or its callbacks.
                    await page.evaluate('''({label,stopName})=>{window.fixturePackingStop=null; const status=document.querySelector('#collection-links').closest('details').querySelector('[role=status]');const ob=new MutationObserver(()=>{const text=status.textContent;if(text.startsWith(label+' ')&&!text.endsWith('100%')){const b=[...status.closest('details').querySelectorAll('button')].find(b=>b.textContent.trim()===stopName);if(b&&!b.disabled){window.fixturePackingStop={text,t:performance.now()};ob.disconnect();b.click();}}});ob.observe(status,{subtree:true,childList:true,characterData:true});}''',{'label':packing,'stopName':stop_label})
                    await export.click();await expect(status).to_have_text(stopped,timeout=90000)
                    started=await page.evaluate('window.fixturePackingStop');assert started and re.search(r'\d+%$',started['text']);elapsed=await page.evaluate('performance.now()-window.fixturePackingStop.t')
                    await expect(stop).to_be_disabled();await expect(export).to_be_enabled();await page.wait_for_timeout(180)
                    assert requests==photos and parse_requests==[article] and not downloads
                    async with page.expect_download(timeout=90000) as event:await export.click()
                    dl=await event.value;assert dl.suggested_filename=='galaxy-collection.zip'
                    with zipfile.ZipFile(await dl.path()) as archive:
                        assert archive.testzip() is None
                        report=json.loads(archive.read('archive-report.json'));manifest=json.loads(archive.read('integrity.json'))
                        assert report['savedAssets']==2 and not report['failures']
                        for f in manifest['files']:
                            data=archive.read(f['path']);assert len(data)==f['bytes'] and hashlib.sha256(data).hexdigest()==f['sha256']
                        for name in ('001/image-001.png','001/image-002.png'):assert hashlib.sha256(archive.read(name)).hexdigest()==sha
                    assert requests==photos+photos and parse_requests==[article] and not errors
                    assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    print(json.dumps({'locale':locale,'width':width,'actualPackingStop':started['text'],'stopMs':round(elapsed),'retryAssets':2,'bytesEach':len(png),'sha256':sha,'ZIPCRC':True,'errors':errors}),flush=True)
                finally:await ctx.close()
        finally:await browser.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--origin',required=True);parser.add_argument('--chromium');parser.add_argument('--static-fixture',action='store_true');args=parser.parse_args()
    u=urlsplit(args.origin)
    if u.hostname not in ('127.0.0.1','localhost','::1') or u.scheme not in ('http','https') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:parser.error('local loopback origin required')
    asyncio.run(run(args.origin.rstrip('/'),args.chromium,args.static_fixture))
