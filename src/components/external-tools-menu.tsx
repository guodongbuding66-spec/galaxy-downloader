'use client'

import { usePathname } from 'next/navigation'
import { Box, ExternalLink } from 'lucide-react'

import { Button } from '@/components/ui/button'
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogHeader,
    DialogTitle,
    DialogTrigger,
} from '@/components/ui/dialog'
import { IMAGE_COPY } from '@/lib/image-converter-copy'
import { CARGOFIT_URL, CARGOFIT_COPY } from '@/lib/related-tools'
import { i18n, type Locale } from '@/lib/i18n/config'

const COPY: Record<string, { trigger: string; title: string; description: string }> = {
    zh: { trigger: '其他工具', title: '其他工具', description: '打开同一工作流中的其他业务工具。' },
    'zh-tw': { trigger: '其他工具', title: '其他工具', description: '開啟同一工作流程中的其他業務工具。' },
    en: { trigger: 'More tools', title: 'More tools', description: 'Open other tools in this workflow.' },
    ja: { trigger: 'その他のツール', title: 'その他のツール', description: '関連する業務ツールを開きます。' },
    es: { trigger: 'Más herramientas', title: 'Más herramientas', description: 'Abre las demás herramientas de este flujo.' },
    ru: { trigger: 'Другие инструменты', title: 'Другие инструменты', description: 'Откройте другие инструменты этого процесса.' },
}

export function ExternalToolsMenu({ triggerClassName = '' }: { triggerClassName?: string }) {
    const pathname = usePathname() || ''
    const firstSegment = pathname.split('/').filter(Boolean)[0]
    const locale = i18n.locales.includes(firstSegment as (typeof i18n.locales)[number])
        ? firstSegment as Locale
        : i18n.defaultLocale
    const copy = COPY[locale] || COPY.en
    const tool = CARGOFIT_COPY[locale]

    return (
        <Dialog>
            <DialogTrigger asChild>
                <Button variant="ghost" size="xs" className={`gap-1.5 ${triggerClassName}`.trim()}>
                    <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{copy.trigger}</span>
                </Button>
            </DialogTrigger>
            <DialogContent className="max-w-md">
                <DialogHeader className="pr-7">
                    <DialogTitle>{copy.title}</DialogTitle>
                    <DialogDescription>{copy.description}</DialogDescription>
                </DialogHeader>

                <div className="divide-y border-y">
                        <a href={`/${locale}/image-converter`} className="block rounded px-1 py-2 text-xs font-medium hover:bg-accent focus-visible:ring-2">
                            {IMAGE_COPY[locale].title}
                        </a>
                    <a
                        href={CARGOFIT_URL}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="group flex min-w-0 items-start gap-2.5 px-1 py-2.5 transition-colors duration-150 hover:bg-accent/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/30"
                    >
                        <Box className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                        <span className="min-w-0 flex-1">
                            <span className="flex items-center justify-between gap-2 text-xs font-medium">
                                <span>{tool.name}</span>
                                <ExternalLink className="h-3 w-3 shrink-0 text-muted-foreground" aria-hidden="true" />
                            </span>
                            <span className="mt-0.5 block text-[11px] leading-4 text-muted-foreground">{tool.detail}</span>
                        </span>
                    </a>
                </div>
            </DialogContent>
        </Dialog>
    )
}
