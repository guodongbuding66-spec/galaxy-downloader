'use client'

import { useEffect, useId, useRef, useState } from 'react'
import { useTheme } from 'next-themes'
import { Button } from '@/components/ui/button'
import { Check, ChevronDown, Laptop, Moon, Sun } from 'lucide-react'
import { cn } from '@/lib/utils'
import { useAppLocale } from '@/i18n/client'
import { useHydrated } from '@/lib/use-hydrated'

interface ThemeSwitcherProps {
    compact?: boolean
    fullWidth?: boolean
}

type ThemeOption = 'light' | 'dark' | 'system'
const THEME_LABELS = {
    zh: {
        title: '主题',
        light: '浅色',
        dark: '深色',
        system: '跟随系统',
    },
    'zh-tw': {
        title: '主題',
        light: '淺色',
        dark: '深色',
        system: '跟隨系統',
    },
    en: {
        title: 'Theme',
        light: 'Light',
        dark: 'Dark',
        system: 'System',
    },
    ja: {
        title: 'テーマ',
        light: 'ライト',
        dark: 'ダーク',
        system: 'システム',
    },
    es: {
        title: 'Tema',
        light: 'Claro',
        dark: 'Oscuro',
        system: 'Sistema',
    },
    ru: {
        title: 'Тема',
        light: 'Светлая',
        dark: 'Темная',
        system: 'Системная',
    },
} as const

function ThemeIcon({ theme }: { theme: ThemeOption }) {
    if (theme === 'light') return <Sun className="h-4 w-4" aria-hidden="true" />
    if (theme === 'dark') return <Moon className="h-4 w-4" aria-hidden="true" />
    return <Laptop className="h-4 w-4" aria-hidden="true" />
}

function normalizeTheme(theme: string | undefined): ThemeOption {
    if (theme === 'light' || theme === 'dark' || theme === 'system') {
        return theme
    }
    return 'system'
}

export function ThemeSwitcher({ compact = false, fullWidth = false }: ThemeSwitcherProps) {
    const locale = useAppLocale()
    const labels = THEME_LABELS[locale]
    const [isOpen, setIsOpen] = useState(false)
    const mounted = useHydrated()
    const containerRef = useRef<HTMLDivElement>(null)
    const triggerRef = useRef<HTMLButtonElement>(null)
    const dropdownRef = useRef<HTMLDivElement>(null)
    const menuId = useId()
    const { theme, setTheme } = useTheme()
    const currentTheme = normalizeTheme(mounted ? theme : 'system')
    const options: ThemeOption[] = ['light', 'dark', 'system']

    useEffect(() => {
        if (!isOpen || fullWidth) return
        dropdownRef.current?.querySelector<HTMLButtonElement>('[aria-checked="true"]')?.focus({ preventScroll: true })
        function handleClickOutside(event: PointerEvent) {
            if (!containerRef.current?.contains(event.target as Node)) setIsOpen(false)
        }
        const desktop = window.matchMedia('(min-width: 768px)')
        function handleMobileBreakpoint() {
            if (desktop.matches) return
            setIsOpen(false)
            const target = document.querySelector<HTMLButtonElement>('header [data-mobile-nav-trigger]')
            target?.focus({ preventScroll: true })
            // The media-query event and CSS layout update do not necessarily
            // complete in the same frame. Retry only if focus was lost, never
            // steal focus from another control the user selected meanwhile.
            if (target && document.activeElement !== target) {
                requestAnimationFrame(() => {
                    if (!desktop.matches && target.isConnected &&
                        (document.activeElement === document.body || containerRef.current?.contains(document.activeElement))) {
                        target.focus({ preventScroll: true })
                    }
                })
            }
        }
        document.addEventListener('pointerdown', handleClickOutside)
        desktop.addEventListener('change', handleMobileBreakpoint)
        return () => {
            document.removeEventListener('pointerdown', handleClickOutside)
            desktop.removeEventListener('change', handleMobileBreakpoint)
        }
    }, [isOpen, fullWidth])

    const optionLabels: Record<ThemeOption, string> = {
        light: labels.light,
        dark: labels.dark,
        system: labels.system,
    }

    const triggerLabel = optionLabels[currentTheme]
    // A native select inside the mobile dialog avoids placing a second menu
    // outside the modal's focus scope, where Radix makes it inert.
    if (fullWidth) return (
        <label className="flex min-h-10 w-full min-w-0 flex-wrap items-center justify-between gap-2 rounded-lg px-2 text-sm">
            <span className="flex items-center gap-2"><ThemeIcon theme={currentTheme} />{labels.title}</span>
            <select
                disabled={!mounted}
                value={currentTheme}
                onChange={event => setTheme(normalizeTheme(event.currentTarget.value))}
                className="min-h-10 min-w-0 max-w-full rounded-md border border-border bg-background px-2 text-sm focus-visible:ring-2 focus-visible:ring-ring"
            >
                {options.map(option => <option key={option} value={option}>{optionLabels[option]}</option>)}
            </select>
        </label>
    )

    const dropdown = isOpen ? (
        <div
            ref={dropdownRef}
            id={menuId}
            className="absolute end-0 top-full z-[70] mt-1 max-h-[calc(100dvh-4rem)] w-44 max-w-[calc(100vw-1rem)] overflow-y-auto rounded-xl border border-border bg-background p-1 shadow-lg"
            role="menu"
            aria-label={labels.title}
        >
            {options.map((option) => {
                const selected = option === currentTheme
                return (
                    <button
                        key={option}
                        type="button"
                        role="menuitemradio"
                        aria-checked={selected}
                        tabIndex={-1}
                        onClick={() => {
                            setTheme(option)
                            setIsOpen(false)
                            triggerRef.current?.focus()
                        }}
                        className="flex min-h-10 w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-start text-sm transition-colors hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    >
                        <span className="flex min-w-0 items-center gap-2">
                            <ThemeIcon theme={option} />
                            <span className="truncate">{optionLabels[option]}</span>
                        </span>
                        {selected ? (
                            <Check className="h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
                        ) : null}
                    </button>
                )
            })}
        </div>
    ) : null

    return (
        <div className="relative" ref={containerRef}
            onBlur={event => {
                if (event.relatedTarget instanceof Node && !event.currentTarget.contains(event.relatedTarget)) setIsOpen(false)
            }}
            onKeyDown={event => {
                if (!isOpen) {
                    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                        event.preventDefault()
                        setIsOpen(true)
                    }
                    return
                }
                if (event.key === 'Escape') {
                    event.preventDefault()
                    event.stopPropagation()
                    setIsOpen(false)
                    triggerRef.current?.focus()
                    return
                }
                if (event.key === 'Tab') {
                    triggerRef.current?.focus()
                    setIsOpen(false)
                    return
                }
                const items = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]')]
                const index = items.indexOf(document.activeElement as HTMLButtonElement)
                const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
                    : event.key === 'ArrowDown' ? (index + 1) % items.length
                    : event.key === 'ArrowUp' ? (index - 1 + items.length) % items.length : -1
                if (next >= 0) { event.preventDefault(); items[next]?.focus() }
            }}>
            <Button
                ref={triggerRef}
                data-theme-trigger
                disabled={!mounted}
                aria-busy={!mounted}
                type="button"
                variant="ghost"
                size={compact ? 'icon' : 'sm'}
                onClick={() => setIsOpen((open) => !open)}
                className={cn(
                    'flex min-h-10 items-center gap-2 text-sm',
                    compact && 'h-10 w-10 p-0',
                )}
                aria-label={`${labels.title}: ${triggerLabel}`}
                aria-haspopup="menu"
                aria-controls={isOpen ? menuId : undefined}
                aria-expanded={isOpen}
            >
                <ThemeIcon theme={currentTheme} />
                {compact ? (
                    <span className="sr-only">{triggerLabel}</span>
                ) : (
                    <>
                        <span className="min-w-0 truncate">{triggerLabel}</span>
                        <ChevronDown
                            className={cn('h-4 w-4 shrink-0 transition-transform', isOpen && 'rotate-180')}
                            aria-hidden="true"
                        />
                    </>
                )}
            </Button>

            {dropdown}
        </div>
    )
}
