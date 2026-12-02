export function sampleTimes(duration,count){
  if(!Number.isFinite(duration)||duration<=0||duration>86400)throw Error("Unsupported video duration");
  if(!Number.isInteger(count)||count<5||count>60)throw Error("Sample count must be 5–60");
  return Array.from({length:count},(_,i)=>Math.min(duration-.001,Math.max(0,duration*(i+.5)/count))).map(t=>Math.max(0,t));
}
export function imageHash(pixels){
  if(pixels.length!==9*8*4)throw Error("Expected 9×8 RGBA");
  const grey=i=>pixels[i*4]*.299+pixels[i*4+1]*.587+pixels[i*4+2]*.114;
  let result="";
  for(let y=0;y<8;y++)for(let x=0;x<8;x++)result+=grey(y*9+x)>grey(y*9+x+1)?"1":"0";
  return result;
}
export function distance(a,b){
  if(a.length!==64||b.length!==64)throw Error("Invalid hash");
  let n=0;for(let i=0;i<64;i++)if(a[i]!==b[i])n++;return n;
}
export function timeStamp(seconds,separator="."){
  const ms=Math.max(0,Math.round(Number(seconds)*1000));
  if(!Number.isFinite(ms)||ms>365*24*3600*1000)throw Error("Invalid timestamp");
  const pad=(x,n=2)=>String(x).padStart(n,"0");
  return pad(Math.floor(ms/3600000))+":"+pad(Math.floor(ms/60000)%60)+":"+pad(Math.floor(ms/1000)%60)+separator+pad(ms%1000,3);
}
export function exportSegments(segments,format){
  const clean=segments.filter(x=>typeof x.text==="string"&&x.text.trim()&&Number.isFinite(x.startSeconds)&&Number.isFinite(x.endSeconds)&&x.endSeconds>=x.startSeconds&&x.startSeconds>=0);
  if(format==="txt")return clean.map(x=>x.text).join("\n")+"\n";
  const sep=format==="srt"?",":".";
  if(!["srt","vtt"].includes(format))throw Error("Unknown format");
  return (format==="vtt"?"WEBVTT\n\n":"")+clean.map((x,i)=>(format==="srt"?i+1+"\n":"")+timeStamp(x.startSeconds,sep)+" --> "+timeStamp(x.endSeconds,sep)+"\n"+x.text.trim()).join("\n\n")+"\n";
}
