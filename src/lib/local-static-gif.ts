/** Strict standalone GIF87a/89a still-image subset. Based on the GIF89a
 * stream grammar, Appendix E (interlace), and Appendix F (variable-width LZW):
 * https://www.w3.org/Graphics/GIF/spec-gif89a.txt
 * No native GIF decoder, application extensions, partial screens or frame flattening.
 */
export type GifFailure = 'invalid' | 'large' | 'animated' | 'unsupported' | 'complex'
export class GifDecodeError extends Error {
    constructor(readonly reason: GifFailure) { super(reason) }
}
function fail(reason: GifFailure): never { throw new GifDecodeError(reason) }
export const GIF_DECODE_BUDGET_MS = 15_000
const WORK_CHUNK = 262144
const MAX_SUBBLOCKS = 131072
type GifLimits = { fileBytes: number; side: number; pixels: number }
type GifFrame = {
    width: number; height: number; interlaced: boolean; palette: Uint8Array
    transparent: number | null; blocks: Uint8Array[]; minCodeSize: number
}
export type DecodedStaticGif = {
    width: number; height: number; palette: Uint8Array; transparent: number | null
    indices: Uint8Array; rowOffsets: Uint32Array
}
function checkDeadline(signal: AbortSignal, deadline: number) {
    signal.throwIfAborted()
    if (performance.now() > deadline) fail('complex')
}

/** Walk the complete container before allocating decoded pixels. */
function readGifFrame(bytes: Uint8Array, limits: GifLimits, signal: AbortSignal, deadline: number): GifFrame {
    checkDeadline(signal, deadline)
    if (bytes.length > limits.fileBytes) fail('large')
    if (bytes.length < 14) fail('invalid')
    const header = String.fromCharCode(...bytes.subarray(0,6))
    if (header !== 'GIF87a' && header !== 'GIF89a') fail('invalid')
    const v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
    const width = v.getUint16(6,true), height = v.getUint16(8,true)
    if (!width || !height) fail('invalid')
    if (width > limits.side || height > limits.side || width * height > limits.pixels) fail('large')
    let p = 13, blockCount = 0
    function table(packed: number) {
        if (!(packed & 0x80)) return null
        const len = (2 << (packed & 7)) * 3
        if (p + len > bytes.length) fail('invalid')
        const result = bytes.subarray(p,p+len); p += len
        return result
    }
    const globalPalette = table(bytes[10])
    if (globalPalette && bytes[11] >= globalPalette.length / 3) fail('invalid')
    function subBlocks(keep: boolean) {
        const blocks: Uint8Array[] = []
        for (;;) {
            if (p >= bytes.length) fail('invalid')
            if (++blockCount > MAX_SUBBLOCKS) fail('complex')
            if ((blockCount & 4095) === 0) checkDeadline(signal, deadline)
            const n = bytes[p++]
            if (n === 0) return blocks
            if (p + n > bytes.length) fail('invalid')
            if (keep) blocks.push(bytes.subarray(p,p+n))
            p += n
        }
    }
    let frame: GifFrame | null = null
    let graphicControl = false, transparent: number | null = null
    for (let count=0; p<bytes.length; ) {
        if (++count > MAX_SUBBLOCKS) fail('complex')
        if ((count & 4095) === 0) checkDeadline(signal,deadline)
        const marker = bytes[p++]
        if (marker === 0x3b) {
            if (!frame || p !== bytes.length || graphicControl) fail('invalid')
            return frame
        }
        if (marker === 0x21) {
            if (p >= bytes.length) fail('invalid')
            const extension = bytes[p++]
            if (header !== 'GIF89a') fail('unsupported')
            if (extension === 0xfe) { subBlocks(false); continue } // inert comment
            if (extension === 0xff) {
                if (p + 12 > bytes.length || bytes[p++] !== 11) fail('invalid')
                const name = String.fromCharCode(...bytes.subarray(p,p+11))
                if (name === 'NETSCAPE2.0' || name === 'ANIMEXTS1.0') fail('animated')
                fail('unsupported') // no unknown/app-dependent rendering
            }
            if (extension !== 0xf9) fail('unsupported') // including Plain Text graphic blocks
            if (frame) fail('animated')
            if (graphicControl || p + 6 > bytes.length || bytes[p++] !== 4) fail('invalid')
            const flags = bytes[p]
            if (flags & 0xe0 || ((flags >> 2) & 7) > 3) fail('invalid')
            if (flags & 2) fail('unsupported') // user-controlled rendering
            transparent = flags & 1 ? bytes[p+3] : null
            p += 4
            if (bytes[p++] !== 0) fail('invalid')
            graphicControl = true
            continue
        }
        if (marker !== 0x2c) fail('invalid')
        if (frame) fail('animated')
        if (p + 9 > bytes.length) fail('invalid')
        const left = v.getUint16(p,true), top = v.getUint16(p+2,true)
        const w = v.getUint16(p+4,true), h = v.getUint16(p+6,true), packed = bytes[p+8]
        p += 9
        if (!w || !h || left+w > width || top+h > height || packed & 0x18) fail('invalid')
        // The background semantics of partial logical screens differ between
        // renderers; do not claim a visually equivalent still for those.
        if (left || top || w !== width || h !== height) fail('unsupported')
        const palette = table(packed) || globalPalette
        if (!palette || (transparent !== null && transparent >= palette.length / 3)) fail('invalid')
        if (p >= bytes.length) fail('invalid')
        const minCodeSize = bytes[p++]
        if (minCodeSize < 2 || minCodeSize > 8) fail('invalid')
        const blocks = subBlocks(true)
        if (blocks.length === 0) fail('invalid')
        frame = {width,height,interlaced: Boolean(packed & 0x40),palette,transparent,blocks,minCodeSize}
        graphicControl = false
    }
    fail('invalid') // no trailer
}

/** GIF LZW dictionary, bounded to 4096 entries and the exact pixel count.
 * Decompress indices into one byte per pixel; expand to RGBA in canvas stripes later.
 */
export async function decodeStaticGif(bytes: Uint8Array, limits: GifLimits, signal: AbortSignal,
    deadline = performance.now() + GIF_DECODE_BUDGET_MS): Promise<DecodedStaticGif> {
    const frame = readGifFrame(bytes,limits,signal,deadline)
    const count = frame.width * frame.height, paletteCount = frame.palette.length / 3
    const indices = new Uint8Array(count)
    const prefix = new Uint16Array(4096), suffix = new Uint8Array(4096)
    const stack = new Uint8Array(4096)
    const clear = 1 << frame.minCodeSize, end = clear+1
    let next = end+1, width = frame.minCodeSize+1, previous = -1, first = 0
    let blockIndex = 0, offset = 0, buffer = 0, bits = 0, written = 0, codes = 0
    let sawClear = false, nextYield = WORK_CHUNK
    function readCode() {
        while (bits < width) {
            while (blockIndex < frame.blocks.length && offset === frame.blocks[blockIndex].length) {
                ++blockIndex; offset=0
            }
            if (blockIndex >= frame.blocks.length) fail('invalid')
            buffer |= frame.blocks[blockIndex][offset++] << bits
            bits += 8
        }
        const code = buffer & ((1 << width) - 1)
        buffer >>>= width; bits -= width
        return code
    }
    for (;;) {
        // Extra redundant clears or excessive data can otherwise cost work
        // without yielding any pixels. No legitimate useful dictionary
        // output needs more than a code per pixel plus clear overhead.
        if (++codes > count*2+1024) fail('complex')
        if (codes+written >= nextYield) {
            checkDeadline(signal,deadline)
            await new Promise<void>(resolve => setTimeout(resolve,0))
            checkDeadline(signal,deadline)
            nextYield = codes+written+WORK_CHUNK
        }
        const code = readCode()
        if (code === clear) {
            sawClear = true; next=end+1; width=frame.minCodeSize+1; previous=-1
            continue
        }
        if (!sawClear) fail('invalid')
        if (code === end) {
            if (written !== count) fail('invalid')
            // Only the unavoidable final partial byte may remain. No
            // appended full bytes/code stream are silently ignored.
            while (blockIndex<frame.blocks.length && offset===frame.blocks[blockIndex].length) {
                ++blockIndex;offset=0
            }
            if (blockIndex !== frame.blocks.length || bits >= 8) fail('invalid')
            break
        }
        if (previous === -1) {
            if (code >= clear || code >= paletteCount || written >= count) fail('invalid')
            indices[written++] = code; first=code; previous=code
            continue
        }
        let current = code, depth=0
        if (current === next && next < 4096) {
            // KwKwK: the only legal not-yet-defined code.
            stack[depth++] = first; current=previous
        } else if (current >= next) fail('invalid')
        while (current >= clear) {
            if (current <= end || current >= next || depth >= stack.length || prefix[current] >= current) fail('invalid')
            stack[depth++] = suffix[current]
            current = prefix[current]
        }
        if (current >= paletteCount || depth >= stack.length) fail('invalid')
        first=current;stack[depth++]=current
        if (written+depth > count) fail('invalid')
        while (depth) {
            const value=stack[--depth]
            if (value >= paletteCount) fail('invalid')
            indices[written++]=value
        }
        if (next < 4096) {
            prefix[next]=previous; suffix[next]=first
            if (++next === (1<<width) && width<12) ++width
        } // full dictionaries remain usable until a deferred clear
        previous=code
    }
    checkDeadline(signal,deadline)
    const rowOffsets = new Uint32Array(frame.height)
    if (frame.interlaced) {
        let row=0
        for (const [start,step] of [[0,8],[4,8],[2,4],[1,2]]) {
            for (let y=start;y<frame.height;y+=step) rowOffsets[y] = row++ * frame.width
        }
        if (row !== frame.height) fail('invalid')
    } else for (let y=0;y<frame.height;++y) rowOffsets[y]=y*frame.width
    return {width:frame.width,height:frame.height,palette:frame.palette,transparent:frame.transparent,indices,rowOffsets}
}

/** Fill a canvas from validated indices only, preserving binary alpha. */
export async function paintStaticGif(canvas: HTMLCanvasElement, gif: DecodedStaticGif,
    signal: AbortSignal, deadline: number) {
    checkDeadline(signal,deadline)
    canvas.width=gif.width;canvas.height=gif.height
    const ctx=canvas.getContext('2d')
    if (!ctx) fail('unsupported')
    const rowsPerStripe = Math.min(128, Math.max(1, Math.floor(WORK_CHUNK/gif.width)))
    for (let y=0;y<gif.height;y+=rowsPerStripe) {
        checkDeadline(signal,deadline)
        const rows=Math.min(rowsPerStripe,gif.height-y)
        const im=ctx.createImageData(gif.width,rows)
        let out=0
        for (let row=0;row<rows;++row) {
            const from=gif.rowOffsets[y+row]
            for (let x=0;x<gif.width;++x) {
                const index=gif.indices[from+x]
                if (index !== gif.transparent) {
                    im.data[out]=gif.palette[index*3];im.data[out+1]=gif.palette[index*3+1]
                    im.data[out+2]=gif.palette[index*3+2];im.data[out+3]=255
                }
                out+=4
            }
        }
        ctx.putImageData(im,0,y)
        if (y+rows<gif.height) await new Promise<void>(resolve=>setTimeout(resolve,0))
    }
    checkDeadline(signal,deadline)
}
