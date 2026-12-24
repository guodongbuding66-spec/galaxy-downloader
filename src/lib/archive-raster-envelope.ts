import { declaredRasterType, sniffRasterType } from './raster-image-file'

const crcTable = Uint32Array.from({length: 256}, (_, initial) => {
  let value = initial
  for (let bit = 0; bit < 8; bit++) value = value & 1 ? (value >>> 1) ^ 0xedb88320 : value >>> 1
  return value >>> 0
})

/** Check the file's own envelope, not just its extension, HTTP type or size.
 * These checks detect incomplete containers; they do not decode pixels. */
export function matchesArchiveRasterEnvelope(b: Uint8Array, type: string, confirmedLength: boolean): boolean {
  const v = new DataView(b.buffer, b.byteOffset, b.byteLength)
  const n = b.length
  if (type === 'image/tiff') {
    if (n < 8 || !confirmedLength) return false // TIFF has no end-of-file marker
    const little = b[0] === 0x49 && b[1] === 0x49
    if (!little && !(b[0] === 0x4d && b[1] === 0x4d)) return false
    const version = v.getUint16(2,little)
    if (version === 43) {
      if (n < 16 || v.getUint16(4,little) !== 8 || v.getUint16(6,little) !== 0) return false
      const off = Number(v.getBigUint64(8,little))
      return off >= 16 && off <= n - 8 && v.getBigUint64(off,little) > BigInt(0) &&
        v.getBigUint64(off,little) <= BigInt(Math.floor((n-off-16)/20))
    }
    if (version !== 42) return false
    const off = v.getUint32(4,little)
    return off >= 8 && off <= n - 2 && v.getUint16(off,little) > 0 && off + 6 + 12*v.getUint16(off,little) <= n
  }
  const mime = declaredRasterType(type)
  if (!mime || sniffRasterType(b) !== mime) return false
  const tag = (p: number) => String.fromCharCode(...b.subarray(p,p+4))
  if (mime === 'image/png') {
    if(n < 45 || v.getUint32(8) !== 13 || tag(12) !== 'IHDR' || !v.getUint32(16) || !v.getUint32(20)) return false
    let image = false
    for (let p = 8, count = 0; p + 12 <= n && ++count <= 65536;) {
      const len = v.getUint32(p), end=p+8+len, name=tag(p+4)
      if (end + 4 > n || name === 'IHDR' && p !== 8) return false
      let crc=0xffffffff
      for(let i=p+4;i<end;i++) crc=crcTable[(crc^b[i]!)&255]!^(crc>>>8)
      if(((crc^0xffffffff)>>>0)!==v.getUint32(end)) return false
      if (name === 'IDAT' && len > 0) image = true
      if (name === 'IEND') return image && !len && end+4 === n
      p=end+4
    }
    return false
  }
  if (mime === 'image/jpeg') {
    // Walk actual markers, skipping opaque APP/EXIF payloads. In scan data
    // FF00 is a byte, FFD0..D7 are restart markers; other markers end a scan.
    let p=2, scan=false, frame=false, seenScan=false
    while (p<n) {
      if (scan) {
        p=b.indexOf(0xff,p)
        if(p<0) return false
      }
      if(b[p++]!==0xff) return false
      while(p<n && b[p]===0xff) ++p
      const m=b[p++]
      if(m===undefined) return false
      if(scan && (m===0 || m>=0xd0 && m<=0xd7)) continue
      if(m===0xd9) return frame && seenScan
      scan=false
      if(m===0x01) continue
      if(m===0 || m>=0xd0&&m<=0xd8 || p+2>n) return false
      const len=v.getUint16(p)
      if(len<2 || p+len>n) return false
      if(m>=0xc0&&m<=0xcf&&![0xc4,0xc8,0xcc].includes(m)) {
        if(len<8 || !v.getUint16(p+3) || !v.getUint16(p+5)) return false
        frame=true
      }
      if(m===0xda) {
        if(!frame || len<6) return false
        scan=true;seenScan=true
      }
      p+=len
    }
    return false
  }
  if (mime === 'image/webp') {
    if(n<20 || v.getUint32(4,true)+8!==n) return false
    let image=false
    for(let p=12,count=0;p+8<=n&&++count<=65536;) {
      const len=v.getUint32(p+4,true),name=tag(p)
      if(name==='VP8 ' && len>=10 || name==='VP8L' && len>=5 || name==='ANMF' && len>=24) image=true
      p+=8+len+(len%2)
      if(p===n) return image
    }
    return false
  }
  if(mime==='image/gif') {
    if(n<14||!v.getUint16(6,true)||!v.getUint16(8,true)) return false
    const palette=(packed:number)=>packed&128 ? 3*(1<<((packed&7)+1)) : 0
    let image=false,p=13+palette(b[10]!)
    while(p<n) {
      const t=b[p++]
      if(t===0x3b) return image && p===n
      if(t===0x21) p++ // extension label
      else if(t===0x2c) {
        if(p+9>n || !v.getUint16(p+4,true) || !v.getUint16(p+6,true)) return false
        p+=9+palette(b[p+8]!)
        if(p>=n || b[p]!<2 || b[p]!>8) return false
        p++;image=true
      } else return false
      while(p<n && b[p]) p+=1+b[p]!
      if(p>=n) return false
      p++
    }
    return false
  }
  if(mime==='image/bmp') return n>=26 && v.getUint32(2,true)===n && v.getUint32(10,true)>=14 && v.getUint32(10,true)<n
  if(mime==='image/avif') {
    let meta=false,data=false
    for(let p=0,count=0;p+8<=n && ++count<=65536;) {
      let len=v.getUint32(p), header=8
      const name=tag(p+4)
      if(len===1) { if(p+16>n) return false; len=Number(v.getBigUint64(p+8));header=16 }
      if(len===0) { if(!confirmedLength) return false;len=n-p }
      if(len<header || len>n-p) return false
      if(name==='meta' && len>=header+4) meta=true
      if(name==='mdat' && len>header) data=true
      p+=len
      if(p===n) return meta && data
    }
  }
  return false
}
