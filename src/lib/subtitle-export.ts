export type Cue = { start: string; end: string; text: string }
function stamp(value: string): string {
  const m = value.trim().match(/^(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})$/)
  if (!m || Number(m[2]) > 59 || Number(m[3]) > 59) throw new Error('Invalid timestamp')
  return (m[1] || '00').padStart(2,'0')+':'+m[2]+':'+m[3]+'.'+m[4]
}
export function parseCues(raw: string): Cue[] {
  const result: Cue[] = []
  for (const block of raw.replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n').split(/\n{2,}/)) {
    const lines = block.split('\n')
    const index = lines.findIndex(line=>line.includes(' --> '))
    if(index<0 || /^\s*(NOTE|STYLE|REGION)\b/.test(lines[0] || ''))continue
    const [start,end] = lines[index]!.split(' --> ')
    try {
      const text=lines.slice(index+1).join('\n').trim()
      if(text) result.push({start:stamp(start!),end:stamp(end!.split(/\s+/)[0]!),text})
    }catch{/* skip invalid cues */}
  }
  if(!result.length)throw new Error('No supported SRT/VTT cues found')
  return result
}
export function serializeCues(cues: Cue[],format:'srt'|'vtt'|'txt'): string {
  if(format==='txt') return cues.map(cue=>cue.text.replace(/<[^>]*>/g,'')).join('\n')+'\n'
  if(format==='vtt')return 'WEBVTT\n\n'+cues.map(cue=>cue.start+' --> '+cue.end+'\n'+cue.text).join('\n\n')+'\n'
  return cues.map((cue,i)=>(i+1)+'\n'+cue.start.replace('.',',')+' --> '+cue.end.replace('.',',')+'\n'+cue.text).join('\n\n')+'\n'
}
