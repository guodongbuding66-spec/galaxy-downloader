import { afterEach, expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { GET as parse } from '@/app/api/web-document/route'
import { extractPublicDocumentBody } from '@/lib/document-public-body'
import { layoutDocumentTable, type TableCellInput, type TableRowGroup } from '@/lib/document-table-layout'
import { collectionLabels } from '@/lib/collection-labels'
import { buildCollectionArchive } from '@/lib/collection-archive-builder'
import type { UnifiedParseResult } from '@/lib/types'
import { createHash } from 'node:crypto'
import JSZip from 'jszip'

const page='https://fixture.invalid/tables'
const wrap=(body:string)=>`<title>Public packing reference</title><main><h1>Public equipment dimensions reference</h1><p>These visible specifications describe the precise dimensions and quantities for each part.</p>${body}<p>The final note confirms the reference is intended for public inspection.</p></main>`
const cell=(text:string,fields:Partial<TableCellInput>={}):TableCellInput=>({text,header:false,...fields})
const grouped:TableRowGroup[]=[
    {tag:'thead',rows:[
        [cell('Product',{header:true,rowspan:'2',scope:'col'}),cell('Dimensions',{header:true,colspan:'2',scope:'colgroup'})],
        [cell('Width',{header:true}),cell('Height',{header:true})],
    ]},
    {tag:'tbody',rows:[
        [cell('Frame',{header:true,rowspan:'0',scope:'rowgroup'}),cell('100'),cell('200')],
        [cell('150'),cell('250')],
    ]},
    {tag:'tfoot',rows:[[cell('Notes',{header:true}),cell('A | B\n<literal> & detail',{colspan:'2'})]]},
]
const table=`<table onclick="window.fixtureMutation=1" style="background:url(https://fixture.invalid/not-requested)"><caption>Dimensions &amp; sizes</caption>
<thead><tr><th rowspan="2" scope="col">Product</th><th colspan="2" scope="colgroup">Dimensions</th></tr><tr><th>Width</th><th>Height</th></tr></thead>
<tbody><tr><th rowspan="0" scope="rowgroup">Frame</th><td>100</td><td>200</td></tr><tr><td>150</td><td>250</td></tr></tbody>
<tfoot><tr><th>Notes</th><td colspan="2" onclick="bad()">A | B<br>&lt;literal&gt; &amp; detail<script>window.fixtureMutation=1</script></td></tr></tfoot></table>`
afterEach(()=>vi.unstubAllGlobals())

it('reconstructs exact row/column spans, groups, scopes and captions without duplicating merged values',()=>{
    const model=layoutDocumentTable(grouped,'Dimensions & sizes')!
    expect(model).not.toBeNull()
    expect(model.text).toBe('Dimensions & sizes\nProduct | Dimensions | ↖[1,2]\n↖[1,1] | Width | Height\nFrame | 100 | 200\n↖[3,1] | 150 | 250\nNotes | "A | B / <literal> & detail" | ↖[5,2]')
    expect(model.md).toBe('<table>\n<caption>Dimensions &amp; sizes</caption>\n<thead>\n  <tr><th rowspan="2" scope="col">Product</th><th colspan="2" scope="colgroup">Dimensions</th></tr>\n  <tr><th>Width</th><th>Height</th></tr>\n</thead>\n<tbody>\n  <tr><th rowspan="2" scope="rowgroup">Frame</th><td>100</td><td>200</td></tr>\n  <tr><td>150</td><td>250</td></tr>\n</tbody>\n<tfoot>\n  <tr><th>Notes</th><td colspan="2">A | B<br>&lt;literal&gt; &amp; detail</td></tr>\n</tfoot>\n</table>')
    expect(model.text.match(/Frame/g)).toHaveLength(1)
    expect(model.text.match(/Product/g)).toHaveLength(1)
})
it('keeps old GFM for true simple column headers and never invents a header from a TD data row',()=>{
    const simple=layoutDocumentTable([{tag:'direct',rows:[[cell('Name',{header:true}),cell('Quantity',{header:true})],[cell('A | B'),cell('2')]]}],'')!
    expect(simple.md).toBe('| Name | Quantity |\n| --- | --- |\n| A \\| B | 2 |')
    const noHeader=layoutDocumentTable([{tag:'direct',rows:[[cell('A'),cell('10')],[cell('B'),cell('20')]]}],'')!
    expect(noHeader.md).toContain('<tr><td>A</td><td>10</td></tr>')
    expect(noHeader.md).not.toContain('<th>')
    expect(noHeader.md).not.toContain('| ---')
    const rowHeaders=layoutDocumentTable([{tag:'tbody',rows:[[cell('A',{header:true,scope:'row'}),cell('10')],[cell('B',{header:true,scope:'row'}),cell('20')]]}],'')!
    expect(rowHeaders.md).toContain('<th scope="row">A</th><td>10</td>')
})
it('rejects overlap, out-of-group rowspan, illegal/oversized spans and bounded grid limits',()=>{
    const bad:TableRowGroup[][]=[
        [{tag:'tbody',rows:[[cell('A',{colspan:'2'}),cell('B',{rowspan:'2'})],[cell('C',{colspan:'3'})]]}],
        [{tag:'thead',rows:[[cell('A',{rowspan:'2'})]]},{tag:'tbody',rows:[[cell('B')]]}],
        [{tag:'tbody',rows:[[cell('A',{colspan:'0'})]]}],
        [{tag:'tbody',rows:[[cell('A',{rowspan:'-1'})]]}],
        [{tag:'tbody',rows:[[cell('A',{colspan:'9999'})]]}],
        [{tag:'tbody',rows:[[cell('A',{rowspan:'2.5'})]]}],
        [{tag:'tbody',rows:Array.from({length:257},()=>[cell('A')])}],
        [{tag:'tbody',rows:Array.from({length:256},()=>[cell('A',{colspan:'64'})])}],
    ]
    for(const model of bad)expect(layoutDocumentTable(model,'')).toBeNull()
})
it('extracts source table through semantic body with safe HTML and degrades uncertain/hidden structures to visible text',()=>{
    const body=extractPublicDocumentBody(page,wrap(table))
    if(!body||body==='restricted')throw Error('expected body')
    expect(body.markdown).toContain(layoutDocumentTable(grouped,'Dimensions & sizes')!.md)
    expect(body.text).toContain(layoutDocumentTable(grouped,'Dimensions & sizes')!.text)
    expect(body.markdown).not.toMatch(/onclick|style=|fixtureMutation|<script>|https:\/\/fixture.invalid\/not-requested/)
    const inList=extractPublicDocumentBody(page,wrap('<ul><li>'+table+'</li></ul>'))
    if(!inList||inList==='restricted')throw Error('expected table inside list')
    expect(inList.markdown).toContain('\n\n'+layoutDocumentTable(grouped,'Dimensions & sizes')!.md+'\n\n')
    expect(inList.markdown).not.toContain('- <table>')
    const simple='<table><tr><th>Name</th><th>Value</th></tr><tr><td>Beam</td><td>2</td></tr></table>'
    for(const nestedTable of ['<ul><li>'+simple+'</li></ul>','<blockquote>'+simple+'</blockquote>']){
        const nested=extractPublicDocumentBody(page,wrap(nestedTable))
        if(!nested||nested==='restricted')throw Error('expected simple nested table')
        expect(nested.markdown).toContain('\n\n| Name | Value |\n| --- | --- |\n| Beam | 2 |\n\n')
        expect(nested.markdown).not.toMatch(/(?:^|\n)[->] \|/)
    }
    const missingClose=extractPublicDocumentBody(page,'<title>Public page</title><article><h1>Public equipment specification</h1><p>These visible specifications describe the dimensions and quantities of the parts.</p><p>There is enough public text to recognize the article independently of its unfinished table.</p><table><tr><th colspan="2">Uncertain A</th></tr><tr><td>Uncertain B</td><td>Value</td></tr></article>')
    if(!missingClose||missingClose==='restricted')throw Error('expected safe text from unclosed table')
    expect(missingClose.text).toContain('Uncertain A')
    expect(missingClose.text).toContain('Uncertain B')
    expect(missingClose.markdown).not.toMatch(/<table>|\| ---/)
    for(const html of [
        '<table><tr><td rowspan="4">Uncertain A</td><td>Uncertain B</td></tr></table>',
        '<table><tr><td>Uncertain A<td>Uncertain B</tr></table>',
        '<table><tr><td>Uncertain A</td><td style="visibility:hidden">PRIVATE HIDDEN</td><td>Uncertain B</td></tr></table>',
        '<table><tbody><tr><td rowspan="2">Uncertain A</td></tr><tr hidden><td>PRIVATE HIDDEN</td></tr><tr><td>Uncertain B</td></tr></tbody></table>',
    ]){
        const fallback=extractPublicDocumentBody(page,wrap(html))
        if(!fallback||fallback==='restricted')throw Error('expected safe static text')
        expect(fallback.text).toContain('Uncertain A')
        expect(fallback.text).toContain('Uncertain B')
        expect(fallback.text).not.toContain('PRIVATE HIDDEN')
        expect(fallback.markdown).not.toContain('<table>')
        expect(fallback.markdown).not.toContain('| ---')
    }
})
it('preserves actual merged table from mock public parse through ZIP, CSV, Markdown, reader and all stored hashes',async()=>{
    const request=vi.fn(async(input:RequestInfo|URL)=>{
        expect(String(input)).toBe(page)
        return new Response(wrap(table),{headers:{'content-type':'text/html; charset=utf-8'}})
    })
    vi.stubGlobal('fetch',request)
    const result=await (await parse(new NextRequest('https://galaxy.invalid/api/web-document?url='+encodeURIComponent(page)))).json() as UnifiedParseResult
    expect(result.success).toBe(true)
    expect(result.data?.textScope).toBe('body')
    const model=layoutDocumentTable(grouped,'Dimensions & sizes')!
    expect(result.data?.markdownContent).toContain(model.md)
    const archive=await buildCollectionArchive([{url:page,data:result.data!}],{task:new AbortController(),copy:collectionLabels.zh,locale:'zh',setMessage:vi.fn(),media:false,subtitles:false})
    expect(archive).toMatchObject({saved:0,failed:0,skipped:0})
    expect(request).toHaveBeenCalledTimes(1)
    const zip=await JSZip.loadAsync(await archive.blob.arrayBuffer())
    expect(await zip.file('001/caption.md')!.async('string')).toContain(model.md)
    expect(await zip.file('001/caption.txt')!.async('string')).toContain(model.text)
    const csv=await zip.file('collection.csv')!.async('string')
    expect(csv).toContain('↖[1,2]')
    expect(csv).toContain('↖[3,1]')
    expect(csv).toContain('"body"')
    const reader=await zip.file('index.html')!.async('string')
    expect(reader).toContain('↖[5,2]')
    expect(reader).toContain('A | B / &lt;literal&gt; &amp; detail')
    expect(reader).not.toMatch(/fixtureMutation|<table>|not-requested/)
    const manifest=JSON.parse(await zip.file('integrity.json')!.async('string'))
    for(const member of manifest.files){
        const data=await zip.file(member.path)!.async('uint8array')
        expect(member.bytes).toBe(data.byteLength)
        expect(member.sha256).toBe(createHash('sha256').update(data).digest('hex'))
    }
})
