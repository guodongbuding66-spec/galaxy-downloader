import { describe, expect, it } from 'vitest'
import { buildDocumentTextExports } from '@/lib/document-text-export'
import { escapeDocumentMarkdownLiteral as literal } from '@/lib/document-source-url'

const labels = { author: '作者', published: '发布时间', source: '来源' }
const base = { title: 'Title [literal]', text: 'Body *literal*\n第二行', markdown: '## Confirmed\n\nBody', author: 'A & B', publishedAt: '2026-12-26', sourceUrl: 'https://example.invalid/article', scopeLabel: '已提取公开静态正文', textScope: 'body' as const }

describe('single document text export', () => {
    it('preserves Unicode, original metadata order and verified structured Markdown', () => {
        const output = buildDocumentTextExports(base, labels)
        expect(output.text).toEqual('Title [literal]\n已提取公开静态正文\n作者: A & B\n发布时间: 2026-12-26\n来源: https://example.invalid/article\n\nBody *literal*\n第二行')
        expect(output.markdown).toContain(`# ${literal(base.title)}\n\n- 作者: ${literal(base.author)}`)
        expect(output.markdown).toContain(`- 来源: ${literal(base.sourceUrl)}`)
        expect(output.markdown).toContain('## Confirmed\n\nBody\n')
        expect(output.displayedText).toBe(base.text)
    })
    it('never substitutes unverified Markdown for the confirmed literal summary', () => {
        const summary = { ...base, textScope: 'summary' as const, scopeLabel: '仅摘要', markdown: 'UNVERIFIED *[link](https://example.invalid)*' }
        const output = buildDocumentTextExports(summary, labels)
        expect(output.markdown).not.toContain('UNVERIFIED')
        expect(output.markdown.endsWith(`仅摘要\n\n${literal(base.text)}\n`)).toBe(true)
        expect(output.text).toContain('仅摘要\n')
    })
    it('does not drop the only displayed text when the summary contains Markdown alone', () => {
        const markdown = 'Literal *[link](https://example.invalid)* & <tag> 精确'
        const output = buildDocumentTextExports({ ...base, textScope: 'summary', scopeLabel: '仅摘要', text: '', markdown }, labels)
        expect(output.displayedText).toBe(markdown)
        expect(output.markdown.endsWith(`仅摘要\n\n${literal(markdown)}\n`)).toBe(true)
        expect(output.markdown).not.toContain('(https://example.invalid)*')
    })
    it('keeps existing unscoped generated Markdown and optional metadata omission', () => {
        const output = buildDocumentTextExports({ title: 'Caption', text: 'text', markdown: '# Preserved', scopeLabel: '' }, { author: 'Author', published: 'Published', source: 'Source' })
        expect(output.text).toBe('Caption\n\ntext')
        expect(output.markdown).toBe('# Caption\n\n# Preserved\n')
    })
})
