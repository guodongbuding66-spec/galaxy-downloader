import type { Metadata } from "next"
import Image from "next/image"
import Link from "next/link"
import { getMessages } from "next-intl/server"
import { ArrowUpRight, ChevronRight, Mail, MessageSquare } from "lucide-react"
import type { ReactNode } from "react"
import { SupportEmailText } from "@/components/support-email-text"
import { PageStructuredData } from "@/components/page-structured-data"
import { FEEDBACK_CONFIG } from "@/lib/feedback-config"
import type { Locale } from "@/lib/i18n/config"
import type { Dictionary } from "@/lib/i18n/types"
import {
    buildLanguageAlternates,
    buildLocaleUrl,
    buildOpenGraphLocaleAlternates,
    localeToOpenGraphLocale,
} from "@/lib/seo"

export async function generateMetadata({
    params,
}: {
    params: Promise<{ locale: Locale }>
}): Promise<Metadata> {
    const { locale } = await params
    const dict = await getMessages({ locale }) as Dictionary
    const title = dict.contactPage.metaTitle
    const description = dict.contactPage.metaDescription
    const url = buildLocaleUrl(locale, "/contact")

    return {
        title,
        description,
        openGraph: {
            title,
            description,
            url,
            siteName: dict.metadata.siteName,
            locale: localeToOpenGraphLocale(locale),
            alternateLocale: buildOpenGraphLocaleAlternates(locale),
            type: "website",
            images: ["/og/contact.png"],
        },
        twitter: {
            card: "summary_large_image",
            title,
            description,
            images: ["/og/contact.png"],
        },
        alternates: {
            canonical: url,
            languages: buildLanguageAlternates("/contact"),
        },
    }
}

type ContactRoute = {
    id: string
    href: string
    title: ReactNode
    description: string
    icon: ReactNode
    internal?: boolean
    openExternal?: boolean
}

function ContactAction({ id, href, title, description, icon, internal, openExternal }: ContactRoute) {
    const labelId = `contact-${id}-title`
    const descriptionId = `contact-${id}-description`
    const className = "grid min-h-11 min-w-0 grid-cols-[2rem_minmax(0,1fr)_1rem] items-start gap-x-2.5 gap-y-0.5 rounded-lg px-2.5 py-2 min-[360px]:gap-y-1 min-[360px]:px-3 min-[360px]:py-3 transition-[background-color,color,transform] duration-[120ms] ease-out hover:bg-muted/50 active:bg-muted/75 motion-safe:active:[transform:translateY(1px)] motion-reduce:transition-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring sm:grid-cols-[2.25rem_minmax(0,1fr)_1rem] sm:gap-x-3 sm:px-4"
    const contents = (
        <>
            <span className="col-start-1 row-start-1 self-center min-[360px]:row-span-2 min-[360px]:self-start flex size-8 shrink-0 items-center justify-center rounded-md bg-muted/65 text-foreground sm:size-9" aria-hidden="true">
                {icon}
            </span>
            <h2 id={labelId} data-support-title className="col-start-2 row-start-1 self-center min-w-0 text-base font-semibold leading-snug [overflow-wrap:anywhere]">
                {title}
            </h2>
            {internal ? <ChevronRight className="col-start-3 row-start-1 self-center size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                : <ArrowUpRight className="col-start-3 row-start-1 self-center size-4 shrink-0 text-muted-foreground" aria-hidden="true" />}
            <p id={descriptionId} data-support-description className="col-span-3 row-start-2 min-w-0 text-[15px] leading-[1.55] text-muted-foreground [overflow-wrap:anywhere] min-[360px]:col-span-2 min-[360px]:col-start-2">
                {description}
            </p>
        </>
    )
    return (
        <section className="min-w-0 p-0.5 min-[360px]:p-1" aria-labelledby={labelId}>
            {internal ? (
                <Link href={href} aria-labelledby={labelId} aria-describedby={descriptionId} data-support-action={id} className={className}>
                    {contents}
                </Link>
            ) : (
                <a href={href} aria-labelledby={labelId} aria-describedby={descriptionId} data-support-action={id}
                    target={openExternal ? "_blank" : undefined} rel={openExternal ? "noopener noreferrer" : undefined}
                    className={className}>
                    {contents}
                </a>
            )}
        </section>
    )
}

const RELATED_LINK_CLASS = "ui-pressable inline-flex min-h-11 min-w-11 max-w-full items-center rounded-md px-2.5 py-2 text-sm leading-snug text-muted-foreground underline-offset-4 hover:bg-muted hover:text-foreground hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring [overflow-wrap:anywhere]"

export default async function ContactPage({
    params,
}: {
    params: Promise<{ locale: Locale }>
}) {
    const { locale } = await params
    const dict = await getMessages({ locale }) as Dictionary
    const copy = dict.contactPage

    return (
        <main id="main-content" className="min-h-[calc(100dvh_-_2.75rem_-_1px_-_env(safe-area-inset-top))] bg-background">
            <div className="mx-auto max-w-3xl space-y-6 px-4 py-8 sm:px-6 sm:py-12 md:px-8">
                <div className="max-w-2xl space-y-2.5">
                    <h1 className="text-3xl font-semibold tracking-tight text-balance sm:text-4xl">{copy.title}</h1>
                    <p className="text-[15px] leading-6 text-muted-foreground text-pretty">{copy.intro}</p>
                </div>

                <div className="min-w-0 divide-y overflow-visible rounded-xl border bg-card">
                    <ContactAction
                        id="feedback" href={`/${locale}/feedback`} internal
                        title={copy.feedback} description={copy.feedbackHint}
                        icon={<MessageSquare className="size-5" aria-hidden="true" />}
                    />
                    <ContactAction
                        id="email" href={`mailto:${FEEDBACK_CONFIG.supportEmail}`}
                        title={<SupportEmailText />} description={copy.emailHint}
                        icon={<Mail className="size-5" aria-hidden="true" />}
                    />
                    <ContactAction
                        id="github" href="https://github.com/guodongbuding66-spec/galaxy-downloader/issues" openExternal
                        title={copy.github} description={copy.githubHint}
                        icon={<Image src="/platform-icons/github.svg" alt="" width={20} height={20} loading="eager" aria-hidden="true" className="dark:invert" />}
                    />
                </div>

                <nav aria-label={dict.common.relatedPages} className="flex min-w-0 flex-wrap items-center gap-1">
                    <span className="w-full text-xs font-medium text-muted-foreground sm:mr-1 sm:w-auto">{dict.common.relatedPages}</span>
                    <Link className={RELATED_LINK_CLASS} href={`/${locale}`}>{dict.common.home}</Link>
                    <Link className={RELATED_LINK_CLASS} href={`/${locale}/feedback`}>{dict.feedbackPage.title}</Link>
                    <Link className={RELATED_LINK_CLASS} href={`/${locale}/privacy`}>{dict.common.privacy}</Link>
                    <Link className={RELATED_LINK_CLASS} href={`/${locale}/terms`}>{dict.common.terms}</Link>
                </nav>
            </div>
            <PageStructuredData
                locale={locale}
                pageTitle={copy.title}
                pageDescription={copy.intro}
                path="/contact"
                breadcrumbs={[
                    { name: dict.common.home, path: "" },
                    { name: copy.title, path: "/contact" },
                ]}
            />
        </main>
    )
}
