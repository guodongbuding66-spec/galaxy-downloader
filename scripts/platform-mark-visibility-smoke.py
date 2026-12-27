"""Check every real logo in both themes through ordinary scroll and actual screenshots."""
import argparse,asyncio,hashlib,json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.async_api import async_playwright
from platform_mark_visibility import visible_marks,painted_pixels

async def run(a):
    a.evidence.mkdir(parents=True,exist_ok=False); records=[]
    async with async_playwright() as w:
        opts={'executable_path':a.chromium} if a.chromium else {}
        b=await w.chromium.launch(**opts,args=['--disable-dev-shm-usage','--no-sandbox'])
        try:
            for theme in ('light','dark'):
                c=await b.new_context(viewport={'width':1366,'height':844},service_workers='block',color_scheme=theme)
                await c.add_init_script("localStorage.setItem('theme',"+json.dumps(theme)+")")
                blocked=[];shell_services=[]
                async def safe(r):
                    if r.request.url.startswith(a.origin+'/') and r.request.method=='GET' and '/api/' not in r.request.url and r.request.resource_type!='media':return await r.continue_()
                    u=urlsplit(r.request.url)
                    if r.request.method=='GET' and (u.hostname,u.path) in {('pagead2.googlesyndication.com','/pagead/js/adsbygoogle.js'),('www.googletagmanager.com','/gtag/js')}:
                        shell_services.append([u.hostname,u.path]);return await r.abort()
                    # The page shell probes first-party counters and optional local engine health.
                    # Abort those passive GETs; never admit native jobs, parsing, or media requests.
                    if r.request.method=='GET' and (r.request.url==a.origin+'/api/site-stats' or r.request.url in ('http://localhost:17836/status','http://127.0.0.1:17836/status')):
                        shell_services.append([u.hostname,u.path]);return await r.abort()
                    blocked.append(r.request.url);await r.abort()
                await c.route('**/*',safe);p=await c.new_page()
                try:
                    await p.goto(a.origin+'/zh',wait_until='domcontentloaded')
                    summary=p.locator('[data-downloader-helper] > summary')
                    await p.wait_for_function("""()=>{const h=document.querySelector('[data-downloader-helper]'),o=document.querySelector('[data-platform-directory-open]');return h?.getAttribute('aria-busy')==='false'&&o&&!o.disabled}""",timeout=45000)
                    await summary.click();opener=p.locator('[data-platform-directory-open]');await opener.click()
                    grid=p.locator('[data-platform-directory-workspace] [data-platform-support-grid]')
                    await grid.wait_for();cards=grid.locator('[data-platform-support-item]')
                    assert await cards.count()==33
                    visited={}; shots=[]
                    for i in [0,16,32]:
                        await cards.nth(i).evaluate("e=>e.scrollIntoView({behavior:'instant',block:'center'})")
                        entries=await visible_marks(p);assert entries
                        name=f'{theme}-{i}.png';raw=await p.screenshot(path=str(a.evidence/name))
                        for rec in await painted_pixels(p,raw,entries):visited[rec['key']]=rec
                        shots.append({'name':name,'sha256':hashlib.sha256(raw).hexdigest()})
                    assert len(visited)==32,(theme,sorted(visited))
                    assert not blocked,blocked
                    records.append({'theme':theme,'marks':visited,'screens':shots,'shellServicesBlocked':shell_services});print(theme,len(visited),'actual painted marks',flush=True)
                finally:await c.close()
        finally:await b.close()
    (a.evidence/'report.json').write_text(json.dumps(records,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--origin',required=True);p.add_argument('--evidence',required=True,type=Path);p.add_argument('--chromium');asyncio.run(run(p.parse_args()))
