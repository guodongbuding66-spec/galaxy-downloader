'use client'

import { useState } from 'react'
import dynamic from 'next/dynamic'
import { Menu } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useDictionary } from '@/i18n/client'
import { useHydrated } from '@/lib/use-hydrated'

const MobileNavMenu = dynamic(
    () => import('@/components/mobile-nav-menu').then((m) => m.MobileNavMenu),
    { ssr: false }
)

export function DeferredMobileNavMenu() {
    const dict = useDictionary()
    const [mounted, setMounted] = useState(false)
    const hydrated = useHydrated()

    if (mounted) {
        return <MobileNavMenu defaultOpen />
    }

    return (
        <Button
            data-mobile-nav-trigger
            disabled={!hydrated}
            aria-busy={!hydrated}
            variant="ghost"
            size="icon"
            className="h-10 w-10"
            onClick={() => setMounted(true)}
            aria-label={dict.page.openMenuLabel}
        >
            <Menu className="h-4 w-4" aria-hidden="true" />
        </Button>
    )
}
