import type { Metadata } from "next"
import { getMessages } from "next-intl/server"
import { AtSign, Mail, ShieldCheck } from "lucide-react"
import { Button } from "@/components/ui/button"
import { SupportEmailText } from "@/components/support-email-text"
import { PageStructuredData } from "@/components/page-structured-data"
import { Footer } from "@/components/layout/footer"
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
    const title = dict.feedbackPage.metaTitle
    const description = dict.feedbackPage.metaDescription
    const url = buildLocaleUrl(locale, "/feedback")

    return {
        title,
        description,
        robots: {
            index: false,
            follow: true,
            googleBot: {
                index: false,
                follow: true,
            },
        },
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
            languages: buildLanguageAlternates("/feedback"),
        },
    }
}

export default async function FeedbackPage({
    params,
}: {
    params: Promise<{ locale: Locale }>
}) {
    const { locale } = await params
    const dict = await getMessages({ locale }) as Dictionary
    const copy = dict.feedbackPage
    const emailSubject = encodeURIComponent(`[Feedback] Galaxy Downloader`)
    const emailBody = encodeURIComponent(copy.emailTemplateBody || '')
    const feedbackMailto = `mailto:${FEEDBACK_CONFIG.supportEmail}?subject=${emailSubject}&body=${emailBody}`

    return (
        <main id="main-content" className="flex min-h-[calc(100dvh_-_2.75rem_-_1px_-_env(safe-area-inset-top))] flex-col bg-background">
            <div className="mx-auto w-full max-w-3xl flex-1 space-y-6 px-4 py-8 sm:px-6 sm:py-12 md:px-8">
                <div className="max-w-2xl space-y-2.5">
                    <h1 className="text-3xl font-semibold tracking-tight text-balance sm:text-4xl">{copy.title}</h1>
                    <p className="text-[15px] leading-6 text-muted-foreground text-pretty">{copy.metaDescription}</p>
                    <div className="inline-flex max-w-full items-center gap-1.5 text-xs font-medium leading-snug text-muted-foreground [overflow-wrap:anywhere]">
                        <ShieldCheck className="size-4 shrink-0" aria-hidden="true" />
                        <span>{copy.privateFeedbackBadge}</span>
                    </div>
                </div>

                <section className="min-w-0 rounded-xl border bg-card p-4 sm:p-5" aria-labelledby="feedback-email-title">
                    <div className="grid min-w-0 grid-cols-[2rem_minmax(0,1fr)] items-start gap-3">
                        <span className="flex size-8 items-center justify-center rounded-md bg-muted/65" aria-hidden="true">
                            <Mail className="size-5" aria-hidden="true" />
                        </span>
                        <div className="min-w-0 space-y-1.5">
                            <h2 id="feedback-email-title" className="text-lg font-semibold tracking-tight leading-snug [overflow-wrap:anywhere]">{copy.privateFeedbackTitle}</h2>
                            <p className="text-[15px] leading-6 text-muted-foreground whitespace-pre-wrap text-pretty [overflow-wrap:anywhere]">
                                {copy.privateFeedbackDescription}
                            </p>
                        </div>
                    </div>

                    <div className="mt-4 flex min-w-0 flex-col items-stretch gap-2 border-t pt-4 sm:flex-row sm:flex-wrap sm:items-center">
                        <Button asChild size="lg" className="h-auto min-h-11 min-w-11 max-w-full whitespace-normal rounded-lg px-4 py-2.5 text-[15px] leading-snug sm:w-auto">
                            <a href={feedbackMailto} data-feedback-template>
                                <Mail className="size-4 shrink-0" aria-hidden="true" />
                                <span className="min-w-0 [overflow-wrap:anywhere]">{copy.emailAction}</span>
                            </a>
                        </Button>
                        <a
                            href={`mailto:${FEEDBACK_CONFIG.supportEmail}`}
                            data-feedback-direct
                            className="ui-pressable inline-flex min-h-11 min-w-11 max-w-full items-center justify-center gap-2 rounded-lg border border-input px-3 py-2 text-sm font-medium leading-snug text-foreground underline-offset-4 hover:bg-muted hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring sm:w-auto"
                        >
                            <AtSign className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                            <span className="min-w-0 [overflow-wrap:anywhere]"><SupportEmailText /></span>
                        </a>
                    </div>
                </section>
            </div>

            <Footer locale={locale} dict={dict} comfortable />

            <PageStructuredData
                locale={locale}
                pageTitle={copy.title}
                pageDescription={copy.metaDescription}
                path="/feedback"
                breadcrumbs={[
                    { name: dict.common.home, path: "" },
                    { name: copy.title, path: "/feedback" },
                ]}
            />
        </main>
    )
}
