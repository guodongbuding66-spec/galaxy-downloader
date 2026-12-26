'use client';

import { useEffect, useId, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { ChevronDown, Share2, X } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { useDictionary } from '@/i18n/client';
import { cn, formatDuration } from '@/lib/utils';

interface ResultCardHeaderProps {
    title: string;
    duration?: number | null;
    canSharePlayLink: boolean;
    onCopyShareLink: () => void;
    onClose: () => void;
}

const TITLE_COPY: Record<string, { expand: string; collapse: string }> = {
    zh: { expand: '查看完整标题', collapse: '收起标题' },
    'zh-tw': { expand: '查看完整標題', collapse: '收合標題' },
    en: { expand: 'Show full title', collapse: 'Collapse title' },
    ja: { expand: 'タイトル全文を表示', collapse: 'タイトルを折りたたむ' },
    es: { expand: 'Ver título completo', collapse: 'Contraer título' },
    ru: { expand: 'Показать весь заголовок', collapse: 'Свернуть заголовок' },
};

function ResultCardHeaderContent({
    title,
    duration,
    canSharePlayLink,
    onCopyShareLink,
    onClose,
}: ResultCardHeaderProps) {
    const dict = useDictionary();
    const pathname = usePathname();
    const copy = TITLE_COPY[pathname?.split('/').filter(Boolean)[0] || 'en'] || TITLE_COPY.en;
    const headingId = useId();
    const headingRef = useRef<HTMLHeadingElement>(null);
    const [expanded, setExpanded] = useState(false);
    const [clipped, setClipped] = useState(false);

    // Measure actual wrapped text rather than estimating from string length.
    // Keep the controls available in an expanded view. The keyed container
    // resets when a different result appears, without modifying media data.
    useEffect(() => {
        const heading = headingRef.current;
        if (!heading || expanded) return;
        let disposed = false;
        const measure = () => {
            if (!disposed) setClipped(heading.scrollHeight > heading.clientHeight + 1);
        };
        const observer = new ResizeObserver(measure);
        observer.observe(heading);
        measure();
        // Late-loaded fonts can change wrapping without a box resize.
        void document.fonts?.ready.then(measure);
        return () => {
            disposed = true;
            observer.disconnect();
        };
    }, [expanded]);

    return (
        <header data-result-card-header className={cn(
            'grid min-w-0 items-start gap-x-2 gap-y-1 border-b px-3 py-2.5 sm:gap-x-3 sm:px-4 sm:py-3',
            expanded ? 'grid-cols-1' : 'grid-cols-[minmax(0,1fr)_auto]',
        )}>
            {/* Keep one control instance. In expanded mode the complete
                title gets the entire available width, not a permanently
                narrow column beside the toolbar. Keyboard order follows
                the top toolbar, then the title disclosure below it. */}
            <div className={cn(
                'flex justify-self-end items-center gap-0.5',
                expanded ? 'col-start-1 row-start-1' : 'col-start-2 row-start-1',
            )}>
                {canSharePlayLink ? (
                    <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="h-11 w-11 rounded-md text-muted-foreground hover:text-foreground sm:h-9 sm:w-9"
                        onClick={onCopyShareLink}
                        aria-label={dict.result.sharePlayLink}
                        title={dict.result.sharePlayLink}
                    >
                        <Share2 className="h-4 w-4" aria-hidden="true" />
                    </Button>
                ) : null}
                <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-11 w-11 rounded-md text-muted-foreground hover:text-foreground sm:h-9 sm:w-9"
                    onClick={onClose}
                    aria-label={dict.result.previewPlayerClose}
                    title={dict.result.previewPlayerClose}
                >
                    <X className="h-4 w-4" aria-hidden="true" />
                </Button>
            </div>

            <div className={cn('col-start-1 min-w-0', expanded ? 'row-start-2' : 'row-start-1')}>
                <h2
                    id={headingId}
                    ref={headingRef}
                    data-result-title
                    className={cn(
                        'min-w-0 break-words text-base font-semibold leading-6 tracking-tight [overflow-wrap:anywhere] sm:text-lg',
                        !expanded && 'line-clamp-3 sm:line-clamp-2',
                    )}
                    title={title}
                >{title}</h2>
                {duration != null || clipped || expanded ? (
                    <div className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">
                        {duration != null ? (
                            <span data-result-duration className="shrink-0 text-xs leading-5 tabular-nums text-muted-foreground">
                                {formatDuration(duration)}
                            </span>
                        ) : null}
                        {clipped || expanded ? (
                            <button
                                data-result-title-toggle
                                type="button"
                                aria-expanded={expanded}
                                aria-controls={headingId}
                                onClick={() => setExpanded((previous) => !previous)}
                                className="ui-pressable -ms-1 inline-flex min-h-11 max-w-full items-center gap-1 rounded-md px-1 text-left text-xs font-medium leading-4 text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:min-h-9"
                            >
                                <span className="min-w-0 break-words [overflow-wrap:anywhere]">{expanded ? copy.collapse : copy.expand}</span>
                                <ChevronDown className={cn('h-4 w-4 shrink-0 transition-transform duration-120 motion-reduce:transition-none', expanded && 'rotate-180')} aria-hidden="true" />
                            </button>
                        ) : null}
                    </div>
                ) : null}
            </div>
        </header>
    );
}

export function ResultCardHeader(props: ResultCardHeaderProps) {
    return <ResultCardHeaderContent key={props.title} {...props} />;
}
