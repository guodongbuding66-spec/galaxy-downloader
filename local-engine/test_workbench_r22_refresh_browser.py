"""Actual browser race regression with controlled, independently held loopback responses.

The dashboard source is real. Jobs/HTTP timing are deterministic fixtures. The
test never fetches external media or sends real job actions outside the fixture.
"""
from __future__ import annotations

import argparse
import copy
import json
import threading
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect, Error as PlaywrightError
from test_workbench_v18_browser import Handler, ThreadingHTTPServer
from test_workbench_r22_browser import A, B, JOBS, SETTINGS
expect.set_options(timeout=3000)

CASES = (
    'stale-success',
    'stale-401',
    'stale-503',
    'post-success-refresh-failure',
    'batch-stale-success',
    'batch-partial-failure',
    'post-missing-snapshot',
    'batch-credential-switch',
    'conflicting-late-post',
)


def wait_until(page, predicate, label):
    for _ in range(200):
        if predicate():
            return
        page.wait_for_timeout(25)
    raise AssertionError(label)


def run_case(browser, origin, name, screenshots, results):
    context = browser.new_context(viewport={'width': 1440, 'height': 900}, reduced_motion='reduce')
    page = context.new_page()
    jobs = copy.deepcopy(JOBS[:2])
    state = {'hold_next_get': False, 'hold_first_post': name in ('batch-credential-switch', 'conflicting-late-post'), 'held_get': None, 'held_post': None, 'fail_next_get': False, 'posts': [], 'gets': 0}
    row = {'case': name, 'status': 'running', 'posts': state['posts'], 'screens': [], 'page_errors': []}
    results.append(row)
    page.on('pageerror', lambda error: row['page_errors'].append(str(error)))
    navigation_count=[0]
    page.on('framenavigated',lambda frame:navigation_count.__setitem__(0,navigation_count[0]+1) if frame==page.main_frame else None)

    def shot(label):
        path = screenshots / f'{name}-{label}.png'
        page.screenshot(path=str(path))
        row['screens'].append(path.name)

    def fixture(route):
        request = route.request
        url = urlsplit(request.url)
        if request.url.startswith(origin + '/dashboard/'):
            return route.continue_()
        if not request.url.startswith(origin + '/v1/'):
            return route.abort()
        if url.path == '/v1/events':
            return route.fulfill(status=200, content_type='text/event-stream', body='')
        if url.path == '/v1/settings':
            return route.fulfill(json={'ok': True, 'settings': SETTINGS})
        if url.path == '/v1/jobs' and request.method == 'GET':
            state['gets'] += 1
            snapshot = copy.deepcopy(jobs)
            if state['hold_next_get']:
                state['hold_next_get'] = False
                state['held_get'] = (route, snapshot)
                return  # Intentionally defer actual HTTP response until user performs action.
            if state['fail_next_get']:
                state['fail_next_get'] = False
                return route.fulfill(status=503, json={'ok': False, 'error': 'fixture refresh unavailable'})
            return route.fulfill(json={'ok': True, 'jobs': snapshot})
        if request.method == 'POST':
            parts = url.path.split('/')
            assert len(parts) == 5 and parts[2] == 'jobs' and parts[4] == 'pause', url.path
            job = next(j for j in jobs if j['id'] == parts[3])
            state['posts'].append({'id': job['id'], 'previous': job['state'], 'action': 'pause', 'authorization': request.headers.get('authorization', '')})
            assert job['state'] in ('running', 'queued')
            if job['id'] == B and name == 'batch-partial-failure':
                state['fail_next_get'] = True
                return route.fulfill(status=409, json={'ok': False, 'error': 'fixture second action failed'})
            # Match actual HeadlessService: running -> pausing, queued -> paused.
            job['state'] = 'pausing' if job['state'] == 'running' else 'paused'
            job['detail'] = job['state']
            reply = {'ok': True, 'job': copy.deepcopy(job)}
            if state['hold_first_post']:
                state['hold_first_post'] = False
                state['held_post'] = (route, reply)
                return
            if name in ('post-success-refresh-failure', 'post-missing-snapshot'):
                state['fail_next_get'] = True
            if name == 'post-missing-snapshot':
                reply = {'ok': True}
            return route.fulfill(json=reply)
        return route.fulfill(json={'ok': True, 'service': 'Galaxy Headless API', 'protocol': 2, 'items': [], 'summary': {}, 'segments': [], 'providers': []})

    def action(ident, name):
        return page.locator(f'[data-id="{ident}"][data-action="{name}"]')

    def badge(ident):
        return page.locator(f'[data-job-row="{ident}"] .queue-state')

    try:
        context.route('**/*', fixture)
        page.goto(origin + '/dashboard/', wait_until='domcontentloaded', timeout=10000)
        page.locator('[data-view=downloads]').first.click()
        expect(action(A, 'pause')).to_be_enabled()
        expect(action(B, 'pause')).to_be_enabled()
        expect(page.locator('#refreshButton')).to_be_enabled()
        expect(page.locator('#connectionLabel')).to_have_text('已连接')
        if name in ('stale-success', 'stale-401', 'stale-503', 'batch-stale-success'):
            state['hold_next_get'] = True
            page.locator('#refreshButton').click()
            wait_until(page, lambda: state['held_get'] is not None, 'old jobs GET was not held')
            expect(page.locator('#refreshButton')).to_be_disabled()
        if name.startswith('batch-'):
            page.locator('#pauseAllButton').click()
        else:
            action(A, 'pause').click()
        if name == 'batch-credential-switch':
            wait_until(page, lambda: state['held_post'] is not None, 'old credential POST was not held')
            page.locator('#credentialsButton').click()
            expect(page.locator('#credentialsPanel')).to_be_visible()
            page.locator('#tokenInput').fill('fixture-new-token')
            page.locator('#credentialsForm button[type=submit]').click()
            page.wait_for_function("sessionStorage.getItem('galaxy.headless.token')==='fixture-new-token'")
            expect(page.locator('#credentialsPanel')).to_be_hidden()
            # A changed credential reinitializes the document. Re-open the
            # same destination with the newly authenticated context.
            page.locator('[data-view=downloads]').first.click()
            expect(badge(A)).to_have_attribute('data-state', 'pausing')
            expect(page.locator('#connectionLabel')).to_have_text('已连接')
            # First actual action succeeded under the old credential. A second
            # batch POST must never inherit user's newly entered credential.
            held, reply = state['held_post']
            try: held.fulfill(json=reply)
            except PlaywrightError:
                assert navigation_count[0]>=2, 'old POST did not finish or navigate'
            page.wait_for_timeout(400)
            assert navigation_count[0]>=2
            expect(action(B, 'pause')).to_be_enabled()
            assert state['posts'] == [{'id': A, 'previous': 'running', 'action': 'pause', 'authorization': ''}], state['posts']
            expect(badge(B)).to_have_attribute('data-state', 'queued')
        elif name == 'conflicting-late-post':
            wait_until(page, lambda: state['held_post'] is not None, 'POST response was not held')
            # Worker progresses from pausing to paused while the successful,
            # but now older, POST response is still held by transport.
            jobs[0]['state'] = jobs[0]['detail'] = 'paused'
            page.locator('#refreshButton').click()
            expect(badge(A)).to_have_attribute('data-state', 'paused')
            expect(page.locator('#refreshButton')).to_be_enabled()
            state['fail_next_get'] = True
            held, reply = state['held_post']
            held.fulfill(json=reply)
            expect(page.locator('#errorNotice')).to_be_visible()
            expect(badge(A)).to_have_attribute('data-state', 'unknown')
            expect(action(A, 'resume')).to_have_count(0)
            shot('conflict-awaiting-sync')
            page.locator('#refreshButton').click()
            expect(action(A, 'resume')).to_be_enabled()
            expect(badge(A)).to_have_attribute('data-state', 'paused')
        elif name == 'post-missing-snapshot':
            expect(page.locator('#errorNotice')).to_be_visible()
            expect(badge(A)).to_have_attribute('data-state', 'unknown')
            expect(action(A, 'pause')).to_have_count(0)
            expect(action(A, 'resume')).to_have_count(0)
            page.locator('#refreshButton').click()
            expect(action(A, 'resume')).to_be_enabled()
            expect(badge(A)).to_have_attribute('data-state', 'pausing')
        else:
            expect(action(A, 'resume')).to_be_enabled()
            expect(badge(A)).to_have_attribute('data-state', 'pausing')
            expect(page.locator('#refreshButton')).to_be_enabled()
            if name == 'batch-stale-success':
                expect(action(B, 'resume')).to_be_enabled()
                expect(badge(B)).to_have_attribute('data-state', 'paused')
            if name in ('post-success-refresh-failure', 'batch-partial-failure'):
                expect(page.locator('#errorNotice')).to_be_visible()
                if name == 'batch-partial-failure':
                    expect(action(B, 'pause')).to_be_enabled()
                    expect(badge(B)).to_have_attribute('data-state', 'queued')
                    expect(page.locator('#errorText')).to_have_text('fixture second action failed')
                shot('known-state-while-disconnected')
                page.locator('#refreshButton').click()
                expect(page.locator('#connectionLabel')).to_have_text('已连接')
                expect(page.locator('#errorNotice')).to_be_hidden()
        if state['held_get']:
            shot('new-snapshot-before-old-response')
            route, stale = state['held_get']
            # Independently deliver withheld response AFTER the new state
            # has been rendered and controls are enabled.
            if name == 'stale-401':
                route.fulfill(status=401, json={'ok': False, 'error': 'fixture stale credentials'})
            elif name == 'stale-503':
                route.fulfill(status=503, json={'ok': False, 'error': 'fixture stale service failure'})
            else:
                route.fulfill(json={'ok': True, 'jobs': stale})
            page.wait_for_timeout(400)
            expect(action(A, 'resume')).to_be_enabled(timeout=1000)
            expect(badge(A)).to_have_attribute('data-state', 'pausing')
            if name == 'batch-stale-success':
                expect(action(B, 'resume')).to_be_enabled(timeout=1000)
                expect(badge(B)).to_have_attribute('data-state', 'paused')
            expect(page.locator('#credentialsPanel')).to_be_hidden()
            expect(page.locator('#errorNotice')).to_be_hidden()
            expect(page.locator('#connectionLabel')).to_have_text('已连接')
            expect(page.locator('#refreshButton')).to_be_enabled()
        assert len(state['posts']) == (2 if name in ('batch-stale-success', 'batch-partial-failure') else 1), state['posts']
        assert not row['page_errors'], row['page_errors']
        shot('final')
        row['gets'] = state['gets']
        row['status'] = 'passed'
    except Exception as error:
        row['status'] = 'failed'
        row['error'] = str(error)
        row['gets'] = state['gets']
        try:
            shot('failure')
        except Exception:
            pass
    finally:
        # Context closure cancels any still-held request; never leave a fixture
        # request hanging across cases.
        context.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--chromium')
    parser.add_argument('--screens', type=Path, default=Path('artifacts/workbench-v18/r22-refresh'))
    parser.add_argument('--case', action='append', choices=CASES)
    args = parser.parse_args()
    args.screens.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f'http://127.0.0.1:{server.server_port}'
    results = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=args.chromium, args=['--disable-dev-shm-usage', '--no-proxy-server', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
            for name in args.case or CASES:
                run_case(browser, origin, name, args.screens, results)
                print(results[-1]['status'], name, flush=True)
            browser.close()
    finally:
        (args.screens / 'report.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert results and all(r['status'] == 'passed' for r in results), [r['case'] for r in results if r['status'] != 'passed']


if __name__ == '__main__':
    main()
