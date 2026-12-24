import {createHash} from 'node:crypto'
import {expect,it} from 'vitest'
import JSZip from 'jszip'
import {createArchiveSha256} from '@/lib/collection-sha256'
import {createIntegrityWriter,hashArchiveBytes,hexDigest,INTEGRITY_SCHEMA} from '@/lib/collection-integrity'
import {buildIntegrityVerifier,INTEGRITY_VERIFIER_SCRIPT} from '@/lib/collection-integrity-verifier'
import {collectionLabels} from '@/lib/collection-labels'
import {i18n} from '@/lib/i18n/config'

const fixture=(length:number)=>Uint8Array.from({length},(_,i)=>(i*113+Math.floor(i/127))&255)
it.each([0,1,55,56,63,64,65,127,128,1024,1024*1024+3])('matches Node SHA-256 at size %i including fragmented updates',(size)=>{
  const bytes=fixture(size)
  const expected=createHash('sha256').update(bytes).digest('hex')
  const hash=createArchiveSha256()
  for(let p=0;p<bytes.length;p+=37) hash.update(bytes.subarray(p,p+37))
  expect(hexDigest(hash.digest())).toBe(expected)
  const one=createArchiveSha256();one.update(bytes)
  expect(hexDigest(one.digest())).toBe(expected)
})
it('hashes the same UTF-8 and binary views that enter the ZIP; excludes both manifests',async()=>{
  const zip=new JSZip()
  const writer=createIntegrityWriter(zip,new AbortController().signal)
  const binary=fixture(67).subarray(4,60)
  await writer.add('001/caption.txt','真实图文\nÉ ☀️')
  await writer.add('001/image.png',binary)
  await expect(writer.add('../outside.txt','wrong')).rejects.toThrow('Invalid archive integrity path')
  await expect(writer.add('001/caption.txt','duplicate')).rejects.toThrow('Invalid archive integrity path')
  writer.finish()
  const packed=await JSZip.loadAsync(await zip.generateAsync({type:'uint8array'}))
  const manifest=JSON.parse(await packed.file('integrity.json')!.async('string'))
  expect(manifest).toMatchObject({schema:INTEGRITY_SCHEMA,algorithm:'SHA-256',scope:'listed-files-only',zipContainerExcluded:true,excluded:['integrity.json','SHA256SUMS']})
  expect(manifest.files.map((file:{path:string})=>file.path)).toEqual(['001/caption.txt','001/image.png'])
  const sum=await packed.file('SHA256SUMS')!.async('string')
  for(const file of manifest.files){
    const actual=await packed.file(file.path)!.async('uint8array')
    expect(file.bytes).toBe(actual.byteLength)
    expect(file.sha256).toBe(createHash('sha256').update(actual).digest('hex'))
    expect(sum).toContain(file.sha256+' *'+file.path+'\n')
  }
  await expect(writer.add('later.txt','not listed')).rejects.toThrow('already finalized')
})
it('aborts during bounded-chunk hashing without emitting an integrity entry',async()=>{
  const abort=new AbortController()
  const work=hashArchiveBytes(fixture(5*1024*1024),abort.signal)
  abort.abort()
  await expect(work).rejects.toMatchObject({name:'AbortError'})
})

it('locks the exact offline verifier script by SHA-256 across six languages',()=>{
  for(const locale of i18n.locales){
    const copy=collectionLabels[locale]
    const html=buildIntegrityVerifier(locale,copy)
    const scripts=[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)]
    expect(scripts).toHaveLength(1)
    expect(scripts[0]![1]).toBe(INTEGRITY_VERIFIER_SCRIPT)
    expect(html).toContain('script-src &#39;sha256-'+createHash('sha256').update(scripts[0]![1]!).digest('base64')+'&#39;')
    expect(html).toContain('connect-src &#39;none&#39;')
    expect(html).toContain('id="integrity-tool" hidden')
    expect(html).toContain(copy.integrityTitle)
    expect(html).toContain(copy.integrityScope)
    expect(html).not.toMatch(/(?:href|src)="https?:/)
  }
})

it('reserves pending paths and cannot finalize before their checksums are ready',async()=>{
  const writer=createIntegrityWriter(new JSZip(),new AbortController().signal)
  const adding=writer.add('001/pending.bin',new Uint8Array(4*1024*1024+1))
  await expect(writer.add('001/pending.bin','duplicate')).rejects.toThrow('Invalid archive integrity path')
  expect(()=>writer.finish()).toThrow('cannot be finalized')
  await adding
  expect(()=>writer.finish()).not.toThrow()
  expect(()=>writer.finish()).toThrow('cannot be finalized')
})
