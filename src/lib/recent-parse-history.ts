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


/** Identify a parsed source without displaying credentials, query or fragment.
 * The original record remains intact for an explicit open, copy or re-parse.
 */
export function recentParseSourceLabel(source: string): string {
    try {
        const url = new URL(source);
        return (url.protocol === 'http:' || url.protocol === 'https:')
            ? url.origin + url.pathname
            : '';
    } catch {
        return '';
    }
}

/** Search stays local; do not modify, normalize or re-submit stored sources. */
export function filterRecentParseHistory(records: RecentParseRecord[], query: string): RecentParseRecord[] {
    const normalized = query.trim().toLowerCase();
    return normalized
        ? records.filter(record => record.title.toLowerCase().includes(normalized)
            || record.url.toLowerCase().includes(normalized))
        : records;
}

export interface RecentParseSourceVariant {
    index: number;
    total: number;
}

/** Different raw links can share the same safe visible address. Allocate
 * non-secret local ordinals from the complete history, never a filtered list.
 * The ordering is deterministic for an unchanged set of links, including when
 * a re-parse moves a record. No hash, query text or credential is rendered.
 */
export function recentParseSourceVariants(records: RecentParseRecord[]): Map<string, RecentParseSourceVariant> {
    const groups = new Map<string, Set<string>>();
    for (const record of records) {
        const label = recentParseSourceLabel(record.url);
        if (!label) continue;
        let group = groups.get(label);
        if (!group) {
            group = new Set<string>();
            groups.set(label, group);
        }
        group.add(record.url);
    }
    const variants = new Map<string, RecentParseSourceVariant>();
    for (const group of groups.values()) {
        if (group.size < 2) continue;
        const ordered = [...group].sort();
        ordered.forEach((url, index) => variants.set(url, { index: index + 1, total: ordered.length }));
    }
    return variants;
}
