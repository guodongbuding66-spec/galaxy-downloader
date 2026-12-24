"""Atomic keyboard/file chooser admission and genuine interruptible ZIP (synthetic static local images only)."""
import argparse, asyncio, hashlib, json, struct, zipfile, zlib
from urllib.parse import urlsplit
from playwright.async_api import async_playwright, expect

LANG={
 'en':('Add selected files instead of replacing the list','Release to add local files','Convert images','Stop','Packing ZIP','Retry ZIP without converting again'),
 'zh':('保留列表，追加所选文件','松开即可追加本地文件','转换图片','停止','正在打包 ZIP','重新打包 ZIP，不重复转换'),
 'zh-tw':('保留清單，新增所選檔案','放開即可新增本機檔案','轉換圖片','停止','正在建立 ZIP','重新建立 ZIP，不重複轉換'),
 'ja':('一覧を置き換えずに選択したファイルを追加','ここにドロップしてローカルファイルを追加','変換する','停止','ZIP を作成中','再変換せずに ZIP 作成を再試行'),
 'es':('Añadir los archivos seleccionados sin sustituir la lista','Suelta para añadir archivos locales','Convertir imágenes','Detener','Creando el ZIP','Reintentar el ZIP sin volver a convertir'),
 'ru':('Добавлять выбранные файлы, не заменяя список','Отпустите, чтобы добавить локальные файлы','Преобразовать','Остановить','Создание ZIP','Повторить упаковку ZIP без повторного преобразования'),
}
def png(w=1,h=1,rgb=(20,51,86)):
 def block(k,b):return struct.pack('>I',len(b))+k+b+struct.pack('>I',zlib.crc32(k+b))
 return b'\x89PNG\r\n\x1a\n'+block(b'IHDR',struct.pack('>2I5B',w,h,8,2,0,0,0))+block(b'IDAT',zlib.compress((b'\0'+bytes(rgb)*w)*h))+block(b'IEND',b'')
def image(name,data):return {'name':name,'mimeType':'image/png','buffer':data}
def verify_bmp(buf,side,rgb):
 assert buf[:2]==b'BM' and struct.unpack_from('<I',buf,2)[0]==len(buf)
 assert struct.unpack_from('<ii',buf,18)==(side,side) and struct.unpack_from('<H',buf,28)[0]==24
 offset=struct.unpack_from('<I',buf,10)[0];stride=((3*side+3)//4)*4
 assert len(buf)==offset+stride*side
 row=bytes(rgb[::-1])*side+b'\0'*(stride-side*3)
 assert buf[offset:]==row*side
async def run(origin,chromium):
 async with async_playwright() as pw:
  browser=await pw.chromium.launch(executable_path=chromium,args=['--disable-dev-shm-usage','--disable-background-networking','--disable-component-update','--disable-sync','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'])
  try:
   for locale,(append_label,drop_label,start_label,stop_label,pack_label,retry_label) in LANG.items():
    width=1280 if locale=='en' else 320
    ctx=await browser.new_context(viewport={'width':width,'height':812},service_workers='block',accept_downloads=True,reduced_motion='reduce')
    unexpected=[];blocked_runtime_scripts=[];errors=[];downloads=[]
    async def route(r):
     # Production (unlike the isolated converter component) bootstraps these
     # existing optional scripts. Block both exact public script URLs without
     # treating their blocked GET attempts as converter uploads or fetches.
     # Every other unexpected destination/method still fails acceptance.
     optional_runtime_scripts={
      'https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-1581472267398547',
      'https://www.googletagmanager.com/gtag/js?id=G-0BEHLKM3W5',
     }
     if r.request.method=='GET' and r.request.resource_type=='script' and r.request.url in optional_runtime_scripts:
      blocked_runtime_scripts.append(r.request.url);await r.abort();return
     if r.request.url.startswith(('blob:','data:')) and r.request.method=='GET':
      await r.continue_();return
     if not r.request.url.startswith(origin+'/') or r.request.method!='GET' or '/api/' in r.request.url or r.request.resource_type=='media':
      unexpected.append(r.request.method+' '+r.request.url);await r.abort()
     else:await r.continue_()
    await ctx.route('**/*',route)
    # Observe decodes without changing their result; re-packing completed
    # entries must not reopen source images. No encoder/ZIP clock is mocked.
    await ctx.add_init_script("""(()=>{const decode=HTMLImageElement.prototype.decode;window.__imageDecodeCount=0;HTMLImageElement.prototype.decode=function(){window.__imageDecodeCount++;return decode.call(this)}})()""")
    page=await ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)));page.on('download',lambda d:downloads.append(d))
    try:
     await page.goto(origin+'/'+locale+'/image-converter',wait_until='domcontentloaded')
     inp=page.locator('input[type=file]');await expect(inp).to_be_enabled(timeout=30000)
     add=page.get_by_role('checkbox',name=append_label,exact=True)
     await expect(add).not_to_be_checked()
     zone=page.locator('[data-image-file-drop]');names=page.locator('[data-image-queue-name]')
     await inp.set_input_files([image('one.png',png())])
     await add.focus();await add.press('Space');await expect(add).to_be_checked()
     await inp.set_input_files([image('two.png',png())]);await expect(names).to_have_text(['one.png','two.png'])
     # Drag feedback responds to native DataTransfer state without reading links.
     await zone.evaluate("""e=>{const d=new DataTransfer();d.items.add(new File(['fixture'],'local.png',{type:'image/png'}));e.dispatchEvent(new DragEvent('dragover',{dataTransfer:d,bubbles:true,cancelable:true}));}""")
     await expect(zone).to_have_attribute('data-active','true');await expect(page.locator('#image-file-drop-hint')).to_have_text(drop_label)
     await zone.dispatch_event('dragleave');await expect(zone).not_to_have_attribute('data-active','true')
     prevented=await page.evaluate("""()=>{const d=new DataTransfer();d.items.add(new File(['outside'],'outside.png',{type:'image/png'}));return ['dragover','drop'].every(type=>{const e=new DragEvent(type,{dataTransfer:d,bubbles:true,cancelable:true});document.body.dispatchEvent(e);return e.defaultPrevented})}""")
     assert prevented;await expect(names).to_have_text(['one.png','two.png'])
     # Moving to an extreme advances focus to a valid action on the same row;
     # removing the focused row transfers to its neighbor, or back to the picker.
     rows=page.locator('[data-image-queue-row]');up=rows.nth(1).locator('[data-action=up]')
     await up.focus();await up.press('Enter');await expect(names).to_have_text(['two.png','one.png'])
     await expect(rows.nth(0).locator('[data-action=down]')).to_be_focused()
     rm=rows.nth(0).locator('[data-action=remove]');await rm.focus();await rm.press('Enter')
     await expect(rows.nth(0).locator('[data-action=remove]')).to_be_focused();await page.keyboard.press('Enter')
     await expect(inp).to_be_focused();await expect(names).to_have_count(0)
     await add.uncheck()
     sizes=[(20,51,86),(100,35,163)];side=2048 if locale in ('en','zh') else 2
     fixtures=[image('same.png',png(side,side,color)) for color in sizes]
     await inp.set_input_files(fixtures);await expect(names).to_have_text(['same.png','same.png'])
     await page.get_by_role('combobox').select_option('image/bmp')
     start=page.get_by_role('button',name=start_label,exact=True)
     if locale in ('en','zh'):
      # Click Stop only once the serializer has emitted real progress, not while encoding.
      await page.evaluate("""({stop,pack})=>{window.__seenPack=null;const ob=new MutationObserver(()=>{const p=document.querySelector('[data-image-zip-progress]');if(p&&p.getAttribute('aria-label')===pack&&p.value>0&&p.value<100){const b=[...document.querySelectorAll('button')].find(x=>x.textContent===stop);if(b&&!b.disabled){window.__seenPack={value:p.value,t:performance.now()};ob.disconnect();const end=new MutationObserver(()=>{if(document.querySelector('[data-image-zip-retry]')){window.__seenPack.delay=performance.now()-window.__seenPack.t;end.disconnect()}});end.observe(document.querySelector('main'),{childList:true,subtree:true});b.click()}}});ob.observe(document.querySelector('main'),{childList:true,subtree:true,attributes:true,characterData:true})}""",{'stop':stop_label,'pack':pack_label})
     await start.click()
     per=page.locator('a[download$=".bmp"]');zip_link=page.locator('a[download="galaxy-images.zip"]')
     await expect(per).to_have_count(2,timeout=90000)
     if locale in ('en','zh'):
      retry=page.get_by_role('button',name=retry_label,exact=True);await expect(retry).to_be_visible(timeout=90000)
      # The two source output URLs survive Stop, rejected pick, and ZIP-only retry.
      urls=await per.evaluate_all('a=>a.map(x=>x.href)');await expect(zip_link).to_have_count(0);assert not downloads
      seen=await page.evaluate("window.__seenPack");decodes=await page.evaluate("window.__imageDecodeCount");assert decodes>=2
      await inp.set_input_files([image('overflow'+str(i)+'.png',png()) for i in range(9)])
      await expect(page.get_by_role('alert')).to_be_visible();await expect(names).to_have_text(['same.png','same.png']);await expect(retry).to_be_visible()
      assert urls==await per.evaluate_all('a=>a.map(x=>x.href)')
      await retry.focus();await retry.press('Enter')
      await expect(zip_link).to_be_visible(timeout=90000);assert urls==await per.evaluate_all('a=>a.map(x=>x.href)')
      assert await page.evaluate('window.__imageDecodeCount')==decodes
      print(json.dumps({'locale':locale,'stopAtPercent':seen['value'],'stopUICommitMs':round(seen['delay']),'unchangedImageURLs':True,'additionalImageDecodesOnRetry':0}),flush=True)
     else:await expect(zip_link).to_be_visible(timeout=30000)
     before=await zip_link.get_attribute('href')
     # Oversized replace and oversized append and empty chooser must be transactional.
     for mode,num in [(False,9),(True,7)]:
      await add.set_checked(mode);await inp.set_input_files([image('new'+str(i)+'.png',png()) for i in range(num)])
      await expect(page.get_by_role('alert')).to_be_visible();await expect(names).to_have_text(['same.png','same.png'])
      await expect(zip_link).to_have_attribute('href',before)
     await inp.set_input_files([]);await expect(zip_link).to_have_attribute('href',before)
     async with page.expect_download() as event:await zip_link.click()
     dl=await event.value;assert dl.suggested_filename=='galaxy-images.zip'
     with zipfile.ZipFile(await dl.path()) as z:
      assert z.testzip() is None and z.namelist()==['same.bmp','same (2).bmp']
      digests=[]
      for i,name in enumerate(z.namelist()):
       body=z.read(name);verify_bmp(body,side,sizes[i]);digests.append(hashlib.sha256(body).hexdigest())
     await expect(names).to_have_text(['same.png','same.png'])
     await inp.set_input_files([image('three.png',png())]);await expect(names).to_have_text(['same.png','same.png','three.png'])
     await expect(page.locator('a[download]')).to_have_count(0)
     scroll=await page.evaluate('({scroll:document.documentElement.scrollWidth,viewport:innerWidth})')
     assert len(downloads)==1 and not errors and not unexpected and scroll['scroll']<=scroll['viewport'],(len(downloads),errors,unexpected,blocked_runtime_scripts,scroll)
     print(json.dumps({'locale':locale,'width':width,'appendReplaceCancelFocus':True,'crc':True,'sha256':digests,'actualDownloads':len(downloads),'blockedRuntimeScripts':blocked_runtime_scripts,'unexpectedRequests':unexpected}),flush=True)
    finally:await ctx.close()
  finally:await browser.close()
if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--origin',required=True);parser.add_argument('--chromium');a=parser.parse_args()
 u=urlsplit(a.origin)
 if u.scheme not in ('http','https') or u.hostname not in ('localhost','127.0.0.1','::1') or u.username or u.password or u.path not in ('','/') or u.query or u.fragment:parser.error('Loopback origin required')
 asyncio.run(run(a.origin.rstrip('/'),a.chromium))
