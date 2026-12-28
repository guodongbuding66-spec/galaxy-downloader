import Image from 'next/image';
import type { Dictionary } from '@/lib/i18n/types';
import { cn } from '@/lib/utils';
import { getPlatformSupportItems } from './platform-support';
import { featuredPlatformDirectoryEntry } from '@/lib/platform-directory';
import type { PlatformDirectoryCopy } from '@/lib/platform-directory-copy';
import { PlatformDirectoryStatus } from './PlatformDirectoryStatus';

interface PlatformSupportGridProps {
    dict: Pick<Dictionary, 'guide'>;
    copy: PlatformDirectoryCopy;
    workspace?: boolean;
}

export function PlatformSupportGrid({ dict, copy, workspace = false }: PlatformSupportGridProps) {
    const items = getPlatformSupportItems(dict);

    return (
        <ul
            role="list"
            data-platform-support-grid
            className={cn('grid min-w-0 grid-cols-[repeat(auto-fill,minmax(min(100%,6.25rem),1fr))] gap-2',
                workspace && 'sm:grid-cols-[repeat(auto-fill,minmax(min(100%,8.75rem),1fr))]')}
        >
            {items.map((item) => (
                <li
                    key={item.key}
                    data-platform-support-item={item.key}
                    title={item.name}
                    className={cn(
                        'flex min-w-0 flex-col items-center gap-1.5 rounded-lg border px-2 py-2 text-center',
                        item.visual.frameClassName,
                    )}
                >
                    <span
                        data-platform-support-icon
                        aria-hidden="true"
                        className={cn('relative flex h-6 w-6 shrink-0 items-center justify-center', item.visual.markSurfaceClassName)}
                    >
                        {item.visual.src && item.visual.darkSrc ? (
                            <>
                                <Image src={item.visual.src} alt="" width={20} height={20} unoptimized className={cn('h-5 w-5 object-contain dark:hidden', item.visual.iconClassName)} />
                                <Image src={item.visual.darkSrc} alt="" width={20} height={20} unoptimized className={cn('hidden h-5 w-5 object-contain dark:block', item.visual.iconClassName)} />
                            </>
                        ) : item.visual.src ? (
                            <Image src={item.visual.src} alt="" width={20} height={20} unoptimized className={cn('h-5 w-5 object-contain', item.visual.iconClassName)} />
                        ) : (
                            <span className="text-[10px] font-semibold uppercase text-foreground/80">
                                {item.visual.fallbackLabel || item.name.slice(0, 2)}
                            </span>
                        )}
                        {item.visual.badgeLabel ? (
                            <span className={cn('absolute -right-1 -top-1 rounded-full px-1 py-0.5 text-[7px] font-semibold leading-none shadow-sm', item.visual.badgeClassName)}>
                                {item.visual.badgeLabel}
                            </span>
                        ) : null}
                    </span>
                    <span data-platform-support-name className="w-full min-w-0 text-[13px] font-medium leading-snug text-foreground [overflow-wrap:anywhere]">
                        {item.name}
                    </span>
                    <PlatformDirectoryStatus entry={featuredPlatformDirectoryEntry(item)} copy={copy} className="w-full" />
                </li>
            ))}
        </ul>
    );
}
