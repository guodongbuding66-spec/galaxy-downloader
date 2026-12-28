'use client'

import { Component, type ReactNode } from 'react'
import type { Locale } from '@/lib/i18n/config'

type FailureProps = { children?: ReactNode; fallback?: ReactNode }

/** A rejected client-only lazy module must not unmount the entire document.
 * Optional services use the empty fallback; the core shell has a native retry.
 * Deliberately no automatic retry: a missing immutable chunk can stay missing. */
export class RuntimeFailureBoundary extends Component<FailureProps, { failed: boolean }> {
    state = { failed: false }

    static getDerivedStateFromError() {
        return { failed: true }
    }

    render() {
        return this.state.failed ? this.props.fallback ?? null : this.props.children
    }
}

const COPY: Record<Locale, { heading: string; description: string; reload: string }> = {
    zh: { heading: '页面组件加载失败', description: '当前页面暂时无法使用。请重新加载页面后再试一次。无需安装本地引擎。', reload: '重新加载页面' },
    'zh-tw': { heading: '頁面元件載入失敗', description: '目前頁面暫時無法使用。請重新載入頁面後再試一次。不需要安裝本機引擎。', reload: '重新載入頁面' },
    en: { heading: 'The page could not load', description: 'A page component failed to load. Reload this page to try again. You do not need to install Local Engine.', reload: 'Reload page' },
    ja: { heading: 'ページの読み込みに失敗しました', description: 'ページの一部を読み込めませんでした。ページを再読み込みして、もう一度お試しください。Local Engine のインストールは不要です。', reload: 'ページを再読み込み' },
    es: { heading: 'No se pudo cargar la página', description: 'Un componente de la página no se pudo cargar. Recarga la página para intentarlo de nuevo. No hace falta instalar Local Engine.', reload: 'Recargar página' },
    ru: { heading: 'Не удалось загрузить страницу', description: 'Не удалось загрузить один из компонентов страницы. Перезагрузите страницу и попробуйте снова. Устанавливать Local Engine не требуется.', reload: 'Перезагрузить страницу' },
}

/** Does not depend on a theme, dictionary, dialog or navigation provider:
 * those may be precisely the components that failed. */
export function CoreRuntimeRecovery({ locale }: { locale: Locale }) {
    const copy = COPY[locale] ?? COPY.en
    return (
        <main id="main-content" data-core-runtime-recovery className="mx-auto flex min-h-[100dvh] w-full min-w-0 max-w-[520px] items-center px-4 py-8 sm:px-6">
            <section role="alert" aria-labelledby="core-runtime-recovery-title" className="w-full min-w-0 rounded-xl border bg-card p-5 text-card-foreground sm:p-6">
                <p className="mb-3 text-sm font-semibold">Galaxy Downloader</p>
                <h1 id="core-runtime-recovery-title" className="break-words text-xl font-semibold leading-snug tracking-tight">{copy.heading}</h1>
                <p className="mt-3 text-sm leading-6 text-card-foreground">{copy.description}</p>
                <a href="" className="mt-5 inline-flex min-h-11 max-w-full items-center justify-center rounded-md bg-primary px-4 py-2 text-sm font-medium leading-5 text-primary-foreground">
                    {copy.reload}
                </a>
            </section>
        </main>
    )
}
