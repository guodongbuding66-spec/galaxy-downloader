import { afterEach, expect, it, vi } from 'vitest'
import { initializeOptionalServiceWorker } from '../src/components/service-worker-registration'

const mocks = vi.hoisted(() => ({
    register: vi.fn(),
    messageSkipWaiting: vi.fn(),
    listeners: new Map<string, () => void>(),
    created: vi.fn(),
}))
vi.mock('@serwist/window', () => ({
    Serwist: class {
        constructor(...args: unknown[]) { mocks.created(...args) }
        register = mocks.register
        messageSkipWaiting = mocks.messageSkipWaiting
        addEventListener(type: string, callback: () => void) { mocks.listeners.set(type, callback) }
    },
}))

afterEach(() => {
    vi.unstubAllGlobals()
    vi.unstubAllEnvs()
    vi.restoreAllMocks()
    mocks.register.mockReset()
    mocks.created.mockReset()
    mocks.messageSkipWaiting.mockReset()
    mocks.listeners.clear()
})

const active = () => false

it('does not try to register when the browser lacks service-worker support', async () => {
    vi.stubGlobal('navigator', {})
    vi.stubEnv('NODE_ENV', 'production')
    await initializeOptionalServiceWorker(active)
    expect(mocks.register).not.toHaveBeenCalled()
})

it('observes both denied registration and optional development cleanup failures', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const rejection = new TypeError("Cannot read properties of undefined (reading 'waiting')")
    vi.stubEnv('NODE_ENV', 'production')
    vi.stubGlobal('navigator', { serviceWorker: {} })
    mocks.register.mockRejectedValue(rejection)
    await expect(initializeOptionalServiceWorker(active)).resolves.toBeUndefined()
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('Optional service worker'), rejection)

    vi.stubEnv('NODE_ENV', 'development')
    const cleanupError = new DOMException('Storage access denied', 'SecurityError')
    const unregister = vi.fn().mockRejectedValue(cleanupError)
    vi.stubGlobal('navigator', { serviceWorker: { getRegistrations: async () => [{ unregister }] } })
    await expect(initializeOptionalServiceWorker(active)).resolves.toBeUndefined()
    expect(unregister).toHaveBeenCalledOnce()
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('Optional service worker'), cleanupError)
})

it('keeps the refresh-after-update lifecycle when registration succeeds', async () => {
    const reload = vi.fn()
    vi.stubEnv('NODE_ENV', 'production')
    vi.stubGlobal('navigator', { serviceWorker: {} })
    vi.stubGlobal('window', { location: { reload } })
    mocks.register.mockResolvedValue({})
    await initializeOptionalServiceWorker(active)
    expect(mocks.created).toHaveBeenCalledWith('/sw.js', { scope: '/', type: 'classic' })
    expect(mocks.register).toHaveBeenCalledOnce()
    mocks.listeners.get('waiting')?.()
    expect(mocks.messageSkipWaiting).toHaveBeenCalledOnce()
    expect(reload).not.toHaveBeenCalled()
    mocks.listeners.get('controlling')?.()
    expect(reload).toHaveBeenCalledOnce()
})

it('does not reload an unmounted registration', async () => {
    vi.stubEnv('NODE_ENV', 'production')
    vi.stubGlobal('navigator', { serviceWorker: {} })
    const reload = vi.fn()
    vi.stubGlobal('window', { location: { reload } })
    let cancelled = false
    mocks.register.mockResolvedValue({})
    await initializeOptionalServiceWorker(() => cancelled)
    mocks.listeners.get('waiting')?.()
    cancelled = true
    mocks.listeners.get('controlling')?.()
    expect(reload).not.toHaveBeenCalled()
})
