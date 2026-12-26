'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { useDictionary } from '@/i18n/client'
import { isLegacyPlaybackJob, PreviewAccessError, resolveLegacyPlaybackJob } from '@/lib/legacy-preview-resolver'
import { HlsVideoPlayer } from './hls-video-player'

interface Props {
    src: string
    sourceUrl: string
    hls?: boolean
    poster?: string
    autoPlay?: boolean
    muted?: boolean
    className?: string
}

export function PreviewVideo(props: Props) {
    return <PreviewMedia {...props} mediaType="video" />
}

export function PreviewAudio(props: Props) {
    return <PreviewMedia {...props} mediaType="audio" />
}

function PreviewMedia(props: Props & { mediaType: 'video' | 'audio' }) {
    const [attempt, setAttempt] = useState(0)
    return <MediaAttempt key={`${props.src}:${props.sourceUrl}:${attempt}`} {...props} onRetry={() => setAttempt(n => n + 1)} />
}

function MediaAttempt({ hls, onRetry, sourceUrl, mediaType, src, ...props }: Props & {
    mediaType: 'video' | 'audio'
    onRetry: () => void
}) {
    const dict = useDictionary()
    const job = isLegacyPlaybackJob(src)
    const [resolved, setResolved] = useState<{ url: string; hls: boolean } | null>(null)
    const [failed, setFailed] = useState(false)
    const [denial, setDenial] = useState<PreviewAccessError['code'] | null>(null)
    const element = useRef<HTMLDivElement>(null)
    const controller = useRef<AbortController | null>(null)
    const fail = useCallback(() => setFailed(true), [])
    useEffect(() => {
        if (!job) return
        const attempt = new AbortController()
        controller.current = attempt
        void resolveLegacyPlaybackJob(src, sourceUrl, mediaType, attempt.signal).then(value => {
            if (!attempt.signal.aborted) setResolved(value)
        }, error => {
            if (!attempt.signal.aborted) {
                if (error instanceof PreviewAccessError) setDenial(error.code)
                fail()
            }
        })
        return () => attempt.abort()
    }, [src, sourceUrl, job, mediaType, fail])

    const resolvedSrc = job ? resolved?.url : src
    const resolvedHls = job ? resolved?.hls : hls
    useEffect(() => {
        if (!resolvedSrc) return
        // Bound media metadata startup, not playback duration or a user's pause.
        const timer = window.setTimeout(() => {
            const media = element.current?.querySelector<HTMLMediaElement>('video, audio')
            if (media && media.readyState === HTMLMediaElement.HAVE_NOTHING) fail()
        }, 30_000)
        return () => window.clearTimeout(timer)
    }, [fail, resolvedSrc])
    return <div ref={element}>
        {failed ? (
            <div role="alert" className="flex min-h-28 flex-wrap items-center justify-center gap-3 bg-background p-4 text-sm text-foreground">
                <span>{denial ? dict.errors.api[denial] : mediaType === 'video' ? dict.result.previewLoadFailed : dict.result.previewAudioLoadFailed}</span>
                <button type="button" className="rounded-md border px-3 py-1.5" onClick={onRetry}>{dict.extractAudio.retry}</button>
            </div>
        ) : !resolvedSrc ? (
            <div className="flex min-h-28 flex-wrap items-center justify-center gap-3 bg-background p-4 text-sm text-foreground">
                <span role="status">{dict.result.loading}</span>
                <button type="button" className="rounded-md border px-3 py-1.5" onClick={() => {
                    controller.current?.abort()
                    fail()
                }}>{dict.errors.cancel}</button>
            </div>
        ) : mediaType === 'audio' ? (
            <audio src={resolvedSrc} autoPlay={props.autoPlay} className={props.className} onError={fail} preload="metadata" controls />
        ) : resolvedHls ? (
            <HlsVideoPlayer {...props} src={resolvedSrc} onPlaybackError={fail} playsInline preload="metadata" controls />
        ) : (
            <video {...props} src={resolvedSrc} onError={fail} playsInline preload="metadata" controls />
        )}
    </div>
}
