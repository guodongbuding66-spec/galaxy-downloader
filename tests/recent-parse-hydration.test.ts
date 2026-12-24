import { describe, expect, it } from 'vitest';
import { readRecentParseHistory } from '../src/lib/recent-parse-history';

const row = { url: 'https://example.org/demo', title: 'QA page', timestamp: 1699000000000, platform: 'bili' };
describe('recent parse history hydration', () => {
    it.each([null, false, 'bad', 42, { length: 1 }])('recovers from non-array storage', raw => {
        expect(readRecentParseHistory(raw)).toEqual([]);
    });
    it('salvages good entries, skips invalid timestamps, titles and unsafe links', () => {
        const broken = [null, {}, { ...row, timestamp: 9e20 }, { ...row, url: 'data:,bad' },
            { ...row, title: 42 }, { ...row, url: 'not a URL' }];
        const other = { ...row, url: 'http://example.org/other', platform: 'constructor' };
        expect(readRecentParseHistory([...broken, row, row, other])).toEqual([
            { ...row, platform: 'bilibili' }, { ...other, platform: 'unknown' }
        ]);
    });
    it('retains newest-first ordering and caps records after validation/deduplication', () => {
        const rows = Array.from({ length: 50 }, (_, n) => ({ ...row, url: row.url + n }));
        expect(readRecentParseHistory([{}, ...rows, row])).toHaveLength(30);
        expect(readRecentParseHistory(rows).at(-1)?.url).toBe(row.url + '29');
    });
});
