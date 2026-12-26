import type { Dictionary } from '@/lib/i18n/types'
import { MediaAccessRestrictionError } from '@/lib/media-download-access'
import { IncompleteMediaError, MediaSizeLimitError } from '@/lib/whole-media-response'

export function localizedMediaToolError(error: unknown, dict: Dictionary): string | undefined {
    if (error instanceof IncompleteMediaError) return dict.extractAudio.errorIncomplete
    if (error instanceof MediaAccessRestrictionError) return dict.extractAudio.errorRestricted
    if (error instanceof MediaSizeLimitError) return dict.errors.fileTooLarge
    return undefined
}
