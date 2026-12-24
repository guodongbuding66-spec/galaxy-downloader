"""Click through real batch controls with intercepted loopback bridge responses.
No engine is contacted, no URLs are resolved and no media is used.
"""
import argparse
import asyncio
import csv
import io
import json
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect

SAMPLES = [
    ('en', 1280, 'Batch download workbench', 'Submission receipt', 'Status filter', 'Row or code', 'Next', 'Previous', 'Export matching CSV'),
    ('zh', 320, '批量下载工作台', '批量提交回执', '按状态筛选', '行号或代码', '下一页', '上一页', '导出筛选结果 CSV'),
]
TEXT = '\n'.join(f'https://example.invalid/{n}.png?token=test-only' if n < 4 or n >= 100 else 'invalid' for n in range(1, 105))
RESULT = dict(ok=True, code='BATCH_PARTIAL', format='txt', inputCount=8, inputIssueCount=96,
              attemptedCount=5, acceptedCount=4, rejectedCount=1, startedCount=3, queuedCount=1,
              remainingCount=3, stoppedCode='QUEUE_FULL',
              issues=[dict(row=n, code='INVALID_URL', message='One invalid URL') for n in range(4, 100)],
              outcomes=[dict(row=n, accepted=True, status=202, code='ACCEPTED') for n in range(1, 4)]
              + [dict(row=100, accepted=True, status=202, code='QUEUED'), dict(row=101, accepted=False, status=409, code='QUEUE_FULL')])


async def check(origin, chromium, static, baseline):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=chromium, args=['--disable-dev-shm-usage', '--disable-background-networking', '--disable-component-update', '--disable-sync', '--no-proxy-server', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
        try:
            for locale, width, heading, receipt_title, filter_label, search_label, nxt, prev, export_label in SAMPLES:
                ctx = await browser.new_context(viewport={'width': width, 'height': 844}, service_workers='block', accept_downloads=True)
                seen = []
                errors = []
                hold = asyncio.Event()
                first_post = asyncio.Event()
                mode = 'receipt'

                async def route(r):
                    u = urlsplit(r.request.url)
                    if u.hostname in ('localhost', '127.0.0.1') and u.port == 17836:
                        headers = {'access-control-allow-origin': origin, 'access-control-allow-methods': 'GET, POST, OPTIONS',
                                   'access-control-allow-headers': 'content-type', 'access-control-allow-private-network': 'true'}
                        if r.request.method == 'OPTIONS':
                            return await r.fulfill(status=204, headers=headers)
                        if u.path == '/status':
                            return await r.fulfill(json=dict(ok=True, version='0.15.2', bridgeProtocol=5, batchDownloadReady=True, queueCapacity=16), headers=headers)
                        if u.path == '/batch/download' and r.request.method == 'POST':
                            assert r.request.post_data_json['input'] == TEXT
                            seen.append((u.hostname, mode))
                            if mode == 'receipt':
                                first_post.set()
                                await hold.wait()
                                return await r.fulfill(status=202, json=RESULT, headers=headers)
                            if mode == 'contradictory':
                                return await r.fulfill(status=400, json={**RESULT, 'ok':False}, headers=headers)
                            return await r.abort('connectionreset')
                        return await r.abort()
                    if not r.request.url.startswith(origin + '/') or r.request.resource_type == 'media':
                        return await r.abort()
                    if static and u.path == '/' + locale:
                        return await r.continue_(url=origin + '/index.html')
                    if u.path.startswith('/api/'):
                        return await r.abort()
                    return await r.continue_()

                await ctx.route('**/*', route)
                pg = await ctx.new_page()
                pg.on('pageerror', lambda e: errors.append(str(e)))
                try:
                    await pg.goto(origin + '/' + locale, wait_until='domcontentloaded')
                    card = pg.locator('details').filter(has=pg.get_by_text(heading, exact=True))
                    await pg.get_by_text(heading, exact=True).click()
                    entry = card.locator('#batch-workbench-input')
                    await entry.fill(TEXT)
                    submit = card.get_by_role('button', name='Submit 104 items to local queue' if locale == 'en' else '提交 104 项到本地队列')
                    await expect(submit).to_be_enabled(timeout=15000)
                    await submit.focus()
                    await pg.keyboard.press('Enter')
                    await asyncio.wait_for(first_post.wait(), 5)
                    if baseline:
                        assert await entry.is_editable()
                    else:
                        await expect(entry).not_to_be_editable()
                    hold.set()
                    await expect(card.get_by_text('BATCH_PARTIAL', exact=True)).to_be_visible()
                    if baseline:
                        assert await card.get_by_text('INVALID_URL', exact=True).count() == 80
                        assert await card.get_by_text('Row 99' if locale == 'en' else '第 99 行', exact=True).count() == 0
                        mode = 'lost'
                        await submit.click()
                        await expect(card.get_by_role('alert')).to_be_visible(timeout=10000)
                        assert sum(m == 'lost' for _, m in seen) == 2
                        print(json.dumps({'baseline': locale, 'visibleIssues': 80, 'totalIssues': 97, 'editableDuringPost': True, 'lostReplyPostCount': 2}), flush=True)
                        continue
                    receipt = card.get_by_role('region', name=receipt_title)
                    table = receipt.get_by_role('table')
                    state_filter = receipt.get_by_label(filter_label)
                    lookup = receipt.get_by_label(search_label)
                    await expect(submit).to_be_disabled()
                    await expect(receipt.get_by_role('status')).to_contain_text('101')
                    await expect(table.locator('tbody tr')).to_have_count(20)
                    next_btn = receipt.get_by_role('button', name=nxt, exact=True)
                    await next_btn.focus()
                    await pg.keyboard.press('Enter')
                    await expect(table.locator('tbody tr').first.locator('th')).to_have_text('21')
                    await state_filter.focus()
                    await pg.keyboard.press('Home')
                    await pg.keyboard.press('ArrowDown')
                    await expect(state_filter).to_have_value('issue')
                    await expect(table.locator('tbody tr').first.locator('th')).to_have_text('4')
                    await expect(receipt.get_by_role('button', name=prev, exact=True)).to_be_disabled()
                    await lookup.fill('99')
                    await expect(table.locator('tbody tr')).to_have_count(1)
                    await expect(table.locator('tbody th')).to_have_text('99')
                    await lookup.fill('not-a-code')
                    await expect(table.locator('tbody tr')).to_have_count(0)
                    await expect(receipt.get_by_role('button', name=export_label)).to_be_disabled()
                    await lookup.fill('')
                    await state_filter.select_option('all')
                    await receipt.get_by_role('button', name=nxt, exact=True).click()
                    async with pg.expect_download() as dl:
                        await receipt.get_by_role('button', name=export_label).click()
                    download = await dl.value
                    assert download.suggested_filename == 'galaxy-batch-receipt.csv'
                    body = (await download.path()).read_text(encoding='utf-8-sig')
                    data = list(csv.DictReader(io.StringIO(body)))
                    assert len(data) == 101 and [r['row'] for r in data] == [str(n) for n in range(1, 102)]
                    assert [r['state'] for r in data].count('accepted') == 4 and 'test-only' not in body and 'example.invalid' not in body
                    await lookup.fill('queue')
                    await expect(table.locator('tbody tr')).to_have_count(2)
                    await state_filter.select_option('rejected')
                    await expect(table.locator('tbody tr')).to_have_count(1)
                    assert (await table.locator('tbody th').inner_text()) == '101'
                    await expect(card.get_by_role('checkbox').last).not_to_be_checked()
                    assert await pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
                    assert len(seen) == 1
                    mode = 'lost'
                    await card.get_by_role('checkbox').last.check()
                    await submit.click()
                    await expect(card.get_by_role('alert')).to_be_visible()
                    await expect(submit).to_be_disabled()
                    assert sum(m == 'lost' for _, m in seen) == 1 and not errors
                    mode = 'contradictory'
                    await card.get_by_role('checkbox').last.check()
                    await submit.click()
                    await expect(card.get_by_role('alert')).to_contain_text('No reliable receipt' if locale == 'en' else '未收到可靠回执')
                    await expect(receipt).to_have_count(0)
                    await expect(submit).to_be_disabled()
                    assert sum(m == 'contradictory' for _, m in seen) == 1 and not errors
                    print(json.dumps({'locale': locale, 'width': width, 'csvRows': len(data), 'lookupRow': 99, 'accepted': 4, 'lostReplyPostCount': 1, 'contradictoryReceiptBlocked': True, 'pageErrors': errors}), flush=True)
                finally:
                    hold.set()
                    await ctx.close()
        finally:
            await browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', required=True)
    parser.add_argument('--chromium')
    parser.add_argument('--static-fixture', action='store_true')
    parser.add_argument('--baseline', action='store_true')
    args = parser.parse_args()
    u = urlsplit(args.origin)
    if u.hostname not in ('127.0.0.1', 'localhost', '::1') or u.scheme not in ('http', 'https') or u.path not in ('', '/') or u.username or u.password or u.query or u.fragment:
        parser.error('loopback origin required')
    asyncio.run(check(args.origin.rstrip('/'), args.chromium, args.static_fixture, args.baseline))
