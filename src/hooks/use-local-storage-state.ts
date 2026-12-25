'use client';

import { useCallback, useState, useSyncExternalStore } from 'react';
import { LocalStorageCell, withLocalStorageLock, type LocalStorageUpdate, type LocalStorageUpdateResult } from '@/lib/local-storage-cell';
import { useHydrated } from '@/lib/use-hydrated';

interface UseLocalStorageStateOptions<T> {
    defaultValue: T;
    decode?: (raw: unknown) => T;
}

// Populated only in browser snapshots/effects, never during SSR.
// Keeps a blocked-storage memory fallback alive through client-side navigation.
const cells = new Map<string, LocalStorageCell<unknown>>();
const CHANGE_EVENT = 'galaxy:local-storage-state';
function cellFor<T>(key: string, fallback: T): LocalStorageCell<T> {
    let cell = cells.get(key);
    if (!cell) {
        cell = new LocalStorageCell<unknown>(fallback);
        cells.set(key, cell);
    }
    return cell as LocalStorageCell<T>;
}
const browserStore = () => window.localStorage;

export function useLocalStorageState<T>(key: string, options: UseLocalStorageStateOptions<T>) {
    const decode = options.decode;
    const [initialValue] = useState(() => options.defaultValue);

    const subscribe = useCallback((onStoreChange: () => void) => {
        const cell = cellFor(key, initialValue);
        const onStorage = (event: StorageEvent) => {
            if (event.key !== null && event.key !== key) return;
            try {
                if (event.storageArea !== browserStore()) return;
            } catch { return; }
            cell.read(key, browserStore, decode, event.key === null);
            onStoreChange();
        };
        const onLocalChange = (event: Event) => {
            if ((event as CustomEvent<string>).detail === key) onStoreChange();
        };
        window.addEventListener('storage', onStorage);
        const onVisible = () => {
            if (document.visibilityState === 'visible') onStoreChange();
        };
        window.addEventListener(CHANGE_EVENT, onLocalChange);
        window.addEventListener('focus', onStoreChange);
        window.addEventListener('pageshow', onStoreChange);
        document.addEventListener('visibilitychange', onVisible);
        return () => {
            window.removeEventListener('storage', onStorage);
            window.removeEventListener(CHANGE_EVENT, onLocalChange);
            window.removeEventListener('focus', onStoreChange);
            window.removeEventListener('pageshow', onStoreChange);
            document.removeEventListener('visibilitychange', onVisible);
        };
    }, [key, decode, initialValue]);
    const getSnapshot = useCallback(() => {
        const cell = cellFor(key, initialValue);
        cell.read(key, browserStore, decode);
        return cell.snapshot();
    }, [key, decode, initialValue]);
    const getServerSnapshot = useCallback(() => initialValue, [initialValue]);
    const value = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
    const isHydrated = useHydrated();

    const updateValue = useCallback((next: LocalStorageUpdate<T>, options?: { clear: boolean }): Promise<LocalStorageUpdateResult> => {
        const cell = cellFor(key, initialValue);
        const apply = (locked: boolean): LocalStorageUpdateResult => {
            const clear = options?.clear && typeof next !== 'function';
            const persisted = clear
                ? cell.clear(key, browserStore, next as T, decode)
                : cell.update(key, browserStore, next, decode, locked);
            window.dispatchEvent(new CustomEvent(CHANGE_EVENT, { detail: key }));
            return persisted ? (locked ? 'persisted' : 'uncoordinated-clear') : 'memory-only';
        };
        try {
            const locks = window.navigator.locks;
            if (locks) return withLocalStorageLock(key, () => apply(true), () => apply(false), (name, run) => locks.request(name, run));
        } catch { /* unavailable lock manager */ }
        return withLocalStorageLock(key, () => apply(true), () => apply(false));
    }, [key, decode, initialValue]);

    return [value, updateValue, isHydrated] as const;
}
