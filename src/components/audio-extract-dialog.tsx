'use client'

import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ChangeEvent, type DragEvent } from 'react'

import { AlertCircle, CheckCircle2, Loader2, Music } from 'lucide-react'
import * as Tabs from '@radix-ui/react-tabs'

import { FileExtractPanel } from '@/components/audio-tool/file-extract-panel'
import { MergePanel } from '@/components/audio-tool/merge-panel'
import { ResultAutoExtractPanel } from '@/components/audio-tool/result-auto-extract-panel'
import type { AudioExtractTask, AudioToolStage, ExtractMode, ResultTaskAction } from '@/components/audio-tool/types'
import { getResultMediaActions } from '@/components/downloader/result-card-visibility'
import { Button } from '@/components/ui/button'
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog'
import { Progress } from '@/components/ui/progress'
import { useFFmpeg, type FFmpegStatus, type FFmpegOutcome } from '@/hooks/use-ffmpeg'
import { useDictionary } from '@/i18n/client'
import { isApiRequestError, resolveApiErrorMessage } from '@/lib/api-errors'
import { toast } from '@/lib/deferred-toast'
import { requestUnifiedParse } from '@/lib/unified-parse'
import { fetchMediaResource } from '@/lib/media-download-access'
import { readCompleteMediaBlob } from '@/lib/whole-media-response'
import { localizedMediaToolError } from '@/lib/media-tool-errors'
import { cn, downloadFile, formatBytes, sanitizeFilename } from '@/lib/utils'

interface AudioExtractDialogProps {
    open: boolean
    onOpenChange: (open: boolean) => void
    entry?: 'toolbar' | 'result'
    autoExtractTask?: AudioExtractTask | null
}

const MAX_VIDEO_FILE_SIZE = 500 * 1024 * 1024
const MAX_AUDIO_FILE_SIZE = 100 * 1024 * 1024
const MAX_TOTAL_MERGE_SIZE = 800 * 1024 * 1024

const SUPPORTED_VIDEO_TYPES = new Set([
    'video/mp4',
    'video/webm',
    'video/quicktime',
    'video/x-matroska',
    'video/avi',
    'video/mpeg',
])

const SUPPORTED_AUDIO_TYPES = new Set([
    'audio/mpeg',
    'audio/mp3',
    'audio/aac',
    'audio/x-aac',
    'audio/wav',
    'audio/x-wav',
    'audio/wave',
    'audio/ogg',
    'audio/flac',
    'audio/x-flac',
    'audio/mp4',
    'audio/x-m4a',
])

const VIDEO_EXTENSIONS = new Set(['mp4', 'webm', 'mov', 'mkv', 'avi', 'mpeg', 'mpg'])
const AUDIO_EXTENSIONS = new Set(['mp3', 'aac', 'wav', 'ogg', 'flac', 'm4a'])
const PROCESSING_STATUSES = new Set<FFmpegStatus>([
    'loading',
    'downloading',
    'converting',
    'reading-video',
    'reading-audio',
    'merging',
])

function getFileExtension(file: File): string {
    const match = /\.([a-z0-9]+)$/i.exec(file.name)
    return match?.[1]?.toLowerCase() ?? ''
}

function isSupportedVideoFile(file: File): boolean {
    const extension = getFileExtension(file)
    if (VIDEO_EXTENSIONS.has(extension)) {
        return true
    }

    return !!file.type && (SUPPORTED_VIDEO_TYPES.has(file.type) || file.type.startsWith('video/'))
}

function isSupportedAudioFile(file: File): boolean {
    const extension = getFileExtension(file)
    if (AUDIO_EXTENSIONS.has(extension)) {
        return true
    }

    return !!file.type && (SUPPORTED_AUDIO_TYPES.has(file.type) || file.type.startsWith('audio/'))
}

function getExtensionFromUrl(url: string): string | null {
    try {
        const pathname = new URL(url).pathname
        const match = /\.([a-z0-9]+)$/i.exec(pathname)
        return match?.[1]?.toLowerCase() ?? null
    } catch {
        return null
    }
}

function getExtensionFromContentType(contentType: string | null, fallback: string): string {
    const normalized = contentType?.split(';')[0]?.trim().toLowerCase() ?? ''

    if (!normalized) {
        return fallback
    }

    const extensionMap: Record<string, string> = {
        'video/mp4': 'mp4',
        'video/webm': 'webm',
        'video/quicktime': 'mov',
        'video/x-matroska': 'mkv',
        'video/avi': 'avi',
        'audio/mpeg': 'mp3',
        'audio/mp3': 'mp3',
        'audio/mp4': 'm4a',
        'audio/x-m4a': 'm4a',
        'audio/aac': 'aac',
        'audio/x-aac': 'aac',
        'audio/wav': 'wav',
        'audio/x-wav': 'wav',
        'audio/ogg': 'ogg',
        'audio/flac': 'flac',
        'audio/x-flac': 'flac',
    }

    return extensionMap[normalized] ?? fallback
}

function resolveResultTaskAction(task: AudioExtractTask | null | undefined): ResultTaskAction | null {
    if (!task) {
        return null
    }

    if (task.action) {
        return task.action
    }

    const actions = getResultMediaActions({
        mediaActions: task.mediaActions,
        videoDownloadUrl: task.videoUrl,
        audioDownloadUrl: task.audioUrl,
    })

    if (actions.videoAction === 'merge-then-download') {
        return 'merge-video'
    }

    if (actions.audioAction === 'extract-audio') {
        return 'extract-audio'
    }

    return null
}

function taskIdentity(task: AudioExtractTask | null | undefined) {
    return task ? JSON.stringify([
        task.action, task.mediaActions?.video, task.mediaActions?.audio,
        task.audioUrl, task.videoUrl, task.sourceUrl, task.title,
    ]) : null
}

// A controlled close/reopen or a change of result identity is a new session.
// Keying the task owner gives React fresh state immediately instead of
// clearing old state later in an exit-animation effect.
export function AudioExtractDialog(props:AudioExtractDialogProps) {
    const key=JSON.stringify([props.open,props.entry??'toolbar',taskIdentity(props.autoExtractTask)])
    return <AudioExtractDialogSession key={key} {...props}/>
}

function AudioExtractDialogSession({
    open,
    onOpenChange,
    entry = 'toolbar',
    autoExtractTask = null,
}: AudioExtractDialogProps) {
    const dict = useDictionary()
    const extractFileInputId = useId()
    const mergeVideoInputId = useId()
    const mergeAudioInputId = useId()
    const [mode, setMode] = useState<ExtractMode>('file')
    const [selectedFile, setSelectedFile] = useState<File | null>(null)
    const [mergeVideoFile, setMergeVideoFile] = useState<File | null>(null)
    const [mergeAudioFile, setMergeAudioFile] = useState<File | null>(null)
    const [stage, setStage] = useState<AudioToolStage>('idle')
    const [errorMessage, setErrorMessage] = useState('')
    // One dialog owns one operation, across parsing, remote reads and local
    // conversion. A second event in the same render cannot start a duplicate.
    const taskRef = useRef<AbortController | null>(null)
    const generationRef=useRef(0)
    const abortTask = useCallback(() => { generationRef.current+=1; taskRef.current?.abort(); taskRef.current = null }, [])
    const claimTask = useCallback(() => {
        if (taskRef.current) return null
        const controller = new AbortController()
        taskRef.current = controller
        return controller
    }, [])
    const finishTask = useCallback((controller: AbortController, outcome: FFmpegOutcome) => {
        if (!controller.signal.aborted && taskRef.current === controller) {
            setStage(outcome === 'cancelled' ? 'idle' : outcome)
        }
    }, [])
    const releaseTask = useCallback((controller: AbortController) => {
        if (taskRef.current === controller) taskRef.current = null
    }, [])
    useLayoutEffect(() => abortTask, [abortTask])
    const { status, progress, progressInfo, error, extractAudio, extractAudioFromFile, mergeVideoAndAudio, reset, cancel } = useFFmpeg()
    const resultTaskAction = resolveResultTaskAction(autoExtractTask)
    const autoTaskKey = taskIdentity(autoExtractTask)

    const ffmpegProcessing = PROCESSING_STATUSES.has(status)
    const showProgress = ffmpegProcessing
    const isBusy = stage === 'parsing' || stage === 'preparing-merge' || stage === 'direct-downloading' || stage === 'reading-file' || stage === 'fallback-extracting' || ffmpegProcessing
    const toolbarDescription = mode === 'merge'
        ? dict.audioTool.mergeDescription
        : dict.audioTool.extractDescription

    const setValidationError = useCallback((message: string) => {
        setStage('error')
        setErrorMessage(message)
        toast.error(message)
    }, [])

    const validateMergeTotalSize = useCallback((videoFile: File | null, audioFile: File | null): boolean => {
        const totalSize = (videoFile?.size ?? 0) + (audioFile?.size ?? 0)
        if (totalSize > MAX_TOTAL_MERGE_SIZE) {
            setValidationError(dict.errors.totalSizeTooLarge)
            return false
        }

        return true
    }, [dict.errors.totalSizeTooLarge, setValidationError])

    const validateExtractVideoFile = useCallback((file: File): boolean => {
        if (file.size > MAX_VIDEO_FILE_SIZE) {
            setValidationError(dict.errors.fileTooLarge)
            return false
        }

        if (file.size === 0) {
            setValidationError(dict.errors.fileEmpty)
            return false
        }

        if (!isSupportedVideoFile(file)) {
            setValidationError(dict.errors.fileFormatNotSupported)
            return false
        }

        return true
    }, [dict.errors.fileEmpty, dict.errors.fileFormatNotSupported, dict.errors.fileTooLarge, setValidationError])

    const validateMergeVideoFile = useCallback((file: File): boolean => {
        if (file.size > MAX_VIDEO_FILE_SIZE) {
            setValidationError(dict.errors.videoFileTooLarge)
            return false
        }

        if (file.size === 0) {
            setValidationError(dict.errors.fileEmpty)
            return false
        }

        if (!isSupportedVideoFile(file)) {
            setValidationError(dict.errors.fileFormatNotSupported)
            return false
        }

        return true
    }, [dict.errors.fileEmpty, dict.errors.fileFormatNotSupported, dict.errors.videoFileTooLarge, setValidationError])

    const validateMergeAudioFile = useCallback((file: File): boolean => {
        if (file.size > MAX_AUDIO_FILE_SIZE) {
            setValidationError(dict.errors.audioFileTooLarge)
            return false
        }

        if (file.size === 0) {
            setValidationError(dict.errors.fileEmpty)
            return false
        }

        if (!isSupportedAudioFile(file)) {
            setValidationError(dict.errors.audioFormatNotSupported)
            return false
        }

        return true
    }, [dict.errors.audioFileTooLarge, dict.errors.audioFormatNotSupported, dict.errors.fileEmpty, setValidationError])

    const fetchRemoteFile = useCallback(async (
        sourceUrl: string,
        fileKind: 'video' | 'audio',
        title: string, signal: AbortSignal
    ): Promise<File> => {
        const response = await fetchMediaResource(sourceUrl, {cache:'no-store',signal})
        const blob = await readCompleteMediaBlob(response, fileKind==='video'?MAX_VIDEO_FILE_SIZE:MAX_AUDIO_FILE_SIZE,signal)
        signal.throwIfAborted()

        const fallbackExtension = fileKind === 'video' ? 'mp4' : 'm4a'
        const extension = getExtensionFromUrl(sourceUrl)
            ?? getExtensionFromContentType(response.headers.get('content-type'), fallbackExtension)
        const filename = `${sanitizeFilename(title || dict.history.unknownTitle)}-${fileKind}.${extension}`

        return new File([blob], filename, {
            type: blob.type || response.headers.get('content-type') || undefined,
        })
    }, [dict.history.unknownTitle])

    const statusText = (() => {
        if (stage === 'error' || status === 'error') return errorMessage || error || dict.errors.downloadError
        if (stage === 'completed' || status === 'completed') return dict.audioTool.statusCompleted
        if (stage === 'download-started') return dict.audioTool.statusDownloadStarted
        if (stage === 'parsing') {
            return dict.audioTool.statusParsing
        }

        if (stage === 'preparing-merge' && status === 'idle') {
            return dict.audioTool.statusPreparingMerge
        }

        if (stage === 'direct-downloading') {
            return dict.audioTool.statusDirectDownloading
        }

        if (stage === 'fallback-extracting' && status === 'idle') {
            return dict.audioTool.statusFallbackExtracting
        }

        if (status === 'reading-video') {
            return dict.audioTool.statusReadingVideo
        }

        if (status === 'reading-audio') {
            return dict.audioTool.statusReadingAudio
        }

        if (status === 'merging') {
            return dict.audioTool.statusMerging
        }

        if (mode === 'merge' && status === 'idle' && !mergeVideoFile && !mergeAudioFile) {
            return dict.audioTool.statusMergeIdle
        }

        if (mode === 'file') {
            if (stage === 'reading-file' && status === 'idle') {
                return dict.audioTool.statusReadingFile
            }

            if (selectedFile && stage === 'idle' && status === 'idle') {
                return dict.audioTool.statusFileReady
            }
        }

        if (status === 'loading') {
            return dict.extractAudio.loading
        }

        if (status === 'downloading') {
            if (progressInfo?.loaded && progressInfo?.total && dict.extractAudio.downloadingWithSize) {
                return dict.extractAudio.downloadingWithSize
                    .replace('{progress}', String(Math.floor(progress)))
                    .replace('{loaded}', formatBytes(progressInfo.loaded))
                    .replace('{total}', formatBytes(progressInfo.total))
            }

            return dict.extractAudio.downloading.replace('{progress}', String(Math.floor(progress)))
        }

        if (status === 'converting') {
            return dict.extractAudio.converting.replace('{progress}', String(Math.floor(progress)))
        }

        return (entry === 'result' && resultTaskAction === 'merge-video') || mode === 'merge'
            ? dict.audioTool.statusMergeIdle
            : dict.audioTool.statusIdle
    })()

    const clearDialog = useCallback(() => {
        abortTask()
        cancel()
        setSelectedFile(null)
        setMergeVideoFile(null)
        setMergeAudioFile(null)
        setStage('idle')
        setErrorMessage('')
        setMode('file')
    }, [abortTask, cancel])

    const clearResult = useCallback(() => {
        setErrorMessage('')
        setStage('idle')
        reset()
    }, [reset])

    const runAutoExtractTask = useCallback(async (task: AudioExtractTask) => {
        const controller = claimTask()
        if (!controller) return
        const signal = controller.signal
        const finish = (outcome: FFmpegOutcome) => finishTask(controller,outcome)
        reset()
        setErrorMessage('')

        try {
            const outputTitle = task.title || dict.history.unknownTitle
            const initialTaskAction = resolveResultTaskAction(task)

            if (initialTaskAction === 'extract-audio' && task.videoUrl) {
                setStage('fallback-extracting')
                finish(await extractAudio(task.videoUrl, outputTitle))
                return
            }

            if (initialTaskAction === 'merge-video' && task.videoUrl && task.audioUrl) {
                setStage('preparing-merge')
                const [videoFile, audioFile] = await Promise.all([
                    fetchRemoteFile(task.videoUrl, 'video', outputTitle, signal),
                    fetchRemoteFile(task.audioUrl, 'audio', outputTitle, signal),
                ])
                signal.throwIfAborted()

                if (
                    !validateMergeVideoFile(videoFile)
                    || !validateMergeAudioFile(audioFile)
                    || !validateMergeTotalSize(videoFile, audioFile)
                ) {
                    return
                }

                finish(await mergeVideoAndAudio(videoFile, audioFile, outputTitle))
                return
            }

            if (!initialTaskAction && task.audioUrl) {
                setStage('direct-downloading')
                downloadFile(task.audioUrl)
                setStage('download-started')
                return
            }

            if (!initialTaskAction && task.videoUrl) {
                setStage('fallback-extracting')
                finish(await extractAudio(task.videoUrl, outputTitle))
                return
            }

            if (!task.sourceUrl?.trim()) {
                setValidationError(dict.audioTool.noAudioSource)
                return
            }

            setStage('parsing')
            const apiResult = await requestUnifiedParse(task.sourceUrl.trim(), signal)
            signal.throwIfAborted()
            const parsed = apiResult.data
            const audioDownloadUrl = parsed.downloadAudioUrl || parsed.originDownloadAudioUrl || null
            const videoDownloadUrl = parsed.downloadVideoUrl || parsed.originDownloadVideoUrl || null
            const resolvedTitle = parsed.title || parsed.desc || outputTitle
            const parsedActions = getResultMediaActions({
                mediaActions: parsed.mediaActions,
                videoDownloadUrl,
                audioDownloadUrl,
            })
            const resolvedTaskAction = initialTaskAction
                ?? (parsedActions.videoAction === 'merge-then-download'
                    ? 'merge-video'
                    : parsedActions.audioAction === 'extract-audio'
                        ? 'extract-audio'
                        : null)

            if (!resolvedTaskAction && parsedActions.audioAction === 'direct-download' && audioDownloadUrl) {
                setStage('direct-downloading')
                downloadFile(audioDownloadUrl)
                setStage('download-started')
                return
            }

            if (resolvedTaskAction === 'merge-video') {
                if (!videoDownloadUrl || !audioDownloadUrl) {
                    setValidationError(dict.audioTool.noMergeSource)
                    return
                }

                setStage('preparing-merge')
                const [videoFile, audioFile] = await Promise.all([
                    fetchRemoteFile(videoDownloadUrl, 'video', resolvedTitle, signal),
                    fetchRemoteFile(audioDownloadUrl, 'audio', resolvedTitle, signal),
                ])
                signal.throwIfAborted()

                if (
                    !validateMergeVideoFile(videoFile)
                    || !validateMergeAudioFile(audioFile)
                    || !validateMergeTotalSize(videoFile, audioFile)
                ) {
                    return
                }

                finish(await mergeVideoAndAudio(videoFile, audioFile, resolvedTitle))
                return
            }

            if (resolvedTaskAction === 'extract-audio') {
                if (!videoDownloadUrl) {
                    setValidationError(dict.audioTool.noAudioSource)
                    return
                }

                setStage('fallback-extracting')
                finish(await extractAudio(videoDownloadUrl, resolvedTitle))
                return
            }

            if (videoDownloadUrl) {
                setStage('fallback-extracting')
                finish(await extractAudio(videoDownloadUrl, resolvedTitle))
                return
            }

            if (audioDownloadUrl) {
                setStage('direct-downloading')
                downloadFile(audioDownloadUrl)
                setStage('download-started')
                return
            }

            setValidationError(dict.audioTool.noAudioSource)
        } catch (err) {
            if (signal.aborted) return
            controller.abort() // Cancel the sibling remote track, if still reading.
            if (isApiRequestError(err)) {
                console.error('Audio tool auto parse failed', {
                    code: err.code,
                    status: err.status,
                    requestId: err.requestId,
                    details: err.details,
                })
            } else {
                console.error('Audio tool operation failed', err)
            }

            // Unknown worker/transport/API diagnostic strings are not
            // translated user copy. Keep them in diagnostics, never mix
            // English technical messages into another language.
            const resolvedMessage = localizedMediaToolError(err, dict) ??
                (isApiRequestError(err) && err.code && Object.prototype.hasOwnProperty.call(dict.errors.api,err.code)
                    ? resolveApiErrorMessage(err, dict) : dict.errors.downloadError)
            setStage('error')
            setErrorMessage(resolvedMessage)
            toast.error(dict.errors.downloadFailed, {
                description: resolvedMessage,
            })
        } finally {
            releaseTask(controller)
        }
    }, [
        claimTask,
        finishTask,
        releaseTask,
        dict,
        extractAudio,
        fetchRemoteFile,
        mergeVideoAndAudio,
        reset,
        setValidationError,
        validateMergeAudioFile,
        validateMergeTotalSize,
        validateMergeVideoFile,
    ])

    const handleExtractFileSelect = useCallback((event: ChangeEvent<HTMLInputElement>) => {
        if (taskRef.current || isBusy) return
        const file = event.target.files?.[0]
        if (!file) return

        clearResult()

        if (!validateExtractVideoFile(file)) {
            setSelectedFile(null)
            event.target.value = ''
            return
        }

        setSelectedFile(file)
    }, [validateExtractVideoFile, clearResult, isBusy])

    const handleExtractFileDrop = useCallback((event: DragEvent<HTMLDivElement>) => {
        event.preventDefault()
        event.stopPropagation()
        if (taskRef.current || isBusy) return

        const file = event.dataTransfer.files?.[0]
        if (!file) return

        clearResult()

        if (!validateExtractVideoFile(file)) {
            setSelectedFile(null)
            return
        }

        setSelectedFile(file)
    }, [validateExtractVideoFile, clearResult, isBusy])

    const handleMergeVideoSelect = useCallback((event: ChangeEvent<HTMLInputElement>) => {
        if (taskRef.current || isBusy) return
        const file = event.target.files?.[0]
        if (!file) return

        clearResult()

        if (!validateMergeVideoFile(file) || !validateMergeTotalSize(file, mergeAudioFile)) {
            event.target.value = ''
            return
        }

        setMergeVideoFile(file)
    }, [mergeAudioFile, validateMergeTotalSize, validateMergeVideoFile, clearResult, isBusy])

    const handleMergeAudioSelect = useCallback((event: ChangeEvent<HTMLInputElement>) => {
        if (taskRef.current || isBusy) return
        const file = event.target.files?.[0]
        if (!file) return

        clearResult()

        if (!validateMergeAudioFile(file) || !validateMergeTotalSize(mergeVideoFile, file)) {
            event.target.value = ''
            return
        }

        setMergeAudioFile(file)
    }, [mergeVideoFile, validateMergeAudioFile, validateMergeTotalSize, clearResult, isBusy])

    const handleMergeVideoDrop = useCallback((event: DragEvent<HTMLDivElement>) => {
        event.preventDefault()
        event.stopPropagation()
        if (taskRef.current || isBusy) return

        const file = event.dataTransfer.files?.[0]
        if (!file) return

        clearResult()

        if (!validateMergeVideoFile(file) || !validateMergeTotalSize(file, mergeAudioFile)) {
            return
        }

        setMergeVideoFile(file)
    }, [mergeAudioFile, validateMergeTotalSize, validateMergeVideoFile, clearResult, isBusy])

    const handleMergeAudioDrop = useCallback((event: DragEvent<HTMLDivElement>) => {
        event.preventDefault()
        event.stopPropagation()
        if (taskRef.current || isBusy) return

        const file = event.dataTransfer.files?.[0]
        if (!file) return

        clearResult()

        if (!validateMergeAudioFile(file) || !validateMergeTotalSize(mergeVideoFile, file)) {
            return
        }

        setMergeAudioFile(file)
    }, [mergeVideoFile, validateMergeAudioFile, validateMergeTotalSize, clearResult, isBusy])

    const handleDragOver = useCallback((event: DragEvent<HTMLDivElement>) => {
        event.preventDefault()
        event.stopPropagation()
    }, [])

    const handleClearExtractFile = useCallback(() => {
        if (taskRef.current || isBusy) return
        setSelectedFile(null)
        setErrorMessage('')
        setStage('idle')
        reset()
    }, [reset, isBusy])

    const handleClearMergeVideo = useCallback(() => {
        if (taskRef.current || isBusy) return
        setMergeVideoFile(null)
        setErrorMessage('')
        setStage('idle')
        reset()
    }, [reset, isBusy])

    const handleClearMergeAudio = useCallback(() => {
        if (taskRef.current || isBusy) return
        setMergeAudioFile(null)
        setErrorMessage('')
        setStage('idle')
        reset()
    }, [reset, isBusy])

    const handleExtractFile = async () => {
        if (taskRef.current || isBusy) return
        if (!selectedFile) {
            setValidationError(dict.errors.emptyUrl)
            return
        }
        const controller = claimTask()
        if (!controller) return
        setStage('reading-file')
        setErrorMessage('')
        try {
            finishTask(controller,await extractAudioFromFile(selectedFile, selectedFile.name.replace(/\.[^.]+$/, '')))
        } finally { releaseTask(controller) }
    }

    const handleMerge = async () => {
        if (taskRef.current || isBusy) return
        if (!mergeVideoFile) {
            setValidationError(dict.errors.noVideoSelected)
            return
        }
        if (!mergeAudioFile) {
            setValidationError(dict.errors.noAudioSelected)
            return
        }
        if (!validateMergeTotalSize(mergeVideoFile, mergeAudioFile)) return
        const controller = claimTask()
        if (!controller) return
        setStage('preparing-merge')
        setErrorMessage('')
        try {
            finishTask(controller,await mergeVideoAndAudio(mergeVideoFile, mergeAudioFile, mergeVideoFile.name.replace(/\.[^.]+$/, '')))
        } finally { releaseTask(controller) }
    }

    useEffect(() => {
        if (!open || entry !== 'result' || !autoExtractTask || !autoTaskKey) {
            return
        }

        if (stage !== 'idle' || ffmpegProcessing || status === 'completed') {
            return
        }

        const generation=generationRef.current
        const timer = window.setTimeout(() => {
            if (generationRef.current===generation) void runAutoExtractTask(autoExtractTask)
        }, 0)

        return () => window.clearTimeout(timer)
    }, [autoExtractTask, autoTaskKey, entry, ffmpegProcessing, open, runAutoExtractTask, stage, status])

    const handleDialogOpenChange = useCallback((nextOpen: boolean) => {
        if (!nextOpen) clearDialog()
        onOpenChange(nextOpen)
    }, [clearDialog, onOpenChange])

    const statusPanel = (
        <div className="rounded-md border bg-muted/30 p-3 space-y-2">
            <div className="flex items-start gap-2 text-sm">
                {(stage === 'error' || status === 'error') ? (
                    <AlertCircle className="h-4 w-4 text-destructive mt-0.5 shrink-0" />
                ) : (stage === 'completed' || status === 'completed') ? (
                    <CheckCircle2 className="h-4 w-4 text-green-600 mt-0.5 shrink-0" />
                ) : ffmpegProcessing || stage === 'parsing' || stage === 'preparing-merge' || stage === 'direct-downloading' || stage === 'reading-file' ? (
                    <Loader2 className="h-4 w-4 animate-spin mt-0.5 shrink-0" />
                ) : (
                    <Music className="h-4 w-4 text-muted-foreground mt-0.5 shrink-0" />
                )}
                <p className={(stage === 'error' || status === 'error') ? 'text-destructive' : 'text-foreground/80'}>
                    {statusText}
                </p>
            </div>

            {showProgress && (
                <Progress value={Math.floor(progress)} className="h-2" />
            )}
        </div>
    )

    return (
        <Dialog open={open} onOpenChange={handleDialogOpenChange}>
            <DialogContent
                closeLabel={dict.audioTool.closeButton}
                className="flex max-h-[calc(100vh-2rem)] max-w-2xl flex-col overflow-hidden p-4 sm:max-h-[90vh] sm:p-6"
                onInteractOutside={(event) => {
                    event.preventDefault()
                }}
            >
                <DialogHeader>
                    <DialogTitle>
                        {entry === 'result'
                            ? (resultTaskAction === 'merge-video'
                                ? dict.result.mergeDownloadVideo
                                : dict.extractAudio.button)
                            : dict.audioTool.title}
                    </DialogTitle>
                    <DialogDescription>
                        {entry === 'result'
                            ? (autoExtractTask?.title || autoExtractTask?.videoUrl || dict.history.unknownTitle)
                            : toolbarDescription}
                    </DialogDescription>
                </DialogHeader>

                <div
                    className="flex-1 min-h-0 overflow-y-auto pr-1"
                    style={{ paddingBottom: 'max(env(safe-area-inset-bottom), 0px)' }}
                >
                    {entry === 'result' && autoExtractTask ? (
                        <ResultAutoExtractPanel
                            task={autoExtractTask}
                            stage={stage}
                            isBusy={isBusy}
                            statusPanel={statusPanel}
                            onRetry={() => void runAutoExtractTask(autoExtractTask)}
                        />
                    ) : (
                        <Tabs.Root value={mode} onValueChange={(value) => { if (!taskRef.current && !isBusy && value!==mode) { clearResult(); setMode(value as ExtractMode) } }} className="space-y-4">
                            <Tabs.List className="grid grid-cols-2 rounded-lg bg-muted p-1">
                                <Tabs.Trigger
                                    value="file"
                                    disabled={isBusy}
                                    className={cn(
                                        'inline-flex items-center justify-center rounded-md px-3 py-1.5 text-sm font-medium transition-all',
                                        mode === 'file'
                                            ? 'bg-background text-foreground shadow-sm'
                                            : 'text-muted-foreground hover:text-foreground'
                                    )}
                                >
                                    {dict.audioTool.fileTab}
                                </Tabs.Trigger>
                                <Tabs.Trigger
                                    value="merge"
                                    disabled={isBusy}
                                    className={cn(
                                        'inline-flex items-center justify-center rounded-md px-3 py-1.5 text-sm font-medium transition-all',
                                        mode === 'merge'
                                            ? 'bg-background text-foreground shadow-sm'
                                            : 'text-muted-foreground hover:text-foreground'
                                    )}
                                >
                                    {dict.audioTool.mergeTab}
                                </Tabs.Trigger>
                            </Tabs.List>

                            <Tabs.Content value="file" className="space-y-4 focus:outline-none">
                                <FileExtractPanel
                                    selectedFile={selectedFile}
                                    inputId={extractFileInputId}
                                    isBusy={isBusy}
                                    statusPanel={statusPanel}
                                    onSelect={handleExtractFileSelect}
                                    onDrop={handleExtractFileDrop}
                                    onDragOver={handleDragOver}
                                    onClear={handleClearExtractFile}
                                    onSubmit={() => void handleExtractFile()}
                                />
                            </Tabs.Content>

                            <Tabs.Content value="merge" className="space-y-4 focus:outline-none">
                                <MergePanel
                                    mergeVideoFile={mergeVideoFile}
                                    mergeAudioFile={mergeAudioFile}
                                    videoInputId={mergeVideoInputId}
                                    audioInputId={mergeAudioInputId}
                                    isBusy={isBusy}
                                    statusPanel={statusPanel}
                                    onVideoSelect={handleMergeVideoSelect}
                                    onAudioSelect={handleMergeAudioSelect}
                                    onVideoDrop={handleMergeVideoDrop}
                                    onAudioDrop={handleMergeAudioDrop}
                                    onDragOver={handleDragOver}
                                    onClearVideo={handleClearMergeVideo}
                                    onClearAudio={handleClearMergeAudio}
                                    onSubmit={() => void handleMerge()}
                                />
                            </Tabs.Content>
                        </Tabs.Root>
                    )}
                </div>
            </DialogContent>
        </Dialog>
    )
}
