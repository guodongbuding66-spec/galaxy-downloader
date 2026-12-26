"""Real local dashboard, synthetic old/new authenticated fixture contexts.

No external service or password is used. A withheld old GET is released only
after a user has connected, received new content, and opened the same module.
The plugin write case tests a real staged 'Update all' button sequence.
"""
from __future__ import annotations

import argparse
import copy
import json
import io
import wave
import threading
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect, Error as PlaywrightError
from test_workbench_v18_browser import Handler, ThreadingHTTPServer
from test_workbench_r22_browser import SETTINGS
from test_workbench_r22_refresh_browser import wait_until

OLD_TOKEN = 'fixture-old-token'
NEW_TOKEN = 'fixture-new-token'
OLD = 'OLD_PRIVATE_FIXTURE'
NEW = 'NEW_CURRENT_FIXTURE'
MODULES = {
    'library': ('[data-view=library]', '/v1/media', '#libraryBody'),
    'transcript': ('[data-view=transcript]', '/v1/media', '#transcriptMediaList'),
    'settings': ('[data-settings-view=settings]', '/v1/settings', '#settingsFactQueue'),
    'subscriptions': ('[data-ops-view=subscriptions]', '/v1/subscriptions', '#subsList'),
    'ai': ('[data-ops-view=ai]', '/v1/ai/providers', '#aiProviderList'),
    'gallery': ('[data-gallery-view=gallery-dl]', '/v1/gallery-dl/jobs', '#galleryJobsList'),
    'learning': ('[data-learning-view=learning]', '/v1/learning/courses', '#learningCourseList'),
    'music': ('[data-music-view]', '/v1/music/songs', '[data-music-song-row]'),
}
GUARD_CASES = ('guard-active-storage', 'guard-pending-storage', 'guard-context-id', 'guard-read-error')
CASES = (*MODULES, 'plugin-batch-write', 'clear-token', 'same-token', 'music-keepalive', *GUARD_CASES)
def silent_wav():
    output=io.BytesIO()
    with wave.open(output,'wb') as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(8000);wav.writeframes(b'\0'*32000)
    return output.getvalue()
SILENCE = silent_wav()


def run_case(browser, origin, name, screenshots, results):
    context = browser.new_context(viewport={'width': 1440, 'height': 900}, reduced_motion='reduce')
    context.add_init_script("""if(!sessionStorage.getItem('fixture-initialized')) {
      sessionStorage.setItem('fixture-initialized','yes');
      sessionStorage.setItem('galaxy.headless.token','fixture-old-token')
    }
    window.addEventListener('pagehide',()=>{
      sessionStorage.setItem('fixture-outgoing-active-token',sessionStorage.getItem('galaxy.headless.token')||'')
    })""")
    page = context.new_page()
    result = dict(case=name, status='running', requests=[], screenshot=[], navigation_count=0, page_errors=[])
    results.append(result)
    page.on('framenavigated', lambda frame: result.update(navigation_count=result['navigation_count']+1) if frame == page.main_frame else None)
    page.on('pageerror', lambda error: result['page_errors'].append(str(error)))
    state = {'hold': True, 'held': None, 'is_new': False}

    def snapshot(path, new):
        marker = NEW if new else OLD
        ident = ('b' if new else 'a') * 32
        if path == '/v1/media':
            return {'ok': True, 'items': [{'id': ident, 'title': marker+'_MEDIA', 'fileName': marker+'.mp4', 'mediaType': 'video', 'available': True, 'durationSeconds': 5, 'sizeBytes': 1000}]}
        if path == '/v1/settings':
            settings=copy.deepcopy(SETTINGS);settings['queue']['capacity']=2222 if new else 1111
            return {'ok': True, 'settings': settings}
        if path == '/v1/subscriptions':
            return {'ok': True, 'subscriptions': [{'id': ident, 'title': marker+'_SUBS', 'sourceUrl': 'https://example.invalid/'+ident, 'enabled': True, 'intervalMinutes':60}]}
        if path == '/v1/ai/providers':
            return {'ok': True, 'providers': [{'id': ident, 'name': marker+'_AI', 'provider':'openai-compatible', 'model':'fixture-model', 'enabled':True}]}
        if path == '/v1/gallery-dl/jobs':
            return {'ok': True, 'jobs': [{'id': ident, 'title': marker+'_GALLERY', 'state': 'completed', 'detail': 'fixture', 'actions':[]}]}
        if path == '/v1/learning/courses':
            return {'ok': True, 'courses': [{'id': ident, 'name': marker+'_COURSE', 'provider':'generic'}]}
        if path.startswith('/v1/learning/courses/'):
            return {'ok': True, 'course': {'id':ident,'name':marker+'_COURSE'}, 'items':[], 'sections':[]}
        if path == '/v1/music/songs':
            return {'ok': True, 'songs':[{'mediaId':ident,'title':marker+'_MUSIC','artist':'Fixture','durationSeconds':5}]}
        if path == '/v1/music/player':
            return {'ok':True,'player':{'currentMediaId':ident,'volume':1} if name=='music-keepalive' and not new else {}}
        if path.endswith('/playback-ticket') and path.startswith('/v1/music/media/'):
            return {'ok':True,'playback':{'mediaId':ident,'url':'/v1/music/playback/'+'t'*32+'/'+ident}}
        if path == '/v1/music/queue':
            return {'ok':True,'queue':[]}
        if path == '/v1/plugins/marketplace':
            suffix = 'new' if new else 'old'
            return {'ok':True,'entries':[{'id':f'{suffix}-plugin-{i}','name':marker+f'_PLUGIN_{i}','installed':True,'updateAvailable':not new,'version':'2.0','installedVersion':'1.0','capabilities':[],'platforms':[]} for i in (1,2)]}
        return {'ok': True, 'service': 'Galaxy Headless API', 'protocol':2, 'jobs':[], 'items':[], 'providers':[], 'summary':{}, 'segments':[], 'entries':[], 'runs':[], 'prompts':[], 'queue':[], 'features':{}}

    def fixture(route):
        req = route.request
        u = urlsplit(req.url)
        if req.url.startswith(origin+'/dashboard/'):
            return route.continue_()
        if not req.url.startswith(origin+'/v1/'):
            return route.abort()
        auth=req.headers.get('authorization','')
        is_new=auth=='Bearer '+NEW_TOKEN or (name=='clear-token' and not auth)
        result['requests'].append({'method':req.method,'path':u.path,'auth':'new' if is_new else 'old' if auth=='Bearer '+OLD_TOKEN else 'none'})
        if u.path=='/v1/events':
            return route.fulfill(status=200,content_type='text/event-stream',body='')
        if u.path.startswith('/v1/music/playback/'):
            # Self-generated silent PCM; no third-party music or media.
            return route.fulfill(status=200,content_type='audio/wav',body=SILENCE,headers={'Accept-Ranges':'bytes'})
        data=snapshot(u.path,is_new)
        if name=='plugin-batch-write' and req.method=='POST' and '/v1/plugins/' in u.path:
            if state['hold']:
                state['hold']=False
                state['held']=(route,{'ok':True})
                return
            return route.fulfill(json={'ok':True})
        target = MODULES.get(name, MODULES['library'] if name=='clear-token' else ('','', ''))
        if u.path==target[1] and req.method=='GET' and not is_new and state['hold']:
            state['hold']=False
            state['held']=(route,data)
            return
        return route.fulfill(json=data)

    def shot(label):
        p=screenshots/f'{name}-{label}.png'
        page.screenshot(path=str(p),timeout=10000);result['screenshot'].append(p.name)

    def change_token(token=NEW_TOKEN):
        button=page.locator('#settingsCredentialsButton' if name=='settings' else '#credentialsButton')
        button.click()
        expect(page.locator('#credentialsPanel')).to_be_visible()
        if token:
            page.locator('#tokenInput').fill(token)
            page.locator('#credentialsForm button[type=submit]').click()
        else:
            page.locator('#clearTokenButton').click()
        page.wait_for_function("(token)=>(sessionStorage.getItem('galaxy.headless.token')||'')===token",arg=token)
        expect(page.locator('#connectionLabel')).to_have_text('已连接')
        if not token and page.locator('#credentialsPanel').is_visible():
            page.locator('#credentialsButton').click()  # old build kept clear-token form open
        expect(page.locator('#credentialsPanel')).to_be_hidden()

    def release_held():
        route, data=state['held']
        try:
            route.fulfill(json=data)
            result['held_outcome']='delivered'
        except PlaywrightError as exc:
            # Navigation is a valid context boundary; only accept cancellation
            # with actual navigation evidence, not any arbitrary route error.
            assert result['navigation_count']>=2, str(exc)
            result['held_outcome']='old document request cancelled by navigation'
        page.wait_for_timeout(500)

    try:
        context.route('**/*',fixture)
        page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=10000)
        expect(page.locator('#connectionLabel')).to_have_text('已连接')
        if name=='clear-token':
            # Persistent, non-credential appearance must survive the new document.
            page.locator('#skinStudioButton').click()
            page.locator('[data-skin-preset=studio-graphite]').click()
            page.locator('button[data-skin-close]').click()
            assert page.evaluate("GalaxySkin.getState().id")=='studio-graphite'
        if name in GUARD_CASES:
            page.locator('[data-plugin-view=plugins]').click()
            expect(page.locator('#pluginUpdateAllButton')).to_be_enabled()
            expect(page.locator('#pluginList')).to_contain_text(OLD+'_PLUGIN_1')
            if name=='guard-active-storage':
                page.evaluate("sessionStorage.setItem('galaxy.headless.token','fixture-new-token')")
            elif name=='guard-pending-storage':
                page.evaluate("sessionStorage.setItem('galaxy.headless.pending-token','fixture-new-token')")
            elif name=='guard-context-id':
                page.evaluate("sessionStorage.setItem('galaxy.headless.connection-context','fixture-other-context')")
            else:
                # Simulate an unavailable context key at fetch dispatch;
                # authHeaders can still read the token normally.
                page.evaluate("()=>{const get=Storage.prototype.getItem;Storage.prototype.getItem=function(k){if(k==='galaxy.headless.connection-context')throw new Error('fixture read unavailable');return get.call(this,k)}}")
            page.locator('#pluginUpdateAllButton').click()
            page.wait_for_timeout(500)
            writes=[r for r in result['requests'] if r['method']=='POST' and r['path'].startswith('/v1/plugins/')]
            result['writes']=writes
            assert not writes,writes
            assert result['navigation_count']>=2,result['navigation_count']
            expect(page.locator('#connectionLabel')).to_have_text('已连接')
            expected=NEW_TOKEN if name in ('guard-active-storage','guard-pending-storage') else OLD_TOKEN
            assert page.evaluate("sessionStorage.getItem('galaxy.headless.token')")==expected
        elif name=='same-token':
            page.locator('[data-ops-view=subscriptions]').click()
            page.locator('#subsNewButton').click()
            page.locator('#subsTitle').fill('Unsaved fixture draft')
            change_token(OLD_TOKEN)
            assert result['navigation_count']==1,result['navigation_count']
            expect(page.locator('#subsTitle')).to_have_value('Unsaved fixture draft')
            expect(page.locator('#subscriptionsView')).to_be_visible()
        elif name=='music-keepalive':
            page.locator('[data-music-view]').click()
            audio=page.locator('audio[data-media-id="'+'a'*32+'"]')
            expect(audio).to_have_count(1)
            page.wait_for_function("e=>Number.isFinite(e.duration)&&e.duration>0",arg=audio.element_handle())
            result['silent_media_duration']=audio.evaluate('e=>e.duration')
            before=len(result['requests'])
            change_token()
            # Trigger actual module's beforeunload handler. With a real reload
            # the old document is gone already; in the soft-switch baseline
            # its captured music session persists and writes with new auth.
            page.evaluate("window.dispatchEvent(new Event('beforeunload'))")
            page.wait_for_timeout(500)
            seeks=[r for r in result['requests'][before:] if r['path']=='/v1/music/player/seek' and r['method']=='POST']
            result['outgoing_progress_writes']=seeks
            assert not seeks,seeks
            expect(page.locator('audio[data-media-id="'+'a'*32+'"]')).to_have_count(0)
        elif name=='plugin-batch-write':
            page.locator('[data-plugin-view=plugins]').click()
            expect(page.locator('#pluginUpdateAllButton')).to_be_enabled()
            expect(page.locator('#pluginList')).to_contain_text(OLD+'_PLUGIN_1')
            page.locator('#pluginUpdateAllButton').click()
            wait_until(page,lambda:state['held'] is not None,'old update request did not reach fixture')
            shot('old-update-in-flight')
            change_token()
            release_held()
            writes=[r for r in result['requests'] if r['method']=='POST' and r['path'].startswith('/v1/plugins/')]
            result['writes']=writes
            assert writes==[{'method':'POST','path':'/v1/plugins/old-plugin-1/update','auth':'old'}],writes
            page.locator('[data-plugin-view=plugins]').click()
            expect(page.locator('#pluginList')).to_contain_text(NEW+'_PLUGIN_1')
            expect(page.locator('#pluginList')).not_to_contain_text(OLD)
        else:
            nav,endpoint,output=MODULES['library' if name=='clear-token' else name]
            page.locator(nav).first.click()
            wait_until(page,lambda:state['held'] is not None,'old module GET was not held')
            shot('old-get-in-flight')
            change_token('' if name=='clear-token' else NEW_TOKEN)
            page.locator(nav).first.click()
            actual=page.locator(output)
            expect(actual).to_contain_text('2222' if name=='settings' else NEW)
            shot('new-context-before-old-response')
            release_held()
            expect(actual).to_contain_text('2222' if name=='settings' else NEW,timeout=1000)
            expect(actual).not_to_contain_text('1111' if name=='settings' else OLD)
        shot('final')
        if name == 'clear-token':
            assert page.evaluate("GalaxySkin.getState().id")=='studio-graphite'
        if result['navigation_count']>=2 and name not in GUARD_CASES:
            result['outgoing_active_token']=page.evaluate("sessionStorage.getItem('fixture-outgoing-active-token')")
            assert result['outgoing_active_token']==OLD_TOKEN,result['outgoing_active_token']
        assert OLD_TOKEN not in page.url and NEW_TOKEN not in page.url
        assert page.evaluate("sessionStorage.getItem('galaxy.headless.pending-token')") is None
        assert not result['page_errors'],result['page_errors']
        result['status']='passed'
    except Exception as error:
        result['status']='failed';result['error']=str(error)
        try:shot('failure')
        except Exception:pass
    finally:
        context.close()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--chromium')
    parser.add_argument('--screens',type=Path,default=Path('artifacts/workbench-v18/r22-credentials'))
    parser.add_argument('--case',action='append',choices=CASES);args=parser.parse_args()
    args.screens.mkdir(parents=True,exist_ok=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    origin=f'http://127.0.0.1:{server.server_port}';results=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=args.chromium,args=['--disable-dev-shm-usage','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
            for name in args.case or CASES:
                run_case(browser,origin,name,args.screens,results)
                print(results[-1]['status'],name,flush=True)
            browser.close()
    finally:
        (args.screens/'report.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
        server.shutdown();server.server_close();thread.join(timeout=2)
    assert results and all(r['status']=='passed' for r in results),[r['case'] for r in results if r['status']!='passed']

if __name__=='__main__':main()
