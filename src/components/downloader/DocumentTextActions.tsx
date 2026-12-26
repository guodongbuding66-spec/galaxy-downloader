'use client'

import { useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { AlertCircle, CheckCircle2, ChevronDown, Copy, Download, FileText } from 'lucide-react'
import { usePathname } from 'next/navigation'

import { Button } from '@/components/ui/button'
import { sanitizeFilename } from '@/lib/utils'
import { collectionLabels } from '@/lib/collection-labels'
import { buildDocumentTextExports } from '@/lib/document-text-export'
import type { Locale } from '@/lib/i18n/config'
import type { DocumentTextScope } from '@/lib/types'

type DocumentCopy = {
    label: string; copy: string; download: string; markdown: string; copied: string; copying: string
    failed: string; expand: string; collapse: string; fullText: string
    requested: string; downloadFailed: string; author: string; published: string; source: string
}

const COPY = {
    zh: { label: '文案 / 正文', copy: '复制文案', download: '下载文本', markdown: '下载 Markdown', copied: '已复制文案', copying: '正在复制…', failed: '复制失败，请手动选中文案。', expand: '展开全文', collapse: '收起全文', fullText: '完整文案（只读）', requested: '已请求下载 {format}。', downloadFailed: '无法准备下载，请重试。', author: '作者', published: '发布时间', source: '来源' },
    'zh-tw': { label: '文案 / 正文', copy: '複製文案', download: '下載文字', markdown: '下載 Markdown', copied: '已複製文案', copying: '正在複製…', failed: '複製失敗，請手動選取文字。', expand: '展開全文', collapse: '收合全文', fullText: '完整文字（唯讀）', requested: '已要求下載 {format}。', downloadFailed: '無法準備下載，請重試。', author: '作者', published: '發佈時間', source: '來源' },
    en: { label: 'Post / article text', copy: 'Copy text', download: 'Download text', markdown: 'Download Markdown', copied: 'Text copied', copying: 'Copying…', failed: 'Copy failed; select the text manually.', expand: 'View full text', collapse: 'Show less', fullText: 'Full text (read only)', requested: '{format} download requested.', downloadFailed: 'Could not prepare the download. Try again.', author: 'Author', published: 'Published', source: 'Source' },
    ja: { label: '投稿 / 記事テキスト', copy: 'テキストをコピー', download: 'テキストを保存', markdown: 'Markdown を保存', copied: 'コピーしました', copying: 'コピー中…', failed: 'コピーできませんでした。テキストを手動で選択してください。', expand: '全文を表示', collapse: '折りたたむ', fullText: '全文（読み取り専用）', requested: '{format} のダウンロードをリクエストしました。', downloadFailed: 'ダウンロードを準備できませんでした。もう一度お試しください。', author: '著者', published: '公開日時', source: '出典' },
    es: { label: 'Texto de la publicación', copy: 'Copiar texto', download: 'Descargar texto', markdown: 'Descargar Markdown', copied: 'Texto copiado', copying: 'Copiando…', failed: 'No se pudo copiar. Selecciona el texto manualmente.', expand: 'Ver texto completo', collapse: 'Ver menos', fullText: 'Texto completo (solo lectura)', requested: 'Se solicitó la descarga de {format}.', downloadFailed: 'No se pudo preparar la descarga. Inténtalo de nuevo.', author: 'Autor', published: 'Publicación', source: 'Fuente' },
    ru: { label: 'Текст публикации', copy: 'Копировать текст', download: 'Скачать текст', markdown: 'Скачать Markdown', copied: 'Текст скопирован', copying: 'Копирование…', failed: 'Не удалось скопировать. Выделите текст вручную.', expand: 'Показать весь текст', collapse: 'Свернуть текст', fullText: 'Полный текст (только чтение)', requested: 'Запрошена загрузка {format}.', downloadFailed: 'Не удалось подготовить загрузку. Повторите попытку.', author: 'Автор', published: 'Дата публикации', source: 'Источник' },
} satisfies Record<Locale, DocumentCopy>

function triggerTextDownload(text: string, filename: string, type = 'text/plain;charset=utf-8') {
    const blob = new Blob([text], { type })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = filename
    anchor.style.display = 'none'
    try {
        document.body.appendChild(anchor)
        anchor.click()
    } finally {
        anchor.remove()
        window.setTimeout(() => URL.revokeObjectURL(url), 0)
    }
}

/** Legacy clipboard fallback is synchronous and scoped to an explicit click.
 * Restore the current focus/selection after its temporary private control. */
function copyWithTemporarySelection(value: string) {
    const active = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const selection = document.getSelection()
    const ranges = selection ? Array.from({ length: selection.rangeCount }, (_, n) => selection.getRangeAt(n).cloneRange()) : []
    const textarea = document.createElement('textarea')
    textarea.value = value
    textarea.readOnly = true
    textarea.tabIndex = -1
    textarea.setAttribute('aria-hidden', 'true')
    textarea.style.cssText = 'position:fixed;left:0;top:0;width:1px;height:1px;opacity:0;pointer-events:none;'
    try {
        document.body.appendChild(textarea)
        textarea.focus({ preventScroll: true })
        textarea.select()
        return document.execCommand('copy')
    } catch {
        return false
    } finally {
        textarea.remove()
        if (active?.isConnected) active.focus({ preventScroll: true })
        if (selection && ranges.length && ranges.every(range => range.commonAncestorContainer.isConnected)) {
            selection.removeAllRanges()
            for (const range of ranges) selection.addRange(range)
        }
    }
}

type DocumentIdentity = object
type Feedback = { identity: DocumentIdentity; role: 'status' | 'alert'; message: string; pending?: boolean }
const ACTION_CLASS = 'h-auto min-h-11 min-w-0 max-w-full flex-[1_1_112px] whitespace-normal px-2.5 py-2 text-[13px] leading-snug [overflow-wrap:anywhere] sm:flex-none'

export function DocumentTextActions({
    title, text, markdown, author, publishedAt, sourceUrl, textScope,
}: {
    title: string
    text?: string | null
    markdown?: string | null
    author?: string | null
    publishedAt?: string | null
    sourceUrl?: string | null
    textScope?: DocumentTextScope
}) {
    const pathname = usePathname() || ''
    const locale = (pathname.split('/').filter(Boolean)[0] || 'en') as Locale
    const copy = COPY[locale] || COPY.en
    const scopeCopy = collectionLabels[locale] || collectionLabels.en
    const scopeLabel = textScope === 'body' ? scopeCopy.documentBodyScope : textScope === 'summary' ? scopeCopy.documentSummaryScope : ''
    const cleanedText = text?.trim() || ''
    const cleanedMarkdown = markdown?.trim() || ''
    const identity = useMemo(() => ({ title, cleanedText, cleanedMarkdown, author, publishedAt, sourceUrl, textScope, locale }), [title, cleanedText, cleanedMarkdown, author, publishedAt, sourceUrl, textScope, locale])
    const currentIdentity = useRef<DocumentIdentity | null>(null)
    const activeCopy = useRef<{ identity: DocumentIdentity } | null>(null)
    const [pendingIdentity, setPendingIdentity] = useState<DocumentIdentity | null>(null)
    const [expandedIdentity, setExpandedIdentity] = useState<DocumentIdentity | null>(null)
    const [feedback, setFeedback] = useState<Feedback | null>(null)
    const [selectionRequest, setSelectionRequest] = useState<{ identity: DocumentIdentity } | null>(null)
    const copyButton = useRef<HTMLButtonElement>(null)
    const manualText = useRef<HTMLTextAreaElement>(null)
    const previewId = useId()
    const expanded = expandedIdentity === identity
    const pending = pendingIdentity === identity
    const currentFeedback = feedback?.identity === identity ? feedback : null
    const statusFeedback = currentFeedback?.role === 'status' ? currentFeedback : null
    const alertFeedback = currentFeedback?.role === 'alert' ? currentFeedback : null
    const exports = useMemo(() => buildDocumentTextExports({ title, text: cleanedText, markdown: cleanedMarkdown, author, publishedAt, sourceUrl, textScope, scopeLabel }, copy), [title, cleanedText, cleanedMarkdown, author, publishedAt, sourceUrl, textScope, scopeLabel, copy])

    // Commit identity synchronously. A late rejected Clipboard API request from
    // an unmounted or replaced result may already have been dispatched by the
    // browser, but must never create a new fallback write or stale UI state.
    useLayoutEffect(() => {
        currentIdentity.current = identity
        return () => {
            if (currentIdentity.current === identity) currentIdentity.current = null
        }
    }, [identity])

    useLayoutEffect(() => {
        const target = manualText.current
        if (!expanded || selectionRequest?.identity !== identity || !target || currentIdentity.current !== identity) return
        target.focus({ preventScroll: true })
        target.setSelectionRange(0, target.value.length)
        target.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' })
    }, [expanded, identity, selectionRequest])

    if (!exports.displayedText) return null

    const handleCopy = async () => {
        if (currentIdentity.current !== identity || activeCopy.current?.identity === identity) return
        const operation = { identity }
        activeCopy.current = operation
        const isCurrent = () => currentIdentity.current === identity && activeCopy.current === operation
        const startedOnBody = document.activeElement === document.body
        setPendingIdentity(identity)
        setFeedback({ identity, role: 'status', message: copy.copying, pending: true })
        let copied = false
        try {
            if (!navigator.clipboard?.writeText) throw new Error('Clipboard API unavailable')
            await navigator.clipboard.writeText(exports.displayedText)
            copied = true
        } catch {
            if (isCurrent()) copied = copyWithTemporarySelection(exports.displayedText)
        }
        if (!isCurrent()) {
            if (activeCopy.current === operation) activeCopy.current = null
            return
        }
        activeCopy.current = null
        setPendingIdentity(null)
        if (copied) {
            setFeedback({ identity, role: 'status', message: copy.copied })
            return
        }
        setFeedback({ identity, role: 'alert', message: copy.failed })
        setExpandedIdentity(identity)
        // Do not reclaim focus if the user moved to a different control while
        // the Clipboard API was pending; the full text remains available.
        if (document.activeElement === copyButton.current || (startedOnBody && document.activeElement === document.body)) {
            setSelectionRequest({ identity })
        }
    }

    const handleDownload = (format: 'TXT' | 'Markdown') => {
        if (currentIdentity.current !== identity) return
        try {
            const extension = format === 'TXT' ? 'txt' : 'md'
            triggerTextDownload(format === 'TXT' ? exports.text : exports.markdown, `${sanitizeFilename(title)}.${extension}`, format === 'TXT' ? undefined : 'text/markdown;charset=utf-8')
            setFeedback({ identity, role: 'status', message: copy.requested.replace('{format}', format) })
        } catch {
            setFeedback({ identity, role: 'alert', message: copy.downloadFailed })
        }
    }

    return (
        <div className="min-w-0 border-y py-2.5" data-document-text-actions>
            {scopeLabel && <p className="mb-1.5 min-w-0 text-[13px] leading-5 text-muted-foreground [overflow-wrap:anywhere]">{scopeLabel}</p>}
            <div className="flex min-w-0 flex-wrap items-center gap-2">
                <Button type="button" variant="ghost" className="h-auto min-h-11 min-w-0 flex-[1_1_210px] justify-start gap-2 whitespace-normal px-2 py-1.5 text-[15px] leading-snug focus-visible:ring-inset"
                    onClick={() => { setSelectionRequest(null); setExpandedIdentity(expanded ? null : identity) }} aria-expanded={expanded} aria-controls={previewId}>
                    <FileText className="size-4 text-muted-foreground" aria-hidden="true" />
                    <span className="min-w-0 flex-1 text-left [overflow-wrap:anywhere]">
                        <span className="block font-semibold">{copy.label}</span>
                        <span className="block text-[13px] font-normal text-muted-foreground">{expanded ? copy.collapse : copy.expand}</span>
                    </span>
                    <ChevronDown className={`size-4 text-muted-foreground motion-safe:transition-transform motion-safe:duration-150 ${expanded ? 'rotate-180' : ''}`} aria-hidden="true" />
                </Button>
                <div className="flex min-w-0 flex-[1_1_300px] flex-wrap gap-1.5 sm:flex-[0_1_auto]">
                    <Button ref={copyButton} type="button" variant="outline" className={`${ACTION_CLASS} aria-disabled:opacity-60 aria-disabled:cursor-not-allowed`} aria-label={copy.copy} aria-disabled={pending || undefined} aria-busy={pending || undefined} onClick={() => void handleCopy()}>
                        <Copy className="size-4" aria-hidden="true" />{copy.copy}
                    </Button>
                    {cleanedText && <Button type="button" variant="outline" className={ACTION_CLASS} aria-label={copy.download} onClick={() => handleDownload('TXT')}>
                        <Download className="size-4" aria-hidden="true" />{copy.download}
                    </Button>}
                    <Button type="button" variant="outline" className={ACTION_CLASS} aria-label={copy.markdown} onClick={() => handleDownload('Markdown')}>
                        <Download className="size-4" aria-hidden="true" />{copy.markdown}
                    </Button>
                </div>
            </div>
            <div data-document-feedback={statusFeedback ? '' : undefined} role="status" aria-live="polite" aria-atomic="true" className={statusFeedback ? "mt-2 flex min-w-0 items-start gap-2 px-1 text-[13px] leading-5 [overflow-wrap:anywhere]" : "sr-only"}>
                {statusFeedback && <>{!statusFeedback.pending && <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-[hsl(var(--success))]" aria-hidden="true" />}<span className="min-w-0">{statusFeedback.message}</span></>}
            </div>
            <div data-document-feedback={alertFeedback ? '' : undefined} role="alert" aria-atomic="true" className={alertFeedback ? "mt-2 flex min-w-0 items-start gap-2 px-1 text-[13px] leading-5 [overflow-wrap:anywhere]" : "sr-only"}>
                {alertFeedback && <><AlertCircle className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden="true" /><span className="min-w-0">{alertFeedback.message}</span></>}
            </div>
            {expanded ? <textarea id={previewId} data-document-text-preview ref={manualText} readOnly aria-label={copy.fullText} value={exports.displayedText} rows={Math.max(3, Math.min(10, Math.ceil(exports.displayedText.length / 60)))} wrap="soft"
                className="mt-2 block w-full min-w-0 resize-y rounded-md border bg-background px-2.5 py-2 text-[15px] leading-6 text-foreground whitespace-pre-wrap [overflow-wrap:anywhere] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset" />
                : <p id={previewId} data-document-text-preview className="mt-2 line-clamp-3 whitespace-normal text-[15px] leading-6 text-muted-foreground [overflow-wrap:anywhere]">{exports.displayedText}</p>}
        </div>
    )
}
