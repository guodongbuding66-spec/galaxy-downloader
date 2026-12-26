'use client'

import { useEffect, useRef } from 'react'
import Hls from 'hls.js'

interface HlsVideoPlayerProps {
    onPlaybackError?: () => void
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
                hls?.destroy()
                hls = null
                onPlaybackError?.()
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
            onError={onPlaybackError}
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
