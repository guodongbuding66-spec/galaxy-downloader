"""Real local browser: collect two static revisions, export Galaxy CSV, then compare and save JSON.
No external media or live platform traffic; the single parsing route returns a deterministic fixture.
"""
import argparse
import asyncio
import csv
import io
import json
from urllib.parse import urlsplit, parse_qs
from playwright.async_api import async_playwright, expect

CASES = [('en', 1280, 'Compare collection snapshots'), ('zh', 320, '比较两次采集结果'),
         ('zh-tw', 320, '比較兩次擷取結果'), ('ja', 390, '収集結果を比較'),
         ('es', 390, 'Comparar dos capturas'), ('ru', 320, 'Сравнить снимки коллекции')]
ORIGINAL = 'https://fixture.invalid/article?ref=A%2Fb&marker=' + 'A'*8178
CAPTION = 'A "quoted", literal line\r\n第二行 <img src="/never-requested">\n' + 'sample ' * 150

def upload(name, data): return {'name': name, 'mimeType': 'text/csv', 'buffer': data}

async def run(origin, chromium, static):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=chromium, args=[
            '--disable-background-networking', '--disable-component-update', '--disable-sync', '--no-proxy-server',
            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
        try:
            snapshots=[]
            for index, (locale, width, heading) in enumerate(CASES):
                ctx = await browser.new_context(viewport={'width':width,'height':840}, service_workers='block', accept_downloads=True)
                revision, captured, errors, blocked = [0], [], [], []
                async def route(r):
                    u=urlsplit(r.request.url)
                    if not r.request.url.startswith(origin+'/'):
                        # The complete homepage can initialise optional background
                        # services. Never let them contact a live destination.
                        if not static and ((u.hostname in ('127.0.0.1','localhost') and u.port==17836 and u.path=='/status' and r.request.method=='GET') or (u.hostname in ('pagead2.googlesyndication.com','www.googletagmanager.com') and r.request.resource_type=='script')):
                            return await r.abort()
                        blocked.append('external'); return await r.abort()
                    if u.path=='/api/site-stats' and r.request.method in ('GET','POST') and not r.request.post_data:
                        return await r.fulfill(json={'success':True,'data':{}})
                    if u.path=='/api/web-document':
                        assert parse_qs(u.query).get('url')==[ORIGINAL]
                        captured.append(revision[0])
                        return await r.fulfill(json={'success':True,'data':{'platform':'generic','kind':'image','url':ORIGINAL,'textScope':'body','title':('Earlier','Later')[revision[0]],'textContent':CAPTION+('OLD','NEW')[revision[0]],'images':[]}})
                    if u.path.startswith('/api/') or u.path=='/never-requested' or r.request.resource_type=='media':
                        blocked.append(u.path); return await r.abort()
                    if static and u.path=='/'+locale: return await r.continue_(url=origin+'/index.html')
                    return await r.continue_()
                await ctx.add_init_script('''(()=>{
                    const make=URL.createObjectURL.bind(URL),drop=URL.revokeObjectURL.bind(URL);
                    window.snapshotBlobAudit={reports:[],revoked:[]};
                    URL.createObjectURL=b=>{const u=make(b);if(b.type==='application/json')snapshotBlobAudit.reports.push(u);return u};
                    URL.revokeObjectURL=u=>{snapshotBlobAudit.revoked.push(u);return drop(u)};
                })()''')
                await ctx.route('**/*',route)
                page=await ctx.new_page();page.on('pageerror',lambda ex:errors.append(str(ex)))
                try:
                    await page.goto(origin+'/'+locale,wait_until='domcontentloaded')
                    panel=page.locator('[data-snapshot-compare]')
                    if index==0:
                        work=page.locator('details:has(> div #collection-links)').first
                        await work.locator('summary').first.click(timeout=30000)
                        await work.locator('#collection-links').fill(ORIGINAL)
                        for version in range(2):
                            revision[0]=version
                            collect=work.get_by_role('button',name=('Collect','Start new collection')[version],exact=True)
                            await collect.click()
                            await expect(work.locator('[data-collection-row]').first).to_contain_text(('Earlier','Later')[version])
                            async with page.expect_download() as event:
                                await work.get_by_role('button',name='CSV',exact=True).click()
                            dl=await event.value;assert dl.suggested_filename=='galaxy-collection.csv'
                            data=(await dl.path()).read_bytes()
                            actual=list(csv.reader(io.StringIO(data.decode('utf-8-sig'),newline='')))
                            assert len(actual)==2 and actual[1][5]==CAPTION+('OLD','NEW')[version]
                            snapshots.append(data)
                        assert captured==[0,1]
                        await work.locator('summary').first.click()
                    header=panel.locator('summary').first
                    await expect(header).to_have_text(heading,timeout=30000)
                    await header.focus();await header.press('Enter')
                    inputs=panel.locator('input[type=file]'); compare=panel.locator('button').nth(0); clear=panel.locator('button').nth(1)
                    await expect(compare).to_be_disabled()
                    await inputs.nth(0).set_input_files(upload('early.csv',snapshots[0]))
                    await inputs.nth(1).set_input_files(upload('late.csv',snapshots[1]))
                    await compare.focus();await compare.press('Space')
                    detail=panel.locator('[data-snapshot-kind=changed]');await expect(detail).to_have_count(1)
                    assert await detail.locator('summary').evaluate('el=>el.getBoundingClientRect().height < 180')
                    await detail.locator('summary').click()
                    assert await detail.locator('textarea').input_value()==ORIGINAL
                    await expect(detail).to_contain_text('OLD');await expect(detail).to_contain_text('NEW')
                    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    assert await panel.evaluate('el=>el.scrollWidth <= el.clientWidth+1')
                    async with page.expect_download() as event:await panel.locator('button').nth(2).click()
                    dl=await event.value;assert dl.suggested_filename=='galaxy-collection-comparison.json'
                    report=json.loads((await dl.path()).read_bytes())
                    assert report['schema']=='galaxy-collection-comparison/1' and len(report['entries'])==1
                    row=report['entries'][0]
                    assert row['source']==ORIGINAL and row['statusBefore']=='ok' and row['statusAfter']=='ok'
                    assert row['fields']==[{'field':'title','before':'Earlier','after':'Later'},{'field':'caption','before':CAPTION+'OLD','after':CAPTION+'NEW'}]
                    if locale in ('zh','en'):
                        for _ in range(2):
                            async with page.expect_download() as e: await panel.locator('button').nth(2).click()
                            assert json.loads((await (await e.value).path()).read_bytes())==report
                        assert await page.evaluate('snapshotBlobAudit.reports.length===1')
                    # Selecting a replacement instantly invalidates the old result/report.
                    await inputs.nth(1).set_input_files(upload('bad.csv',b'bad'))
                    await expect(panel.locator('[data-snapshot-kind]')).to_have_count(0)
                    for _ in range(40):
                        if await page.evaluate('snapshotBlobAudit.reports.every(u=>snapshotBlobAudit.revoked.includes(u))'): break
                        await asyncio.sleep(.05)
                    else: raise AssertionError('previous report Blob URL was not released')
                    await compare.click();await expect(panel.get_by_role('status')).to_contain_text('UTF-8')
                    await expect(panel.locator('button')).to_have_count(2)
                    await inputs.nth(0).set_input_files(upload('large.csv',b'x'*(4*1024*1024+1)))
                    await inputs.nth(1).set_input_files(upload('late.csv',snapshots[1]))
                    await expect(compare).to_be_disabled();await expect(panel.get_by_role('status')).not_to_be_empty()
                    await clear.click();await expect(inputs.first).to_be_focused();await expect(panel.get_by_role('status')).to_be_empty()
                    assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    assert not errors and not blocked and captured==([0,1] if not index else []),(errors,blocked,captured)
                    print(json.dumps({'locale':locale,'width':width,'actualCsvExports':2 if not index else 0,'changedFields':2,'fullJSON':True,'noUnexpectedRequests':True}),flush=True)
                finally:await ctx.close()
        finally:await browser.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--static-fixture',action='store_true');args=p.parse_args()
    u=urlsplit(args.origin)
    if u.hostname not in ('127.0.0.1','localhost','::1') or u.scheme not in ('http','https') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:p.error('loopback origin required')
    asyncio.run(run(args.origin.rstrip('/'),args.chromium,args.static_fixture))
