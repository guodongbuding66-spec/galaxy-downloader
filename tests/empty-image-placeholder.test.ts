import { afterEach, expect, it, vi } from 'vitest'
import { isEmptyImagePlaceholder, requestUnifiedParse } from '@/lib/unified-parse'
import type { UnifiedParseResult } from '@/lib/types'
const placeholder = {
    title:'无标题',platform:'xiaohongshu',kind:'image',noteType:'image',
    images:[],cover:null,downloadAudioUrl:null,downloadVideoUrl:null,
    originDownloadVideoUrl:null,url:'https://example.invalid/note',
} satisfies NonNullable<UnifiedParseResult['data']>
afterEach(()=>vi.unstubAllGlobals())

it('rejects only a wholly empty placeholder image note while preserving real text, image covers, galleries and mixed posts',()=>{
    expect(isEmptyImagePlaceholder(placeholder)).toBe(true)
    for (const fields of [
        {title:'A genuine short title'},
        {desc:'真实文字'},
        {textContent:'真实短文'},
        {markdownContent:'Text'},
        {cover:'https://cdn.example.invalid/photo.jpg'},
        {images:[{url:'https://cdn.example.invalid/photo.jpg'}]},
        {downloadVideoUrl:'https://cdn.example.invalid/movie.mp4'},
        {downloadAudioUrl:'https://cdn.example.invalid/voice.mp3'},
        {videos:[{id:'clip',title:'A clip',downloadVideoUrl:'https://cdn.example.invalid/movie.mp4'}]},
    ]) expect(isEmptyImagePlaceholder({...placeholder,...fields})).toBe(false)
})

it('continues to the normal next parse endpoint after an empty placeholder payload',async()=>{
    const proper = { success:true, data:{...placeholder,title:'Actual text-only note',textContent:'A genuine note.'} }
    const empty = { success:true,data:placeholder }
    const calls:string[]=[]
    vi.stubGlobal('fetch',vi.fn(async (input:RequestInfo|URL)=>{
        const url=String(input)
        if(url.includes('/api/site-stats'))return new Response('{}',{headers:{'Content-Type':'application/json'}})
        calls.push(url)
        return new Response(JSON.stringify(calls.length===1?empty:proper),{headers:{'Content-Type':'application/json'}})
    }))
    const result=await requestUnifiedParse('https://example.invalid/note')
    expect(result.data.title).toBe('Actual text-only note')
    expect(calls).toHaveLength(2)
})
