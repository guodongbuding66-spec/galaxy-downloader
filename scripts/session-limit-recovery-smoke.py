"""Actual Chromium UI: a page-limit warning must not destroy unexported work.
Only local application assets plus synthetic parser fixtures; no external media.
"""
import argparse
import asyncio
import csv
import io
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from playwright.async_api import async_playwright, expect

LANGS = ('en', 'zh', 'zh-tw', 'ja', 'es', 'ru')
ROOT = Path(__file__).resolve().parents[1]

async def run(origin, chromium, samples, baseline):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=chromium)
        try:
            for lang,width in samples:
                ctx = await browser.new_context(viewport={'width':width,'height':844},service_workers='block',accept_downloads=True)
                pg = await ctx.new_page()
                captures=[]; nav=[]; errors=[]
                pg.on('pageerror',lambda e: errors.append(str(e)))
                pg.on('framenavigated',lambda f: nav.append(f.url) if f==pg.main_frame else None)
                async def intercept(route):
                    u=urlsplit(route.request.url)
                    if not route.request.url.startswith(origin+'/') or route.request.resource_type=='media':
                        return await route.abort()
                    if u.path=='/api/web-document':
                        src=parse_qs(u.query)['url'][0]
                        assert src.startswith('https://fixture.invalid/')
                        captures.append(src)
                        return await route.fulfill(json={'success':True,'data':{'platform':'generic','kind':'image','noteType':'image','url':src,'title':'QA '+src.split('/')[-1],'textContent':'Saved caption'}})
                    if u.path.startswith('/api/site-stats'):return await route.fulfill(json={'success':True,'data':{}})
                    if u.path.startswith('/api/'):return await route.abort()
                    return await route.continue_()
                await ctx.route('**/*',intercept)
                try:
                    await pg.goto(origin+'/'+lang,wait_until='domcontentloaded')
                    main=pg.locator('#url')
                    await main.fill('https://fixture.invalid/first-result')
                    await pg.locator('form button[type=submit]').first.click()
                    await expect(pg.get_by_role('heading',name='QA first-result',exact=True)).to_be_visible()
                    batch=pg.locator('details:has(#collection-links)')
                    summary=batch.locator(':scope > summary')
                    await summary.focus();await pg.keyboard.press('Enter')
                    field=pg.locator('#collection-links')
                    for round_no,n in enumerate((20,20,19)):
                        urls=[f'https://fixture.invalid/batch-{round_no}-{i}' for i in range(n)]
                        await field.fill('\n'.join(urls))
                        await batch.get_by_role('button').first.click()
                        await expect(batch.locator('[data-collection-row]')).to_have_count(n)
                        await expect(batch.locator('[data-collection-row]').last).to_contain_text('QA '+urls[-1].split('/')[-1])
                        await expect(field).to_be_editable()
                    assert len(captures)==60, len(captures)
                    draft='https://fixture.invalid/saved-batch-draft'
                    await field.fill(draft)
                    incoming='https://fixture.invalid/waiting'
                    await main.fill(incoming)
                    nav_before=len(nav)
                    await expect(pg.locator('form button[type=submit]').first).to_be_enabled()
                    await pg.locator('form button[type=submit]').first.focus()
                    await pg.keyboard.press('Enter')
                    if baseline:
                        await expect(main).to_have_value('',timeout=8000)
                        await expect(batch.locator('[data-collection-row]')).to_have_count(0)
                        assert len(nav)>nav_before and len(captures)==60
                        print(f'RED {lang} {width}: unexpected document reload; 19 rows and both typed drafts lost; request 61 not sent',flush=True)
                    else:
                        msg=json.loads((ROOT/'src/lib/i18n/dictionaries'/f'{lang}.json').read_text())['errors']['api']['PAGE_PARSE_LIMIT']
                        await expect(pg.get_by_role('alert').filter(has_text=msg).first).to_be_visible()
                        await expect(main).to_have_value(incoming)
                        await expect(field).to_have_value(draft)
                        # Editing the main field intentionally retires the old result panel.
                        # The actual previous result is still reachable in recent parse history.
                        history=pg.locator('section.scroll-mt-20 button[aria-expanded]').first
                        await history.focus(); await pg.keyboard.press('Enter')
                        await expect(pg.locator('article h3[title="QA first-result"]')).to_be_visible()
                        await expect(batch.locator('[data-collection-row]')).to_have_count(19)
                        async with pg.expect_download() as evt:
                            btn=batch.get_by_role('button',name='CSV',exact=True)
                            await btn.focus();await pg.keyboard.press('Enter')
                        dl=await evt.value
                        contents=(await dl.path()).read_text(encoding='utf-8-sig')
                        data=list(csv.DictReader(io.StringIO(contents)))
                        assert [row['source'] for row in data]==urls and all(row['caption']=='Saved caption' for row in data)
                        assert len(nav)==nav_before and len(captures)==60
                        assert await pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
                        # The user explicitly reloads after saving, in the same context.
                        await pg.reload(wait_until='domcontentloaded')
                        await main.fill(incoming)
                        await pg.locator('form button[type=submit]').first.click()
                        await expect(pg.get_by_role('heading',name='QA waiting',exact=True)).to_be_visible()
                        assert len(captures)==61 and captures[-1]==incoming and not errors,(captures[-2:],errors)
                        print(f'GREEN {lang} {width}: no automatic reload/request; drafts, history and all 19 rows preserved; CSV equality, keyboard, no overflow, manual reload resumes',flush=True)
                finally:await ctx.close()
        finally:await browser.close()

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--origin',required=True);ap.add_argument('--chromium');ap.add_argument('--baseline',action='store_true');ap.add_argument('--locales',default=','.join(LANGS));ap.add_argument('--widths',default='390,1366');args=ap.parse_args()
    u=urlsplit(args.origin)
    if u.hostname not in ('localhost','127.0.0.1','::1') or u.scheme not in ('http','https') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:ap.error('loopback origin required')
    asyncio.run(run(args.origin.rstrip('/'),args.chromium,[(l,int(w)) for l in args.locales.split(',') for w in args.widths.split(',')],args.baseline))
