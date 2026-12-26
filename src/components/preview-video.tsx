'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { useDictionary } from '@/i18n/client'
import { HlsVideoPlayer } from './hls-video-player'

interface Props {
    src: string
    hls?: boolean
    poster?: string
    autoPlay?: boolean
    muted?: boolean
    className?: string
}

export function PreviewVideo(props: Props) {
    const [attempt, setAttempt] = useState(0)
    return <VideoAttempt key={`${props.src}:${attempt}`} {...props} onRetry={() => setAttempt(n => n + 1)} />
}

function VideoAttempt({ hls, onRetry, ...props }: Props & { onRetry: () => void }) {
    const dict = useDictionary()
    const [failed, setFailed] = useState(false)
    const element = useRef<HTMLDivElement>(null)
    const fail = useCallback(() => setFailed(true), [])
    useEffect(() => {
        // Connection/worker failures do not always dispatch a media error.
        // Bound metadata startup, not playback duration or a user's pause.
        const timer = window.setTimeout(() => {
            const video = element.current?.querySelector('video')
            if (video && video.readyState === HTMLMediaElement.HAVE_NOTHING) fail()
        }, 30_000)
        return () => window.clearTimeout(timer)
    }, [fail])
    return <div ref={element}>
        {failed ? (
            <div role="alert" className="flex min-h-28 flex-wrap items-center justify-center gap-3 bg-background p-4 text-sm text-foreground">
                <span>{dict.result.previewLoadFailed}</span>
                <button type="button" className="rounded-md border px-3 py-1.5" onClick={onRetry}>{dict.extractAudio.retry}</button>
            </div>
        ) : hls ? (
            <HlsVideoPlayer {...props} onPlaybackError={fail} playsInline preload="metadata" controls />
        ) : (
            <video {...props} onError={fail} playsInline preload="metadata" controls />
        )}
    </div>
}
