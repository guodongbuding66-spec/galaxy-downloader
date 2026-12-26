"""Real Chromium test: editing batch input cannot clear an ambiguous receipt guard.
Only intercepted fixtures; the actual engine never sees a link or POST.
"""
import argparse
import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.async_api import async_playwright, expect

TEXT = 'https://fixture.invalid/owned-a\nhttps://fixture.invalid/owned-b'
SAMPLES = [
    ('zh', '提交 2 项到本地队列'),
    ('en', 'Submit 2 items to local queue'),
    ('zh-tw', '提交 2 項到本機佇列'),
    ('ja', '2 件をローカル待ちに送信'),
    ('es', 'Enviar 2 elementos a la cola local'),
    ('ru', 'Отправить 2 элементов в локальную очередь'),
]

async def smoke(origin, executable, locales, widths, screen_dir, red, storage_failure):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=executable)
        results=[]
        for lang, submit_text in SAMPLES:
            if lang not in locales:
                continue
            for width in widths:
                ctx = await browser.new_context(viewport={'width': width,'height':844},service_workers='block')
                if storage_failure:
                    method={'read':'getItem','quota':'setItem','noop':'setItem'}[storage_failure]
                    mode=storage_failure
                    await ctx.add_init_script(f'''const original=Storage.prototype.{method};
                    Storage.prototype.{method}=function(key,value){{
                        if(key==='galaxy.batch.queue-review-required') {{
                            if ('{mode}' === 'noop') return;
                            throw new DOMException('Storage not available','QuotaExceededError');
                        }}
                        return original.call(this,key,value);
                    }}''')
                posts=[]
                errors=[]
                async def intercept(route):
                    u=urlsplit(route.request.url)
                    if u.hostname in ('localhost','127.0.0.1') and u.port==17836:
                        headers={'Access-Control-Allow-Origin':origin,'Access-Control-Allow-Methods':'GET,POST,OPTIONS','Access-Control-Allow-Headers':'content-type','Access-Control-Allow-Private-Network':'true'}
                        if route.request.method=='OPTIONS': return await route.fulfill(status=204,headers=headers)
                        if u.path=='/status':return await route.fulfill(json={'ok':True,'version':'0.15.2','bridgeProtocol':5,'batchDownloadReady':True,'queueCapacity':16},headers=headers)
                        if u.path=='/batch/download' and route.request.method=='POST':
                            posts.append(route.request.post_data_json['input'])
                            if len(posts)==2 and not red:
                                # A generic intermediary 403 body is not a trustworthy receipt.
                                return await route.fulfill(status=403,body='<html>Request rejected</html>',content_type='text/html',headers=headers)
                            return await route.abort('connectionreset')
                        return await route.abort()
                    if not route.request.url.startswith(origin+'/') or route.request.resource_type=='media' or u.path.startswith('/api/'):
                        return await route.abort()
                    return await route.continue_()
                await ctx.route('**/*',intercept)
                page=await ctx.new_page()
                page.on('pageerror',lambda e: errors.append(str(e)))
                pfx=f'{lang}-{width}-'+('red' if red else 'green')+(f'-{storage_failure}' if storage_failure else '')
                try:
                    await page.goto(origin+'/'+lang,wait_until='domcontentloaded')
                    await expect(page.locator('#url')).to_be_editable(timeout=15000)
                    if screen_dir: await page.screenshot(path=str(screen_dir/(pfx+'-home.png')))
                    card=page.locator('details:has(#batch-workbench-input)')
                    await card.locator(':scope > summary').click()
                    entry=card.locator('#batch-workbench-input')
                    await entry.fill(TEXT)
                    submit=card.get_by_role('button',name=submit_text,exact=True)
                    if storage_failure:
                        if storage_failure!='read':
                            await expect(submit).to_be_enabled(timeout=15000)
                            await submit.focus();await page.keyboard.press('Enter')
                        await expect(card.locator('[data-batch-review-storage]')).to_be_visible()
                        await expect(submit).to_be_disabled()
                        assert posts==[] and not errors
                        if screen_dir: await page.screenshot(path=str(screen_dir/(pfx+'-storage-blocked.png')))
                        # Reload cannot turn an unavailable store into permission.
                        await page.reload(wait_until='domcontentloaded')
                        await card.locator(':scope > summary').click()
                        await entry.fill(TEXT)
                        if storage_failure!='read':
                            await expect(submit).to_be_enabled(timeout=15000);await submit.click()
                        await expect(card.locator('[data-batch-review-storage]')).to_be_visible()
                        await expect(submit).to_be_disabled()
                        assert posts==[] and not errors
                        results.append({'locale':lang,'width':width,'result':'PASS','storageFailure':storage_failure,'posts':0,'screens':pfx+'-storage-blocked.png'})
                        print(json.dumps(results[-1],ensure_ascii=False),flush=True)
                        continue
                    await expect(submit).to_be_enabled(timeout=15000)
                    await submit.focus();await page.keyboard.press('Enter')
                    await expect(card.get_by_role('alert').first).to_be_visible(timeout=12000)
                    await expect(submit).to_be_disabled()
                    assert posts==[TEXT]
                    if screen_dir: await page.screenshot(path=str(screen_dir/(pfx+'-lost-receipt.png')))
                    # Text-only editing would previously drop the warning though the
                    # semantic two jobs are exactly the same as before the lost reply.
                    changed=TEXT+'\n'
                    await entry.fill(changed)
                    if red:
                        await expect(submit).to_be_enabled()
                        assert await card.get_by_role('alert').count()==0
                        if screen_dir: await page.screenshot(path=str(screen_dir/(pfx+'-unguarded.png')))
                        await submit.click()
                        await expect(card.get_by_role('alert').first).to_be_visible(timeout=10000)
                        assert posts==[TEXT,changed],posts
                        results.append({'locale':lang,'width':width,'result':'RED','posts':len(posts),'screens':pfx+'-unguarded.png'})
                    else:
                        await expect(submit).to_be_disabled()
                        await expect(card.get_by_role('alert').first).to_be_visible()
                        box=card.locator('#batch-reviewed-queue')
                        await expect(box).not_to_be_checked()
                        # Changing the input or format after a review invalidates that
                        # confirmation. No extra POST may occur without explicit review.
                        await box.check()
                        await expect(submit).to_be_enabled()
                        await entry.fill(TEXT+'\n\n')
                        await expect(box).not_to_be_checked()
                        await expect(submit).to_be_disabled()
                        if screen_dir: await page.screenshot(path=str(screen_dir/(pfx+'-protected.png')))
                        assert posts==[TEXT]
                        # Reload is a different app document. The session marker
                        # contains no user URL, only an opaque pending-review token.
                        marker=await page.evaluate("sessionStorage.getItem('galaxy.batch.queue-review-required')")
                        assert marker and 'fixture.invalid' not in marker
                        await page.reload(wait_until='domcontentloaded')
                        await card.locator(':scope > summary').click()
                        await entry.fill(TEXT+'\n\n')
                        await expect(card.get_by_role('alert').first).to_be_visible()
                        await expect(box).not_to_be_checked()
                        await expect(submit).to_be_disabled()
                        if screen_dir: await page.screenshot(path=str(screen_dir/(pfx+'-reload-protected.png')))
                        await box.focus();await page.keyboard.press('Space')
                        await expect(submit).to_be_enabled()
                        await submit.focus();await page.keyboard.press('Enter')
                        await expect(card.locator('[data-batch-review-required]')).to_be_visible(timeout=10000)
                        await expect(submit).to_be_disabled()
                        await expect(box).not_to_be_checked()
                        assert posts==[TEXT,TEXT+'\n\n']
                        assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth') and not errors
                        results.append({'locale':lang,'width':width,'result':'PASS','posts':len(posts),'screens':[pfx+'-home.png',pfx+'-lost-receipt.png',pfx+'-protected.png',pfx+'-reload-protected.png']})
                    print(json.dumps(results[-1],ensure_ascii=False),flush=True)
                finally:
                    await ctx.close()
        await browser.close()
        if screen_dir:
            (screen_dir/('batch-red.json' if red else 'batch-green-'+storage_failure+'.json' if storage_failure else 'batch-green.json')).write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--origin',required=True);a.add_argument('--chromium');a.add_argument('--red',action='store_true');a.add_argument('--locales',default=','.join(s[0] for s in SAMPLES));a.add_argument('--widths',default='390,1366');a.add_argument('--screens',type=Path);a.add_argument('--storage-failure',choices=('read','quota','noop'));x=a.parse_args()
    u=urlsplit(x.origin)
    if u.hostname not in ('localhost','127.0.0.1','::1') or u.scheme not in ('http','https') or u.username or u.password or u.path not in ('','/') or u.query or u.fragment:a.error('loopback origin required')
    if x.screens: x.screens.mkdir(parents=True,exist_ok=True)
    asyncio.run(smoke(x.origin.rstrip('/'),x.chromium,x.locales.split(','),[int(w) for w in x.widths.split(',')],x.screens,x.red,x.storage_failure))
