import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { checkFFmpegExit, EngineStartupError, withFFmpeg } from '../src/lib/ffmpeg'

const fixtures = vi.hoisted(() => ({
  load: vi.fn<() => Promise<boolean>>(),
  terminated: 0,
}))
vi.mock('@ffmpeg/ffmpeg', () => ({
  FFFSType: {},
  FFmpeg: class {
    load = fixtures.load
    terminate() { fixtures.terminated++ }
  },
}))

describe('task-owned browser media worker', () => {
  beforeEach(() => {
    fixtures.load.mockReset().mockResolvedValue(true)
    fixtures.terminated = 0
    vi.stubGlobal('fetch', vi.fn(async () => new Response(new Uint8Array([1, 2, 3]))))
    vi.spyOn(console, 'warn').mockImplementation(() => {})
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('accepts a cold app-hosted core, reports real bytes, and releases all URLs', async () => {
    const revoke = vi.spyOn(URL, 'revokeObjectURL')
    const bytes = vi.fn()
    const result = await withFFmpeg(undefined, async () => 'done', bytes)
    expect(result).toBe('done')
    expect(bytes).toHaveBeenLastCalledWith(9) // script + two parts, not an invented percentage
    expect(fixtures.load).toHaveBeenCalledTimes(1)
    expect(revoke).toHaveBeenCalledTimes(2)
    expect(fixtures.terminated).toBe(1)
  })

  it('terminates even a noncooperative startup, then retries in a fresh worker', async () => {
    const cancel = new AbortController()
    let began!: () => void
    const begun = new Promise<void>(r => { began = r })
    fixtures.load.mockImplementationOnce(() => { began(); return new Promise(() => {}) })
    const run = vi.fn()
    const first = withFFmpeg(cancel.signal, run)
    await begun
    cancel.abort()
    await expect(first).rejects.toMatchObject({name:'AbortError'})
    expect(run).not.toHaveBeenCalled()
    expect(fixtures.terminated).toBe(1)
    expect(await withFFmpeg(undefined, async () => 2)).toBe(2)
    expect(fixtures.terminated).toBe(2)
  })

  it('never starts assets or a worker for an already canceled task', async () => {
    const cancel = new AbortController()
    cancel.abort()
    await expect(withFFmpeg(cancel.signal, vi.fn())).rejects.toMatchObject({name:'AbortError'})
    expect(fetch).not.toHaveBeenCalled()
  })

  it('terminates only the canceled operation during a running mux', async () => {
    const a = new AbortController()
    let started!: () => void
    const begun = new Promise<void>(r => { started = r })
    const first = withFFmpeg(a.signal, () => { started(); return new Promise(() => {}) })
    await begun
    const second = withFFmpeg(undefined, async () => 'second')
    a.abort()
    await expect(first).rejects.toMatchObject({name:'AbortError'})
    expect(await second).toBe('second')
    expect(fixtures.terminated).toBe(2)
  })

  it('uses one startup time budget when workers never respond', async () => {
    vi.useFakeTimers({toFake:['setTimeout','clearTimeout','performance']})
    fixtures.load.mockImplementation(() => new Promise(() => {}))
    const run = vi.fn()
    const finished = expect(withFFmpeg(undefined, run)).rejects.toBeInstanceOf(EngineStartupError)
    await vi.advanceTimersByTimeAsync(90_001)
    await finished
    expect(run).not.toHaveBeenCalled()
    expect(fixtures.terminated).toBeLessThanOrEqual(2)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('rejects nonzero FFmpeg output before a file is saved', () => {
    expect(() => checkFFmpegExit(1)).toThrow('code 1')
    expect(() => checkFFmpegExit(0)).not.toThrow()
  })
})
