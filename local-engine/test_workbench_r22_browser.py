"""Actual Chromium dashboard UI; all API data/actions are deterministic loopback fixtures.

Tests source HTML and production asset injection, not platform download availability.
No external URL is contacted. Receipts and PNGs are emitted even on assertion failure.
"""
from __future__ import annotations

import argparse
import copy
import json
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect
from test_workbench_v18_browser import Handler, ThreadingHTTPServer

LONG_NAME = '设备安装说明_测试_長いファイル名_' + '长文件名' * 95 + '.txt'
A, B, C, D = [letter * 32 for letter in 'abcd']
JOBS = [
    dict(id=A, fileName=LONG_NAME, sourceHost='example.invalid', state='running', progress=40, detail='downloading', attempt=1, createdAt='2026-12-24T16:37:44Z', updatedAt='2026-12-24T16:39:44Z'),
    dict(id=B, fileName='', sourceHost='example.invalid', state='queued', progress=0, detail='queued', attempt=1, createdAt='2026-12-24T16:36:44Z', updatedAt='2026-12-24T16:36:44Z'),
    dict(id=C, fileName='previous.txt', sourceHost='example.invalid', state='failed', progress=0, detail='example fixture failure', attempt=1, createdAt='2026-12-23T08:21:44Z', updatedAt='2026-12-23T08:39:44Z'),
    dict(id=D, fileName='complete.txt', sourceHost='example.invalid', state='completed', progress=100, detail='completed', attempt=1, createdAt='2026-12-22T06:12:44Z', updatedAt='2026-12-22T07:39:44Z'),
]
FORMATS = [
    dict(format_id='v4k', width=3840, height=2160, fps=60, vcodec='av01', acodec='none', ext='mp4', dynamic_range='HDR10', filesize=725614592),
    dict(format_id='v2k', width=2560, height=1440, fps=30, vcodec='vp9', acodec='none', ext='webm', filesize_approx=304087040),
    dict(format_id='v1080', width=1920, height=1080, fps=30, vcodec='avc1', acodec='mp4a', ext='mp4', filesize=153092096),
    dict(format_id='v720', width=1280, height=720, fps=25, vcodec='avc1', acodec='none', ext='mp4'),
    dict(format_id='audio', width=0, height=0, fps=0, vcodec='none', acodec='mp4a', ext='m4a', abr=128),
]
SETTINGS = {
    'bindingMode': 'loopback', 'remoteAccess': False,
    'authentication': {'mode': 'none', 'configured': False, 'required': False},
    'queue': {'capacity': 8},
    'features': {k: k in ('webDashboard', 'downloads') for k in ('webDashboard', 'plugins', 'transfer', 'subscriptions', 'media', 'downloads', 'learning', 'music', 'reader', 'ai', 'asr', 'transcript', 'whisperx')},
    'configuration': {'mode': 'environment-or-cli', 'writable': False, 'environment': [{'name': 'GALAXY_DOWNLOAD_DIR', 'sensitive': True, 'restartRequired': True}, {'name': 'GALAXY_HEADLESS_TOKEN', 'secret': True, 'restartRequired': True}]},
}

# Canvas normalizes computed CSS colors (including color-mix()/color(srgb ...)).
# All measured components use solid/transparent surfaces. No screenshot inference.
CONTRAST = """selectors => {
  const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
  function rgba(s){ctx.clearRect(0,0,1,1);ctx.fillStyle='#000';ctx.fillStyle=s;ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data].map(x=>x/255)}
  function blend(f,b){return [0,1,2].map(i=>f[i]*f[3]+b[i]*(1-f[3])).concat(1)}
  function bg(e){let layers=[];for(let p=e;p;p=p.parentElement)layers.push(rgba(getComputedStyle(p).backgroundColor));return layers.reverse().reduce((b,f)=>blend(f,b),[1,1,1,1])}
  function lum(a){return [0.2126,0.7152,0.0722].reduce((s,v,i)=>s+v*(a[i]<=.04045?a[i]/12.92:((a[i]+.055)/1.055)**2.4),0)}
  return [...document.querySelectorAll(selectors)].filter(e=>e.getClientRects().length && e.innerText.trim() && !e.closest(':disabled')).map(e=>{
    const cs=getComputedStyle(e),b=bg(e),f=blend(rgba(cs.color),b),l1=lum(f),l2=lum(b);
    return {text:e.innerText.trim().slice(0,45),ratio:+((Math.max(l1,l2)+.05)/(Math.min(l1,l2)+.05)).toFixed(3),size:cs.fontSize,color:cs.color,bg:b.map(x=>Math.round(x*255))}
  })
}"""

def real_hit(locator, minimum=42):
    locator.scroll_into_view_if_needed()
    result = locator.evaluate("""e=>{const r=e.getBoundingClientRect(),target=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return{width:r.width,height:r.height,hit:!!target&&(e===target||e.contains(target))}}""")
    assert result['width'] >= minimum - .1 and result['height'] >= minimum - .1 and result['hit'], result
    return result


def run_case(browser, origin, width, height, theme, screens, report):
    label = f'{theme}-{width}'
    row = {'case': label, 'viewport': [width, height], 'screens': [], 'checks': [], 'contrast': {}, 'posts': []}
    report.append(row)
    jobs = copy.deepcopy(JOBS)
    context = browser.new_context(viewport={'width': width, 'height': height}, reduced_motion='no-preference' if label == 'light-1440' else 'reduce', permissions=['clipboard-read', 'clipboard-write'])
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))

    def shot(name):
        path = screens / f'{label}-{name}.png'
        page.screenshot(path=str(path), timeout=12000)
        row['screens'].append(path.name)

    def contrast(name, selectors):
        entries = page.evaluate(CONTRAST, selectors)
        assert entries, name
        row['contrast'][name] = entries
        assert all(e['ratio'] >= 4.5 and float(e['size'].removesuffix('px')) >= 12 for e in entries), (name, [e for e in entries if e['ratio'] < 4.5 or float(e['size'].removesuffix('px')) < 12])

    def no_overflow():
        assert page.evaluate('document.documentElement.scrollWidth') <= width + 1
        assert not errors, errors

    def route(r):
        u = urlsplit(r.request.url)
        cors = {'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': 'X-Galaxy-Preview'}
        if r.request.url.startswith(origin + '/dashboard/'):
            return r.continue_()
        if u.hostname == '127.0.0.1' and u.port == 17837:
            if r.request.method == 'OPTIONS':
                return r.fulfill(status=204, headers={**cors, 'Access-Control-Allow-Methods': 'GET, OPTIONS'}, body='')
            if u.path == '/health':
                return r.fulfill(json={'ok': True}, headers=cors)
            if u.path == '/inspect':
                return r.fulfill(json={'ok': True, 'media': {'title': '装配说明示例 · Product assembly guide long title 日本語', 'extractor': 'Offline fixture', 'duration': 125, 'height': 2160, 'fps': 60, 'formats': FORMATS}}, headers=cors)
        if r.request.url.startswith(origin + '/v1/'):
            if u.path == '/v1/events':
                return r.fulfill(status=200, content_type='text/event-stream', body='')
            if u.path == '/v1/settings':
                return r.fulfill(json={'ok': True, 'settings': SETTINGS})
            if r.request.method == 'POST':
                parts = u.path.split('/')
                assert len(parts) == 5 and parts[2] == 'jobs', u.path
                job = next(j for j in jobs if j['id'] == parts[3])
                action = parts[4]
                row['posts'].append([job['id'], job['state'], action])
                expected, result = {'pause': (('running', 'queued'), 'paused'), 'resume': (('paused', 'pausing'), 'queued'), 'retry': (('failed', 'cancelled'), 'queued'), 'cancel': (('queued', 'running', 'paused', 'pausing'), 'cancelled')}[action]
                assert job['state'] in expected, row['posts']
                job['state'] = result
                job['detail'] = result
                return r.fulfill(json={'ok': True, 'job': job})
            return r.fulfill(json={'ok': True, 'service': 'Galaxy Headless API', 'protocol': 2, 'jobs': jobs, 'items': [], 'summary': {}, 'segments': [], 'providers': []})
        return r.abort()

    try:
        context.route('**/*', route)
        start = time.monotonic()
        page.goto(origin + '/dashboard/', wait_until='domcontentloaded', timeout=10000)
        expect(page.locator('#quickDownloadForm')).to_be_visible()
        page.wait_for_function('window.GalaxySkin && window.GalaxyMediaPreview')
        row['cold_ms'] = round((time.monotonic() - start) * 1000)
        assert page.evaluate('GalaxySkin.getState().id') == 'workbench-light'
        if theme == 'dark':
            page.locator('#skinStudioButton').click()
            page.locator('[data-skin-preset=studio-graphite]').click()
            page.locator('button[data-skin-close]').click()
            assert page.evaluate('GalaxySkin.getState().id') == 'studio-graphite'
        no_overflow()
        shot('quick-top')
        # No external media is fetched: inspect only returns a fixture response.
        page.locator('#quickSourceUrl').fill('https://example.invalid/owned')
        real_hit(page.locator('#quickInspectButton'))
        page.locator('#quickInspectButton').click()
        expect(page.locator('#previewResult')).to_be_visible()
        formats = page.locator('.preview-format-row')
        expect(formats).to_have_count(5)
        assert formats.first.get_attribute('aria-pressed') == 'true'
        assert page.locator('#previewFormatSummary').inner_text() == '5'
        text = page.locator('#previewFormatList').inner_text()
        for token in ('60', 'HDR10', '128'):
            assert token in text, (token, text)
        dimensions = page.locator('#previewFormatList').evaluate('(e)=>({client:e.clientHeight,scroll:e.scrollHeight,overflow:getComputedStyle(e).overflowY})')
        assert dimensions['client'] == dimensions['scroll'] and dimensions['overflow'] == 'visible', dimensions
        row['formatList'] = dimensions
        for index in range(formats.count()):
            real_hit(formats.nth(index))
        shot('formats')
        contrast('formats', '.preview-quality strong,.preview-quality small,.preview-codec strong,.preview-codec small,.preview-cell,.preview-meta-chip,.preview-filter.is-active,#previewDownloadButton,.preview-selection-copy,.preview-summary strong,.preview-format-count')
        if label == 'light-1440':
            target = formats.nth(1)
            target.scroll_into_view_if_needed()
            page.mouse.move(0, 0)
            page.wait_for_timeout(160)
            shot('motion-before')
            row['motion'] = {'duration': target.evaluate('(e)=>getComputedStyle(e).transitionDuration')}
            assert '0.12s' in row['motion']['duration'], row['motion']
            target.evaluate("""e=>{window.r22samples=[];e.addEventListener('click',()=>{const t=performance.now();function sample(now){window.r22samples.push([Math.round(now-t),getComputedStyle(e).backgroundColor]);if(now-t<220)requestAnimationFrame(sample)}requestAnimationFrame(sample)},{capture:true,once:true})}""")
            target.click()
            page.wait_for_timeout(260)
            row['motion']['samples'] = page.evaluate('window.r22samples')
            assert len({s[1] for s in row['motion']['samples']}) >= 3, row['motion']
            shot('motion-after')
            # A second real transition is paused at its actual CSS animation midpoint
            # solely to preserve a deterministic screenshot. Uninterrupted run above
            # proves interpolation and timing without manipulating the animation.
            target = formats.first
            target.evaluate("""e=>e.addEventListener('click',()=>requestAnimationFrame(()=>{for(const anim of e.getAnimations()){anim.pause();anim.currentTime=60}}),{capture:true,once:true})""")
            target.click()
            page.wait_for_timeout(40)
            row['motion']['captured_midpoint'] = target.evaluate('e=>e.getAnimations().map(a=>({time:a.currentTime,state:a.playState}))')
            assert any(a['time'] == 60 and a['state'] == 'paused' for a in row['motion']['captured_midpoint']), row['motion']
            shot('motion-midpoint')
            target.evaluate('e=>e.getAnimations().forEach(a=>a.play())')
        else:
            assert formats.first.evaluate('e=>getComputedStyle(e).transitionDuration').split(',')[0].strip() == '0s'
        formats.last.focus()
        formats.last.press('Space')
        expect(formats.last).to_have_attribute('aria-pressed', 'true')
        expect(formats.last).to_be_focused()
        expect(page.locator('#previewApplyButton')).to_be_disabled()
        page.locator('[data-preview-filter=audio]').click()
        expect(formats).to_have_count(1)
        page.locator('[data-preview-filter=recommended]').click()
        expect(formats).to_have_count(5)
        real_hit(page.locator('#previewDownloadButton'))
        no_overflow()
        row['checks'].append('preview: metadata, all rows hit, keyboard selection, disabled audio quality, filters, motion')
        page.locator('[data-view=downloads]').first.click()
        expect(page.locator('#downloadsView')).to_be_visible()
        expect(page.locator('[data-job-detail]')).to_have_count(4)
        select = lambda ident: page.locator(f'[data-job-detail="{ident}"]')
        action = lambda ident, name: page.locator(f'[data-id="{ident}"][data-action="{name}"]')
        select(A).click()
        expect(page.locator('#downloadDetailsPanel')).to_be_visible()
        expect(select(A)).to_have_attribute('aria-expanded', 'true')
        expect(page.locator('#downloadDetailsHeading')).to_be_focused()
        summary = page.locator('#downloadDetailTitle').evaluate('e=>({height:e.clientHeight,line:parseFloat(getComputedStyle(e).lineHeight)})')
        assert summary['height'] <= summary['line'] * 2 + 2, summary
        shot('queue')
        contrast('queue', '.queue-title-copy strong,.queue-title-copy small,.queue-state,.queue-progress-unknown,.queue-action,.queue-date-cell,.detail-filename-summary,.download-detail-facts dt,.download-detail-facts dd')
        real_hit(page.locator('#downloadCopyFilename'))
        page.locator('#downloadCopyFilename').click()
        assert page.evaluate('navigator.clipboard.readText()') == LONG_NAME
        page.locator('#downloadFilenameDisclosure summary').click()
        expect(page.locator('#downloadFullFilename')).to_have_value(LONG_NAME)
        page.locator('#downloadCopyId').click()
        assert page.evaluate('navigator.clipboard.readText()') == A
        page.locator('#downloadDetailClose').click()
        expect(select(A)).to_be_focused()
        page.locator('#downloadFilterSearch').fill(A)
        expect(page.locator('[data-job-detail]')).to_have_count(1)
        page.locator('#downloadFilterSearch').fill('')
        page.locator('#downloadFilterStatus').select_option('running')
        expect(page.locator('[data-job-detail]')).to_have_count(1)
        page.locator('#downloadFilterStatus').select_option('')
        expect(page.locator('[data-job-detail]')).to_have_count(4)
        # Actual UI requests; verify exact action/previous state against fixture.
        if label == 'light-1440':
            real_hit(action(A, 'pause'))
            action(A, 'pause').click()
            expect(action(A, 'resume')).to_be_enabled()
            action(A, 'resume').click()
            expect(action(A, 'pause')).to_be_enabled()
            action(B, 'cancel').click()
            expect(action(B, 'retry')).to_be_enabled()
            action(B, 'retry').click()
            expect(action(B, 'pause')).to_be_enabled()
            page.locator('#downloadFilterSearch').fill(A)
            page.locator('#pauseAllButton').click()
            expect(action(A, 'resume')).to_be_enabled()
            page.locator('#downloadFilterSearch').fill('')
            expect(action(B, 'resume')).to_be_enabled()
            expected = [[A,'running','pause'],[A,'paused','resume'],[B,'queued','cancel'],[B,'cancelled','retry'],[A,'queued','pause'],[B,'queued','pause']]
            assert row['posts'] == expected, row['posts']
            disabled = page.get_by_role('button', name='清理已完成')
            expect(disabled).to_be_disabled()
            disabled.evaluate('e=>e.click()')
            assert row['posts'] == expected
        # Ensure fixture updates and periodic events do not consume focus or freeze.
        select(A).click()
        page.locator('#downloadDetailClose').click()
        page.locator('#refreshButton').click()
        expect(page.locator('#refreshButton')).to_be_enabled()
        expect(select(A)).to_be_visible()
        no_overflow()
        row['checks'].append('queue: state-specific actions, exact clipboard, full ID filter, details, disabled unsupported action, refresh')
        btn = page.locator('[data-settings-view=settings]')
        btn.click()
        expect(page.locator('#settingsView')).to_be_visible()
        expect(page.locator('#settingsFactBinding')).not_to_have_text('—')
        assert page.locator('#settingsBinding').count() == 0
        expect(page.locator('#settingsModuleIds')).to_be_hidden()
        shot('settings')
        contrast('settings', '.settings-facts dt,.settings-facts dd,.settings-security-note,.settings-feature-row strong,.settings-pill,.settings-diagnostics-summary strong,.settings-diagnostics-summary small')
        page.locator('.settings-diagnostics-summary').click()
        expect(page.locator('#settingsModuleIds')).to_be_visible()
        assert page.locator('#settingsModuleIds').inner_text()
        shot('settings-diagnostics')
        no_overflow()
        row['checks'].append('settings: connection facts, single source, modules and diagnostic disclosure')
        page.wait_for_timeout(300)
        assert not errors, errors
        row['status'] = 'passed'
    except Exception as error:
        row['status'] = 'failed'
        row['error'] = str(error)
        row['page_errors'] = errors
        try:
            shot('failure')
        except Exception:
            pass
        raise
    finally:
        context.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--chromium')
    parser.add_argument('--screens', type=Path, default=Path('artifacts/workbench-v18/r22'))
    parser.add_argument('--case', action='append', help='Run specific label e.g. light-640 (CI runs all)')
    args = parser.parse_args()
    args.screens.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f'http://127.0.0.1:{server.server_port}'
    report = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=args.chromium, args=['--disable-dev-shm-usage', '--no-proxy-server', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
            for theme, width, height in [('light', 1440, 900), ('light', 640, 820), ('light', 320, 720), ('light', 1024, 768), ('dark', 640, 820), ('dark', 1440, 900)]:
                if not args.case or f'{theme}-{width}' in args.case:
                    run_case(browser, origin, width, height, theme, args.screens, report)
                    print(f"PASS {theme}-{width}", flush=True)
            browser.close()
    finally:
        (args.screens / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


if __name__ == '__main__':
    main()
