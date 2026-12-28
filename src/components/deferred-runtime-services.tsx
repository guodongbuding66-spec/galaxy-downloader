'use client'

import dynamic from 'next/dynamic'
import { RuntimeFailureBoundary } from '@/components/runtime-failure-boundary'

const RuntimeServices = dynamic(
    () => import('@/components/runtime-services').then((m) => m.RuntimeServices),
    { ssr: false }
)

export function DeferredRuntimeServices() {
    return <RuntimeFailureBoundary><RuntimeServices /></RuntimeFailureBoundary>
}
