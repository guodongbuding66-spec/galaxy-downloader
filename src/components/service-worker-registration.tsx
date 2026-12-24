'use client'

import { useEffect } from 'react'

/**
 * A service worker is an optional enhancement. Privacy policies, storage
 * restrictions and registration failures must not interrupt the downloader.
 */
export async function initializeOptionalServiceWorker(cancelled: () => boolean): Promise<void> {
    try {
        if (!('serviceWorker' in navigator) || cancelled()) {
            return
        }

        if (process.env.NODE_ENV !== 'production') {
            const registrations = await navigator.serviceWorker.getRegistrations()
            await Promise.all(registrations.map((registration) => registration.unregister()))
            return
        }

        const { Serwist } = await import('@serwist/window')
        if (cancelled()) return

        const serwist = new Serwist('/sw.js', {
            scope: '/',
            type: 'classic',
        })

        serwist.addEventListener('waiting', () => {
            if (cancelled()) return
            serwist.addEventListener('controlling', () => {
                if (!cancelled()) window.location.reload()
            })
            serwist.messageSkipWaiting()
        })

        // Some environments disallow registration even when the API exists.
        // Observe the promise, including rejection from inside Serwist.
        await serwist.register()
    } catch (error) {
        console.warn('[Galaxy Downloader] Optional service worker could not be initialized', error)
    }
}

export function ServiceWorkerRegistration() {
    useEffect(() => {
        let cancelled = false
        void initializeOptionalServiceWorker(() => cancelled)
        return () => {
            cancelled = true
        }
    }, [])

    return null
}
