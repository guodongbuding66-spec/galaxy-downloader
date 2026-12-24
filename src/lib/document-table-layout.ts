import { escapeDocumentMarkdownLiteral } from './document-source-url'

export interface TableCellInput {
    text:string
    header:boolean
    rowspan?:string
    colspan?:string
    scope?:string
}
export interface TableRowGroup {
    tag:'thead'|'tbody'|'tfoot'|'direct'
    rows:TableCellInput[][]
}
type Cell={text:string;header:boolean;scope?:string;row:number;col:number;rows:number;cols:number}
const ROW_LIMIT=256, COLUMN_LIMIT=64, SLOT_LIMIT=8192
const validScope=new Set(['row','col','rowgroup','colgroup'])

function span(raw:string|undefined,limit:number,zeroAllowed=false):number|null{
    if(raw===undefined)return 1
    if(!/^\d{1,4}$/.test(raw))return null
    const value=Number(raw)
    return value>=Number(!zeroAllowed)&&value<=limit?value:null
}
function htmlText(text:string):string{
    return text.replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]!)).replace(/\n+/g,'<br>')
}
function plainCell(text:string):string{
    const line=text.replace(/\n+/g,' / ')
    // Distinguish a source value containing a separator or continuation-like
    // marker from the generated grid, without repeating merged source values.
    return /[|]|^↖\[/.test(line)?'"'+line.replace(/"/g,'""')+'"':line
}

/** Build the explicit, bounded HTML table model. Overlapping/out-of-range or
 * ambiguous structure must not be made into a fictitious rectangular table. */
export function layoutDocumentTable(groups:TableRowGroup[],caption:string):{text:string;md:string}|null{
    const height=groups.reduce((count,group)=>count+group.rows.length,0)
    if(!height||height>ROW_LIMIT||groups.some(group=>!group.rows.length))return null
    const grid:(Cell|undefined)[][]=Array.from({length:height},()=>[])
    const origins:Cell[][]=Array.from({length:height},()=>[])
    let offset=0,width=0,used=0
    for(const group of groups){
        for(let localRow=0;localRow<group.rows.length;localRow++){
            const row=offset+localRow
            let col=0
            for(const input of group.rows[localRow]!){
                const rawRows=span(input.rowspan,ROW_LIMIT,true),cols=span(input.colspan,COLUMN_LIMIT)
                if(rawRows===null||cols===null)return null
                // HTML rowspan=0 spans the remainder of the current row group,
                // not the entire table. Normalize it to the actual bounded span.
                const rows=rawRows===0?group.rows.length-localRow:rawRows
                if(rows>group.rows.length-localRow)return null
                while(grid[row]![col])col++
                if(col+cols>COLUMN_LIMIT||used+rows*cols>SLOT_LIMIT)return null
                for(let r=row;r<row+rows;r++)for(let c=col;c<col+cols;c++)if(grid[r]![c])return null
                const scope=input.header&&input.scope&&validScope.has(input.scope)?input.scope:undefined
                const cell:Cell={text:input.text,header:input.header,scope,row,col,rows,cols}
                for(let r=row;r<row+rows;r++)for(let c=col;c<col+cols;c++)grid[r]![c]=cell
                origins[row]!.push(cell)
                used+=rows*cols
                col+=cols;width=Math.max(width,col)
            }
        }
        offset+=group.rows.length
    }
    if(!width||width*height>SLOT_LIMIT||grid.some(row=>!row.some(Boolean)))return null
    const plainRows=grid.map((row,r)=>Array.from({length:width},(_,c)=>{
        const cell=row[c]
        if(!cell)return ''
        if(cell.row===r&&cell.col===c)return plainCell(cell.text)
        // 1-based source-grid coordinates identify the exact original cell.
        return '↖['+(cell.row+1)+','+(cell.col+1)+']'
    }).join(' | '))
    const text=(caption?caption+'\n':'')+plainRows.join('\n')
    const simple=!caption&&!groups.some(group=>group.tag==='tfoot')&&
        origins[0]!.length===width&&origins[0]!.every(cell=>cell.header)&&
        origins.slice(1).every(row=>row.length===width&&row.every(cell=>!cell.header))&&
        origins.every(row=>row.every(cell=>cell.rows===1&&cell.cols===1&&!cell.scope&&!cell.text.includes('\n')))
    if(simple){
        const mdRows=origins.map(row=>'| '+row.map(cell=>escapeDocumentMarkdownLiteral(cell.text)).join(' | ')+' |')
        return {text,md:[mdRows[0],'| '+Array(width).fill('---').join(' | ')+' |',...mdRows.slice(1)].join('\n')}
    }
    // Markdown has no native rowspan/colspan or multiple header row groups.
    // Generate only our own table tags, validated numeric spans, allowed scope
    // values and escaped cell/caption text; never copy raw source HTML/attrs.
    const html=['<table>']
    if(caption)html.push('<caption>'+htmlText(caption)+'</caption>')
    offset=0
    for(const group of groups){
        const tag=group.tag==='direct'?'tbody':group.tag
        html.push('<'+tag+'>')
        for(let r=offset;r<offset+group.rows.length;r++){
            html.push('  <tr>'+origins[r]!.map(cell=>{
                const element=cell.header?'th':'td'
                return '<'+element+(cell.rows>1?' rowspan="'+cell.rows+'"':'')+(cell.cols>1?' colspan="'+cell.cols+'"':'')+
                    (cell.scope?' scope="'+cell.scope+'"':'')+'>'+htmlText(cell.text)+'</'+element+'>'
            }).join('')+'</tr>')
        }
        html.push('</'+tag+'>');offset+=group.rows.length
    }
    html.push('</table>')
    return {text,md:html.join('\n')}
}
