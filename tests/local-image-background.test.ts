import {describe,expect,it,vi} from 'vitest'
import {FORMATS,convertLocalImage,imageBackground,parseImageBackground} from '../src/lib/local-image-converter'
import {IMAGE_BACKGROUND_COPY} from '../src/lib/image-background-copy'

describe('explicit image matte',()=>{
    it('preserves default transparent vs white behavior in all output formats',()=>{
        for(const f of ['image/png','image/webp'] as const)expect(imageBackground(f)).toBeNull()
        for(const f of ['image/jpeg','image/bmp'] as const)expect(imageBackground(f)).toBe('#ffffff')
        for(const f of FORMATS)expect(imageBackground(f,'#AB00cD')).toBe('#ab00cd')
    })
    it('requires an opaque RGB value and does not accept CSS expressions or alpha',async()=>{
        const read=vi.fn();const file={size:1,arrayBuffer:read} as unknown as File
        for(const value of ['','#123','red','transparent','#12345678','rgb(0,0,0)','url(https://example.invalid)','#12345g','#01234\n5',null,8]){
            if(typeof value==='string')expect(parseImageBackground(value)).toBeUndefined()
            await expect(convertLocalImage(file,'image/png',new AbortController().signal,{quality:92,maximumSide:null,background:value as string})).rejects.toThrow('settings')
        }
        expect(read).not.toHaveBeenCalled()
    })
    it('provides labels for every locale',()=>{
        expect(Object.keys(IMAGE_BACKGROUND_COPY)).toHaveLength(6)
        expect(new Set(Object.values(IMAGE_BACKGROUND_COPY).map(copy=>copy.title)).size).toBe(6)
        for(const copy of Object.values(IMAGE_BACKGROUND_COPY))expect(Object.values(copy).every(v=>v.trim().length>0)).toBe(true)
    })
})
