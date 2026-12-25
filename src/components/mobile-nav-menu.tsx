'use client'

import { useEffect, useState } from 'react'
import Image from 'next/image'
import { usePathname } from 'next/navigation'
import { Box, ExternalLink, HardDriveDownload, Menu, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
    Dialog,
    DialogContent,
    DialogClose,
    DialogHeader,
    DialogTitle,
    DialogTrigger,
} from '@/components/ui/dialog'
import { DeferredChangelogDialog } from '@/components/deferred-changelog-dialog'
import { DeferredLanguageSwitcher } from '@/components/deferred-language-switcher'
import { ThemeSwitcher } from '@/components/theme-switcher'
import { useDictionary } from '@/i18n/client'
import { IMAGE_COPY } from '@/lib/image-converter-copy'
import { CARGOFIT_URL, CARGOFIT_COPY } from '@/lib/related-tools'
import { i18n, type Locale } from '@/lib/i18n/config'
import { LOCAL_ENGINE_RELEASE_URL } from '@/lib/local-engine'

interface MobileNavMenuProps {
    defaultOpen?: boolean
}

const COPY: Record<string, { engine: string; other: string; settings: string; close: string }> = {
    zh: { engine: '下载 Galaxy Local Engine', other: '其他工具', settings: '设置', close: '关闭菜单' },
    'zh-tw': { engine: '下載 Galaxy Local Engine', other: '其他工具', settings: '設定', close: '關閉選單' },
    en: { engine: 'Download Galaxy Local Engine', other: 'More tools', settings: 'Settings', close: 'Close menu' },
    ja: { engine: 'Galaxy Local Engine をダウンロード', other: 'その他のツール', settings: '設定', close: 'メニューを閉じる' },
    es: { engine: 'Descargar Galaxy Local Engine', other: 'Más herramientas', settings: 'Ajustes', close: 'Cerrar menú' },
    ru: { engine: 'Скачать Galaxy Local Engine', other: 'Другие инструменты', settings: 'Настройки', close: 'Закрыть меню' },
}

export function MobileNavMenu({ defaultOpen = false }: MobileNavMenuProps) {
    const dict = useDictionary()
    const pathname = usePathname() || ''
    const firstSegment = pathname.split('/').filter(Boolean)[0]
    const locale = i18n.locales.includes(firstSegment as (typeof i18n.locales)[number])
        ? firstSegment as Locale
        : i18n.defaultLocale
    const copy = COPY[locale] || COPY.en
    const [open, setOpen] = useState(defaultOpen)

    // Dialog content is a portal, so hiding the mobile trigger at the desktop
    // breakpoint does not hide its modal backdrop or release its focus trap.
    useEffect(() => {
        const desktop = window.matchMedia('(min-width: 768px)')
        const closeAtDesktop = () => { if (desktop.matches) setOpen(false) }
        closeAtDesktop()
        desktop.addEventListener('change', closeAtDesktop)
        return () => desktop.removeEventListener('change', closeAtDesktop)
    }, [])

    return (
        <Dialog open={open} onOpenChange={setOpen}>
            <DialogTrigger asChild>
                <Button data-mobile-nav-trigger variant="ghost" size="icon" className="h-10 w-10" aria-label={dict.page.openMenuLabel}>
                    <Menu className="h-4 w-4" aria-hidden="true" />
                </Button>
            </DialogTrigger>
            <DialogContent
                showCloseButton={false}
                aria-describedby={undefined}
                onEscapeKeyDown={event => {
                    // The language menu owns Escape while focus is inside it;
                    // close that menu rather than dismissing both levels.
                    if (event.target instanceof Element && event.target.closest('[role="menu"], [aria-haspopup="menu"][aria-expanded="true"]')) event.preventDefault()
                }}
                onCloseAutoFocus={event => {
                    if (!window.matchMedia('(min-width: 768px)').matches) return
                    event.preventDefault()
                    document.querySelector<HTMLButtonElement>('header [data-theme-trigger]')?.focus()
                }}
                className="bottom-3 left-1/2 top-auto w-[calc(100%-1.5rem)] max-w-sm max-h-[calc(100dvh-1.5rem)] overflow-y-auto overscroll-contain -translate-x-1/2 translate-y-0 gap-2 rounded-md p-3"
            >
                <DialogHeader className="flex flex-row items-center justify-between gap-2">
                    <DialogTitle>{dict.page.openMenuLabel}</DialogTitle>
                    <DialogClose asChild>
                        <Button type="button" variant="ghost" size="icon" className="h-10 w-10 shrink-0" aria-label={copy.close}>
                            <X aria-hidden="true" />
                        </Button>
                    </DialogClose>
                </DialogHeader>

                <Button size="sm" className="h-9 w-full justify-start" asChild>
                    <a href={LOCAL_ENGINE_RELEASE_URL} onClick={() => setOpen(false)}>
                        <HardDriveDownload className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{copy.engine}</span>
                    </a>
                </Button>

                <section className="border-t pt-2">
                    <div className="px-1 pb-1 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">{copy.other}</div>
                    <div className="divide-y">
                        <a href={`/${locale}/image-converter`} className="block rounded px-1 py-2 text-xs font-medium hover:bg-accent focus-visible:ring-2">
                            {IMAGE_COPY[locale].title}
                        </a>
                        <a
                            href={CARGOFIT_URL}
                            target="_blank"
                            rel="noopener noreferrer"
                            onClick={() => setOpen(false)}
                            className="flex h-9 items-center gap-2 px-1 text-xs transition-colors duration-150 hover:bg-accent/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/30"
                        >
                            <Box className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
                            <span className="min-w-0 flex-1 truncate text-left">{CARGOFIT_COPY[locale].name}</span>
                            <ExternalLink className="h-3 w-3 shrink-0 text-muted-foreground" aria-hidden="true" />
                        </a>
                    </div>
                </section>

                <section className="border-t pt-2">
                    <div className="px-1 pb-1 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">{copy.settings}</div>
                    <div className="space-y-0.5">
                        <DeferredLanguageSwitcher fullWidth onNavigate={() => setOpen(false)} />
                        <ThemeSwitcher fullWidth />
                        <DeferredChangelogDialog triggerClassName="w-full justify-start" />
                    </div>
                </section>

                <Button variant="ghost" size="sm" className="h-9 w-full justify-start border-t rounded-none pt-2" asChild>
                    <a
                        href="https://github.com/guodongbuding66-spec/galaxy-downloader"
                        target="_blank"
                        rel="noopener noreferrer"
                        onClick={() => setOpen(false)}
                    >
                        <Image
                            src="/platform-icons/github.svg"
                            alt=""
                            width={14}
                            height={14}
                            aria-hidden="true"
                            className="dark:invert"
                        />
                        <span>GitHub</span>
                    </a>
                </Button>
            </DialogContent>
        </Dialog>
    )
}
