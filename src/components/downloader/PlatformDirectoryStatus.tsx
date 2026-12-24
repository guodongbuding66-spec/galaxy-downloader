import { CheckCircle2, Info, CircleHelp } from 'lucide-react'
import type { PlatformDirectoryEntry } from '@/lib/platform-directory'
import type { PlatformDirectoryCopy } from '@/lib/platform-directory-copy'
import { cn } from '@/lib/utils'

export function PlatformDirectoryStatus({
    entry, copy, className,
}: {
    entry: PlatformDirectoryEntry
    copy: PlatformDirectoryCopy
    className?: string
}) {
    const Icon = entry.status === 'downloadVerified' ? CheckCircle2 : entry.status === 'parseVerified' ? Info : CircleHelp
    return (
        <span
            data-platform-directory-status={entry.status}
            title={copy.statusMeaning[entry.status]}
            className={cn('flex min-w-0 max-w-full flex-col gap-0.5 text-[0.6875rem] leading-tight [overflow-wrap:anywhere]',className)}
        >
            <span className="flex min-w-0 items-start justify-center gap-1 font-medium">
                <Icon role="presentation" aria-hidden="true" className={cn('mt-px size-3 shrink-0',
                    entry.status === 'downloadVerified' ? 'text-success' : entry.status === 'parseVerified' ? 'text-info' : 'text-muted-foreground')} />
                <span className="min-w-0">{copy.statusShort[entry.status]}</span>
            </span>
            {entry.evidence && (
                <span data-platform-directory-scope className="text-muted-foreground">
                    {copy.scopes[entry.evidence.scope]}
                </span>
            )}
        </span>
    )
}
