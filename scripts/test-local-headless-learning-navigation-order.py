"""Actual local Headless API + dashboard course-order browser regression.

Same deterministic nine owned text lessons/provider/insertion order as the
native regression. No external media, credentials or backend jobs. All DOM
content comes from the real isolated server, never a fabricated API response.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import Request,urlopen
from uuid import UUID

# Identical independently declared fixture as test-native-course-navigation-order.py.
INSERTION=('A3','B3','U2','A1','B1','U3','A2','B2','U1')
GROUPS={'A':('A1','A2','A3'),'B':('B1','B2','B3'),'U':('U3','U1','U2')}
POSITION={'A1':10,'A2':20,'A3':30,'B1':7,'B2':7,'B3':0,'U1':3,'U2':0,'U3':3}
ID={f'{letter}{n}':digit+str(i)+'0'*30 for i,letter in enumerate('ABU',1)
    for n,digit in ((1,'f'),(2,'1'),(3,'8'))}
ORDER=tuple(n for g in GROUPS.values() for n in g)
TOKEN='owned-r127-local-fixture-credential'


def source_identity(source):
    def git(*args):
        return subprocess.check_output(['git','-C',str(source),*args],text=True).strip()
    return {'commit':git('rev-parse','HEAD'),'tree':git('rev-parse','HEAD^{tree}'),
            'clean':not bool(git('status','--porcelain'))}


def run(args):
    source,args.out=args.source.resolve(),args.out.resolve(); before=source_identity(source)
    assert before['clean'] and before['commit']==args.expect_commit and before['tree']==args.expect_tree
    args.out.mkdir(parents=True,exist_ok=False); sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    report={'sourceBefore':before,'scope':__doc__,'viewport':[args.width,args.height],
            'expectedIds':ID,'expectedOrder':ORDER,'checks':{},'screenshots':[],
            'fixture':{},'actualNavigation':[],'pageErrors':[],'externalBlocked':[],
            'loopbackApiReceipts':[],'passed':False}
    def check(name,condition):
        report['checks'][name]=bool(condition); print('PASS' if condition else 'FAIL',name,flush=True)

    try:
        with tempfile.TemporaryDirectory(prefix='owned-r127-headless-order-') as tmp:
            base=Path(tmp)
            for key,name in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),
                             ('XDG_DATA_HOME','data-home'),('XDG_STATE_HOME','state-home'),('XDG_RUNTIME_DIR','xdg-runtime')):
                path=base/name;path.mkdir(mode=0o700);os.environ[key]=str(path)
            os.environ.update({key:'http://127.0.0.1:9' for key in
                               ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')})
            os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base/'runtime'))
            from headless_api import GalaxyApiServer
            from headless_learning_api import HeadlessLearningContext,HeadlessLearningApi
            from headless_media_api import HeadlessMediaContext,HeadlessMediaApi
            from headless_service import HeadlessRuntime
            from media_library import sync_media_library,list_media_items,resolve_media_item_path
            from course_structure import upsert_course_section,set_course_item_metadata
            from headless_learning_resume import resolve_headless_course_resume
            import course_workspace,headless_web_dashboard
            assert headless_web_dashboard._DASHBOARD_ROOT.resolve()==(source/'local-engine/web-dashboard').resolve()
            downloads,program,state,data=(base/x for x in ('downloads','program','state','data'))
            for directory in (downloads,program,state,data):directory.mkdir()
            ctx=HeadlessLearningContext(program,data,state,downloads)
            assert all(path.resolve().is_relative_to(base) for path in (ctx.data_dir(),ctx.state_dir(),ctx.default_download_dir()))
            api=HeadlessLearningApi(downloads,context=ctx)
            files={n:downloads/f'owned-{n}.txt' for n in INSERTION}
            for n,path in files.items():path.write_text(f'Owned local lesson document {n}\n',encoding='utf-8')
            count=sync_media_library(ctx,[{'state':'completed','filePath':str(path),'fileName':path.name,
                                             'label':f'Owned lesson {n}'} for n,path in files.items()])
            ids={row['fileName']:row['id'] for row in list_media_items(ctx)}
            check('nine_actual_owned_indexed_documents',count==len(files)==len(ids)==9 and all(
                  resolve_media_item_path(ctx,ids[path.name])==path.resolve() for path in files.values()))
            course=api.create_course({'name':'Owned Provider Order'})['course']; course_id=course['id']
            sections={letter:upsert_course_section(ctx,course_id,provider_section_id=f'owned:{letter}',
                         title=f'Owned Chapter {letter}',position=i)['id'] for letter,i in (('B',20),('A',10))}
            for n in INSERTION:
                with patch.object(course_workspace,'uuid',SimpleNamespace(uuid4=lambda:UUID(hex=ID[n]))):
                    item=api.add_item(course_id,{'mediaId':ids[files[n].name]})['item']
                assert item['id']==ID[n]
                set_course_item_metadata(ctx,ID[n],section_id=sections.get(n[0],''),
                                             provider_item_id='owned:'+n,provider_position=POSITION[n])
            check('real_owned_documents_no_playable_media',resolve_headless_course_resume(api,course_id)['resume']['state']=='empty')
            media=HeadlessMediaApi(downloads,context=HeadlessMediaContext(program,state,downloads))
            runtime=HeadlessRuntime(downloads,max_queue_size=2)
            srv=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',media,learning_api=api)
            thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
            origin=f'http://127.0.0.1:{srv.server_port}'
            detail_path=f'/v1/learning/courses/{course_id}'
            try:
                def get_json(path):
                    req=Request(origin+path,headers={'Authorization':'Bearer '+TOKEN,'Accept':'application/json'})
                    with urlopen(req,timeout=5) as f:
                        assert f.status==200;return json.load(f)
                detail=get_json(detail_path+'?itemLimit=2000'); items=get_json(detail_path+'/items?limit=2000')
                model={row['id']:row for row in detail['items']}; items_model={row['id']:row for row in items['items']}
                report['fixture']={'httpDetailIds':[row['id'] for row in detail['items']],
                    'httpItemsIds':[row['id'] for row in items['items']],
                    'httpOrdinals':{n:model[ID[n]].get('courseItemIndex') for n in ORDER},
                    'httpSections':detail['sections']}
                check('http_preserves_actual_persisted_item_array_order',
                      [row['id'] for row in detail['items']]==[ID[n] for n in INSERTION]
                      and [row['id'] for row in items['items']]==[ID[n] for n in INSERTION])
                check('http_both_interfaces_authoritative_nine_ordinals',
                      [model[ID[n]].get('courseItemIndex') for n in ORDER]==list(range(1,10))
                      and [items_model[ID[n]].get('courseItemIndex') for n in ORDER]==list(range(1,10)))
                check('http_exact_prev_next_and_sections_identity',all(
                      model[ID[n]]['previousItemId']==(ID[ORDER[i-1]] if i else '')
                      and model[ID[n]]['nextItemId']==(ID[ORDER[i+1]] if i+1<len(ORDER) else '')
                      for i,n in enumerate(ORDER)) and [s['id'] for s in detail['sections']]==[sections['A'],sections['B']])

                def create_legacy_course():
                    # Independent real manual course, deliberately created
                    # AFTER the nine-lesson primary UI scene so its initial
                    # selection and all previous assertions are unaffected.
                    legacy=api.create_course({'name':'Owned Legacy Manual Order'})['course']['id']
                    legacy_names=('A3','A1','A2')
                    legacy_ids=('e4'+'0'*30,'24'+'0'*30,'84'+'0'*30)
                    for name,ident in zip(legacy_names,legacy_ids):
                        with patch.object(course_workspace,'uuid',SimpleNamespace(uuid4=lambda:UUID(hex=ident))):
                            item=api.add_item(legacy,{'mediaId':ids[files[name].name]})['item']
                        assert item['id']==ident
                    legacy_detail=get_json(f'/v1/learning/courses/{legacy}?itemLimit=2000')
                    legacy_items=get_json(f'/v1/learning/courses/{legacy}/items?limit=2000')
                    titles=[f'Owned lesson {n}' for n in legacy_names]
                    report['legacyFixture']={'id':legacy,'titles':titles,'actualIds':[row['id'] for row in legacy_detail['items']]}
                    check('legacy_real_http_both_interfaces_no_ordinal_and_original_storage_order',
                          legacy_detail['sections']==legacy_items['sections']==[]
                          and sorted(legacy_ids)!=list(legacy_ids)
                          and all([r['id'] for r in response['items']]==list(legacy_ids)
                                  and [r['title'] for r in response['items']]==titles
                                  and all('courseItemIndex' not in r for r in response['items'])
                                  for response in (legacy_detail,legacy_items)))
                    return legacy,titles

                if args.contract_only:
                    create_legacy_course()
                if not args.contract_only:
                    from playwright.sync_api import sync_playwright
                    with sync_playwright() as pw:
                        launch={'headless':True,'chromium_sandbox':True,'args':['--disable-background-networking','--disable-sync',
                            '--disable-component-update','--disable-domain-reliability','--no-first-run',
                            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1']}
                        if args.chromium:launch['executable_path']=str(args.chromium.resolve())
                        browser=pw.chromium.launch(**launch)
                        context=browser.new_context(viewport={'width':args.width,'height':args.height},
                                                    reduced_motion='reduce',service_workers='block')
                        def route_origin(route):
                            u=urlsplit(route.request.url)
                            if f'{u.scheme}://{u.netloc}'==origin or u.scheme=='data':route.continue_()
                            else:report['externalBlocked'].append(f'{u.scheme}://{u.netloc}');route.abort()
                        context.route('**/*',route_origin)
                        context.add_init_script(f"sessionStorage.setItem('galaxy.headless.token',{json.dumps(TOKEN)})")
                        page=context.new_page();page.set_default_timeout(7000)
                        page.on('pageerror',lambda e:report['pageErrors'].append(str(e).replace(TOKEN,'<fixture-token>')))
                        def receive(response):
                            u=urlsplit(response.url)
                            if f'{u.scheme}://{u.netloc}'==origin and u.path.startswith('/v1/learning/'):
                                report['loopbackApiReceipts'].append({'path':u.path,'status':response.status})
                        page.on('response',receive)
                        select=page.locator('#learningNavigationLecture')
                        chapters=page.locator('#learningChapterNav [data-learning-chapter-first]')
                        previous=page.locator('#learningNavigationPrevious');following=page.locator('#learningNavigationNext')
                        summary=page.locator('#learningSubtitleSummary')
                        def snapshot():
                            return {'options':select.locator('option').evaluate_all('nodes=>nodes.map(n=>({id:n.value,title:n.textContent}))'),
                                    'selected':select.input_value(),'chapterTargets':chapters.evaluate_all('nodes=>nodes.map(n=>({id:n.dataset.learningChapterFirst,title:n.textContent}))'),
                                    'detailCards':page.locator('#learningSections .learning-section').evaluate_all('nodes=>nodes.map(n=>({section:n.querySelector(".learning-section-head strong")?.textContent,lessons:[...n.querySelectorAll(".learning-lecture > div:first-child > strong")].map(x=>x.textContent)}))'),
                                    'previousEnabled':previous.is_enabled(),'nextEnabled':following.is_enabled(),
                                    'summary':summary.locator('strong').text_content() if summary.locator('strong').count() else ''}
                        def shot(name):
                            page.screenshot(path=str(args.out/(name+'.png')),full_page=True,timeout=8000)
                            report['screenshots'].append(name+'.png')
                        def wait_loaded():
                            page.wait_for_function("""cid=>document.querySelector('[data-learning-course].is-selected')?.dataset.learningCourse===cid
                              &&document.querySelector('#learningNavigationLecture')?.options.length===9
                              &&document.querySelectorAll('#learningChapterNav [data-learning-chapter-first]').length===3
                              &&document.querySelectorAll('#learningSections .learning-lecture').length===9""",arg=course_id,timeout=12000)
                        try:
                            page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000)
                            page.locator('[data-learning-view="learning"]').click();wait_loaded()
                            initial=snapshot();report['initial']=initial
                            check('actual_browser_received_real_course_detail',any(r['path']==detail_path and r['status']==200 for r in report['loopbackApiReceipts']))
                            check('dom_nine_option_ids_and_visible_numbered_titles_exact',initial['options']==[
                                  {'id':ID[n],'title':f'{i+1}. Owned lesson {n}'} for i,n in enumerate(ORDER)])
                            check('dom_initial_selected_actual_first_lecture',initial['selected']==ID[ORDER[0]]
                                  and initial['summary']==f'Owned lesson {ORDER[0]}' and not initial['previousEnabled'] and initial['nextEnabled'])
                            check('dom_three_chapter_first_targets_exact',[r['id'] for r in initial['chapterTargets']]==[ID['A1'],ID['B1'],ID['U3']])
                            check('dom_visible_main_chapter_card_rows_match_authoritative_order',initial['detailCards']==[
                                  {'section':'Owned Chapter A','lessons':[f'Owned lesson {n}' for n in GROUPS['A']]},
                                  {'section':'Owned Chapter B','lessons':[f'Owned lesson {n}' for n in GROUPS['B']]},
                                  {'section':'Unsectioned','lessons':[f'Owned lesson {n}' for n in GROUPS['U']]}])
                            shot('01-initial-real-course')
                            for i,n in enumerate(('A1','B1','U3')):
                                chapters.nth(i).click()
                                state=snapshot();check(f'dom_actual_chapter_{i+1}_selects_{n}',state['selected']==ID[n] and state['summary']==f'Owned lesson {n}')
                                shot(f'02-chapter-{i+1}')
                            # A real select control and actual Next/Previous
                            # button events; compare the observed neighboring
                            # option and actual summary, not just API metadata.
                            select.select_option(value=ID[ORDER[0]])
                            check('dom_real_select_first_item',select.input_value()==ID[ORDER[0]])
                            for direction,names,button in (('next',ORDER,following),('previous',tuple(reversed(ORDER)),previous)):
                                for old,new in zip(names,names[1:]):
                                    before_state=snapshot();flat=[r['id'] for r in before_state['options']]
                                    ix=flat.index(ID[old]);j=ix+(1 if direction=='next' else -1)
                                    neighbor=flat[j] if 0<=j<len(flat) else None
                                    assert button.is_enabled(),(direction,old,before_state)
                                    button.click();state=snapshot()
                                    report['actualNavigation'].append({'direction':direction,'from':old,'expectedTo':new,
                                          'beforeSelected':before_state['selected'],'visibleNeighbor':neighbor,'observed':state['selected'],
                                          'summary':state['summary']})
                                    check(f'dom_{direction}_{old}_to_{new}_identity_and_title',before_state['selected']==ID[old]
                                          and state['selected']==ID[new] and state['summary']==f'Owned lesson {new}')
                                    check(f'dom_{direction}_{old}_to_{new}_display_neighbor',neighbor==ID[new])
                                    if old[0]!=new[0]:shot(f'{direction}-{old}-{new}-cross-chapter')
                                state=snapshot();check(f'dom_{direction}_endpoint_disabled',state['selected']==ID[names[-1]]
                                        and not state['nextEnabled' if direction=='next' else 'previousEnabled'])
                            select.select_option(value=ID['B2'])
                            old_option=select.locator('option').first.element_handle()
                            with page.expect_response(lambda r:urlsplit(r.url).path==detail_path and r.status==200):
                                page.locator('#learningNavigationRefresh').click()
                            page.wait_for_function('old=>!old.isConnected',arg=old_option)
                            wait_loaded()
                            # Wait until the actual chosen identity is still
                            # displayed after the real API render; never inject DOM.
                            page.wait_for_function("""id=>document.querySelector('#learningNavigationLecture')?.value===id""",arg=ID['B2'])
                            refreshed=snapshot();report['refreshed']=refreshed
                            check('dom_real_refresh_keeps_identity_and_full_order',refreshed['selected']==ID['B2']
                                  and refreshed['summary']=='Owned lesson B2' and [r['id'] for r in refreshed['options']]==[ID[n] for n in ORDER])
                            shot('03-refreshed-real-course')
                            legacy,titles=create_legacy_course()
                            old_card=page.locator('#learningSections .learning-lecture').first.element_handle()
                            page.locator('#learningRefreshButton').click()
                            legacy_button=page.locator(f'[data-learning-course="{legacy}"]')
                            legacy_button.wait_for(state='visible')
                            # Let the real current-course refresh finish before
                            # another intentional course selection.
                            page.wait_for_function('old=>!old.isConnected',arg=old_card)
                            legacy_button.click()
                            page.wait_for_function("""cid=>document.querySelector('[data-learning-course].is-selected')?.dataset.learningCourse===cid
                              &&document.querySelector('#learningDetailTitle')?.textContent==='Owned Legacy Manual Order'
                              &&document.querySelectorAll('#learningSections .learning-lecture').length===3
                              &&document.querySelector('#learningNavigationLecture')?.options.length===3""",arg=legacy,timeout=12000)
                            legacy_state=snapshot();report['legacyActual']=legacy_state
                            check('dom_legacy_main_cards_keep_original_storage_order_without_ordinal',
                                  legacy_state['detailCards']==[{'section':'Unsectioned','lessons':titles}])
                            check('dom_actual_legacy_detail_api_received',any(r['path']==f'/v1/learning/courses/{legacy}'
                                  and r['status']==200 for r in report['loopbackApiReceipts']))
                            shot('04-legacy-original-storage-order')
                        except BaseException:
                            try:shot('99-exception')
                            except Exception:pass
                            raise
                        finally:browser.close()
                check('no_job_created',len(runtime.list_jobs())==0)
            finally:srv.shutdown();srv.server_close();thread.join(timeout=4);runtime.stop()
        report['sourceAfter']=source_identity(source)
        check('source_unchanged',report['sourceAfter']==before)
        # The dashboard's independent default local service probe may be
        # attempted, but it is blocked and no external site is allowed.
        check('no_external_connections_or_page_errors',all(x=='http://127.0.0.1:17837' for x in report['externalBlocked'])
              and not report['pageErrors'])
        report['passed']=all(report['checks'].values())
    except BaseException:
        import traceback
        report['exception']=traceback.format_exc();raise
    finally:
        (args.out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),
                          'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900)
    p.add_argument('--contract-only',action='store_true');raise SystemExit(run(p.parse_args()))
