/** Deterministic state-machine/hook harness (not a DOM/browser test).
 * Execute real hook and dialog callbacks, mock only React render scheduling
 * and the expensive media worker. Actual browser acceptance is separate.
 */
import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import type {ReactElement} from 'react'
import en from '../src/lib/i18n/dictionaries/en.json'
import zh from '../src/lib/i18n/dictionaries/zh.json'
import tw from '../src/lib/i18n/dictionaries/zh-tw.json'
import ja from '../src/lib/i18n/dictionaries/ja.json'
import es from '../src/lib/i18n/dictionaries/es.json'
import ru from '../src/lib/i18n/dictionaries/ru.json'
import {MediaAccessRestrictionError} from '../src/lib/media-download-access'
import {useFFmpeg} from '../src/hooks/use-ffmpeg'
import {AudioExtractDialog} from '../src/components/audio-extract-dialog'
import {FileExtractPanel} from '../src/components/audio-tool/file-extract-panel'
import {ResultAutoExtractPanel} from '../src/components/audio-tool/result-auto-extract-panel'
import {DialogContent} from '../src/components/ui/dialog'

const harness=vi.hoisted(()=>{
    type Slot={value:unknown;deps?:readonly unknown[];cleanup?:()=>void}
    let slots:Slot[]=[],cursor=0,pending:(()=>void)[]=[]
    const changed=(previous:readonly unknown[]|undefined,next:readonly unknown[])=>!previous||next.length!==previous.length||next.some((x,i)=>!Object.is(x,previous[i]))
    const useState=(initial:unknown)=>{
        const i=cursor++
        if(!slots[i])slots[i]={value:typeof initial==='function'?(initial as ()=>unknown)():initial}
        return [slots[i].value,(next:unknown)=>{if(slots[i])slots[i].value=typeof next==='function'?(next as (v:unknown)=>unknown)(slots[i].value):next}]
    }
    const useRef=(value:unknown)=>{
        const i=cursor++
        if(!slots[i])slots[i]={value:{current:value}}
        return slots[i].value
    }
    const useCallback=(value:unknown,deps:readonly unknown[])=>{
        const i=cursor++
        if(!slots[i]||changed(slots[i].deps,deps))slots[i]={value,deps}
        return slots[i].value
    }
    const useEffect=(fn:()=>void|(()=>void),deps:readonly unknown[])=>{
        const i=cursor++
        if(!slots[i]||changed(slots[i].deps,deps)){
            const old=slots[i]?.cleanup
            slots[i]={value:null,deps}
            pending.push(()=>{old?.();const cleanup=fn();if(typeof cleanup==='function'&&slots[i])slots[i].cleanup=cleanup})
        }
    }
    const useId=()=>String(cursor++)
    const render=<T,>(fn:()=>T)=>{
        cursor=0;pending=[]
        const value=fn();const jobs=pending;pending=[];jobs.forEach(j=>j())
        return value
    }
    const unmount=()=>{for(const slot of slots)slot?.cleanup?.();slots=[];cursor=0;pending=[]}
    return {useState,useRef,useCallback,useEffect,useId,render,unmount}
})
const mocks=vi.hoisted(()=>({extract:vi.fn(),merge:vi.fn(),download:vi.fn(),dictionary:null as unknown,parse:vi.fn()}))
vi.mock('react',async(importOriginal)=>{
    const actual=await importOriginal<typeof import('react')>()
    return {...actual,useState:harness.useState,useRef:harness.useRef,useCallback:harness.useCallback,useEffect:harness.useEffect,useLayoutEffect:harness.useEffect,useId:harness.useId}
})
vi.mock('@/i18n/client',()=>({useDictionary:()=>mocks.dictionary}))
vi.mock('@/lib/ffmpeg',()=>({extractAudioFromVideo:mocks.extract,mergeVideoAudio:mocks.merge,downloadBlob:mocks.download}))
vi.mock('@/lib/deferred-toast',()=>({toast:{error:vi.fn()}}))
vi.mock('@/lib/unified-parse',()=>({requestUnifiedParse:mocks.parse}))

function deferred<T>(){
    let resolve!:(value:T)=>void
    const promise=new Promise<T>(r=>resolve=r)
    return {promise,resolve}
}
const file=(name='first.mp4')=>new File([new Uint8Array([1,2,3])],name,{type:'video/mp4'})
const blob=()=>new Blob([new Uint8Array([0,1])],{type:'audio/mpeg'})
const tick=async()=>{await Promise.resolve();await Promise.resolve();await Promise.resolve()}
function find(node:unknown,type:unknown):ReactElement<Record<string, unknown>>|undefined{
    if(Array.isArray(node))for(const item of node){const found=find(item,type);if(found)return found}
    if(node&&typeof node==='object'&&'type' in node&&'props' in node){
        const e=node as ReactElement<Record<string,unknown>>
        if(e.type===type)return e
        return find(e.props.children,type)
    }
}
type Props=Parameters<typeof AudioExtractDialog>[0]
let currentKey:string|null=null
function dialog(props:Props){
    const wrapper=AudioExtractDialog(props) as ReactElement<Props>
    if(wrapper.key!==currentKey){harness.unmount();currentKey=wrapper.key}
    return harness.render(()=> (wrapper.type as (p:Props)=>ReactElement)(wrapper.props))
}
const panel=(tree:unknown)=>find(tree,FileExtractPanel)!.props as unknown as Parameters<typeof FileExtractPanel>[0]
const result=(tree:unknown)=>find(tree,ResultAutoExtractPanel)!.props as unknown as Parameters<typeof ResultAutoExtractPanel>[0]
const choose=(f:File)=>({target:{files:[f],value:'x'}}) as unknown as Parameters<Parameters<typeof FileExtractPanel>[0]['onSelect']>[0]

describe('audio task ownership and terminal dialog state',()=>{
    beforeEach(()=>{
        currentKey=null;harness.unmount()
        mocks.dictionary=en;mocks.extract.mockReset();mocks.merge.mockReset();mocks.download.mockReset();mocks.parse.mockReset()
        mocks.extract.mockResolvedValue(blob());mocks.merge.mockResolvedValue(blob())
        vi.stubGlobal('window',{setTimeout:(...args:Parameters<typeof setTimeout>)=>setTimeout(...args),clearTimeout:(id:ReturnType<typeof setTimeout>)=>clearTimeout(id)})
        vi.spyOn(console,'error').mockImplementation(()=>{})
    })
    afterEach(()=>{harness.unmount();vi.unstubAllGlobals();vi.useRealTimers();vi.restoreAllMocks()})
    it('keeps local outcomes terminal until reset, rejects unexpected AbortError and ignores late progress',async()=>{
        vi.useFakeTimers()
        const hook=harness.render(useFFmpeg)
        expect(await hook.extractAudioFromFile(file())).toBe('completed')
        let view=harness.render(useFFmpeg)
        expect(view.status).toBe('completed')
        const input=mocks.extract.mock.calls[0][0]
        input.onProgress(30,'converting')
        await vi.advanceTimersByTimeAsync(3000)
        view=harness.render(useFFmpeg)
        expect(view.status).toBe('completed');expect(view.progress).toBe(100)
        expect(mocks.download).toHaveBeenCalledTimes(1)
        view.reset()
        expect(harness.render(useFFmpeg).status).toBe('idle')
        mocks.extract.mockRejectedValueOnce(new DOMException('worker failed','AbortError'))
        expect(await harness.render(useFFmpeg).extractAudioFromFile(file())).toBe('error')
        expect(harness.render(useFFmpeg).status).toBe('error')
        expect(mocks.download).toHaveBeenCalledTimes(1)
    })
    it('cancels old work and prevents a late completion from downloading or overwriting a new task',async()=>{
        const old=deferred<Blob>();mocks.extract.mockReturnValueOnce(old.promise)
        const started=harness.render(useFFmpeg).extractAudioFromFile(file('old.mp4'))
        await vi.waitFor(()=>expect(mocks.extract).toHaveBeenCalledTimes(1))
        const previous=mocks.extract.mock.calls[0][0]
        harness.render(useFFmpeg).cancel()
        expect(previous.signal.aborted).toBe(true)
        expect(await harness.render(useFFmpeg).extractAudioFromFile(file('new.mp4'))).toBe('completed')
        old.resolve(blob())
        expect(await started).toBe('cancelled')
        expect(mocks.download.mock.calls.map(a=>a[1])).toEqual(['new.mp3'])
        expect(harness.render(useFFmpeg).status).toBe('completed')
    })
    it('blocks duplicate toolbar clicks and drop mutations; local success and failure both leave controls usable',async()=>{
        const props:Props={open:true,entry:'toolbar',onOpenChange:vi.fn()}
        panel(dialog(props)).onSelect(choose(file()))
        const before=panel(dialog(props))
        const slow=deferred<Blob>();mocks.extract.mockReturnValueOnce(slow.promise)
        before.onSubmit();before.onSubmit()
        await vi.waitFor(()=>expect(mocks.extract).toHaveBeenCalledTimes(1))
        let active=panel(dialog(props))
        expect(active.isBusy).toBe(true)
        active.onDrop({preventDefault:vi.fn(),stopPropagation:vi.fn(),dataTransfer:{files:[file('wrong.mp4')]}} as never)
        active=panel(dialog(props));expect(active.selectedFile?.name).toBe('first.mp4')
        slow.resolve(blob());await tick()
        await vi.waitFor(()=>expect(panel(dialog(props)).isBusy).toBe(false))
        expect(mocks.download).toHaveBeenCalledTimes(1)
        mocks.extract.mockRejectedValueOnce(new Error('local failure'))
        panel(dialog(props)).onSubmit()
        await vi.waitFor(()=>expect(mocks.extract).toHaveBeenCalledTimes(2))
        await vi.waitFor(()=>expect(panel(dialog(props)).isBusy).toBe(false))
        panel(dialog(props)).onSelect(choose(file('retry.mp4')))
        expect(panel(dialog(props)).selectedFile?.name).toBe('retry.mp4')
        panel(dialog(props)).onSubmit()
        await vi.waitFor(()=>expect(mocks.download).toHaveBeenCalledTimes(2))
    })
    it('new controlled close/open and result identities create fresh owners immediately (no 150ms state timer)',async()=>{
        const close=vi.fn()
        const props:Props={open:true,entry:'toolbar',onOpenChange:close}
        panel(dialog(props)).onSelect(choose(file()))
        expect(panel(dialog(props)).selectedFile).not.toBeNull()
        const key=AudioExtractDialog(props).key
        const closed={...props,open:false}
        expect(AudioExtractDialog(closed).key).not.toBe(key)
        dialog(closed)
        expect(panel(dialog(props)).selectedFile).toBeNull()
        const first:Props={...props,entry:'result',autoExtractTask:{action:'extract-audio',title:'A',videoUrl:'https://a.invalid/a.mp4'}}
        const second:Props={...first,autoExtractTask:{action:'extract-audio',title:'B',videoUrl:'https://a.invalid/b.mp4'}}
        const old=deferred<Blob>();mocks.extract.mockReturnValueOnce(old.promise)
        dialog(first)
        await vi.waitFor(()=>expect(mocks.extract).toHaveBeenCalledTimes(1))
        const signal=mocks.extract.mock.calls[0][0].signal
        // Parent-controlled close/reopen does not depend on the close event's timer.
        dialog({...first,open:false});dialog(second)
        expect(signal.aborted).toBe(true)
        await vi.waitFor(()=>expect(mocks.extract).toHaveBeenCalledTimes(2))
        await vi.waitFor(()=>expect(result(dialog(second)).stage).toBe('completed'))
        old.resolve(blob());await tick()
        expect(mocks.download.mock.calls.map(a=>a[1])).toEqual(['B.mp3'])
        expect(result(dialog(second)).stage).toBe('completed')
    })
    it('shows localized generic failures in every language without mislabeling a restriction',async()=>{
        for(const dict of [en,zh,tw,ja,es,ru]){
            mocks.dictionary=dict
            mocks.extract.mockRejectedValueOnce(new Error('FFmpeg exited with code 1'))
            expect(await harness.render(useFFmpeg).extractAudioFromFile(file())).toBe('error')
            expect(harness.render(useFFmpeg).error).toBe(dict.errors.downloadError)
            mocks.extract.mockRejectedValueOnce(new MediaAccessRestrictionError(403))
            expect(await harness.render(useFFmpeg).extractAudio('https://example.invalid/video','owned')).toBe('error')
            expect(harness.render(useFFmpeg).error).toBe(dict.extractAudio.errorRestricted)
        }
        expect(mocks.download).not.toHaveBeenCalled()
    })
    it('passes a correctly translated accessible close label in all six locales',()=>{
        for(const [dict,expected] of [[en,'Close'],[zh,'关闭'],[tw,'關閉'],[ja,'閉じる'],[es,'Cerrar'],[ru,'Закрыть']] as const){
            mocks.dictionary=dict
            const node=dialog({open:true,entry:'toolbar',onOpenChange:vi.fn()})
            expect(find(node,DialogContent)?.props.closeLabel).toBe(expected)
        }
    })
})
