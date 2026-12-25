import { describe, expect, it } from 'vitest'

import {ApiRequestError, resolveApiErrorMessage} from '../src/lib/api-errors.ts'

const dict = {
    errors: {
        downloadError: 'Generic error',
        api: {
            BAD_REQUEST: 'Bad request message',
            INVALID_JSON: 'INVALID_JSON',
            UNSUPPORTED_PLATFORM: 'UNSUPPORTED_PLATFORM',
            PLATFORM_MISMATCH: 'PLATFORM_MISMATCH',
            INVALID_DOWNLOAD_TYPE: 'INVALID_DOWNLOAD_TYPE',
            INVALID_QUALITY: 'INVALID_QUALITY',
            NOT_FOUND: 'NOT_FOUND',
            DOWNLOAD_URL_NOT_FOUND: 'DOWNLOAD_URL_NOT_FOUND',
            RATE_LIMITED: 'RATE_LIMITED',
            UPSTREAM_ERROR: 'UPSTREAM_ERROR',
            SERVICE_UNAVAILABLE: 'SERVICE_UNAVAILABLE',
            INTERNAL_ERROR: 'INTERNAL_ERROR',
            FEEDBACK_SUBMIT_FAILED: 'FEEDBACK_SUBMIT_FAILED',
            MEDIA_PROCESSOR_INIT_FAILED: 'MEDIA_PROCESSOR_INIT_FAILED',
            PARSE_FAILED: 'PARSE_FAILED',
        },
    },
} as const

describe('resolveApiErrorMessage', () => {
it('uses localized message when api error code is known', () => {
    const error = new ApiRequestError({code: 'BAD_REQUEST'})
    expect(resolveApiErrorMessage(error, dict as never)).toBe('Bad request message')
})

it('falls back to backend message when api code is missing', () => {
    const error = new ApiRequestError({fallbackMessage: 'Backend message'})
    expect(resolveApiErrorMessage(error, dict as never)).toBe('Backend message')
})

it('falls back to generic message when error payload is empty', () => {
    const error = new ApiRequestError({})
    expect(resolveApiErrorMessage(error, dict as never)).toBe('Generic error')
})
})

it.each(['en','zh','zh-tw','es','ja','ru'])('localizes source HTTP 403 and optional local failure for %s',async(lang)=>{
    const locale=(await import(`../src/lib/i18n/dictionaries/${lang}.json`)).default
    const denied=new ApiRequestError({code:'ACCESS_DENIED',status:403,details:{parser:'web-document',upstreamStatus:403}})
    const msg=resolveApiErrorMessage(denied,locale)
    expect(msg).toBe(locale.errors.onlineSourceDenied)
    expect(msg).toContain('403')
    const mismatch=new ApiRequestError({code:'NOT_FOUND',status:404,details:{parser:'web-document',productIdentityUnverified:true}})
    expect(resolveApiErrorMessage(mismatch,locale)).toBe(locale.errors.productIdentityUnverified)
    const realMissing=new ApiRequestError({code:'NOT_FOUND',status:404,details:{parser:'web-document',upstreamStatus:404}})
    expect(resolveApiErrorMessage(realMissing,locale)).toBe(locale.errors.api.NOT_FOUND)
    const offline=new ApiRequestError({code:'LOCAL_ENGINE_PARSE_FAILED',fallbackMessage:'无法访问 Galaxy Local Engine'})
    expect(resolveApiErrorMessage(offline,locale)).toBe(locale.errors.api.LOCAL_ENGINE_PARSE_FAILED)
})
