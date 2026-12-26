'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { useDictionary } from '@/i18n/client'
import { isLegacyPlaybackJob, PreviewAccessError, resolveLegacyPlaybackJob } from '@/lib/legacy-preview-resolver'
import { HlsVideoPlayer, mediaErrorCode, type PlaybackFailure } from './hls-video-player'
import { formatPreviewDiagnostic, type PreviewEvidence } from '@/lib/preview-diagnostic'

interface Props {
    src: string
    sourceUrl: string
    hls?: boolean
    poster?: string
    autoPlay?: boolean
    muted?: boolean
    className?: string
    onReparse?: () => void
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

function MediaAttempt({ hls, onRetry, onReparse, sourceUrl, mediaType, src, ...props }: Props & {
    mediaType: 'video' | 'audio'
    onRetry: () => void
}) {
    const dict = useDictionary()
    const job = isLegacyPlaybackJob(src)
    const [resolved, setResolved] = useState<{ url: string; hls: boolean } | null>(null)
    type Failure = PlaybackFailure | 'RESOLVER' | 'CANCELLED' | 'TIMEOUT'
    const [failureInfo, setFailureInfo] = useState<{ reason: Failure; evidence?: PreviewEvidence } | null>(null)
    const failure = failureInfo?.reason ?? null
    const [denial, setDenial] = useState<PreviewAccessError['code'] | null>(null)
    const element = useRef<HTMLDivElement>(null)
    const controller = useRef<AbortController | null>(null)
    const [reportState, setReportState] = useState<'hidden' | 'copied' | 'manual'>('hidden')
    const reportField = useRef<HTMLTextAreaElement>(null)
    useEffect(() => {
        if (reportState !== 'manual') return
        reportField.current?.focus()
        reportField.current?.select()
    }, [reportState])
    const fail = useCallback((reason: Failure, observed?: PreviewEvidence) => {
        setFailureInfo(previous => previous ?? { reason, evidence: observed })
    }, [])
    const mediaFail = useCallback((event: React.SyntheticEvent<HTMLMediaElement>) => {
        // Native media error codes cannot identify an HTTP response. Avoid
        // attributing another request's status/type to this playback failure.
        fail(mediaErrorCode(event.currentTarget.error?.code))
    }, [fail])
    useEffect(() => {
        if (!job) return
        const attempt = new AbortController()
        controller.current = attempt
        let observed: PreviewEvidence | undefined
        void resolveLegacyPlaybackJob(src, sourceUrl, mediaType, attempt.signal, window.location.origin, value => {
            if (!attempt.signal.aborted) observed = value
        }).then(value => {
            if (!attempt.signal.aborted) setResolved(value)
        }, error => {
            if (!attempt.signal.aborted) {
                if (error instanceof PreviewAccessError) setDenial(error.code)
                fail('RESOLVER', observed)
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
            if (media && media.readyState === HTMLMediaElement.HAVE_NOTHING) fail('TIMEOUT')
        }, 30_000)
        return () => window.clearTimeout(timer)
    }, [fail, resolvedSrc])
    const accessDenied = denial || failure === 'HTTP_401' || failure === 'HTTP_403' || failure === 'HTTP_429'
    const reason = denial ?? failure
    const stage = job && !resolvedSrc ? 'resolver' : 'media'
    const resolverReturnedPage = !accessDenied && stage === 'resolver' && failure === 'RESOLVER'
        && failureInfo?.evidence?.httpStatus === 200 && failureInfo.evidence.mime === 'html'
    const report = reason ? formatPreviewDiagnostic({
        stage, route: job ? 'job' : 'direct', playback: !resolvedSrc ? 'pending' : resolvedHls ? 'hls' : 'native',
        mediaType, reason, evidence: failureInfo?.evidence,
    }) : ''
    const copyReport = async () => {
        try {
            await navigator.clipboard.writeText(report)
            setReportState('copied')
        } catch {
            // The readonly report remains visible and manually copyable.
            setReportState('manual')
            // A second failed click does not retrigger the state effect.
            reportField.current?.focus()
            reportField.current?.select()
        }
    }
    return <div ref={element}>
        {failure ? (
            <div role="alert" className="flex min-h-28 flex-wrap items-center justify-center gap-3 bg-background p-4 text-sm text-foreground">
                <span>{denial ? dict.errors.api[denial] : accessDenied ? dict.result.previewFailureDetail[failure] : resolverReturnedPage ? dict.result.previewResolverHtml : mediaType === 'video' ? dict.result.previewLoadFailed : dict.result.previewAudioLoadFailed}</span>
                <span className="basis-full text-center text-xs text-muted-foreground" data-preview-error={reason}>
                    {!accessDenied && dict.result.previewFailureDetail[failure]} ({reason})
                </span>
                {!accessDenied && <button type="button" className="min-h-11 rounded-md border px-3 py-1.5" onClick={onRetry}>{dict.extractAudio.retry}</button>}
                <button type="button" className="min-h-11 rounded-md border px-3 py-1.5" onClick={copyReport}>{dict.result.previewCopyDiagnostic}</button>
                {reportState !== 'hidden' && <div className="min-w-0 basis-full">
                    <span role="status">{reportState === 'copied' ? dict.result.previewDiagnosticCopied : dict.result.previewDiagnosticManual}</span>
                    <textarea ref={reportField} aria-label={dict.result.previewCopyDiagnostic} className="block w-full rounded-md border p-2 font-mono text-xs" rows={6} readOnly value={report} onFocus={event => event.currentTarget.select()} />
                </div>}
                {!denial && !accessDenied && onReparse && <button type="button" className="min-h-11 rounded-md border px-3 py-1.5" onClick={onReparse}>{dict.result.previewReparse}</button>}
            </div>
        ) : !resolvedSrc ? (
            <div className="flex min-h-28 flex-wrap items-center justify-center gap-3 bg-background p-4 text-sm text-foreground">
                <span role="status">{dict.result.loading}</span>
                <button type="button" className="min-h-11 rounded-md border px-3 py-1.5" onClick={() => {
                    controller.current?.abort()
                    fail('CANCELLED')
                }}>{dict.errors.cancel}</button>
            </div>
        ) : mediaType === 'audio' ? (
            <audio src={resolvedSrc} autoPlay={props.autoPlay} className={props.className} onError={mediaFail} preload="metadata" controls />
        ) : resolvedHls ? (
            <HlsVideoPlayer {...props} src={resolvedSrc} onPlaybackError={fail} playsInline preload="metadata" controls />
        ) : (
            <video {...props} src={resolvedSrc} onError={mediaFail} playsInline preload="metadata" controls />
        )}
    </div>
}
