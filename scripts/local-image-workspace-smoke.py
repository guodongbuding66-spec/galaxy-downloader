"""Exercise the actual image workspace with 8 generated opaque PNGs, no external content."""
import argparse
import asyncio
import hashlib
import io
import json
from pathlib import Path
import zipfile
from urllib.parse import urlsplit
from importlib import import_module

_png = import_module("local-image-layout-smoke")
from playwright.async_api import async_playwright, expect

CASES = [('en',1366,'light'),('en',320,'dark'),('zh',1366,'dark'),('zh',320,'light'),
         ('zh-tw',1366,'light'),('zh-tw',390,'dark'),('ja',1366,'dark'),('ja',320,'light'),
         ('es',1366,'light'),('es',320,'dark'),('ru',1366,'dark'),('ru',320,'light')]

PICKER={'en':'Choose images','zh':'选择图片','zh-tw':'選擇圖片','ja':'画像を選択','es':'Elegir imágenes','ru':'Выбрать изображения'}

def sha(b): return hashlib.sha256(b).hexdigest()
def raw_png(i):
    return _png.png([[((i*29+x*7)%256,(y*33+i)%256,(x+y+i)*8,255) for x in range(8)] for y in range(6)])
def pixels(b):
    rows=_png.read_png(b)
    assert len(rows)==6 and all(len(row)==8 for row in rows)
    return bytes(v for row in rows for pixel in row for v in pixel)

def profile_id(case):return '-'.join(map(str,case))

async def run(a):
    a.evidence.mkdir(exist_ok=False,parents=True)
    cases=CASES if not a.profile else [case for case in CASES if profile_id(case)==a.profile]
    if not cases: raise ValueError('Unknown profile')
    files=[]
    for i in range(8):
        name=f'{i+1:02d}-owned.png'
        files.append({'name':name,'mimeType':'image/png','buffer':raw_png(i)})
    want={f['name']:pixels(f['buffer']) for f in files}
    out=[]
    async with async_playwright() as pw:
        opts={'executable_path':a.chromium} if a.chromium else {}
        browser=await pw.chromium.launch(**opts,args=['--disable-dev-shm-usage','--no-sandbox','--disable-background-networking'])
        try:
            for locale,width,theme in cases:
                prefix=profile_id((locale,width,theme)); path=a.evidence/prefix;path.mkdir()
                ctx=await browser.new_context(viewport={'width':width,'height':844},color_scheme=theme,accept_downloads=True,service_workers='block')
                await ctx.add_init_script("localStorage.setItem('theme',"+json.dumps(theme)+")")
                blocked=[]; shell_services=[];errors=[];checks={};shots=[]
                async def owned(r):
                    if r.request.url.startswith(a.origin+'/') and r.request.method=='GET' and '/api/' not in r.request.url:
                        return await r.continue_()
                    if r.request.url.startswith(('blob:','data:')):return await r.continue_()
                    u=urlsplit(r.request.url)
                    if r.request.method=='GET' and (u.hostname,u.path) in {('pagead2.googlesyndication.com','/pagead/js/adsbygoogle.js'),('www.googletagmanager.com','/gtag/js')}:
                        shell_services.append([u.hostname,u.path]);return await r.abort()
                    blocked.append([r.request.method,r.request.url]); await r.abort()
                await ctx.route('**/*',owned)
                page=await ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
                async def snap(name):
                    dest=path/(name+'.png');await page.screenshot(path=str(dest));shots.append([dest.name,sha(dest.read_bytes())])
                def check(k,x): checks[k]=bool(x);assert x,(prefix,k)
                async def dims(locator):
                    return await locator.evaluate('e=>{const a=e.getBoundingClientRect();return {w:a.width,h:a.height,x:a.x+scrollX,y:a.y+scrollY}}')
                async def pointer(locator):
                    await locator.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
                    return await locator.evaluate("""e=>{const r=e.getBoundingClientRect();return [ [.5,.5],[.15,.2],[.85,.2],[.15,.8],[.85,.8] ].every(([x,y])=>e.contains(document.elementFromPoint(r.x+x*r.width,r.y+y*r.height)))}""")
                async def save(locator,name):
                    async with page.expect_download() as waiting: await locator.click()
                    item=await waiting.value;await item.save_as(path/name)
                    assert await item.failure() is None and item.suggested_filename==name
                    return (path/name).read_bytes()
                try:
                    await page.goto(f'{a.origin}/{locale}/image-converter',wait_until='domcontentloaded')
                    main=page.locator('main[data-image-workspace]')
                    inp=main.locator('input[type=file]');state=main.locator('[data-image-settings-pane]')
                    src=main.locator('[data-image-source-pane]');start=main.locator('[data-image-start]')
                    await expect(inp).to_be_enabled(timeout=30000)
                    await page.evaluate('document.fonts.ready')
                    s0=await dims(state);q0=await dims(src)
                    check('responsive_columns',s0['x']>=q0['x']+q0['w'] and abs(s0['y']-q0['y'])<2 if width>=1024 else s0['y']>=q0['y']+q0['h']-1)
                    check('usable_width',(await dims(main))['w']>=(1100 if width>=1024 else width-2))
                    check('initial_action_disabled',await start.is_disabled())
                    label=main.locator('[data-image-picker-label]')
                    check('local_picker_label',await label.locator('[data-image-picker-text]').inner_text()==PICKER[locale] and await inp.get_attribute('type')=='file' and await inp.evaluate("e=>getComputedStyle(e).opacity==='0'&&e.labels?.[0]?.textContent.trim()!==''"))
                    await inp.focus()
                    check('native_keyboard_picker_focus',await inp.evaluate("e=>document.activeElement===e&&e.parentElement.matches(':focus-within')"))

                    specs=main.locator('[data-image-specs]');await specs.locator('summary').press('Enter')
                    check('technical_details_reachable',await specs.locator('[data-image-tiff-scope]').is_visible())
                    await specs.locator('summary').press('Enter')
                    await page.evaluate('scrollTo(0,0)');await snap('01-empty')
                    # Drive the real file picker so hydration/labels/disabled state are exercised.
                    async with page.expect_file_chooser() as waiting:
                        if locale=='en' and width>=1024:await inp.press('Enter')
                        else:await inp.click()
                    await (await waiting.value).set_files(files)
                    rows=main.locator('[data-image-queue-row]');await expect(rows).to_have_count(8)
                    await expect(start).to_be_enabled()
                    s1=await dims(state)
                    check('queue_does_not_bury_desktop_settings',abs(s0['y']-s1['y'])<2 if width>=1024 else s1['y']>s0['y'])
                    await page.evaluate('scrollTo(0,0)');await snap('02-eight')
                    names=main.locator('[data-image-queue-name]');ordered=[f['name'] for f in files]
                    down=rows.nth(0).locator('[data-action=down]');await down.press('Enter')
                    ordered[0],ordered[1]=ordered[1],ordered[0]
                    check('keyboard_row_reorder',await names.all_text_contents()==ordered)
                    check('focus_stays_with_moved_file',await rows.nth(1).locator('[data-action=down]').evaluate('e=>document.activeElement===e'))
                    if width<1024:
                        jump=main.locator('[data-image-settings-jump]');await jump.press('Enter')
                        check('mobile_settings_shortcut',await main.locator('#image-settings-heading').evaluate("e=>document.activeElement===e&&e.getBoundingClientRect().top>=0&&e.getBoundingClientRect().top<innerHeight/2"))
                    else: check('no_mobile_shortcut_on_desktop',not await main.locator('[data-image-settings-jump]').is_visible())
                    for loc,ctl in [(start,'start'),(inp,'picker'),(state.locator('select').first,'format'),(rows.first.locator('[data-action=remove]'),'remove')]:
                        d=await dims(loc);check(ctl+'_44px',d['w']>=44 and d['h']>=44);check(ctl+'_five_hits',await pointer(loc))
                    await start.evaluate("e=>e.scrollIntoView({block:'center'})")
                    rect=await start.bounding_box();before=await dims(start)
                    await page.mouse.move(rect['x']+rect['width']/2,rect['y']+rect['height']/2)
                    await page.mouse.down();await snap('03-pressed')
                    # Release outside, without submitting an unintended conversion.
                    await page.mouse.move(1,1);await page.mouse.up();after=await dims(start)
                    check('press_no_reflow',all(abs(before[k]-after[k])<1 for k in before))
                    check('short_normal_motion',0<float(await start.evaluate("e=>parseFloat(getComputedStyle(e).transitionDuration)"))<=.14)
                    await page.emulate_media(reduced_motion='reduce')
                    check('reduced_motion',float(await start.evaluate("e=>parseFloat(getComputedStyle(e).transitionDuration)"))<.001)
                    # Hold delivery of the first real encoder result; Stop must prevent save links.
                    await page.evaluate("""()=>{const old=HTMLCanvasElement.prototype.toBlob;
                      window.__r88Restore=()=>{HTMLCanvasElement.prototype.toBlob=old};
                      HTMLCanvasElement.prototype.toBlob=function(cb,...args){return old.call(this,b=>{window.__r88Release=()=>cb(b)},...args)}}""")
                    await start.click();await page.wait_for_function("typeof window.__r88Release==='function'")
                    stop=main.locator('[data-image-stop]');await expect(stop).to_be_enabled();await snap('04-working')
                    await stop.click();await page.evaluate('()=>{window.__r88Restore();window.__r88Release()}')
                    await expect(start).to_be_enabled()
                    check('cancel_no_save',await main.locator('a[download]').count()==0)
                    await start.press('Enter'); links=main.locator('a[download$=".png"]');ziplink=main.locator('a[download="galaxy-images.zip"]')
                    await expect(ziplink).to_be_visible(timeout=45000)
                    check('eight_outputs_in_queue_order',await links.evaluate_all('es=>es.map(e=>e.download)')==ordered)
                    first=links.first;d=await dims(first);check('save_44px',d['w']>=44 and d['h']>=44)
                    check('save_five_hits',await pointer(first))
                    blob=await save(first,ordered[0]);check('saved_pixels',pixels(blob)==want[ordered[0]])
                    await expect(ziplink).to_have_attribute('aria-disabled','false')
                    z=await save(ziplink,'galaxy-images.zip')
                    with zipfile.ZipFile(io.BytesIO(z)) as archive:
                        check('zip_members',archive.namelist()==ordered and archive.testzip() is None)
                        check('zip_all_pixels',all(pixels(archive.read(n))==want[n] for n in ordered))
                        check('zip_member_matches_single',archive.read(ordered[0])==blob)
                    await snap('05-saved')
                    old=await first.get_attribute('href')
                    await state.locator('select').first.select_option('image/jpeg')
                    check('changed_settings_invalidates_results',await links.count()==0 and await ziplink.count()==0)
                    check('old_URL_revoked',await page.evaluate("async url=>{try{await fetch(url);return false}catch{return true}}",old))
                    check('no_page_overflow',await page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'))
                    check('no_external_or_api_requests',not blocked);check('no_runtime_errors',not errors)
                    out.append(dict(profile=prefix,checks=checks,screens=shots,queue=ordered,sha256={ordered[0]:sha(blob),'galaxy-images.zip':sha(z)},settingsBefore=s0,settingsAfter=s1))
                    print(prefix,len(checks),'passed',flush=True)
                finally:
                    (path/'receipt.json').write_text(json.dumps(dict(checks=checks,screens=shots,errors=errors,blocked=blocked,shellServicesBlocked=shell_services),ensure_ascii=False,indent=2));await ctx.close()
        finally: await browser.close()
    (a.evidence/'report.json').write_text(json.dumps(out,ensure_ascii=False,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--origin',required=True)
    p.add_argument('--evidence',type=Path,required=True);p.add_argument('--chromium');p.add_argument('--profile')
    asyncio.run(run(p.parse_args()))
