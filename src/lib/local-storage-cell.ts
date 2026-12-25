// One cell per key per browser document. Unavailable storage is an explicit
// memory-only fallback, never a reason to replay a stale persisted snapshot.
export type LocalStorageUpdate<T> = T | ((previous: T) => T);
export type LocalStorageUpdateResult = 'persisted' | 'memory-only' | 'uncoordinated-clear';
type Store = Pick<Storage, 'getItem' | 'setItem'>;
type StoreProvider = () => Store;
type Decode<T> = (raw: unknown) => T;

const REVISION_KEY = '__galaxyStorageRevision';
function hasRevision(candidate: unknown): candidate is Record<string, unknown> {
    if (!candidate || typeof candidate !== 'object') return false;
    const record = candidate as Record<string, unknown>;
    return typeof record[REVISION_KEY] === 'string' && Boolean(record[REVISION_KEY]);
}
export function unpackStorageValue(parsed: unknown): unknown {
    // Keep the array shape for cached old history decoders, which naturally
    // ignore the metadata record. Legacy bare arrays remain readable.
    if (Array.isArray(parsed)) {
        const marker = parsed.at(-1);
        return hasRevision(marker) && Object.keys(marker).length === 1 ? parsed.slice(0, -1) : parsed;
    }
    if (hasRevision(parsed) && Object.prototype.hasOwnProperty.call(parsed, 'value')) return parsed.value;
    return parsed;
}
function packStorageValue<T>(value: T): string | undefined {
    if (value === undefined) return undefined;
    // Even an empty->empty clear must be a fresh revision, otherwise a tab
    // with dirty memory-only records receives no storage notification.
    const revision = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`;
    return JSON.stringify(Array.isArray(value)
        ? [...value, { [REVISION_KEY]: revision }]
        : { [REVISION_KEY]: revision, value });
}

export class LocalStorageCell<T> {
    private value: T;
    private raw: string | null | undefined;
    private dirty = false;

    constructor(private readonly defaultValue: T) {
        this.value = defaultValue;
    }

    // The caller may mark an actual cross-document storage event authoritative.
    // Re-read the current disk value rather than applying possibly delayed
    // event.newValue, which could undo a newer edit.
    read(key: string, getStore: StoreProvider, decode?: Decode<T>, authoritative = false): Store | null {
        let storage: Store;
        let raw: string | null;
        try {
            storage = getStore();
            raw = storage.getItem(key);
        } catch {
            return null;
        }
        if (raw === this.raw && !(authoritative && this.dirty)) return storage;
        let next = this.defaultValue;
        try {
            if (raw !== null) {
                const parsed = unpackStorageValue(JSON.parse(raw));
                next = decode ? decode(parsed) : parsed as T;
            }
        } catch {
            // Malformed or outdated values are not valid persisted state.
        }
        this.value = next;
        this.raw = raw;
        this.dirty = false;
        return storage;
    }

    snapshot(): T {
        return this.value;
    }

    update(key: string, getStore: StoreProvider, next: LocalStorageUpdate<T>, decode?: Decode<T>, persist = true): boolean {
        // Compute against the latest storage, not against a stale React
        // closure. Keep storage writes outside React state updater functions.
        const storage = this.read(key, getStore, decode);
        this.value = typeof next === 'function' ? (next as (previous: T) => T)(this.value) : next;
        this.dirty = true;
        return persist && storage ? this.persist(key, storage) : false;
    }

    // Explicitly replacing with the caller's empty value does not need a
    // read/modify/write cycle. Even when reading fails it can erase storage.
    clear(key: string, getStore: StoreProvider, empty: T, decode?: Decode<T>): boolean {
        this.read(key, getStore, decode);
        this.value = empty;
        this.dirty = true;
        try {
            return this.persist(key, getStore());
        } catch {
            return false;
        }
    }

    private persist(key: string, storage: Store): boolean {
        try {
            const raw = packStorageValue(this.value);
            if (raw === undefined) return false;
            storage.setItem(key, raw);
            this.raw = raw;
            this.dirty = false;
            return true;
        } catch {
            // Keep local edits while the last observed persisted raw value has
            // not changed. Once it changes, the persisted value wins.
            return false;
        }
    }
}

type ExclusiveLock<R> = (key: string, callback: () => R) => Promise<R>;

// Web Locks serializes cooperating tabs. localStorage has no atomic CAS;
// an unsupported or refused lock uses an explicitly non-persisting append
// fallback (clear may independently replace with an empty fresh revision).
// A later lock rejection must never execute an already applied operation twice.
export async function withLocalStorageLock<R>(
    key: string, operation: () => R, fallback: () => R, request?: ExclusiveLock<R>
): Promise<R> {
    if (!request) return fallback();
    let ran = false;
    let completed = false;
    let result!: R;
    const once = () => {
        if (!ran) {
            ran = true;
            result = operation();
            completed = true;
        }
        return result;
    };
    try {
        return await request('galaxy.local-storage:' + key, once);
    } catch (error) {
        if (!ran) return fallback();
        if (completed) return result;
        throw error;
    }
}
