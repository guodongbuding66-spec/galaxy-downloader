import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const source = (path: string) => readFileSync(path, 'utf8')

describe('primary downloader presentation contracts', () => {
  it('orders labeled link intake before secondary engine onboarding without removing either', () => {
    const ui = source('src/app/[locale]/unified-downloader.tsx')
    expect(ui.indexOf('data-link-intake')).toBeLessThan(ui.indexOf('<form onSubmit={handleSubmit}'))
    expect(ui.indexOf('<form onSubmit={handleSubmit}')).toBeLessThan(ui.indexOf('<LocalEngineSetupHint className='))
    expect(ui).toMatch(/<label htmlFor="url" className="[^"]*block/)
    expect(ui).toContain('data-link-paste')
    expect(ui).toContain('data-link-paste-status')
    expect(ui).not.toContain('toast.success(dict.toast.linkFilled)')
    expect(ui).toContain('data-link-clear')
    expect(ui).toContain('data-link-parse')
    expect(ui).toContain('motion-reduce:transition-none')
  })
  it('uses real title overflow, explicit localized disclosure and independent result buttons', () => {
    const ui = source('src/components/downloader/ResultCardHeader.tsx')
    expect(ui).toContain('heading.scrollHeight > heading.clientHeight + 1')
    expect(ui).toContain('observer.disconnect()')
    expect(ui).toContain('<ResultCardHeaderContent key={props.title}')
    expect(ui).toContain('aria-expanded={expanded}')
    expect(ui).toContain('aria-controls={headingId}')
    expect(ui).toContain('motion-reduce:transition-none')
    expect(ui).toContain('onCopyShareLink')
    expect(ui).toContain('onClose')
    for (const label of ['查看完整标题', '查看完整標題', 'Show full title', 'タイトル全文を表示', 'Ver título completo', 'Показать весь заголовок']) {
      expect(ui).toContain(label)
    }
  })
  it('keeps quality settings and entire option labels available in the existing download plan', () => {
    const ui = source('src/components/downloader/AdvancedDownloadOptions.tsx')
    expect(ui).toContain('data-download-plan-summary')
    expect(ui).toContain('data-download-quality-trigger')
    expect(ui).toContain('min-h-11')
    expect(ui).toContain('data-download-toggle')
    expect(ui).toContain('onChange={(event) => onChange(event.target.checked)}')
    expect(ui).toContain('<LocalEngineDownloadCard result={result} plan={localEnginePlan} disabled={running}')
    expect(ui).toContain('startFinalExport')
  })
})
