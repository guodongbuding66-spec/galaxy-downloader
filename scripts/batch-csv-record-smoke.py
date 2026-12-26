"""Exercise real browser import, preview and receipt. Only a loopback Worker
and intercepted bridge are used. The unmodified native CSV parser checks the
wire payload; admission is simulated, media and downloads are never requested.
"""
import argparse
import asyncio
import csv
import io
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'local-engine'))
from batch_input import parse_batch_input
from batch_bridge import handle_batch_download_request
from batch_submission import submit_batch_input_result
from bridge_submission_policy import JobSubmissionResult


def source(count, prefix=''):
    buf = io.StringIO(newline='')
    buf.write(prefix)
    w = csv.writer(buf)
    w.writerow(['title', 'url'])
    for n in range(1, count + 1):
        w.writerow([f'#{n}, a "quoted"\r\ncontinued', f'https://example.invalid/{n}'])
    return buf.getvalue()


async def run(args):
    origin = args.origin.rstrip('/')
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=args.chromium)
        for lang, width in [('zh', 390), ('en', 1366)]:
            ctx = await browser.new_context(viewport={'width':width,'height':844},service_workers='block')
            posts, errors, evidence = [], [], []
            async def route(r):
                u = urlsplit(r.request.url)
                if u.hostname in ('localhost','127.0.0.1') and u.port == 17836:
                    headers = {'access-control-allow-origin':origin,'access-control-allow-methods':'GET, POST, OPTIONS','access-control-allow-headers':'content-type','access-control-allow-private-network':'true'}
                    if r.request.method == 'OPTIONS':
                        return await r.fulfill(status=204,headers=headers)
                    if u.path == '/status':
                        return await r.fulfill(json=dict(ok=True,version='0.15.2',bridgeProtocol=5,batchDownloadReady=True,queueCapacity=16),headers=headers)
                    if u.path == '/batch/download' and r.request.method == 'POST':
                        req = r.request.post_data_json
                        parsed = parse_batch_input(req['input'],format_hint=req['format'])
                        posts.append((parsed.format, [(i.source_url, i.display_title) for i in parsed.items]))
                        response = handle_batch_download_request(req, lambda batch, options:
                            submit_batch_input_result(batch,options,lambda _: JobSubmissionResult(True,'test queue',202,'QUEUED')))
                        return await r.fulfill(status=response.status,json=response.payload,headers=headers)
                    return await r.abort()
                if not r.request.url.startswith(origin+'/') or r.request.resource_type=='media' or u.path.startswith('/api/'):
                    return await r.abort()
                return await r.continue_()
            await ctx.route('**/*',route)
            pg=await ctx.new_page();pg.on('pageerror',lambda e: errors.append(str(e)))
            async def shot(name, locator):
                await locator.scroll_into_view_if_needed()
                if args.screens:
                    await pg.screenshot(path=str(args.screens/f'{lang}-{width}-{name}.png'))
                evidence.append(name)
            try:
                await pg.goto(origin+'/'+lang,wait_until='domcontentloaded')
                card=pg.locator('details:has(#batch-workbench-input)')
                await card.locator(':scope > summary').click()
                # get_by_role correctly handles the enabled and disabled states, both keyboard and mouse.
                def button(count):
                    return card.get_by_role('button',name=f'提交 {count} 项到本地队列' if lang=='zh' else f'Submit {count} items to local queue',exact=True)
                async def load(data):
                    await card.locator('input[type=file]').set_input_files(dict(name='sample.csv',mimeType='text/csv',buffer=data.encode()))
                await load(source(300))
                if args.red:
                    await expect(button(600)).to_be_disabled()
                    await shot('red-300-miscount',card.get_by_role('alert').first)
                    await load(source(2,'# export\r\n\r\n'))
                    await expect(button(4)).to_be_enabled()
                    await button(4).click()
                    await expect(card.get_by_text('BATCH_INVALID_INPUT',exact=True)).to_be_visible()
                    assert posts==[('txt',[])]
                    await shot('red-preamble-rejected',card.get_by_text('BATCH_INVALID_INPUT',exact=True))
                else:
                    for n in [300,500,501]:
                        await load(source(n))
                        if n==501:
                            await expect(button(n)).to_be_disabled()
                        else:
                            await expect(button(n)).to_be_enabled(timeout=15000)
                        await shot(f'green-{n}-preview',card.locator('[aria-live=polite]').first)
                    assert not posts
                    await load(source(300,'# export\r\n\r\n'))
                    await button(300).focus(); await pg.keyboard.press('Enter')
                    await expect(card.get_by_text('BATCH_ACCEPTED',exact=True)).to_be_visible()
                    assert posts==[('csv', [(f'https://example.invalid/{n}',f'#{n}, a "quoted" continued') for n in range(1,301)])]
                    table=card.get_by_role('table')
                    await expect(table.locator('tbody th').first).to_have_text('4')
                    await expect(table.locator('tbody th').nth(1)).to_have_text('6')
                    await shot('green-300-receipt',table.locator('tbody th').first)
                    await load('url,title\r\nhttps://example.invalid/1,"unclosed\r\nhttps://example.invalid/2,two')
                    await expect(card.get_by_role('alert').first).to_be_visible()
                    assert await card.locator('button').filter(has=pg.locator('svg.lucide-send')).is_disabled()
                    assert len(posts)==1
                    await shot('green-invalid-csv',card.get_by_role('alert').first)
                    # Only the preamble changed. Exactly the same queued payload
                    # still requires an intentional repeat confirmation.
                    await load(source(300,'# another export\r\n'))
                    await expect(button(300)).to_be_disabled()
                    await expect(card.locator('#batch-reviewed-queue')).not_to_be_checked()
                    await shot('green-repeat-guard',card.locator('#batch-reviewed-queue'))
                    # BOM, blank records, comments, hash-leading title with URL,
                    # missing URL data, a valid empty title and trailing blank.
                    await load('\ufefftitle,url\r\n,\r\n# note\r\n#chapter,https://example.invalid/1\r\nonly-title,\r\n,https://example.invalid/2\r\n\r\n')
                    await button(3).click()
                    await expect(card.get_by_text('BATCH_PARTIAL',exact=True)).to_be_visible()
                    assert posts[-1]==('csv',[('https://example.invalid/1','#chapter'),('https://example.invalid/2','')])
                    assert await table.locator('tbody th').all_text_contents()==['4','5','6']
                    await shot('green-mixed-receipt',table.locator('tbody th').first)
                    await load('url,link\nhttps://example.invalid/right,https://example.invalid/wrong')
                    await expect(card.get_by_role('alert').first).to_be_visible()
                    await expect(button(1)).to_be_disabled()
                    assert len(posts)==2
                    await shot('green-ambiguous',card.get_by_role('alert').first)
                    # First row is valid, but Python would accept it then report
                    # csv.Error on the huge field; validation must prevent ANY POST.
                    huge='url,title\nhttps://example.invalid/first,ok\nhttps://example.invalid/second,"'+'x'*131073+'"'
                    assert len(parse_batch_input(huge,format_hint='csv').items)==1
                    await load(huge)
                    await expect(card.get_by_role('alert').first).to_contain_text('131,072')
                    await expect(button(2)).to_be_disabled()
                    await shot('green-field-limit',card.get_by_role('alert').first)
                    await load('title,url\nfirst,https://example.invalid/1\nwrong,title,https://example.invalid/2')
                    await expect(card.get_by_role('alert').first).to_be_visible()
                    await expect(button(2)).to_be_disabled()
                    assert len(posts)==2
                    await shot('green-extra-columns',card.get_by_role('alert').first)
                    # Exercise pasted (not file-name hinted) multiline header.
                    await card.locator('#batch-workbench-input').fill('"unused\ncolumn",url\nNote,https://example.invalid/3')
                    await expect(button(1)).to_be_enabled()
                    await button(1).click()
                    await expect(card.get_by_text('BATCH_ACCEPTED',exact=True)).to_be_visible()
                    assert posts[-1]==('csv',[('https://example.invalid/3','')]) and len(posts)==3
                    await expect(table.locator('tbody th').first).to_have_text('3')
                    await shot('green-multiline-header',table.locator('tbody th').first)
                assert not errors and await pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
                report=dict(locale=lang,width=width,tests=evidence,posts=[(f,len(l)) for f,l in posts],errors=errors,
                            scope='actual browser + native batch parser and bridge contract, simulated queue, zero media requests')
                if args.screens:
                    (args.screens/f'{lang}-{width}.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
                print(json.dumps(report,ensure_ascii=False),flush=True)
            finally:
                await ctx.close()
        await browser.close()


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--screens',type=Path);p.add_argument('--red',action='store_true')
    args=p.parse_args()
    u=urlsplit(args.origin)
    if u.scheme not in ('http','https') or u.hostname not in ('localhost','127.0.0.1','::1') or u.username or u.password or u.path not in ('','/') or u.query or u.fragment: p.error('Loopback origin required')
    if args.screens: args.screens.mkdir(parents=True,exist_ok=True)
    asyncio.run(run(args))
