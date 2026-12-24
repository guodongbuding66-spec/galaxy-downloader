/** Only inert raster files are accepted as direct image resources. A file
 * suffix or declared MIME alone is never evidence of a matching image. */
export const SAFE_RASTER_CONTENT_TYPES = new Set([
    'image/jpeg', 'image/jpg', 'image/png', 'image/apng',
    'image/gif', 'image/webp', 'image/avif', 'image/bmp',
])
export const MAX_RASTER_BYTES = 32 * 1024 * 1024
export const RASTER_SNIFF_BYTES = 64
export const RASTER_PROBE_LIMITS = { maxReads: 128, maxReadTimeMs: 5_000 }
export const RASTER_ACCEPT = 'image/avif,image/webp,image/apng,image/png,image/jpeg,image/gif,image/bmp;q=0.9'

const EXTENSIONS: Record<string, string> = {
    'image/jpeg': 'jpg', 'image/png': 'png', 'image/gif': 'gif',
    'image/webp': 'webp', 'image/avif': 'avif', 'image/bmp': 'bmp',
}

export function declaredRasterType(value: string): string | null {
    const mime = value.split(';')[0]!.trim().toLowerCase()
    if (!SAFE_RASTER_CONTENT_TYPES.has(mime)) return null
    return mime === 'image/jpg' ? 'image/jpeg' : mime === 'image/apng' ? 'image/png' : mime
}

export function rasterExtension(contentType: string): string | null {
    return Object.hasOwn(EXTENSIONS, contentType) ? EXTENSIONS[contentType]! : null
}

export function rasterTypeFromPath(url: URL): string | null {
    const suffix = url.pathname.match(/\.([a-z]+)$/i)?.[1]?.toLowerCase()
    switch (suffix) {
        case 'jpg': case 'jpeg': return 'image/jpeg'
        case 'png': case 'apng': return 'image/png'
        case 'gif': return 'image/gif'
        case 'webp': return 'image/webp'
        case 'avif': return 'image/avif'
        case 'bmp': return 'image/bmp'
        default: return null
    }
}

export function hasKnownRasterPath(url: URL): boolean {
    return rasterTypeFromPath(url) !== null
}

function startsWithBytes(bytes: Uint8Array, signature: number[], offset = 0): boolean {
    return bytes.length >= offset + signature.length
        && signature.every((byte, index) => bytes[offset + index] === byte)
}

export function sniffRasterType(bytes: Uint8Array): string | undefined {
    if (startsWithBytes(bytes, [0xff, 0xd8, 0xff])) return 'image/jpeg'
    if (startsWithBytes(bytes, [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])) return 'image/png'
    if (startsWithBytes(bytes, [0x47, 0x49, 0x46, 0x38, 0x37, 0x61]) || startsWithBytes(bytes, [0x47, 0x49, 0x46, 0x38, 0x39, 0x61])) return 'image/gif'
    if (startsWithBytes(bytes, [0x42, 0x4d])) return 'image/bmp'
    if (startsWithBytes(bytes, [0x52, 0x49, 0x46, 0x46]) && startsWithBytes(bytes, [0x57, 0x45, 0x42, 0x50], 8)) return 'image/webp'
    if (bytes.length >= 16 && startsWithBytes(bytes, [0x66, 0x74, 0x79, 0x70], 4)) {
        const boxSize = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(0)
        if (boxSize >= 16) {
            const brandAt = (offset: number) => String.fromCharCode(...bytes.slice(offset, offset + 4))
            const isAvif = (brand: string) => brand === 'avif' || brand === 'avis'
            if (isAvif(brandAt(8))) return 'image/avif'
            // AVIF files may advertise mif1/miaf as the major brand and AVIF
            // as a compatible brand; inspect only within the bounded ftyp box.
            for (let offset = 16; offset + 4 <= Math.min(boxSize, bytes.length); offset += 4) {
                if (isAvif(brandAt(offset))) return 'image/avif'
            }
        }
    }
    return undefined
}
