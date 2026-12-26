import { rasterExtension, sniffRasterType } from './raster-image-file'
import { decodeStaticGif, paintStaticGif, GifDecodeError, GIF_DECODE_BUDGET_MS } from './local-static-gif'

export const FORMATS = ['image/png', 'image/jpeg', 'image/webp', 'image/bmp'] as const
export type ImageFormat = (typeof FORMATS)[number]
export const IMAGE_LIMITS = { files: 8, fileBytes: 16 * 1024 * 1024, batchBytes: 48 * 1024 * 1024, side: 8192, pixels: 16_000_000 } as const
export type Failure = 'invalid' | 'large' | 'animated' | 'unsupported' | 'batch' | 'output' | 'settings' | 'complex' | 'coverTooSmall' | 'targetUnmet'
export class ImageConversionError extends Error {
    constructor(readonly reason: Failure, readonly smallestTestedBytes?: number) { super(reason) }
}
function fail(reason: Failure): never { throw new ImageConversionError(reason) }
export function checkBatch(files: readonly Pick<File, 'size'>[]) {
    if (!files.length || files.length > IMAGE_LIMITS.files || files.reduce((sum, file) => sum + file.size, 0) > IMAGE_LIMITS.batchBytes) fail('batch')
}

function dimensions(width: number, height: number) {
    if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width <= 0 || height <= 0) fail('invalid')
    if (width > IMAGE_LIMITS.side || height > IMAGE_LIMITS.side || width * height > IMAGE_LIMITS.pixels) fail('large')
    return { width, height }
}

/** Empty text keeps dimensions; undefined means an invalid input, not a default. */
export function parseMaximumSide(input: string): number | null | undefined {
    const text = input.trim()
    if (!text) return null
    if (!/^[0-9]+$/.test(text)) return undefined
    const value = Number(text)
    return Number.isSafeInteger(value) && value >= 1 && value <= IMAGE_LIMITS.side ? value : undefined
}
export const DEFAULT_IMAGE_QUALITY = 92
export const DEFAULT_MINIMUM_TARGET_QUALITY = 60
export const MAX_TARGET_ENCODINGS = 9
export type ExactImageLayout = {
    width: number
    height: number
    mode: 'contain' | 'cover'
    allowUpscale: boolean
}
export type ImageSizeTarget = { maximumBytes: number; minimumQuality: number }
/** Optional opaque matte. Undefined keeps legacy format-specific defaults:
 * PNG/WebP retain alpha; JPEG/BMP use white. */
export type ImageConversionOptions = { maximumSide: number | null; quality: number; exact?: ExactImageLayout; target?: ImageSizeTarget; background?: string }

export function parseImageBackground(input: string): string | undefined {
    const normalized = input.trim().toLowerCase()
    return /^#[0-9a-f]{6}$/.test(normalized) ? normalized : undefined
}
export function imageBackground(format: ImageFormat, custom?: string): string | null {
    if (custom !== undefined) {
        if (typeof custom !== 'string') fail('settings')
        const color = parseImageBackground(custom)
        if (!color) fail('settings')
        return color
    }
    return format === 'image/jpeg' || format === 'image/bmp' ? '#ffffff' : null
}

/** A blank size target preserves single-encode behavior. KiB is binary (1024 bytes). */
export function parseSizeTargetKiB(input: string): number | null | undefined {
    const text = input.trim()
    if (!text) return null
    if (!/^[0-9]+$/.test(text)) return undefined
    const value = Number(text)
    return Number.isSafeInteger(value) && value >= 1 && value <= IMAGE_LIMITS.batchBytes / 1024 ? value * 1024 : undefined
}
export function parseTargetMinimumQuality(input: string): number | undefined {
    const text = input.trim()
    if (!/^[0-9]+$/.test(text)) return undefined
    const value = Number(text)
    return Number.isSafeInteger(value) && value >= 1 && value <= 100 ? value : undefined
}
function validateSizeTarget(target: ImageSizeTarget, quality: number) {
    if (!Number.isSafeInteger(quality) || quality < 1 || quality > 100 ||
        !Number.isSafeInteger(target.minimumQuality) || target.minimumQuality < 1 || target.minimumQuality > quality ||
        !Number.isSafeInteger(target.maximumBytes) || target.maximumBytes < 1 || target.maximumBytes > IMAGE_LIMITS.batchBytes) fail('settings')
}

/**
 * Encode at the requested maximum quality first. If it is too large, try the
 * quality floor and refine a verified passing candidate using bounded binary
 * search. Encoder byte counts are not guaranteed monotonic: report the best
 * passing candidate actually tested, not a proof of optimality or impossibility.
 * Keep only the passing candidate and current trial, never an array of blobs.
 */
export async function fitLossyImageSize(
    encode: (quality: number) => Promise<Blob>,
    maximumQuality: number,
    target: ImageSizeTarget,
    signal: AbortSignal,
): Promise<{blob: Blob; quality: number; attempts: number}> {
    validateSizeTarget(target, maximumQuality)
    let attempts = 0, smallest = Infinity
    const trial = async (quality: number) => {
        signal.throwIfAborted()
        const blob = await encode(quality)
        signal.throwIfAborted()
        if (!blob.size) fail('output')
        ++attempts
        smallest = Math.min(smallest, blob.size)
        return {blob,quality}
    }
    {
        const upper = await trial(maximumQuality)
        if (upper.blob.size <= target.maximumBytes) return {...upper,attempts}
    }
    if (target.minimumQuality === maximumQuality) throw new ImageConversionError('targetUnmet',smallest)
    let best = await trial(target.minimumQuality)
    if (best.blob.size > target.maximumBytes) throw new ImageConversionError('targetUnmet',smallest)
    let lo = target.minimumQuality + 1, hi = maximumQuality - 1
    while (lo <= hi && attempts < MAX_TARGET_ENCODINGS) {
        const quality = Math.floor((lo + hi) / 2)
        const candidate = await trial(quality)
        if (candidate.blob.size <= target.maximumBytes) {
            best = candidate
            lo = quality + 1
        } else hi = quality - 1
    }
    signal.throwIfAborted()
    return {...best,attempts}
}

/** Both dimensions are required and output allocation has the same pixel cap as input. */
export function parseExactImageSize(width: string, height: string) {
    const w = parseMaximumSide(width), h = parseMaximumSide(height)
    if (!w || !h || w * h > IMAGE_LIMITS.pixels) return undefined
    return { width: w, height: h }
}
export function scaledImageSize(width: number, height: number, maximumSide: number | null) {
    const size = dimensions(width, height)
    if (maximumSide === null) return size
    if (!Number.isSafeInteger(maximumSide) || maximumSide < 1 || maximumSide > IMAGE_LIMITS.side) fail('settings')
    const longest = Math.max(width, height)
    if (longest <= maximumSide) return size // a maximum is not a target to upscale to
    // Round the shorter edge to the nearest pixel, never down to zero.
    return {width: Math.max(1, Math.round(width * maximumSide / longest)),
        height: Math.max(1, Math.round(height * maximumSide / longest))}
}

type ImagePlacement = {
    width: number; height: number
    sx: number; sy: number; sw: number; sh: number
    dx: number; dy: number; dw: number; dh: number
}

function validateExactLayout(exact: ExactImageLayout) {
    if (!Number.isSafeInteger(exact.width) || !Number.isSafeInteger(exact.height) ||
        exact.width <= 0 || exact.height <= 0 || exact.width > IMAGE_LIMITS.side ||
        exact.height > IMAGE_LIMITS.side || exact.width * exact.height > IMAGE_LIMITS.pixels ||
        (exact.mode !== 'contain' && exact.mode !== 'cover') || typeof exact.allowUpscale !== 'boolean') fail('settings')
}

/**
 * Plan source and destination rectangles without allocating an intermediate image.
 * Contain rounds the scaled edges to whole pixels (at least one), placing an odd
 * spare pixel on the bottom/right. Cover crops symmetrically in source coordinates
 * and scales once to the exact output; no enlarged intermediate canvas is needed.
 */
export function exactImagePlacement(sourceWidth: number, sourceHeight: number, exact: ExactImageLayout): ImagePlacement {
    dimensions(sourceWidth, sourceHeight)
    validateExactLayout(exact)
    const {width, height, mode, allowUpscale} = exact
    if (mode === 'contain') {
        const scale = Math.min(width / sourceWidth, height / sourceHeight, allowUpscale ? Infinity : 1)
        const dw = Math.max(1, Math.min(width, Math.round(sourceWidth * scale)))
        const dh = Math.max(1, Math.min(height, Math.round(sourceHeight * scale)))
        return {width,height,sx:0,sy:0,sw:sourceWidth,sh:sourceHeight,
            dx:Math.floor((width-dw)/2),dy:Math.floor((height-dh)/2),dw,dh}
    }
    if (!allowUpscale && (width > sourceWidth || height > sourceHeight)) fail('coverTooSmall')
    const wider = sourceWidth * height > width * sourceHeight
    const sw = wider ? sourceHeight * width / height : sourceWidth
    const sh = wider ? sourceHeight : sourceWidth * height / width
    return {width,height,sx:(sourceWidth-sw)/2,sy:(sourceHeight-sh)/2,sw,sh,dx:0,dy:0,dw:width,dh:height}
}

const BMP_HEADER_BYTES = 54
function bmpLayout(width: number, height: number) {
    dimensions(width, height)
    const stride = Math.ceil(width * 3 / 4) * 4
    return { stride, dataBytes: stride * height }
}
/** Explicit, conservative 24-bit BI_RGB Windows BITMAPINFOHEADER subset.
 * Every pixel row (including 4-byte alignment padding) must be present. */
export function inspectBmp24(bytes: Uint8Array) {
    if (bytes.length < BMP_HEADER_BYTES || bytes[0] !== 0x42 || bytes[1] !== 0x4d) fail('invalid')
    const v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
    if (v.getUint32(2, true) !== bytes.length || v.getUint32(6, true) !== 0) fail('invalid')
    if (v.getUint32(14, true) !== 40 || v.getUint16(28, true) !== 24 ||
        v.getUint32(30, true) !== 0 || v.getUint32(46, true) !== 0) fail('unsupported')
    if (v.getUint16(26, true) !== 1) fail('invalid')
    const width = v.getInt32(18, true), signedHeight = v.getInt32(22, true)
    const height = Math.abs(signedHeight)
    const {stride, dataBytes} = bmpLayout(width, height)
    const offset = v.getUint32(10, true)
    const declaredDataBytes = v.getUint32(34, true)
    // No palette, additional DIB fields, embedded profile, partial rows or
    // unexplained trailing data. A gap before pixels is allowed and bounded.
    if (offset < BMP_HEADER_BYTES || offset + dataBytes !== bytes.length ||
        (declaredDataBytes !== 0 && declaredDataBytes !== dataBytes)) fail('invalid')
    return {width, height, topDown: signedHeight < 0, offset, stride}
}
/** Build a canonical complete 24-bit BMP container before writing its BGR rows. */
export function allocateBmp24(width: number, height: number) {
    const {stride, dataBytes} = bmpLayout(width, height)
    const total = BMP_HEADER_BYTES + dataBytes
    if (total > IMAGE_LIMITS.batchBytes) fail('output')
    const bytes = new Uint8Array(total)
    bytes.set([0x42, 0x4d])
    const v = new DataView(bytes.buffer)
    v.setUint32(2, total, true); v.setUint32(10, BMP_HEADER_BYTES, true)
    v.setUint32(14, 40, true); v.setInt32(18, width, true); v.setInt32(22, height, true)
    v.setUint16(26, 1, true); v.setUint16(28, 24, true)
    v.setUint32(34, dataBytes, true)
    return {bytes, stride}
}
async function encodeBmp24(ctx: CanvasRenderingContext2D, width: number, height: number, signal: AbortSignal) {
    const {bytes, stride} = allocateBmp24(width, height)
    // Read stripes instead of allocating a full extra RGBA frame. Yield
    // between stripes to let a slow device service Stop while writing rows.
    const stripeRows = Math.min(128, Math.max(1, Math.floor(262144 / width)))
    for (let y=0; y<height; y+=stripeRows) {
        signal.throwIfAborted()
        const rows = Math.min(stripeRows, height-y)
        const rgba = ctx.getImageData(0, y, width, rows).data
        for (let row=0; row<rows; ++row) {
            let src = row * width * 4
            let dst = BMP_HEADER_BYTES + (height-1-y-row) * stride
            for (let x=0; x<width; ++x) {
                // BMP stores BGR bottom-up. Fresh array padding stays zero.
                bytes[dst++] = rgba[src+2]; bytes[dst++] = rgba[src+1]; bytes[dst++] = rgba[src]
                src += 4
            }
        }
        if (y + rows < height) await new Promise<void>(resolve => setTimeout(resolve, 0))
    }
    signal.throwIfAborted()
    inspectBmp24(bytes)
    return new Blob([bytes], {type:'image/bmp'})
}

const PNG_CRC_TABLE = Uint32Array.from({length:256}, (_,n) => {
    let crc = n
    for (let i=0; i<8; ++i) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0)
    return crc >>> 0
})
function pngCrc(bytes: Uint8Array, start: number, end: number) {
    let crc = 0xffffffff
    for (let i=start; i<end; ++i) crc = (crc >>> 8) ^ PNG_CRC_TABLE[(crc ^ bytes[i]!) & 255]!
    return (crc ^ 0xffffffff) >>> 0
}

// An eXIf chunk is a TIFF profile without the JPEG APP1 identifier. Only
// the bounded IFD0 Orientation tag of type SHORT, count 1, is interpreted.
// Malformed or absent orientation is ignored; the entire profile is removed
// before native decoding so engines cannot apply it twice or disagree.
export function pngExifOrientation(profile: Uint8Array): number | undefined {
    if (profile.length < 14) return undefined
    const le=profile[0]===0x49 && profile[1]===0x49
    if (!le && !(profile[0]===0x4d && profile[1]===0x4d)) return undefined
    const v=new DataView(profile.buffer,profile.byteOffset,profile.byteLength)
    if (v.getUint16(2,le)!==42) return undefined
    const offset=v.getUint32(4,le)
    const tables: {start:number; end:number}[]=[]
    let address=offset
    // Validate linked IFD table geometry without interpreting unrelated tags.
    // Bound the chain, reject overlaps/cycles, truncation and odd TIFF offsets.
    while(address!==0){
        if(address<8 || address%2!==0 || address>profile.length-2 || tables.length>=64) return undefined
        const end=address+2+12*v.getUint16(address,le)+4
        if(end>profile.length || tables.some(t=>address<t.end && t.start<end)) return undefined
        tables.push({start:address,end})
        address=v.getUint32(end-4,le)
    }
    if(!tables.length) return undefined
    const count=v.getUint16(offset,le)
    let orientation: number | undefined
    for(let i=0;i<count;i++){
        const p=offset+2+i*12
        if(v.getUint16(p,le)!==0x0112) continue
        if(orientation!==undefined || v.getUint16(p+2,le)!==3 || v.getUint32(p+4,le)!==1) return undefined
        orientation=v.getUint16(p+8,le)
    }
    return orientation!==undefined && orientation>=1 && orientation<=8 ? orientation : undefined
}

// Native format envelopes; GIF instead goes through the complete bounded index decoder.
// Inspect before allocating a decoder/canvas; never silently flatten an animation.
export function inspectLocalImage(bytes: Uint8Array) {
    if (!bytes.length) fail('invalid')
    if (bytes.length > IMAGE_LIMITS.fileBytes) fail('large')
    const mime = sniffRasterType(bytes)
    const v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
    const tag = (at: number) => String.fromCharCode(...bytes.subarray(at, at + 4))
    if (mime === 'image/bmp') {
        const {width, height} = inspectBmp24(bytes)
        return {mime, width, height}
    }
    if (mime === 'image/png') {
        if (bytes.length < 33 || v.getUint32(8) !== 13 || tag(12) !== 'IHDR') fail('invalid')
        const size = dimensions(v.getUint32(16), v.getUint32(20))
        let dataBytes = 0
        let pngExif: {start:number;end:number;orientation:number} | undefined
        for (let p = 8, count = 0; p + 12 <= bytes.length && ++count <= 65536;) {
            const length = v.getUint32(p), name = tag(p + 4)
            if (p + 12 + length > bytes.length) fail('invalid')
            if (pngCrc(bytes,p+4,p+8+length) !== v.getUint32(p+8+length)) fail('invalid')
            if (name === 'acTL' || name === 'fcTL' || name === 'fdAT') fail('animated')
            if (name === 'eXIf') {
                if (pngExif) fail('invalid') // PNG allows at most one profile.
                pngExif={start:p,end:p+12+length,orientation:pngExifOrientation(bytes.subarray(p+8,p+8+length)) ?? 1}
            }
            if (name === 'IDAT') dataBytes += length
            if (name === 'IEND') {
                if (!dataBytes || length !== 0 || p + 12 !== bytes.length) fail('invalid')
                return { mime, ...size, ...(pngExif ? {pngExif} : {}) }
            }
            p += 12 + length
        }
        fail('invalid')
    }
    if (mime === 'image/jpeg') {
        // Browsers may decode truncated photos partially. Require a complete scan and
        // its end marker, not just the SOF dimensions, before calling the native decoder.
        let size: ReturnType<typeof dimensions> | undefined
        let inScan = false, sawScan = false
        for (let p = 2, count = 0; p + 2 <= bytes.length && ++count <= bytes.length / 2;) {
            if (inScan) {
                p = bytes.indexOf(0xff, p)
                if (p === -1 || p + 1 >= bytes.length) fail('invalid')
            }
            if (bytes[p++] !== 0xff) fail('invalid')
            while (p < bytes.length && bytes[p] === 0xff) ++p
            if (p >= bytes.length) fail('invalid')
            const marker = bytes[p++]
            if (inScan && (marker === 0 || marker >= 0xd0 && marker <= 0xd7)) continue
            inScan = false
            if (marker === 0xd9) {
                if (!sawScan || !size) fail('invalid')
                return { mime, ...size }
            }
            if (p + 2 > bytes.length) fail('invalid')
            const length = v.getUint16(p)
            if (length < 2 || p + length > bytes.length) fail('invalid')
            if (marker === 0xc0 || marker === 0xc1 || marker === 0xc2) {
                if (length < 8 || size) fail('invalid')
                size = dimensions(v.getUint16(p + 5), v.getUint16(p + 3))
            } else if (marker === 0xda) {
                if (length < 6 || !size) fail('invalid')
                inScan = sawScan = true
            }
            p += length
        }
        fail('invalid')
    }
    if (mime === 'image/webp') {
        if (v.getUint32(4, true) + 8 !== bytes.length) fail('invalid')
        let size: ReturnType<typeof dimensions> | undefined
        let extended: ReturnType<typeof dimensions> | undefined
        for (let p = 12, count = 0; p < bytes.length && ++count <= 65536;) {
            if (p + 8 > bytes.length) fail('invalid')
            const name = tag(p), length = v.getUint32(p + 4, true), d = p + 8
            const next = d + length + (length % 2)
            if (next > bytes.length) fail('invalid')
            if (name === 'ANIM' || name === 'ANMF') fail('animated')
            if (name === 'VP8X') {
                if (length !== 10 || extended) fail('invalid')
                if (bytes[d] & 2) fail('animated')
                const read24 = (i: number) => bytes[i] | (bytes[i+1] << 8) | (bytes[i+2] << 16)
                extended = dimensions(1 + read24(d+4), 1 + read24(d+7))
            } else if (name === 'VP8 ' || name === 'VP8L') {
                if (size) fail('invalid')
                if (name === 'VP8 ') {
                    if (length < 10 || bytes[d+3] !== 0x9d || bytes[d+4] !== 0x01 || bytes[d+5] !== 0x2a) fail('invalid')
                    size = dimensions(v.getUint16(d+6, true) & 0x3fff, v.getUint16(d+8, true) & 0x3fff)
                } else {
                    if (length < 5 || bytes[d] !== 0x2f) fail('invalid')
                    const bits = v.getUint32(d+1, true)
                    size = dimensions((bits & 0x3fff) + 1, ((bits >>> 14) & 0x3fff) + 1)
                }
            }
            p = next
            if (p === bytes.length && size && (!extended || (extended.width === size.width && extended.height === size.height))) return { mime, ...size }
        }
        fail('invalid')
    }
    fail('unsupported')
}

export function nextImageName(name: string, format: ImageFormat, used: Set<string>) {
    const clean = name.split(/[\\/]/).pop()?.replace(/\.[^.]*$/, '').replace(/[<>:"|?*\p{Cc}\p{Cf}]/gu, '-').replace(/[. ]+$/, '').trim()
    let stem = Array.from(clean || 'image').slice(0, 100).join('')
    if (/^(con|prn|aux|nul|conin\$|conout\$|com[1-9¹²³]|lpt[1-9¹²³])(?: *\.| *$)/i.test(stem)) stem = '_' + stem
    const ext = rasterExtension(format)!
    // Keep each exported component portable to byte-limited file systems.
    // Reserve the actual extension and duplicate suffix, and account for
    // canonical decomposition used by some file systems without splitting
    // surrogate pairs. Preserve the original spelling of retained characters.
    const encoder = new TextEncoder()
    const portableName = (suffix: string) => {
        const tail = suffix + '.' + ext
        let prefix = ''
        for (const character of stem) {
            const candidate = prefix + character + tail
            if (Math.max(encoder.encode(candidate).length, encoder.encode(candidate.normalize('NFD')).length) > 255) break
            prefix += character
        }
        return (prefix || 'image') + tail
    }
    let result = portableName('')
    for (let n = 2; used.has(result.normalize('NFC').toLowerCase()); ++n) result = portableName(' (' + n + ')')
    used.add(result.normalize('NFC').toLowerCase())
    return result
}

export async function convertLocalImage(file: File, format: ImageFormat, signal: AbortSignal,
    options: ImageConversionOptions = {maximumSide: null, quality: DEFAULT_IMAGE_QUALITY}) {
    signal.throwIfAborted()
    if (!FORMATS.includes(format) || !Number.isSafeInteger(options.quality) || options.quality < 1 || options.quality > 100) fail('settings')
    const background = imageBackground(format, options.background)
    if (options.target) {
        if (format !== 'image/jpeg' && format !== 'image/webp') fail('settings')
        validateSizeTarget(options.target,options.quality)
    }
    // Reject invalid/conflicting size options before touching the source file.
    if (options.exact) {
        if (options.maximumSide !== null) fail('settings')
        validateExactLayout(options.exact)
    } else scaledImageSize(1, 1, options.maximumSide)
    if (file.size > IMAGE_LIMITS.fileBytes) fail('large')
    const bytes = new Uint8Array(await file.arrayBuffer())
    signal.throwIfAborted()
    const canvas = document.createElement('canvas')
    let nativeUrl: string | undefined, img: HTMLImageElement | undefined, gifCanvas: HTMLCanvasElement | undefined, orientationCanvas: HTMLCanvasElement | undefined
    try {
        let original: ReturnType<typeof dimensions>
        let source: CanvasImageSource
        if (sniffRasterType(bytes) === 'image/gif') {
            const deadline=performance.now()+GIF_DECODE_BUDGET_MS
            const decoded=await decodeStaticGif(bytes,IMAGE_LIMITS,signal,deadline)
            signal.throwIfAborted()
            gifCanvas=document.createElement('canvas')
            await paintStaticGif(gifCanvas,decoded,signal,deadline)
            original=dimensions(decoded.width,decoded.height)
            source=gifCanvas
        } else {
            const info = inspectLocalImage(bytes)
            signal.throwIfAborted()
            // Retype from the signature rather than trusting the extension or OS MIME.
            const exif = info.mime==='image/png' && 'pngExif' in info ? info.pngExif : undefined
            const nativeParts=exif ? [bytes.subarray(0,exif.start),bytes.subarray(exif.end)] : [bytes]
            nativeUrl = URL.createObjectURL(new Blob(nativeParts, { type: info.mime }))
            img = new Image()
            img.src = nativeUrl
            await img.decode()
            signal.throwIfAborted()
            original = dimensions(img.naturalWidth, img.naturalHeight)
            // PNG eXIf is stripped before decoding. JPEG/WebP may still be
            // oriented by the native decoder.
            if (!(original.width === info.width && original.height === info.height) &&
                !((info.mime === 'image/jpeg' || info.mime === 'image/webp') && original.height === info.width && original.width === info.height)) fail('invalid')
            source=img
            if(exif && exif.orientation !== 1){
                const {width:w,height:h}=original,n=exif.orientation
                orientationCanvas=document.createElement('canvas')
                const oriented=dimensions(n>=5?h:w,n>=5?w:h)
                orientationCanvas.width=oriented.width;orientationCanvas.height=oriented.height
                const c=orientationCanvas.getContext('2d')
                if(!c) fail('unsupported')
                // Affine transforms on raw source pixels, all eight EXIF cases.
                switch(n){
                    case 2:c.setTransform(-1,0,0,1,w,0);break
                    case 3:c.setTransform(-1,0,0,-1,w,h);break
                    case 4:c.setTransform(1,0,0,-1,0,h);break
                    case 5:c.setTransform(0,1,1,0,0,0);break
                    case 6:c.setTransform(0,1,-1,0,h,0);break
                    case 7:c.setTransform(0,-1,-1,0,h,w);break
                    case 8:c.setTransform(0,-1,1,0,0,w);break
                }
                c.drawImage(img,0,0)
                signal.throwIfAborted()
                original=oriented
                source=orientationCanvas
            }
        }
        const placement = options.exact ? exactImagePlacement(original.width, original.height, options.exact) : undefined
        const size = placement ? {width:placement.width,height:placement.height} :
            scaledImageSize(original.width, original.height, options.maximumSide)
        canvas.width = size.width
        canvas.height = size.height
        const ctx = canvas.getContext('2d')
        if (!ctx) fail('unsupported')
        if (background !== null) { ctx.fillStyle = background; ctx.fillRect(0, 0, canvas.width, canvas.height) }
        ctx.imageSmoothingEnabled = true
        ctx.imageSmoothingQuality = 'high'
        if (placement) {
            const {sx,sy,sw,sh,dx,dy,dw,dh} = placement
            ctx.drawImage(source, sx, sy, sw, sh, dx, dy, dw, dh)
        } else ctx.drawImage(source, 0, 0, size.width, size.height)
        // The validated GIF source is no longer needed during output encoding.
        if (gifCanvas) gifCanvas.width=gifCanvas.height=0
        if (orientationCanvas) orientationCanvas.width=orientationCanvas.height=0
        const encodeAt = async (quality: number) => {
            signal.throwIfAborted()
            const blob = await new Promise<Blob | null>(resolve =>
                canvas.toBlob(resolve, format, format === 'image/png' ? undefined : quality / 100))
            signal.throwIfAborted()
            // A browser may substitute PNG for an unsupported encoder. Do
            // not treat its byte size as an eligible JPEG or WebP trial.
            if (!blob || !blob.size || blob.type !== format) fail('output')
            return blob
        }
        const fitted = options.target ? await fitLossyImageSize(encodeAt,options.quality,options.target,signal) : undefined
        const blob = fitted?.blob ?? (format === 'image/bmp' ? await encodeBmp24(ctx, size.width, size.height, signal) : await encodeAt(options.quality))
        signal.throwIfAborted()
        // Unsupported encoders can silently substitute PNG. Never mislabel that file.
        if (!blob || !blob.size || blob.type !== format || blob.size > IMAGE_LIMITS.batchBytes) fail('output')
        if (options.target && blob.size > options.target.maximumBytes) throw new ImageConversionError('targetUnmet',blob.size)
        if (sniffRasterType(new Uint8Array(await blob.slice(0, 64).arrayBuffer())) !== format) fail('output')
        signal.throwIfAborted()
        return { blob, ...size, ...(fitted ? {qualityUsed:fitted.quality} : {}) }
    } catch(error) {
        if (error instanceof GifDecodeError) fail(error.reason)
        throw error
    } finally {
        if (nativeUrl) URL.revokeObjectURL(nativeUrl)
        img?.removeAttribute('src')
        if (gifCanvas) gifCanvas.width=gifCanvas.height=0
        if (orientationCanvas) orientationCanvas.width=orientationCanvas.height=0
        canvas.width = canvas.height = 0
    }
}
