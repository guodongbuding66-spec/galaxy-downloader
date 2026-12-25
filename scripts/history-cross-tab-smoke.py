"""Recent parse history coherence, in a real Chromium with synthetic text.

Only loopback assets from the local production bundle can be fetched. Parse
replies are intercepted text fixtures; no real parser or media is accessed.
"""
import argparse
import asyncio
import json
import time
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


KEY = 'download-history'
BASE = 'https://example.invalid/'


def record(name):
    return dict(url=BASE + name, title=name, platform='generic', timestamp=int(time.time() * 1000))


async def stored(page):
    return await page.evaluate("JSON.parse(localStorage.getItem('download-history') || '[]').filter(x=>x && typeof x.title==='string').map(x=>x.title)")


async def wait_titles(page, titles):
    await page.wait_for_function(
        "titles => JSON.stringify(JSON.parse(localStorage.getItem('download-history') || '[]').filter(x=>x && typeof x.title==='string').map(x=>x.title).sort())===JSON.stringify(titles.slice().sort())",
        arg=titles, timeout=15000,
    )


def history_button(page, count):
    return page.get_by_role('button', name=f'Recent parses {count}', exact=True)


async def open_history(page, count):
    button = history_button(page, count)
    await expect(button).to_be_visible(timeout=15000)
    if await button.get_attribute('aria-expanded') != 'true':
        await button.click()


async def clear_history(page, count, cancel=False):
    await open_history(page, count)
    await page.get_by_role('button', name='Clear', exact=True).click()
    dialog = page.get_by_role('alertdialog')
    await expect(dialog).to_be_visible()
    await dialog.get_by_role('button', name='Cancel' if cancel else 'Clear', exact=True).click()


async def parse(page, key):
    await page.locator('#url').fill(BASE + key)
    submit = page.locator('button[type=submit]').first
    await expect(submit).to_be_enabled(timeout=15000)
    await submit.click()
    await expect(page.get_by_role('heading', name=key, exact=True, level=2)).to_be_visible(timeout=15000)


async def profile(browser, origin, mode):
    context = await browser.new_context(viewport={'width': 390 if mode == 'fallback' else 1366, 'height': 844}, service_workers='block', has_touch=mode == 'fallback')
    errors = []
    parse_calls = []
    gates = {}
    seen = {}
    if mode == 'fallback':
        await context.add_init_script("Object.defineProperty(Navigator.prototype,'locks',{configurable:true,get:()=>undefined})")
    if mode == 'rejected-lock':
        await context.add_init_script("Object.defineProperty(Navigator.prototype,'locks',{configurable:true,get:()=>({request:()=>Promise.reject(new DOMException('Denied','SecurityError'))})})")
    if mode == 'blocked':
        await context.add_init_script("""(() => {
          const get=Storage.prototype.getItem,set=Storage.prototype.setItem;
          Storage.prototype.getItem=function(k){if(k==='download-history')throw new DOMException('Blocked','SecurityError');return get.call(this,k)};
          Storage.prototype.setItem=function(k,v){if(k==='download-history')throw new DOMException('Blocked','QuotaExceededError');return set.call(this,k,v)};
        })()""")

    async def route(r):
        url = urlsplit(r.request.url)
        if not r.request.url.startswith(origin + '/') or r.request.resource_type == 'media':
            return await r.abort()
        if url.path == '/api/web-document':
            source = parse_qs(url.query)['url'][0]
            assert source.startswith(BASE), source
            title = source[len(BASE):]
            parse_calls.append(title)
            if title in seen:
                seen[title].set()
                await gates[title].wait()
            return await r.fulfill(status=200, json={'success': True, 'data': {'title': title, 'desc': 'Synthetic local text only', 'type': 'document', 'platform': 'generic', 'url': source, 'images': []}})
        if url.path.startswith('/api/'):
            return await r.abort()
        return await r.continue_()

    await context.route('**/*', route)
    pending_tasks = []
    try:
        a = await context.new_page()
        a.on('pageerror', lambda e: errors.append(str(e)))
        await a.goto(origin + '/en', wait_until='domcontentloaded')
        if mode == 'blocked':
            await parse(a, 'memory-only')
            # Client-route unmount/remount must retain the in-memory fallback.
            await a.locator('footer a[href="/en/privacy"]').click()
            await expect(a).to_have_url(origin + '/en/privacy')
            await a.locator('header a[href="/en"]').first.click()
            await expect(a).to_have_url(origin + '/en')
            await open_history(a, 1)
            await expect(a.locator('article').get_by_role('heading', name='memory-only', exact=True)).to_be_visible()
            await clear_history(a, 1)
            await expect(a.get_by_text('Cleared here, but browser storage and other tabs could not be confirmed cleared.', exact=True)).to_be_visible()
            await expect(history_button(a, 1)).to_have_count(0)
            assert parse_calls == ['memory-only'] and not errors
            print(json.dumps({'mode': mode, 'memory_only': True, 'clear_warning': True, 'page_errors': errors}), flush=True)
            return

        # Seed only synthetic data in a new ephemeral browser profile.
        await a.evaluate("(row)=>localStorage.setItem('download-history',JSON.stringify([row]))", record('old'))
        await a.reload(wait_until='domcontentloaded')
        b = await context.new_page()
        b.on('pageerror', lambda e: errors.append(str(e)))
        await b.goto(origin + '/en', wait_until='domcontentloaded')
        for p in [a, b]:
            await open_history(p, 1)
            await expect(p.locator('article').get_by_role('heading', name='old', exact=True)).to_be_visible()
        if mode in ['fallback','rejected-lock']:
            # No atomic read/modify/write is possible: don't reinsert any
            # history from a stale tab when the lock is missing or refused.
            await clear_history(a,1,cancel=True)
            assert await stored(b)==['old']
            await clear_history(a,1)
            await expect(a.get_by_text('Browser storage cleared without cross-tab locking. Close other open pages and verify the history.', exact=True)).to_be_visible()
            await wait_titles(a,[])
            await expect(history_button(b,1)).to_have_count(0)
            await asyncio.gather(parse(a,'memory-a'),parse(b,'memory-b'))
            for p in [a,b]:
                await expect(p.get_by_text('This parse history is saved in this page session only; safe persistent history synchronization is unavailable.',exact=True)).to_be_visible()
                await open_history(p,1)
            assert await stored(a)==[] and await stored(b)==[]
            # An equal-empty clear still changes the revision, so the other
            # memory-only tab discards its unsaved record.
            await clear_history(a,1)
            await expect(history_button(b,1)).to_have_count(0)
            assert await stored(a)==[] and not errors
            print(json.dumps({'mode':mode,'memory_only_adds':True,'clear_warning':True,'same_empty_revision':True,'page_errors':errors}),flush=True)
            return
        if mode == 'dirty-clear':
            # Both tabs have different memory-only rows but the same empty
            # persisted value due to quota failure.
            await a.evaluate("localStorage.setItem('download-history','[]')")
            await a.reload(wait_until='domcontentloaded')
            await b.reload(wait_until='domcontentloaded')
            for p in [a,b]:
                await p.evaluate("""() => {
                    const set=Storage.prototype.setItem;
                    window.__restoreWrites=()=>{Storage.prototype.setItem=set};
                    Storage.prototype.setItem=function(k,v){if(k==='download-history')throw new DOMException('Blocked','QuotaExceededError');return set.call(this,k,v)}
                }""")
            await asyncio.gather(parse(a,'dirty-a'),parse(b,'dirty-b'))
            await open_history(a,1)
            await open_history(b,1)
            assert await stored(a)==[]
            for p in [a,b]:
                await p.evaluate("window.__restoreWrites()")
            # Simulate a suspended tab missing the authoritative event while
            # its reads are temporarily unavailable.
            await b.evaluate("""() => {
                const get=Storage.prototype.getItem;
                window.__restoreReads=()=>{Storage.prototype.getItem=get};
                Storage.prototype.getItem=function(k){if(k==='download-history')throw new DOMException('Blocked','SecurityError');return get.call(this,k)}
            }""")
            await clear_history(a,1)
            await wait_titles(a,[])
            assert await a.evaluate("localStorage.getItem('download-history')!=='[]'")
            await b.evaluate("window.__restoreReads();window.dispatchEvent(new Event('pageshow'))")
            await expect(history_button(b,1)).to_have_count(0)
            await parse(b,'after-dirty-clear')
            await wait_titles(a,['after-dirty-clear'])
            assert not errors,errors
            print(json.dumps({'mode':mode,'old_dirty_rows_not_revived':True,'pageshow_recovery':True,'final':await stored(a),'page_errors':errors}),flush=True)
            return
        if mode == 'quota':
            await a.evaluate("""() => {
                const set=Storage.prototype.setItem;
                window.__restoreHistoryWrites=()=>{Storage.prototype.setItem=set};
                Storage.prototype.setItem=function(k,v){if(k==='download-history')throw new DOMException('Blocked','QuotaExceededError');return set.call(this,k,v)}
            }""")
            await clear_history(a, 1)
            await expect(a.get_by_text('Cleared here, but browser storage and other tabs could not be confirmed cleared.', exact=True)).to_be_visible()
            await expect(history_button(a, 1)).to_have_count(0)
            assert await stored(b) == ['old']
            await a.evaluate("window.__restoreHistoryWrites()")
            await parse(a, 'after-quota')
            await wait_titles(b, ['after-quota'])
            await open_history(b, 1)
            await expect(b.locator('article').get_by_role('heading', name='after-quota', exact=True)).to_be_visible()
            assert not errors, errors
            print(json.dumps({'mode':mode,'truthful_warning':True,'memory_clear_then_persist':['after-quota'],'page_errors':errors}), flush=True)
            return
        await clear_history(a, 1, cancel=True)
        assert await stored(a) == ['old']
        await clear_history(a, 1)
        await wait_titles(a, [])
        for p in [a, b]:
            await expect(history_button(p, 1)).to_have_count(0)
        await parse(b, 'new-after-clear')
        await wait_titles(a, ['new-after-clear'])
        await open_history(a, 1)
        await expect(a.locator('article').get_by_role('heading', name='new-after-clear', exact=True)).to_be_visible()

        # Removal and entire-origin storage clear are external notifications,
        # not writes that should revive local state.
        await a.evaluate("localStorage.removeItem('download-history')")
        await expect(history_button(b, 1)).to_have_count(0)
        await parse(a, 'before-remove')
        await wait_titles(b, ['before-remove'])
        await b.evaluate("localStorage.clear()")
        await expect(history_button(a, 1)).to_have_count(0)
        await a.reload(wait_until='domcontentloaded')
        await expect(history_button(a, 1)).to_have_count(0)
        await parse(b, 'after-remove')
        await wait_titles(a, ['after-remove'])

        if mode == 'locks':
            assert await a.evaluate("Boolean(navigator.locks?.request)"), 'Chromium Web Locks unavailable'
            # Both handlers reach the same-origin boundary before their
            # responses are delivered, then complete together.
            for title in ['parallel-a', 'parallel-b']:
                seen[title] = asyncio.Event()
                gates[title] = asyncio.Event()
            pending_tasks += [asyncio.create_task(parse(a, 'parallel-a')), asyncio.create_task(parse(b, 'parallel-b'))]
            await asyncio.wait_for(asyncio.gather(seen['parallel-a'].wait(), seen['parallel-b'].wait()), timeout=20)
            for title in ['parallel-a', 'parallel-b']:
                gates[title].set()
            await asyncio.gather(*pending_tasks)
            pending_tasks.clear()
            await wait_titles(a, ['after-remove', 'parallel-a', 'parallel-b'])
            for p in [a, b]:
                await expect(history_button(p, 3)).to_be_visible()

            # Clearing while another tab is resolving a NEW link may save that
            # new link, but must not resurrect previously cleared records.
            seen['in-flight-new'] = asyncio.Event()
            gates['in-flight-new'] = asyncio.Event()
            task = asyncio.create_task(parse(b, 'in-flight-new'))
            pending_tasks.append(task)
            await asyncio.wait_for(seen['in-flight-new'].wait(), timeout=20)
            await clear_history(a, 3)
            await wait_titles(b, [])
            gates['in-flight-new'].set()
            await task
            pending_tasks.clear()
            await wait_titles(a, ['in-flight-new'])

            # Prove actual browser lock participation, not merely a convenient
            # ordering of same-process operations.
            await a.evaluate("""() => {
                let unlock;
                const wait = new Promise(resolve=>{unlock=resolve});
                window.__releaseHistoryLock=unlock;
                navigator.locks.request('galaxy.local-storage:download-history', async()=>{
                    window.__historyLockHeld=true;
                    await wait;
                });
            }""")
            await a.wait_for_function("window.__historyLockHeld===true")
            try:
                await clear_history(b, 1)
                await b.wait_for_timeout(200)
                assert await stored(a)==['in-flight-new'], 'clear bypassed the held cross-tab lock'
            finally:
                await a.evaluate("window.__releaseHistoryLock()")
            await wait_titles(a, [])
            await expect(history_button(a, 1)).to_have_count(0)

        assert not errors, errors
        print(json.dumps({'mode': mode, 'two_tabs': True, 'reset_remove_clear': True, 'concurrent': mode == 'locks', 'final': await stored(a), 'synthetic_parses': parse_calls, 'page_errors': errors}), flush=True)
    finally:
        for g in gates.values():
            g.set()
        for task in pending_tasks:
            task.cancel()
        await context.close()


async def smoke(origin, chromium):
    async with async_playwright() as p:
        kwargs = {'args': ['--disable-dev-shm-usage']}
        if chromium:
            kwargs['executable_path'] = chromium
        browser = await p.chromium.launch(**kwargs)
        try:
            for mode in ['locks', 'fallback', 'rejected-lock', 'blocked', 'quota', 'dirty-clear']:
                await profile(browser, origin, mode)
        finally:
            await browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', required=True)
    parser.add_argument('--chromium')
    args = parser.parse_args()
    target = urlsplit(args.origin)
    if target.scheme != 'http' or target.hostname not in ('127.0.0.1', 'localhost', '::1') or target.path not in ('', '/') or target.query or target.fragment or target.username or target.password:
        parser.error('Only loopback test origins are allowed')
    asyncio.run(smoke(args.origin.rstrip('/'), args.chromium))
