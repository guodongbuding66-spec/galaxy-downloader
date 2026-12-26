import { escapeDocumentMarkdownLiteral } from '@/lib/document-source-url'
import type { DocumentTextScope } from '@/lib/types'

type DocumentExportInput = {
    title: string
    text: string
    markdown: string
    author?: string | null
    publishedAt?: string | null
    sourceUrl?: string | null
    textScope?: DocumentTextScope
    scopeLabel: string
}

type MetadataLabels = { author: string; published: string; source: string }

function joinLines(lines: string[]) {
    return lines.filter((line, index, all) => line || (index > 0 && all[index - 1])).join('\n')
}

/** Keep the existing metadata order and explicit body/summary boundary.
 * A summary never becomes active Markdown merely because that parser field
 * was returned; its displayed literal text must also survive the export. */
export function buildDocumentTextExports(input: DocumentExportInput, labels: MetadataLabels) {
    const { title, text, markdown, author, publishedAt, sourceUrl, textScope, scopeLabel } = input
    const exportText = joinLines([
        title.trim(), scopeLabel,
        author ? `${labels.author}: ${author}` : '',
        publishedAt ? `${labels.published}: ${publishedAt}` : '',
        sourceUrl ? `${labels.source}: ${sourceUrl}` : '', '', text,
    ])
    const safe = escapeDocumentMarkdownLiteral
    const metadataValue = (value: string) => textScope ? safe(value) : value
    const prefix = joinLines([
        `# ${metadataValue(title).trim()}`, '',
        author ? `- ${labels.author}: ${metadataValue(author)}` : '',
        publishedAt ? `- ${labels.published}: ${metadataValue(publishedAt)}` : '',
        sourceUrl ? `- ${labels.source}: ${metadataValue(sourceUrl)}` : '', '',
    ])
    const displayedText = text || markdown
    const exportedBody = textScope === 'summary' ? safe(displayedText) : markdown || (textScope ? safe(text) : text)
    return { text: exportText, markdown: `${prefix}\n${scopeLabel ? safe(scopeLabel) + '\n\n' : ''}${exportedBody}\n`, displayedText }
}
