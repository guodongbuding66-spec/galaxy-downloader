"""Verify the actual *painted* product mark on-screen; do not force offscreen/lazy images eager."""
import io
from math import ceil, floor
from PIL import Image

GEOMETRY="""() => [...document.querySelectorAll('[data-platform-support-item]')].flatMap(card=>{
 const slot=card.querySelector('[data-platform-support-icon]'),r=slot.getBoundingClientRect();
 if(r.width<1||r.left<0||r.top<0||r.right>innerWidth||r.bottom>innerHeight)return [];
 if(!slot.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)))return [];
 const img=[...slot.querySelectorAll('img')].find(x=>x.getBoundingClientRect().width>0),b=img?.getBoundingClientRect();
 return [{key:card.dataset.platformSupportItem, frame:[r.x,r.y,r.width,r.height],
   image:b?[b.x,b.y,b.width,b.height]:null, width:img?.naturalWidth, height:img?.naturalHeight,
   complete:!img||img.complete, name:img?.currentSrc?.split('/').pop()||slot.textContent.trim()}]
})"""

def rgb_lum(c):
    parts=[v/255 for v in c[:3]]
    return sum(k*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)
               for v,k in zip(parts,(.2126,.7152,.0722)))

def contrast(a,b):
    low,high=sorted((rgb_lum(a),rgb_lum(b)));return (high+.05)/(low+.05)

def painted_pixels(bitmap,entries):
    img=Image.open(io.BytesIO(bitmap)).convert('RGB')
    records=[]
    for e in entries:
        if not e['image']:
            assert e['key']=='generic' and e['name']=='WEB',e
            continue
        assert e['complete'] and e['width']>0 and e['height']>0,e
        x,y,w,h=e['frame'];ix,iy,iw,ih=e['image']
        # 24px slot; 20px mark. Sample the known two-pixel side gutter rather
        # than inferring a color from page styles. This includes real compositing.
        bg=img.getpixel((floor(x+1),floor(y+h/2)))
        region=img.crop((ceil(ix),ceil(iy),floor(ix+iw),floor(iy+ih)))
        ratios=[contrast(p,bg) for p in region.getdata()]
        ink=sum(v>=2.7 for v in ratios);peak=max(ratios,default=0)
        assert ink>=12 and peak>=2.85,(e['key'],e['name'],ink,peak,bg)
        records.append(dict(key=e['key'],asset=e['name'],ink=ink,peak=round(peak,3)))
    return records

async def visible_marks(page):
    entries=await page.evaluate(GEOMETRY)
    if not entries:return []
    keys=[e['key'] for e in entries if e['image']]
    if keys:
        await page.wait_for_function("""keys=>keys.every(k=>{
          const e=document.querySelector('[data-platform-support-item="'+k+'"]');
          const i=[...e.querySelectorAll('img')].find(x=>x.getBoundingClientRect().width>0);
          return i&&i.complete&&i.naturalWidth>0&&i.naturalHeight>0})""",arg=keys,timeout=15000)
        await page.evaluate("""async keys=>{await Promise.all(keys.map(k=>
         [...document.querySelector('[data-platform-support-item="'+k+'"]').querySelectorAll('img')].find(x=>x.getBoundingClientRect().width>0).decode()));
         await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))) }""",keys)
    return await page.evaluate(GEOMETRY)
