import { describe, expect, it } from 'vitest';
import { LocalStorageCell, withLocalStorageLock, unpackStorageValue } from '../src/lib/local-storage-cell';

import { readRecentParseHistory } from '../src/lib/recent-parse-history';
const key = 'test-history';
function rows(raw: string | null) { return unpackStorageValue(JSON.parse(raw || '[]')); }
function fixture(initial: string | null) {
    let raw = initial;
    let readBlocked = false;
    let writeBlocked = false;
    const store = {
        getItem: () => { if (readBlocked) throw Error('blocked read'); return raw; },
        setItem: (_key: string, next: string) => { if (writeBlocked) throw Error('blocked write'); raw = next; },
    };
    return { get: () => store, raw: () => raw, put: (next: string | null) => { raw = next; }, blockRead: () => { readBlocked = true; }, blockWrite: () => { writeBlocked = true; }, restore: () => { readBlocked = false; writeBlocked = false; } };
}
const decode = (raw: unknown): string[] => Array.isArray(raw) ? raw.filter(x => typeof x === 'string') : [];

describe('browser local storage coherence', () => {
    it('reads the latest persisted state at mutation time; never restores cleared links from a stale cell', () => {
        const disk = fixture('["old"]');
        const a = new LocalStorageCell<string[]>([]);
        const b = new LocalStorageCell<string[]>([]);
        a.read(key, disk.get, decode);
        b.read(key, disk.get, decode);
        expect(b.snapshot()).toEqual(['old']);
        expect(a.update(key, disk.get, [], decode)).toBe(true);
        expect(b.update(key, disk.get, prev => ['new', ...prev], decode)).toBe(true);
        expect(rows(disk.raw())).toEqual(["new"]);
        // A delayed storage event should refresh the newest bytes.
        a.read(key, disk.get, decode, true);
        expect(a.snapshot()).toEqual(['new']);
        expect(rows(disk.raw())).toEqual(["new"]);
    });
    it('preserves new records from successive tabs and processes external storage.clear()', () => {
        const disk = fixture(null);
        const a = new LocalStorageCell<string[]>([]);
        const b = new LocalStorageCell<string[]>([]);
        const add = (value: string) => (prev: string[]) => [...prev, value];
        a.update(key, disk.get, add('one'), decode);
        b.update(key, disk.get, add('two'), decode);
        expect(rows(disk.raw())).toEqual(["one","two"]);
        disk.put(null);
        a.read(key, disk.get, decode, true);
        b.read(key, disk.get, decode, true);
        expect(a.snapshot()).toEqual([]);
        expect(b.snapshot()).toEqual([]);
    });
    it('ignores malformed storage, then writes a new valid state', () => {
        for (const raw of ['invalid-json', '{"bad":true}', '[null,42,"valid"]']) {
            const disk = fixture(raw);
            const cell = new LocalStorageCell<string[]>([]);
            expect(cell.update(key, disk.get, prev => [...prev, 'fresh'], decode)).toBe(true);
            expect(cell.snapshot()).toEqual(raw.startsWith('[') ? ['valid', 'fresh'] : ['fresh']);
        }
    });
    it('keeps memory-only edits for denied writes while disk is unchanged and gives newer external values priority', () => {
        const disk = fixture('["old"]');
        const cell = new LocalStorageCell<string[]>([]);
        disk.blockWrite();
        expect(cell.update(key, disk.get, [], decode)).toBe(false);
        expect(cell.snapshot()).toEqual([]);
        cell.read(key, disk.get, decode);
        expect(cell.snapshot()).toEqual([]);
        disk.restore();
        expect(cell.update(key, disk.get, prev => [...prev, 'new'], decode)).toBe(true);
        expect(rows(disk.raw())).toEqual(["new"]);
        disk.blockWrite();
        cell.update(key, disk.get, prev => [...prev, 'unsaved'], decode);
        disk.put('[]');
        cell.read(key, disk.get, decode, true);
        expect(cell.snapshot()).toEqual([]);
    });
    it('reports blocked reads without attempting to overwrite unknown persisted data', () => {
        const disk = fixture('["external"]');
        const cell = new LocalStorageCell<string[]>([]);
        disk.blockRead();
        expect(cell.update(key, disk.get, prev => [...prev, 'memory'], decode)).toBe(false);
        expect(cell.snapshot()).toEqual(['memory']);
        expect(disk.raw()).toBe('["external"]');
        disk.restore();
        cell.read(key, disk.get, decode);
        expect(cell.snapshot()).toEqual(['external']);
    });
    it('always advances the persisted revision on clear, including equal empty arrays; older decoders ignore the marker', () => {
        const disk = fixture('[]');
        const a = new LocalStorageCell<string[]>([]);
        const b = new LocalStorageCell<string[]>([]);
        disk.blockWrite();
        a.update(key, disk.get, ['private-a'], decode);
        b.update(key, disk.get, ['private-b'], decode);
        disk.restore();
        expect(a.update(key, disk.get, [], decode)).toBe(true);
        const first = disk.raw();
        expect(first).not.toBe('[]');
        expect(rows(first)).toEqual([]);
        expect(readRecentParseHistory(JSON.parse(first!))).toEqual([]);
        b.update(key, disk.get, prev => ['public-new', ...prev], decode);
        expect(rows(disk.raw())).toEqual(['public-new']);
        a.update(key, disk.get, [], decode);
        const second = disk.raw();
        a.update(key, disk.get, [], decode);
        expect(disk.raw()).not.toBe(second);
        expect(rows(disk.raw())).toEqual([]);
    });
    it('handles a later rejected lock without executing an already applied mutation a second time', async () => {
        let calls = 0;
        const op = () => { calls++; return true; };
        expect(await withLocalStorageLock(key, op, () => false, async (_, apply) => { apply(); throw Error('lock later failed'); })).toBe(true);
        expect(calls).toBe(1);
        expect(await withLocalStorageLock(key, op, () => false, async () => { throw Error('lock not acquired'); })).toBe(false);
        expect(calls).toBe(1);
        expect(await withLocalStorageLock(key, op, () => false)).toBe(false);
        expect(calls).toBe(1);
    });
    it('never persists an uncoordinated append; direct clear needs no authoritative read', async () => {
        const disk = fixture('["old"]');
        const cell = new LocalStorageCell<string[]>([]);
        expect(await withLocalStorageLock(key, () => cell.update(key, disk.get, ['bad'], decode),
            () => cell.update(key, disk.get, prev => ['temporary', ...prev], decode, false))).toBe(false);
        expect(rows(disk.raw())).toEqual(['old']);
        expect(cell.snapshot()).toEqual(['temporary', 'old']);
        disk.blockRead();
        expect(cell.clear(key, disk.get, [], decode)).toBe(true);
        expect(rows(disk.raw())).toEqual([]);
    });
    it('serializes cooperating concurrent updates when a lock manager is available', async () => {
        let pending = Promise.resolve<unknown>(undefined);
        const request = (_: string, fn: () => boolean): Promise<boolean> => {
            const next = pending.then(fn);
            pending = next;
            return next;
        };
        const disk = fixture('["old"]');
        const a = new LocalStorageCell<string[]>([]);
        const b = new LocalStorageCell<string[]>([]);
        const add = (cell: LocalStorageCell<string[]>, name: string) => () => cell.update(key, disk.get, prev => [...prev, name], decode);
        await Promise.all([withLocalStorageLock(key, () => a.update(key, disk.get, [], decode), () => false, request), withLocalStorageLock(key, add(b, 'new1'), () => false, request), withLocalStorageLock(key, add(a, 'new2'), () => false, request)]);
        expect(rows(disk.raw())).toEqual(["new1","new2"]);
    });
});
