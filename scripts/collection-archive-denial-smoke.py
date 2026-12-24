"""Real loopback batch ZIP: stop image requests after 429; explicit manual retry.
Only synthetic text and a generated PNG, with all other requests blocked.
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import struct
import tempfile
from urllib.parse import parse_qs,urlsplit
import zipfile
import zlib

from playwright.async_api import async_playwright,expect


def make_png():
    def chunk(t,b):return struct.pack('>I',len(b))+t+b+struct.pack('>I',zlib.crc32(t+b))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>2I5B',2,1,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b'\0\xff\x00\x00\x00\xff\x00'))+chunk(b'IEND',b'')


def inspect(archive):
    report=json.loads(archive.read('archive-report.json'))
    manifest=json.loads(archive.read('integrity.json'))
    actual={i.filename for i in archive.infolist() if not i.is_dir()}-{'integrity.json','SHA256SUMS'}
    assert {f['path'] for f in manifest['files']}==actual
    for f in manifest['files']:
        data=archive.read(f['path'])
        assert f['bytes']==len(data) and f['sha256']==hashlib.sha256(data).hexdigest()
    return report,sorted(name for name in actual if name.endswith('.png'))


async def run(origin,chromium):
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=chromium,args=['--disable-dev-shm-usage'])
        ctx=await browser.new_context(viewport={'width':320,'height':844},service_workers='block',accept_downloads=True)
        png=make_png();posts=['https://fixture.invalid/first','https://fixture.invalid/second']
        good,rate,later,other=['https://'+host+'/proof.png' for host in ('good.invalid','rate.invalid','later.invalid','other.invalid')]
        expected={posts[0]:[good,rate,later],posts[1]:[other,rate]}
        requests=[];errors=[];allowed=False
        async def intercept(r):
            u=urlsplit(r.request.url)
            if not r.request.url.startswith(origin+'/'):return await r.abort()
            if u.path=='/api/web-document':
                src=parse_qs(u.query)['url'][0]
                await r.fulfill(json={'success':True,'data':{'platform':'generic','kind':'image','url':src,'title':'First' if src==posts[0] else 'Second','textContent':'合成文字','images':expected[src]}})
            elif u.path=='/api/proxy-image':
                src=parse_qs(u.query)['url'][0]
                assert src in (good,rate,later,other)
                requests.append(src)
                if src==rate and not allowed:await r.fulfill(status=429,headers={'retry-after':'60'},body='rate limited')
                else:await r.fulfill(status=200,content_type='image/png',body=png)
            elif u.path.startswith('/api/') or r.request.resource_type=='media':await r.abort()
            else:await r.continue_()
        await ctx.route('**/*',intercept)
        p=await ctx.new_page();p.on('pageerror',lambda e:errors.append(str(e)))
        await p.goto(origin+'/zh',wait_until='domcontentloaded')
        await p.get_by_text('批量文案与图文采集',exact=True).click()
        await p.locator('#collection-links').fill('\n'.join(posts))
        await p.get_by_role('button',name='开始采集',exact=True).click()
        export=p.get_by_role('button',name='整套 ZIP 归档',exact=True)
        async with p.expect_download(timeout=30000) as event:await export.click(timeout=25000)
        dl=await event.value;assert dl.suggested_filename=='galaxy-collection.zip'
        with tempfile.TemporaryDirectory() as folder:
            with zipfile.ZipFile(await dl.path()) as archive:
                report,names=inspect(archive)
                assert report['savedAssets']==1 and len(report['failures'])==1 and report['skippedAssets']==3 and report['imageRateLimited']
                assert len(report['skipped'])==3 and all('HTTP 429' in s for s in report['skipped'])
                assert names==['001/image-001.png'] and archive.read(names[0])==png
                archive.extractall(folder)
            assert requests==[good,rate],requests
            await expect(p.get_by_role('status').filter(has_text='资源数 1 · 失败 1 · 未尝试 3')).to_be_visible()
            await expect(p.get_by_role('status').filter(has_text='请等待服务允许后手动重试')).to_be_visible()
            offline=await browser.new_context(viewport={'width':320,'height':844},service_workers='block',offline=True)
            http=[];offline.on('request',lambda req:http.append(req.url) if req.url.startswith(('http:','https:')) else None)
            page=await offline.new_page()
            await page.goto((Path(folder)/'index.html').as_uri())
            await page.locator('#offline-failures').check()
            await expect(page.locator('article:visible')).to_have_count(2)
            await expect(page.locator('#entry-2 details summary')).to_contain_text('未尝试: 2')
            await page.locator('#entry-2 details summary').click()
            await expect(page.locator('#entry-2 details li').first).to_be_visible()
            assert await page.locator('#entry-2 img').count()==0 and not http
            assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            await offline.close()
        # No timeout timer, fallback, or hidden retry may fetch further images.
        await p.wait_for_timeout(300)
        assert requests==[good,rate]
        # A later explicitly requested new export can retry, now that the
        # synthetic service allows requests again.
        allowed=True
        async with p.expect_download(timeout=30000) as event:await export.click(timeout=25000)
        dl=await event.value
        with zipfile.ZipFile(await dl.path()) as archive:
            report,names=inspect(archive)
            assert report['savedAssets']==5 and report['failures']==[] and report['skippedAssets']==0 and not report['imageRateLimited']
            assert len(names)==5
        assert requests==[good,rate,good,rate,later,other,rate],requests
        assert not errors and await p.evaluate('document.documentElement.scrollWidth<=innerWidth')
        print(json.dumps({'width':320,'firstArchiveRequests':2,'saved':1,'failed429':1,'notAttempted':3,'noAutomaticRetry':True,'manualRetrySaved':5,'verifiedSHA256':True,'offlineHTTP':0,'overflow':0}),flush=True)
        await ctx.close();await browser.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--origin',required=True);parser.add_argument('--chromium');args=parser.parse_args()
    u=urlsplit(args.origin)
    if u.hostname not in ('127.0.0.1','localhost','::1') or u.scheme not in ('http','https') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:
        parser.error('local loopback origin required')
    asyncio.run(run(args.origin.rstrip('/'),args.chromium))
