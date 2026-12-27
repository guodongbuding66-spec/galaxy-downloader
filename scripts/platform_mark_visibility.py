"""Verify the actual *painted* product mark on-screen; do not force offscreen/lazy images eager."""
import base64

GEOMETRY="""() => [...document.querySelectorAll('[data-platform-support-item]')].flatMap(card=>{
 const slot=card.querySelector('[data-platform-support-icon]'),r=slot.getBoundingClientRect();
 if(r.width<1||r.left<0||r.top<0||r.right>innerWidth||r.bottom>innerHeight)return [];
 if(!slot.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)))return [];
 const img=[...slot.querySelectorAll('img')].find(x=>x.getBoundingClientRect().width>0),b=img?.getBoundingClientRect();
 return [{key:card.dataset.platformSupportItem, frame:[r.x,r.y,r.width,r.height],
   image:b?[b.x,b.y,b.width,b.height]:null, width:img?.naturalWidth, height:img?.naturalHeight,
   complete:!img||img.complete, name:img?.currentSrc?.split('/').pop()||slot.textContent.trim()}]
})"""

async def painted_pixels(page,bitmap,entries):
    # Decode the *original Playwright screenshot*, not the DOM images under test.
    # The browser CI profile only installs Playwright. Avoid adding a desktop
    # imaging dependency simply to decode a screenshot.
    return await page.evaluate("""async ({encoded,entries})=>{
      const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));
      const img=await createImageBitmap(new Blob([bytes],{type:'image/png'}));
      try{
        const cv=new OffscreenCanvas(img.width,img.height);
        const ctx=cv.getContext('2d',{willReadFrequently:true});ctx.drawImage(img,0,0);
        const lum=c=>[.2126,.7152,.0722].reduce((v,k,i)=>{
          const t=c[i]/255;return v+k*(t<=.04045?t/12.92:((t+.055)/1.055)**2.4)},0);
        return entries.flatMap(e=>{
          if(!e.image){if(e.key!=='generic'||e.name!=='WEB')throw Error('Invalid text mark: '+e.key);return []}
          if(!e.complete||!(e.width>0&&e.height>0))throw Error('Undecoded mark: '+e.key);
          const [x,y,w,h]=e.frame,[ix,iy,iw,ih]=e.image;
          const bg=lum(ctx.getImageData(Math.floor(x+1),Math.floor(y+h/2),1,1).data);
          const px=ctx.getImageData(Math.ceil(ix),Math.ceil(iy),Math.floor(ix+iw)-Math.ceil(ix),Math.floor(iy+ih)-Math.ceil(iy)).data;
          let ink=0,peak=1;
          for(let i=0;i<px.length;i+=4){const v=lum(px.subarray(i,i+3)),r=(Math.max(v,bg)+.05)/(Math.min(v,bg)+.05);peak=Math.max(peak,r);if(r>=2.7)ink++}
          if(ink<12||peak<2.85)throw Error('Blank or faint mark '+e.key+': '+ink+' pixels, peak '+peak);
          return [{key:e.key,asset:e.name,ink,peak:+peak.toFixed(3)}]
        });
      } finally {img.close()}
    }""",{'encoded':base64.b64encode(bitmap).decode('ascii'),'entries':entries})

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
