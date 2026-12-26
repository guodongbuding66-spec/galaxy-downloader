import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

function source(path: string): string {
  return readFileSync(resolve(process.cwd(), path), 'utf8')
}

describe('downloader Local Engine onboarding UI', () => {
  it('offers online parsing independently from optional Local Engine features', () => {
    const downloader = source('src/app/[locale]/unified-downloader.tsx')
    const setup = source('src/components/downloader/LocalEngineSetupHint.tsx')
    expect(downloader).toContain('直接粘贴公开链接即可尝试在线解析')
    expect(downloader).toContain('部分平台和本机下载功能可配合 Galaxy Local Engine 使用')
    expect(downloader).not.toContain('首次使用请先下载并打开 Galaxy Local Engine')
    expect(setup).toContain('可直接在线解析公开链接')
    expect(setup).toContain('下载引擎')
    expect(setup).toContain('打开引擎')
  })

  it('shows an explicit clear-link action next to parse instead of only an icon in the input', () => {
    const downloader = source('src/app/[locale]/unified-downloader.tsx')
    expect(downloader).toContain("clearInput: '清空链接'")
    expect(downloader).toContain('{workbenchCopy.clearInput}')
    expect(downloader).toMatch(/variant="ghost"\s+data-link-clear/)
  })

  it('keeps the four-step guide and explicit optional Local Engine installation links', () => {
    const quickStart = source('src/components/downloader/QuickStartCard.tsx')
    expect(quickStart).toContain("title: '四步轻松下载'")
    expect(quickStart).toContain("engineTitle: '按需安装并打开本地引擎（可选）'")
    expect(quickStart).toContain('公开链接可跳过此步，直接在线解析')
    for (const optional of ['（選用）', '(optional)', '（任意）', '(opcional)', '(необязательно)']) {
      expect(quickStart).toContain(optional)
    }
    expect(quickStart).toContain('href={LOCAL_ENGINE_RELEASE_URL}')
    expect(quickStart).toContain('href="galaxy-downloader://open"')
    expect(quickStart).toContain("open: '打开引擎'")
  })
})
