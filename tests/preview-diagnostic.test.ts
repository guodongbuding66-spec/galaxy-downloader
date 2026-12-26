import {describe, expect, it} from 'vitest'
import {classifyPreviewMime, formatPreviewDiagnostic, observedHTTPStatus} from '../src/lib/preview-diagnostic'

describe('private, observed playback diagnostics', () => {
    it.each([0,undefined,NaN,200.5,600,'403',{},null])('never invents status from %j', v => {
        expect(observedHTTPStatus(v)).toBeUndefined()
    })
    it.each([200,206,403,429,503])('accepts measured numeric status %s', v => {
        expect(observedHTTPStatus(v)).toBe(v)
    })
    it.each([['text/html; private=secret','html'],['application/problem+json','json'],
        ['video/mp4','video'],['application/x-mpegurl','playlist'],['','unknown']])('uses only content family for %s', (v, kind) => {
        expect(classifyPreviewMime(v)).toBe(kind)
    })
    it('never attributes earlier observations to an opaque native failure', () => {
        const base = {stage:'media' as const, route:'job' as const, mediaType:'video' as const,
            reason:'MEDIA_UNSUPPORTED', evidence:{httpStatus:403,mime:'html' as const}}
        for (const playback of ['native','hls'] as const) {
            const report = formatPreviewDiagnostic({...base, playback})
            expect(report).toContain('httpStatusSource=NOT_OBSERVED\nhttpStatus=NOT_OBSERVED\nresponseType=unknown')
            expect(report).not.toContain('403')
        }
        expect(formatPreviewDiagnostic({...base, playback:'hls',reason:'HTTP_403'})).toContain('httpStatusSource=HLS_LOADER\nhttpStatus=403')
    })
    it('distinguishes observed denial, successful HTML, and opaque native failure without URLs', () => {
        const common = {stage:'resolver' as const, route:'job' as const, playback:'pending' as const, mediaType:'video' as const}
        const denied = formatPreviewDiagnostic({...common, reason:'ACCESS_DENIED', evidence:{httpStatus:403,mime:'json'}})
        const html = formatPreviewDiagnostic({...common, reason:'RESOLVER', evidence:{httpStatus:200,mime:'html'}})
        const opaque = formatPreviewDiagnostic({...common, stage:'media', route:'direct', playback:'native', reason:'MEDIA_UNSUPPORTED'})
        expect(denied).toContain('httpStatus=403')
        expect(html).toContain('httpStatus=200\nresponseType=html')
        expect(opaque).toContain('httpStatus=NOT_OBSERVED\nresponseType=unknown')
        expect(new Set([denied,html,opaque]).size).toBe(3)
        const attack = formatPreviewDiagnostic({...common, reason:'https://example.invalid/private?token=secret', evidence:{mime:'Cookie=session' as never}})
        expect(attack).not.toMatch(/https:|token|secret|Cookie|session/)
    })
})
