import Link from "next/link"
import type { Locale } from "@/lib/i18n/config"
import type { Dictionary } from "@/lib/i18n/types"

interface FooterProps {
    locale: Locale
    dict: Dictionary
    comfortable?: boolean
}

export function Footer({ locale, dict, comfortable = false }: FooterProps) {
    const currentYear = new Date().getFullYear()
    const linkClass = comfortable
        ? "ui-pressable inline-flex min-h-11 min-w-11 max-w-full items-center rounded-md px-2.5 py-2 text-[13px] leading-snug underline-offset-4 hover:bg-muted hover:text-foreground hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring [overflow-wrap:anywhere]"
        : "underline-offset-4 hover:text-foreground hover:underline"

    return (
        <footer className="mt-auto border-t py-3">
            <div className={comfortable
                ? "mx-auto flex min-w-0 max-w-3xl flex-col gap-1.5 px-4 text-xs leading-5 text-muted-foreground sm:px-6 md:px-8"
                : "mx-auto flex max-w-[1380px] flex-col gap-1 px-3 text-[10px] leading-4 text-muted-foreground sm:px-4 md:px-5 lg:flex-row lg:items-center lg:justify-between"}>
                <p className="min-w-0">
                    {dict.page.copyrightYear.replace("{year}", String(currentYear))}
                    <span className="mx-1.5 text-border" aria-hidden="true">·</span>
                    {dict.page.copyrightVideo}
                    <span className="mx-1.5 hidden text-border sm:inline" aria-hidden="true">·</span>
                    <span className="hidden sm:inline">{dict.page.copyrightStorage}</span>
                </p>
                <nav className={comfortable ? "flex min-w-0 flex-wrap items-center gap-1" : "flex shrink-0 flex-wrap items-center gap-x-2.5"} aria-label={dict.common.trustAndPolicies}>
                    <Link className={linkClass} href={`/${locale}/privacy`} prefetch={false}>
                        {dict.common.privacy}
                    </Link>
                    <Link className={linkClass} href={`/${locale}/terms`} prefetch={false}>
                        {dict.common.terms}
                    </Link>
                    <Link className={linkClass} href={`/${locale}/contact`} prefetch={false}>
                        {dict.common.contact}
                    </Link>
                </nav>
            </div>
        </footer>
    )
}