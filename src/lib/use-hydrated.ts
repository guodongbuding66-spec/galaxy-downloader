'use client'

import { useSyncExternalStore } from 'react'

const subscribe = () => () => {}
const getClientSnapshot = () => true
const getServerSnapshot = () => false

// Interactive SSR placeholders remain disabled until React can handle input.
export function useHydrated() {
    return useSyncExternalStore(subscribe, getClientSnapshot, getServerSnapshot)
}
