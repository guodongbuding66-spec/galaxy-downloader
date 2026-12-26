"""Actual workbench subscription controls with held real HTTP fixture responses.

All subscriptions, IDs, URLs and mutations are synthetic loopback fixture data.
No real subscription or external platform is created, changed or deleted.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from playwright.sync_api import sync_playwright, expect, Error as PlaywrightError

parser=argparse.ArgumentParser()
parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
parser.add_argument('--screens',type=Path,default=Path('artifacts/workbench-v18/r29-subscriptions'))
parser.add_argument('--chromium')
CASES=('late-detail-rules','pending-delete','late-items','draft-replaced','late-save-selection','duplicate-create','keyboard-focus','same-id-stale-detail','stale-detail-error','wrong-item-owner','late-filter','late-list-draft','rules-save-preserves-core','core-save-preserves-rules','transition-preserves-core')
parser.add_argument('--case',action='append',choices=CASES)
args=parser.parse_args()
sys.path.insert(0,str(args.root.resolve()/'local-engine'))
from test_workbench_v18_browser import Handler, ThreadingHTTPServer
from test_workbench_r22_browser import SETTINGS
from test_workbench_r22_refresh_browser import wait_until
expect.set_options(timeout=3000)
A,B,C=['a'*32,'b'*32,'c'*32]
ALPHA='Alpha fixture'
BETA='Beta fixture'
DRAFT='Unsaved fixture draft'
SUBS=[dict(id=A,title=ALPHA,sourceUrl='https://example.invalid/alpha',browser='none',intervalMinutes=60,videoQuality='best',audioQuality='best',enabled=True,autoDownload=False,includeAudio=True),dict(id=B,title=BETA,sourceUrl='https://example.invalid/beta',browser='none',intervalMinutes=60,videoQuality='best',audioQuality='best',enabled=True,autoDownload=False,includeAudio=True)]
RULES={A:dict(includeKeywords=['ALPHA_RULE'],excludeKeywords=[],latestN=5,tags=['alpha'],manualReview=True,autoDownload=False,profile='',filename=''),B:dict(includeKeywords=['BETA_RULE'],excludeKeywords=[],latestN=7,tags=['beta'],manualReview=True,autoDownload=False,profile='',filename='')}
ITEMS={A:[dict(subscriptionId=A,entryId='shared-entry',title='ALPHA_ITEM',sourceHost='example.invalid',state='waiting',present=True)],B:[dict(subscriptionId=B,entryId='shared-entry',title='BETA_ITEM',sourceHost='example.invalid',state='waiting',present=True)]}

def run_case(browser,origin,name,results):
    context=browser.new_context(viewport={'width':1440,'height':900},reduced_motion='reduce')
    page=context.new_page()
    subscriptions=copy.deepcopy(SUBS);rules=copy.deepcopy(RULES);items=copy.deepcopy(ITEMS)
    if name=='late-filter': items[B].append(dict(subscriptionId=B,entryId='approved-entry',title='BETA_APPROVED',sourceHost='example.invalid',state='approved',present=True))
    row=dict(case=name,status='running',requests=[],writes=[],screens=[],page_errors=[],dialogs=[])
    results.append(row)
    state=dict(hold=None,held=None)
    page.on('pageerror',lambda e:row['page_errors'].append(str(e)))
    def dialog(d):
        row['dialogs'].append(d.message)
        d.accept() # Synthetic fixture only; test actual confirmation UI.
    page.on('dialog',dialog)

    def shot(label):
        path=args.screens/f'{name}-{label}.png';page.screenshot(path=str(path));row['screens'].append(path.name)

    def fixture(r):
        req=r.request;u=urlsplit(req.url)
        if req.url.startswith(origin+'/dashboard/'):return r.continue_()
        if not req.url.startswith(origin+'/v1/'):return r.abort()
        row['requests'].append([req.method,u.path,u.query])
        if u.path=='/v1/events':return r.fulfill(status=200,content_type='text/event-stream',body='')
        if u.path=='/v1/settings':return r.fulfill(json={'ok':True,'settings':SETTINGS})
        result={'ok':True,'service':'Galaxy Headless API','protocol':2,'jobs':[],'items':[],'summary':{},'segments':[],'providers':[]}
        if u.path=='/v1/subscriptions':
            if req.method=='GET':result={'ok':True,'subscriptions':copy.deepcopy(subscriptions)}
            elif req.method=='POST':
                payload=req.post_data_json
                row['writes'].append(dict(path=u.path,payload=payload))
                created=dict(id=C,**payload)
                if not any(x['id']==C for x in subscriptions):subscriptions.append(created)
                rules[C]={};items[C]=[]
                result={'ok':True,'subscription':copy.deepcopy(created)}
        elif u.path.startswith('/v1/subscriptions/'):
            parts=u.path.split('/');ident=parts[3];suffix='/'.join(parts[4:])
            sub=next((x for x in subscriptions if x['id']==ident),None)
            if sub is None:return r.fulfill(status=404,json={'ok':False,'error':'fixture subscription not found'})
            if req.method=='GET':
                if not suffix:result={'ok':True,'subscription':copy.deepcopy(sub),'rules':copy.deepcopy(rules[ident]),'counts':{'waiting':1}}
                elif suffix=='items':
                    requested=parse_qs(u.query).get('state',[''])[0]
                    rows=[item for item in items[ident] if not requested or item['state']==requested]
                    if name=='wrong-item-owner' and ident==B: rows=items[A]
                    result={'ok':True,'items':copy.deepcopy(rows),'state':requested}
                elif suffix=='counts':
                    result={'ok':True,'counts':{'waiting':sum(item['state']=='waiting' for item in items[ident]),'approved':sum(item['state']=='approved' for item in items[ident])}}
            elif req.method=='POST':
                payload=req.post_data_json or {}
                row['writes'].append(dict(path=u.path,payload=payload))
                if suffix=='rules':
                    rules[ident]=copy.deepcopy(payload);result={'ok':True,'rules':copy.deepcopy(rules[ident])}
                elif suffix=='update':
                    sub.update(payload);result={'ok':True,'subscription':copy.deepcopy(sub)}
                elif suffix=='delete':
                    subscriptions.remove(sub);result={'ok':True,'deleted':True,'subscriptionId':ident}
                elif suffix=='items/transition':
                    for item in items[ident]:
                        if item['entryId']==payload.get('entryId'):
                            item['state']=payload.get('state');result={'ok':True,'item':copy.deepcopy(item)}
                elif suffix=='reconcile':result={'ok':True,'missing':0,'duplicates':0,'recovered':0}
        if state['hold']==(req.method,u.path):
            state['hold']=None;state['held']=(r,copy.deepcopy(result));return
        return r.fulfill(json=result)

    def hold(method,path):
        assert state['held'] is None
        state['hold']=(method,path)

    def wait_held():
        wait_until(page,lambda:state['held'] is not None,'fixture request not held')

    def release(status=200):
        assert state['held'] is not None
        r,result=state['held'];state['held']=None
        r.fulfill(status=status,json=result if status==200 else {'ok':False,'error':'fixture stale failure'})
        # The actual browser must process the independently delayed response.
        page.wait_for_timeout(400)

    def button(ident):return page.locator(f'[data-subscription-select="{ident}"]')
    def select(ident,expected):
        button(ident).click()
        expect(page.locator('#subsTitle')).to_have_value(expected)
        expect(page.locator('#subsId')).to_have_value(ident)

    def selected():
        return page.locator('#subsList .is-selected').get_attribute('data-subscription-select') if page.locator('#subsList .is-selected').count() else None

    def form_snapshot():
        return dict(selected=selected(),id=page.locator('#subsId').input_value(),title=page.locator('#subsTitle').input_value(),rules=page.locator('#subsIncludeKeywords').input_value(),editor_visible=page.locator('#subsEditor').is_visible(),delete_visible=page.locator('#subsDeleteButton').is_visible(),delete_enabled=page.locator('#subsDeleteButton').is_enabled())

    def await_writes(count):
        wait_until(page,lambda:len(row['writes'])>=count,'expected fixture POST not reached')

    try:
        context.route('**/*',fixture)
        page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=10000)
        page.locator('[data-ops-view=subscriptions]').click()
        expect(button(A)).to_be_visible()
        expect(button(B)).to_be_visible()
        if name=='late-detail-rules':
            hold('GET',f'/v1/subscriptions/{A}');button(A).click();wait_held()
            select(B,BETA)
            expect(page.locator('#subsIncludeKeywords')).to_have_value('BETA_RULE')
            shot('beta-ready-before-redelivery')
            release()
            before=form_snapshot();row['before_write']=before;shot('visible-before-rule-write')
            page.locator('#subsRulesForm button[type=submit]').click()
            await_writes(1)
            assert before['selected']==B and before['id']==B and before['title']==BETA and before['rules']=='BETA_RULE',before
            assert row['writes'][0]['path']==f'/v1/subscriptions/{B}/rules' and row['writes'][0]['payload']['includeKeywords']==['BETA_RULE'],row['writes']
        elif name=='pending-delete':
            select(A,ALPHA)
            hold('GET',f'/v1/subscriptions/{B}');button(B).click();wait_held()
            row['pending']=form_snapshot();shot('pending-beta-while-alpha-visible')
            dangerous=page.locator('#subsDeleteButton')
            # Use real click/confirm only when user can see and operate control.
            if dangerous.is_visible() and dangerous.is_enabled():
                dangerous.click()
                await_writes(1)
            release()
            assert not row['writes'],(row['pending'],row['writes'])
            expect(page.locator('#subsTitle')).to_have_value(BETA)
            expect(page.locator('#subsId')).to_have_value(B)
            expect(dangerous).to_be_enabled()
        elif name=='late-items':
            hold('GET',f'/v1/subscriptions/{A}/items')
            select(A,ALPHA);wait_held()
            select(B,BETA)
            expect(page.locator('#subsItems')).to_contain_text('BETA_ITEM')
            page.locator('#subsItems [data-sub-item-state=approved]').focus()
            release()
            row['item_focus_after_late']=page.evaluate("({owner:document.activeElement?.dataset.subItemOwner,state:document.activeElement?.dataset.subItemState})")
            before=page.locator('#subsItems').inner_text();row['visible_before_transition']=before;shot('visible-before-transition')
            page.locator('#subsItems [data-sub-item-state=approved]').click()
            await_writes(1)
            assert selected()==B and 'BETA_ITEM' in before and 'ALPHA_ITEM' not in before,before
            assert row['item_focus_after_late']=={'owner':B,'state':'approved'},row['item_focus_after_late']
            assert row['writes'][0]['path']==f'/v1/subscriptions/{B}/items/transition',row['writes']
        elif name=='draft-replaced':
            hold('GET',f'/v1/subscriptions/{A}');button(A).click();wait_held()
            page.locator('#subsNewButton').click()
            page.locator('#subsTitle').fill(DRAFT)
            page.locator('#subsSourceUrl').fill('https://example.invalid/draft')
            shot('draft-before-old-response')
            release()
            row['before_save']=form_snapshot();shot('visible-before-draft-save')
            page.locator('#subsForm button[type=submit]').click();await_writes(1)
            assert row['before_save']['id']=='' and row['before_save']['title']==DRAFT,row['before_save']
            assert row['writes'][0]['path']=='/v1/subscriptions' and row['writes'][0]['payload']['title']==DRAFT,row['writes']
        elif name=='late-save-selection':
            select(A,ALPHA);page.locator('#subsTitle').fill('Alpha edited fixture')
            hold('POST',f'/v1/subscriptions/{A}/update')
            page.locator('#subsForm button[type=submit]').click();wait_held()
            select(B,BETA);page.locator('#subsTitle').fill('Beta unsaved fixture')
            shot('beta-edited-while-alpha-save-pending')
            release()
            row['after_save']=form_snapshot();shot('after-old-alpha-save')
            assert row['after_save']['selected']==B and row['after_save']['id']==B and row['after_save']['title']=='Beta unsaved fixture',row['after_save']
            assert len(row['writes'])==1 and row['writes'][0]['path']==f'/v1/subscriptions/{A}/update',row['writes']
        elif name=='duplicate-create':
            page.locator('#subsNewButton').click()
            page.locator('#subsTitle').fill(DRAFT)
            page.locator('#subsSourceUrl').fill('https://example.invalid/draft')
            hold('POST','/v1/subscriptions')
            save=page.locator('#subsForm button[type=submit]')
            save.click();wait_held()
            row['pending_save_enabled']=save.is_enabled();shot('pending-create')
            if save.is_visible() and save.is_enabled():
                save.click()
                await_writes(2)
            release()
            assert len(row['writes'])==1,row['writes']
        elif name=='keyboard-focus':
            button(A).focus();button(A).press('Enter')
            expect(page.locator('#subsTitle')).to_have_value(ALPHA)
            row['focus']=page.evaluate("({tag:document.activeElement?.tagName,id:document.activeElement?.dataset.subscriptionSelect,aria:document.querySelector('.subscription-list-item.is-selected')?.getAttribute('aria-pressed')})")
            shot('keyboard-selected-alpha')
            expect(button(A)).to_be_focused()
            expect(button(A)).to_have_attribute('aria-pressed','true')
            button(A).press('Tab')
            expect(button(B)).to_be_focused()
        elif name=='same-id-stale-detail':
            hold('GET',f'/v1/subscriptions/{A}');button(A).click();wait_held()
            # The same ID may have a fresher detail while an old read is held.
            subscriptions[0]['title']='Alpha refreshed'
            rules[A]['includeKeywords']=['ALPHA_NEW']
            select(B,BETA);select(A,'Alpha refreshed')
            expect(page.locator('#subsIncludeKeywords')).to_have_value('ALPHA_NEW')
            release()
            row['after_same_id']=form_snapshot()
            expect(page.locator('#subsTitle')).to_have_value('Alpha refreshed')
            expect(page.locator('#subsIncludeKeywords')).to_have_value('ALPHA_NEW')
        elif name=='stale-detail-error':
            hold('GET',f'/v1/subscriptions/{A}');button(A).click();wait_held()
            select(B,BETA);release(401)
            expect(page.locator('#subsTitle')).to_have_value(BETA)
            expect(page.locator('#errorNotice')).to_be_hidden()
            expect(page.locator('#credentialsPanel')).to_be_hidden()
        elif name=='wrong-item-owner':
            select(B,BETA)
            # Exact backend public item shape includes subscriptionId; the
            # fixture intentionally supplies an owner mismatch.
            page.wait_for_timeout(350)
            expect(page.locator('#subsItems [data-sub-item-state]')).to_have_count(0)
            expect(page.locator('#errorNotice')).to_be_visible()
            assert not row['writes']
        elif name=='late-filter':
            select(B,BETA);expect(page.locator('#subsItems')).to_contain_text('BETA_APPROVED')
            hold('GET',f'/v1/subscriptions/{B}/items')
            page.locator('#subsItemState').select_option('waiting');wait_held()
            page.locator('#subsItemState').select_option('approved')
            expect(page.locator('#subsItems')).to_contain_text('BETA_APPROVED')
            expect(page.locator('#subsItems')).not_to_contain_text('BETA_ITEM')
            release()
            expect(page.locator('#subsItems')).to_contain_text('BETA_APPROVED')
            expect(page.locator('#subsItems')).not_to_contain_text('BETA_ITEM')
        elif name=='late-list-draft':
            select(A,ALPHA)
            hold('GET','/v1/subscriptions');page.locator('#subsRefreshButton').click();wait_held()
            select(B,BETA);page.locator('#subsTitle').fill('Beta unsaved fixture')
            release()
            expect(page.locator('#subsTitle')).to_have_value('Beta unsaved fixture')
            expect(page.locator('#subsId')).to_have_value(B)
        elif name=='rules-save-preserves-core':
            select(B,BETA);page.locator('#subsTitle').fill('Beta unsaved fixture')
            page.locator('#subsIncludeKeywords').fill('BETA_NEW_RULE')
            page.locator('#subsRulesForm button[type=submit]').click();await_writes(1);page.wait_for_timeout(500)
            expect(page.locator('#subsRulesForm button[type=submit]')).to_be_enabled()
            expect(page.locator('#subsTitle')).to_have_value('Beta unsaved fixture')
            expect(page.locator('#subsIncludeKeywords')).to_have_value('BETA_NEW_RULE')
        elif name=='core-save-preserves-rules':
            select(B,BETA);page.locator('#subsIncludeKeywords').fill('BETA_UNSAVED_RULE')
            page.locator('#subsTitle').fill('Beta edited fixture')
            page.locator('#subsForm button[type=submit]').click();await_writes(1);page.wait_for_timeout(500)
            expect(page.locator('#subsForm button[type=submit]')).to_be_enabled()
            expect(page.locator('#subsIncludeKeywords')).to_have_value('BETA_UNSAVED_RULE')
        elif name=='transition-preserves-core':
            select(B,BETA);page.locator('#subsTitle').fill('Beta unsaved fixture')
            page.locator('#subsItems [data-sub-item-state=approved]').click();await_writes(1)
            expect(page.locator('#subsItems .ops-status')).to_have_attribute('data-state','approved')
            expect(page.locator('#subsItems .ops-status')).to_have_text('已批准')
            expect(page.locator('#subsForm button[type=submit]')).to_be_enabled()
            expect(page.locator('#subsTitle')).to_have_value('Beta unsaved fixture')
            expect(page.locator('#subsItems')).to_contain_text('已批准')
        assert not row['page_errors'],row['page_errors']
        shot('final');row['status']='passed'
    except Exception as e:
        row['status']='failed';row['error']=str(e)
        try:shot('failure')
        except Exception:pass
        if state['held']:
            try:release()
            except Exception:pass
    finally:context.close()

def main():
    args.screens.mkdir(parents=True,exist_ok=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    origin=f'http://127.0.0.1:{server.server_port}';results=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=args.chromium,args=['--disable-dev-shm-usage','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
            for name in args.case or CASES:
                run_case(browser,origin,name,results)
                print(results[-1]['status'],name,flush=True)
            browser.close()
    finally:
        (args.screens/'report.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
        server.shutdown();server.server_close();thread.join(timeout=2)
    assert len(results)>0 and all(x['status']=='passed' for x in results),[x['case'] for x in results if x['status']!='passed']
if __name__=='__main__':main()
