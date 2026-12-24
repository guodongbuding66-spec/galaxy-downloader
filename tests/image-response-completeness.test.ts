import {afterEach, expect, it, vi} from 'vitest'
import {fetchImageBlobCandidates} from '@/components/downloader/result-card-utils'

const PNG=Uint8Array.from(Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGM0jKlgYGBgYmBgOKfcDwAPXgKJsfKCcAAAAABJRU5ErkJggg==','base64'))
const source='https://fixture.invalid/synthetic.png'
afterEach(()=>vi.unstubAllGlobals())
it('rejects an unsolicited 206 and may use a truly complete later candidate',async()=>{
 const fetchMock=vi.fn().mockResolvedValueOnce(new Response(PNG.subarray(0,12),{status:206,headers:{'content-type':'image/png','content-range':`bytes 0-11/${PNG.length}`}}))
   .mockResolvedValueOnce(new Response(PNG,{status:200,headers:{'content-type':'image/png','content-length':String(PNG.length)}}))
 vi.stubGlobal('fetch',fetchMock)
 const result=await fetchImageBlobCandidates(['/api/proxy-image?mode=download&url='+encodeURIComponent(source),source])
 expect(fetchMock).toHaveBeenCalledTimes(2)
 expect(new Uint8Array(await result.blob.arrayBuffer())).toEqual(PNG)
})
it.each([206,200])('never saves a final incomplete HTTP %s response with Content-Range',async(status)=>{
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(PNG.subarray(0,12),{status,headers:{'content-type':'image/png','content-range':`bytes 0-11/${PNG.length}`}})))
 await expect(fetchImageBlobCandidates([source])).rejects.toThrow()
})
it('never saves a body shorter than a known identity length',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(PNG.subarray(0,12),{status:200,headers:{'content-type':'image/png','content-length':String(PNG.length),'content-encoding':'identity'}})))
 await expect(fetchImageBlobCandidates([source])).rejects.toThrow()
})
it('never saves an empty successful image body',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(null,{status:200,headers:{'content-type':'image/png'}})))
 await expect(fetchImageBlobCandidates([source])).rejects.toThrow()
})
