import {describe,expect,it} from 'vitest'
import {admitImages} from '../src/lib/local-image-queue'
import {IMAGE_LIMITS} from '../src/lib/local-image-converter'
import {IMAGE_QUEUE_COPY} from '../src/lib/image-queue-copy'
import {i18n} from '../src/lib/i18n/config'
const photo=(name:string,size=1)=>({name,size}) as File
const files=(n:number)=>Array.from({length:n},(_,i)=>photo('synthetic-'+i))
describe('atomic local image queue admission',()=>{
  it.each([false,true])('ignores cancelled empty selections (append=%s)',append=>{
    expect(admitImages(files(8),[],append)).toEqual({state:'empty'})
  })
  it('keeps same-name distinct files and original incoming order',()=>{
    const a=photo('same'),b=photo('same'),old=[a],incoming=[b,a]
    const result=admitImages(old,incoming,true)
    expect(result).toEqual({state:'accepted',added:[b,a]});expect(old).toEqual([a])
    if(result.state==='accepted'){expect(result.added[0]).toBe(b);expect(result.added[1]).toBe(a)}
  })
  it('does not enumerate an oversized FileList',()=>{
    const list={length:9,get 0():File{throw new Error('unnecessary read')}}
    expect(admitImages([],list,false)).toEqual({state:'overLimit'})
  })
  it('checks additive counts separately from replacement',()=>{
    expect(admitImages(files(7),files(2),true).state).toBe('overLimit')
    expect(admitImages(files(8),files(8),false).state).toBe('accepted')
    expect(admitImages(files(7),files(1),true).state).toBe('accepted')
  })
  it('checks exact aggregate byte limit with old bytes only in append mode',()=>{
    const old=[photo('a',IMAGE_LIMITS.batchBytes-1)]
    expect(admitImages(old,[photo('b',1)],true).state).toBe('accepted')
    expect(admitImages(old,[photo('b',2)],true).state).toBe('overLimit')
    expect(admitImages(old,[photo('b',2)],false).state).toBe('accepted')
    expect(admitImages([], [photo('oversized',IMAGE_LIMITS.batchBytes+1)],false).state).toBe('overLimit')
  })
  it('keeps per-image validation with the converter so one bad file cannot block others',()=>{
    const files=[photo('too-large-but-within-batch',IMAGE_LIMITS.fileBytes+1),photo('ok')]
    expect(admitImages([],files,false)).toEqual({state:'accepted',added:files})
  })
  it('defines nonempty localized queue interactions for all supported locales',()=>{
    for(const key of Object.keys(IMAGE_QUEUE_COPY.en) as (keyof typeof IMAGE_QUEUE_COPY.en)[]){
      for(const locale of i18n.locales.filter(l=>l!=='en'))expect(IMAGE_QUEUE_COPY[locale][key]).not.toBe(IMAGE_QUEUE_COPY.en[key])
      for(const locale of i18n.locales)expect(IMAGE_QUEUE_COPY[locale][key].trim()).not.toBe('')
    }
  })
})
