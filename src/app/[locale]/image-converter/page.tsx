import type { Metadata } from 'next'
import { LocalImageConverter } from '@/components/local-image-converter'
import { IMAGE_COPY } from '@/lib/image-converter-copy'
import type { Locale } from '@/lib/i18n/config'
import { buildLanguageAlternates, buildLocaleUrl } from '@/lib/seo'

export async function generateMetadata({params}: { params: Promise<{locale:Locale}> }): Promise<Metadata> {
    const {locale} = await params
    const copy = IMAGE_COPY[locale] ?? IMAGE_COPY.en
    return {title: copy.title, description: copy.intro, alternates:{canonical:buildLocaleUrl(locale,'/image-converter'), languages:buildLanguageAlternates('/image-converter')}}
}
export default function Page() { return <LocalImageConverter/> }
