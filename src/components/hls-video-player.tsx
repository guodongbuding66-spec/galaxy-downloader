'use client'

import { useEffect, useRef } from 'react'
import Hls from 'hls.js'
import { observedHTTPStatus, type PreviewEvidence } from '@/lib/preview-diagnostic'

export type PlaybackFailure = 'MEDIA_ABORTED' | 'MEDIA_NETWORK' | 'MEDIA_DECODE' | 'MEDIA_UNSUPPORTED' | 'MEDIA_UNKNOWN'
    | 'HLS_NETWORK' | 'HLS_DECODE' | 'HLS_UNKNOWN' | 'HTTP_401' | 'HTTP_403' | 'HTTP_429'

export function mediaErrorCode(code?: number): PlaybackFailure {
    switch (code) {
        case 1: return 'MEDIA_ABORTED'
        case 2: return 'MEDIA_NETWORK'
        case 3: return 'MEDIA_DECODE'
        case 4: return 'MEDIA_UNSUPPORTED'
        default: return 'MEDIA_UNKNOWN'
    }
}

interface HlsVideoPlayerProps {
    onPlaybackError?: (reason: PlaybackFailure, evidence?: PreviewEvidence) => void
    src: string
    autoPlay?: boolean
    muted?: boolean
    controls?: boolean
    playsInline?: boolean
    preload?: 'none' | 'metadata' | 'auto'
    poster?: string
    className?: string
}

export function HlsVideoPlayer({
    onPlaybackError,
    src,
    autoPlay = false,
    muted = false,
    controls = true,
    playsInline = true,
    preload = 'metadata',
    poster,
    className,
}: HlsVideoPlayerProps) {
    const videoRef = useRef<HTMLVideoElement | null>(null)

    useEffect(() => {
        const video = videoRef.current
        if (!video || !src) {
            return
        }

        let hls: Hls | null = null
        let mounted = true

        const cleanupVideoElement = () => {
            video.pause()
            video.removeAttribute('src')
            video.load()
        }

        if (video.canPlayType('application/vnd.apple.mpegurl')) {
            video.src = src
            return () => {
                mounted = false
                cleanupVideoElement()
            }
        }

        if (Hls.isSupported()) {
            hls = new Hls({
                enableWorker: true,
            })

            hls.on(Hls.Events.ERROR, (_event, data) => {
                if (!data.fatal || !mounted) {
                    return
                }

                // hls.js has already exhausted its own recovery policy.
                // Never loop on a fatal response (including access denial).
                const status = data.response?.code
                const reason: PlaybackFailure = status === 401 ? 'HTTP_401'
                    : status === 403 ? 'HTTP_403' : status === 429 ? 'HTTP_429'
                    : data.type === Hls.ErrorTypes.NETWORK_ERROR ? 'HLS_NETWORK'
                    : data.type === Hls.ErrorTypes.MEDIA_ERROR ? 'HLS_DECODE' : 'HLS_UNKNOWN'
                onPlaybackError?.(reason, { httpStatus: observedHTTPStatus(status) })
                hls?.destroy()
                hls = null
            })

            hls.attachMedia(video)
            hls.on(Hls.Events.MEDIA_ATTACHED, () => {
                if (!mounted || !hls) {
                    return
                }

                hls.loadSource(src)
            })

            return () => {
                mounted = false
                hls?.destroy()
                cleanupVideoElement()
            }
        }

        video.src = src

        return () => {
            mounted = false
            cleanupVideoElement()
        }
    }, [src, onPlaybackError])

    return (
        <video
            ref={videoRef}
            onError={event => onPlaybackError?.(mediaErrorCode(event.currentTarget.error?.code))}
            controls={controls}
            autoPlay={autoPlay}
            muted={muted}
            playsInline={playsInline}
            preload={preload}
            poster={poster}
            className={className}
        />
    )
}
