"""Actual page metadata-status matrix. Only controlled self-made responses;
no external media download/playback, no platform coverage claim."""
import argparse,asyncio,json,re
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from playwright.async_api import async_playwright,expect
from parse_result_label_fixture import CASES,LABELS,PROFILES,SEED,PNG,PHOTO,POSTER,source,title,payload,expected

GEOMETRY="""e=>{const span=e.querySelector('span'),r=e.getBoundingClientRect(),icon=e.querySelector('[data-parse-status-icon]');const s=getComputedStyle(span);return {viewport:innerWidth,documentWidth:document.documentElement.scrollWidth,width:r.width,right:r.right,left:r.left,font:parseFloat(s.fontSize),line:parseFloat(s.lineHeight),spanWidth:span.clientWidth,spanScrollWidth:span.scrollWidth,role:e.getAttribute('role'),live:e.getAttribute('aria-live'),atomic:e.getAttribute('aria-atomic'),kind:e.getAttribute('data-parse-status-kind'),icon:icon?.getAttribute('data-parse-status-icon')||null,iconTag:icon?.tagName||null,iconClass:icon?.getAttribute('class')||'',iconHidden:icon?.getAttribute('aria-hidden')||null}}"""

async def run(args):
    rows=[]
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=args.chromium,args=['--disable-dev-shm-usage','--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
        try:
            for locale in args.locales.split(','):
                width,theme=PROFILES[locale];cases=args.cases.split(',');ctx=await browser.new_context(viewport={'width':width,'height':844},color_scheme=theme,reduced_motion='reduce',has_touch=width<600,service_workers='block')
                await ctx.add_init_script("localStorage.setItem('theme',"+json.dumps(theme)+");if (!sessionStorage.getItem('owned-r80-seeded')){localStorage.setItem('download-history',"+json.dumps(json.dumps([SEED]))+");sessionStorage.setItem('owned-r80-seeded','1')}")
                calls=[];errors=[];blocked=[];shots=[];results=[];selected={source(c):c for c in cases}
                async def route(r):
                    u=urlsplit(r.request.url)
                    if r.request.url.startswith(args.origin+'/') and u.path=='/api/web-document':
                        src=parse_qs(u.query).get('url',[''])[0];calls.append(src)
                        if src in selected:return await r.fulfill(json=payload(selected[src]))
                        return await r.abort()
                    if (r.request.url in (PHOTO,POSTER,source('image')) and r.request.method=='GET'):
                        return await r.fulfill(status=200,content_type='image/png',body=PNG)
                    if r.request.url.startswith(args.origin+'/') and u.path=='/api/proxy-image' and parse_qs(u.query).get('url',[''])[0] in (PHOTO,POSTER,source('image')):
                        return await r.fulfill(status=200,content_type='image/png',body=PNG)
                    if r.request.url.startswith(args.origin+'/') and r.request.method=='GET' and not u.path.startswith('/api/') and r.request.resource_type!='media':return await r.continue_()
                    blocked.append(r.request.url);return await r.abort()
                await ctx.route('**/*',route);page=await ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
                async def snap(name,el):
                    await el.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})");await page.wait_for_timeout(40)
                    path=f'{locale}-{name}.png';await page.screenshot(path=str(args.evidence/path));shots.append(path)
                try:
                    for case in cases:
                        # A real new page navigation removes cooldown; no JS clock
                        # shortcuts or forced submission. History survives in the same context.
                        await page.goto(args.origin+'/'+locale,wait_until='domcontentloaded');await page.wait_for_function('(t)=>document.documentElement.classList.contains(t)',arg=theme)
                        inp=page.locator('#url');await expect(inp).to_be_editable(timeout=30000);await inp.fill(source(case))
                        button=page.locator('form button[type=submit]').first;await expect(button).to_be_enabled()
                        if width<600:await button.tap()
                        else:await button.click()
                        heading=page.get_by_role('heading',name=re.compile('^'+re.escape(title(case))+'(?: · .+)?$') if case=='collection' else title(case),level=2,exact=case!='collection');await expect(heading).to_be_visible(timeout=30000)
                        status=page.locator('[data-parse-success-status]');await expect(status).to_be_visible();actual=(await status.inner_text()).strip();wanted=expected(locale,case)
                        await snap(case,status);g=await status.evaluate(GEOMETRY)
                        checks={'correctSourceAndKind':actual==wanted,'inlineAccessibleStatus':g['role']=='status' and g['live']=='polite' and g['atomic']=='true',
                                'noStatusOverflow':g['viewport']==g['documentWidth']==width and g['left']>=0 and g['right']<=width+1 and g['spanScrollWidth']<=g['spanWidth']+1,
                                'readableStatus':g['font']>=13 and g['line']/g['font']>=1.4,
                                'neutralUnknownNotSuccess':g['kind']==('unconfirmed' if CASES[case][1]=='unconfirmed' else 'identified') and g['icon']==('info' if CASES[case][1]=='unconfirmed' else 'success') and (g['iconTag'] or '').lower()=='svg' and g['iconHidden']=='true' and ('text-muted-foreground' in g['iconClass'] if CASES[case][1]=='unconfirmed' else 'var(--success)' in g['iconClass'])}
                        results.append(dict(case=case,actual=actual,expected=wanted,geometry=g,checks=checks))
                    # Existing history rows have only genuine platform identity.
                    # Do not infer a content type from their title/URL or migrate schema.
                    trigger=page.locator('[data-recent-parse-trigger]');await expect(trigger).to_be_visible();await (trigger.tap() if width<600 else trigger.click());history=trigger.locator('xpath=ancestor::section[1]');article=history.locator('article').filter(has=page.locator(f'a[href="{SEED["url"]}"]'));await expect(article).to_have_count(1)
                    badge=article.locator('div.inline-flex.rounded.border').first;await expect(badge).to_be_visible();old_label=await badge.inner_text();await snap('legacy-history',article)
                    stored=await page.evaluate("JSON.parse(localStorage.getItem('download-history')).filter(x=>x&&typeof x.url==='string')")
                    parsed_records={x['url']:x for x in stored};generic=LABELS[locale][0]
                    actual_badges={}
                    for case in cases:
                        item=history.locator('article').filter(has=page.locator(f'a[href="{source(case)}"]'));await expect(item).to_have_count(1)
                        actual_badges[case]=await item.locator('div.inline-flex.rounded.border').first.inner_text()
                    intended_badges={case:dict(generic=generic,unknown=LABELS[locale][1],youtube=LABELS[locale][3])[CASES[case][0]] for case in cases}
                    legacy_source=await article.locator('[data-recent-parse-source]').inner_text()
                    checks={'allActualStatusChecks':all(all(r['checks'].values()) for r in results),'legacyHistoryNeutral':old_label==generic,
                            'parsedHistoryProviderOnly':actual_badges==intended_badges and parsed_records.get(SEED['url'])==SEED and all(set(parsed_records[source(c)])=={'url','title','timestamp','platform'} and parsed_records[source(c)]['platform']==CASES[c][0] for c in cases),
                            'legacySourceStillRedacted':legacy_source==SEED['url'].split('?')[0],
                            'oneParsePerExplicitAction':calls==[source(c) for c in cases],'noPageErrors':not errors}
                    rows.append(dict(locale=locale,width=width,theme=theme,result='PASS' if all(checks.values()) else 'FAIL',checks=checks,cases=results,history={'legacyLabel':old_label,'legacySourceLabel':legacy_source,'badges':actual_badges,'records':stored},parseCalls=calls,blockedRequests=blocked,errors=errors,screens=shots))
                    print(locale,[r['case'] for r in results if not all(r['checks'].values())],[k for k,v in checks.items() if not v],flush=True)
                except Exception:
                    await page.screenshot(path=str(args.evidence/f'{locale}-harness-error.png'));raise
                finally:await ctx.close()
        finally:await browser.close()
    (args.evidence/'report.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    if any(r['result']!='PASS' for r in rows):raise SystemExit(1)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--evidence',required=True,type=Path);p.add_argument('--locales',default=','.join(PROFILES));p.add_argument('--cases',default=','.join(CASES));a=p.parse_args();u=urlsplit(a.origin)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost') or u.path not in ('','/') or u.username or u.password or u.query or u.fragment:p.error('loopback only')
    if any(c not in CASES for c in a.cases.split(',')):p.error('unknown case')
    a.origin=a.origin.rstrip('/');a.evidence.mkdir(parents=True,exist_ok=False);asyncio.run(run(a))
