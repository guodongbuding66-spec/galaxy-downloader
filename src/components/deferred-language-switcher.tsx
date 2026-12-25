'use client'

import { useState } from 'react'
import dynamic from 'next/dynamic'
import { useHydrated } from '@/lib/use-hydrated'
import { Globe, ChevronDown } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { useAppLocale, useDictionary } from '@/i18n/client'
import { getLocaleLabel } from '@/lib/i18n/locale-meta'

const LanguageSwitcher = dynamic(
    () => import('@/components/language-switcher').then((m) => m.LanguageSwitcher),
    { ssr: false }
)

interface DeferredLanguageSwitcherProps {
    onNavigate?: () => void
    compact?: boolean
    fullWidth?: boolean
    iconOnly?: boolean
}

export function DeferredLanguageSwitcher({
    onNavigate,
    compact = false,
    fullWidth = false,
    iconOnly = false,
}: DeferredLanguageSwitcherProps) {
    const currentLocale = useAppLocale()
    const dict = useDictionary()
    const [mounted, setMounted] = useState(false)
    const hydrated = useHydrated()

    if (mounted) {
        return (
            <LanguageSwitcher
                compact={compact}
                fullWidth={fullWidth}
                iconOnly={iconOnly}
                onNavigate={onNavigate}
                defaultOpen
            />
        )
    }

    return (
        <Button
            variant="ghost"
            size="sm"
            onClick={() => setMounted(true)}
            disabled={!hydrated}
            aria-busy={!hydrated}
            className={cn(
                'flex min-h-10 items-center gap-2 text-sm',
                compact && 'h-10 max-w-[8rem] gap-1.5 px-2.5',
                iconOnly && 'h-10 w-10 p-0',
                fullWidth && 'w-full justify-between'
            )}
            aria-label={iconOnly ? dict.page.switchLanguageLabel : getLocaleLabel(currentLocale)}
            aria-haspopup="menu"
        >
            <Globe className="h-4 w-4" aria-hidden="true" />
            {iconOnly ? (
                <span className="sr-only">{dict.page.switchLanguageLabel}</span>
            ) : compact ? (
                <span className="max-w-[5.5rem] truncate">{getLocaleLabel(currentLocale)}</span>
            ) : (
                <>
                    <span>{getLocaleLabel(currentLocale)}</span>
                    <ChevronDown className="h-4 w-4" aria-hidden="true" />
                </>
            )}
        </Button>
    )
}
