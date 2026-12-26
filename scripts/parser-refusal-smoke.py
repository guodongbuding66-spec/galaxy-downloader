"""Real browser submit against a local build. All parser responses are inert fixtures.
Usage: python scripts/parser-refusal-smoke.py http://127.0.0.1:8817 GREEN [/path/to/chromium]
"""
import asyncio,sys
from urllib.parse import urlsplit
from playwright.async_api import async_playwright
from qa_evidence import capture
origin=sys.argv[1].rstrip('/')
assert urlsplit(origin).hostname in ('localhost','127.0.0.1')
mode=sys.argv[2]
cases=[
 ('http-429-html',429,None,False),
 ('http-429-masked',429,{'success':False,'status':200,'code':'PARSE_FAILED'},False),
 ('http-403-html',403,None,False),
 ('http-401-json',401,{'success':False,'code':'UNKNOWN'},False),
 ('body-rate-limited',200,{'success':False,'code':' RATE_LIMITED '},False),
 ('wrapped-status',200,{'success':False,'code':'PARSE_FAILED','details':{'upstreamStatus':429}},False),
 ('wrapped-success',200,{'success':True,'data':{'title':'refusal','url':'https://fixture.invalid/item','platform':'generic','kind':'image','details':{'upstreamStatus':429}}},False),
 ('ordinary-unsupported',422,{'success':False,'code':'UNSUPPORTED_PLATFORM'},True)]
async def main():
 async with async_playwright() as pw:
  b=await pw.chromium.launch(executable_path=sys.argv[3] if len(sys.argv)>3 else None)
  failed=[]
  for name,status,payload,should_fallback in cases:
   ctx=await b.new_context(service_workers='block',viewport={'width':390,'height':844}); pg=await ctx.new_page(); calls=[]
   async def route(r):
    u=urlsplit(r.request.url)
    if r.request.url.startswith(origin+'/') and u.path=='/api/web-document':
     calls.append('document')
     if payload is None:return await r.fulfill(status=status,content_type='text/html',body='<html>refused</html>')
     return await r.fulfill(status=status,json=payload)
    if u.path in ('/api/local-parse','/api/parse') or (u.hostname in ('127.0.0.1','localhost') and u.path.endswith('/parse')):
     calls.append('next-parser')
     return await r.fulfill(status=403,json={'success':False,'code':'ACCESS_DENIED'},headers={'Access-Control-Allow-Origin':'*'})
    if not r.request.url.startswith(origin+'/') or r.request.resource_type=='media':return await r.abort()
    if u.path.startswith('/api/site-stats'):return await r.fulfill(json={'success':True,'data':{}})
    if u.path.startswith('/api/'):return await r.abort()
    return await r.continue_()
   await ctx.route('**/*',route)
   await pg.goto(origin+'/en',wait_until='domcontentloaded')
   await pg.locator('#url').fill('https://fixture.invalid/item')
   await pg.locator('form button[type=submit]').first.focus();await pg.keyboard.press('Enter')
   await pg.locator('[role="alert"], h2:has-text("refusal"),h3:has-text("refusal")').filter(visible=True).first.wait_for(timeout=12000)
   await pg.wait_for_timeout(200)
   fake=await pg.get_by_role('heading',name='refusal',exact=True).count()
   good=(('next-parser' in calls)==should_fallback and not fake and calls[:1]==['document'])
   print(name, 'PASS' if good else 'DEFECT',calls,'fakeResult=',fake,flush=True)
   if mode=='GREEN':
    await capture(pg,'parser-refusal',name,outcome=('PASS' if should_fallback else 'EXPECTED_REJECTION') if good else 'FAIL',checks={'parserCalls':calls,'fakeResult':fake,'expectedFallback':should_fallback})
   if not good:failed.append(name)
   await ctx.close()
  await b.close()
  if mode=='GREEN':assert not failed,failed
  else:assert failed, 'no RED reproduced'
asyncio.run(main())
