import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Globe } from 'lucide-react';
import { cn } from '@/lib/utils';
import { PlatformDirectory } from './PlatformDirectory';
import type { Locale } from '@/lib/i18n/config';
import { getPlatformDirectoryCopy } from '@/lib/platform-directory-copy';

interface PlatformGuideCardProps {
    className?: string;
    locale: Locale;
}

export function PlatformGuideCard({ className, locale }: PlatformGuideCardProps) {
    return (
        <Card className={cn('overflow-hidden', className)}>
            <CardHeader className="p-5 pb-3 sm:p-6 sm:pb-4">
                <CardTitle className="flex items-center gap-2 text-base">
                    <Globe className="h-4 w-4 text-primary" />
                    {getPlatformDirectoryCopy(locale).title}
                </CardTitle>
            </CardHeader>
            <CardContent className="p-5 pt-0 sm:p-6 sm:pt-0">
                <PlatformDirectory />
            </CardContent>
        </Card>
    );
} 
