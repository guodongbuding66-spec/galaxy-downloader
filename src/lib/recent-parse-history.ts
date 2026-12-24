import { RECENT_PARSE_HISTORY_MAX_COUNT } from './constants';
import { normalizePlatform, type CanonicalPlatform } from './platforms';

export interface RecentParseRecord {
    url: string;
    title: string;
    timestamp: number;
    platform: CanonicalPlatform;
}

/** Old, partial or damaged browser data is not a trustworthy UI model. */
export function readRecentParseHistory(raw: unknown): RecentParseRecord[] {
    if (!Array.isArray(raw)) return [];
    const records: RecentParseRecord[] = [];
    const seen = new Set<string>();
    for (const entry of raw) {
        if (!entry || typeof entry !== 'object') continue;
        const { url, title, timestamp, platform } = entry;
        if (typeof url !== 'string' || typeof title !== 'string' || typeof timestamp !== 'number'
            || !Number.isFinite(new Date(timestamp).getTime())) continue;
        const trimmed = url.trim();
        if (seen.has(trimmed)) continue;
        try {
            const parsed = new URL(trimmed);
            if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') continue;
        } catch { continue; }
        seen.add(trimmed);
        records.push({ url: trimmed, title, timestamp, platform: normalizePlatform(typeof platform === 'string' ? platform : '') });
        if (records.length === RECENT_PARSE_HISTORY_MAX_COUNT) break;
    }
    return records;
}
