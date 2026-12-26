'use client'

import { useCallback, useEffect, useState } from 'react'
import { CheckCircle2, HardDriveDownload, Play, RefreshCw } from 'lucide-react'
import { usePathname } from 'next/navigation'

import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { LOCAL_ENGINE_RELEASE_URL, LOCAL_ENGINE_REQUIRED_VERSION } from '@/lib/local-engine'
import { getLocalEngineBridgeStatus } from '@/lib/local-engine-bridge'
import { getLocalImageEngineVersion } from '@/lib/local-image-engine'

type Status = 'checking' | 'ready' | 'limited' | 'offline'

type Copy = {
  ready: string
  limited: string
  checking: string
  offline: string
  download: string
  open: string
  retry: string
}

const COPY: Record<string, Copy> = {
  zh: {
    ready: '本地引擎已连接 · 原图、大文件和批量打包优先在本机完成',
    limited: '本地引擎已连接，但原图/批量能力未全部确认。请检查引擎版本（需 {version}+）与权限。',
    checking: '正在检测本地引擎…',
    offline: '可直接在线解析公开链接；部分平台、原图、大文件与批量下载可配合本地引擎',
    download: '下载引擎',
    open: '打开引擎',
    retry: '重新检测',
  },
  'zh-tw': {
    ready: '本機引擎已連線 · 原圖、大檔案與批次打包優先在本機完成',
    limited: '本機引擎已連線，但原圖／批次能力未完整確認。請檢查引擎版本（需 {version}+）及權限。',
    checking: '正在檢測本機引擎…',
    offline: '可直接線上解析公開連結；部分平台、原圖、大檔案與批次下載可搭配本機引擎',
    download: '下載引擎',
    open: '開啟引擎',
    retry: '重新檢測',
  },
  en: {
    ready: 'Local Engine connected · originals, large files and batch archives stay on this device',
    limited: 'Local Engine is connected, but original-image or batch capabilities are unconfirmed. Check version {version}+ and permissions.',
    checking: 'Checking Local Engine…',
    offline: 'Try public links online. Local Engine helps with supported platforms, originals, large files and batch downloads.',
    download: 'Download engine',
    open: 'Open engine',
    retry: 'Check again',
  },
  ja: {
    ready: 'Local Engine 接続済み · 原画像・大容量・一括保存はこのPCで処理します',
    limited: 'Local Engine は接続済みですが、原画像・一括保存の機能を確認できません。バージョン {version}+ と権限を確認してください。',
    checking: 'Local Engine を確認中…',
    offline: '公開リンクはオンラインで解析できます。一部のサイト、原画像、大容量、一括保存には Local Engine を利用できます。',
    download: 'エンジンを取得',
    open: 'エンジンを開く',
    retry: '再確認',
  },
  es: {
    ready: 'Local Engine conectado · originales, archivos grandes y lotes se procesan en este equipo',
    limited: 'Local Engine está conectado, pero no se confirmaron las funciones de originales o lotes. Comprueba la versión {version}+ y los permisos.',
    checking: 'Comprobando Local Engine…',
    offline: 'Prueba los enlaces públicos en línea. Local Engine ayuda con algunos sitios, archivos originales, grandes y por lotes.',
    download: 'Descargar motor',
    open: 'Abrir motor',
    retry: 'Comprobar',
  },
  ru: {
    ready: 'Local Engine подключён · оригиналы, большие файлы и архивы скачиваются на этом ПК',
    limited: 'Local Engine подключён, но поддержка оригиналов или пакетных загрузок не подтверждена. Проверьте версию {version}+ и разрешения.',
    checking: 'Проверка Local Engine…',
    offline: 'Общедоступные ссылки можно анализировать онлайн. Local Engine помогает с некоторыми платформами, оригиналами, большими файлами и пакетными загрузками.',
    download: 'Скачать',
    open: 'Открыть',
    retry: 'Проверить',
  },
}

function localeFromPath(pathname: string): string {
  return pathname.split('/').filter(Boolean)[0] || 'en'
}

export function LocalEngineSetupHint({ className }: { className?: string }) {
  const pathname = usePathname()
  const copy = COPY[localeFromPath(pathname)] || COPY.en
  const [status, setStatus] = useState<Status>('checking')
  const [version, setVersion] = useState<string | null>(null)

  const check = useCallback(async () => {
    const media = await getLocalEngineBridgeStatus()
    if (!media) {
      setVersion(null)
      setStatus('offline')
      return
    }
    setVersion(media.version)
    const imageVersion = await getLocalImageEngineVersion()
    setStatus(imageVersion && media.batchDownloadReady ? 'ready' : 'limited')
  }, [])

  useEffect(() => {
    const initialCheckTimer = window.setTimeout(() => {
      void check()
    }, 0)
    const onFocus = () => void check()
    window.addEventListener('focus', onFocus)
    return () => {
      window.clearTimeout(initialCheckTimer)
      window.removeEventListener('focus', onFocus)
    }
  }, [check])

  const launch = () => {
    window.location.href = 'galaxy-downloader://open'
    window.setTimeout(() => void check(), 1800)
  }

  const retry = () => {
    setStatus('checking')
    void check()
  }

  if (status === 'ready') {
    return (
      <div className={cn('flex min-w-0 items-center gap-1.5 text-[11px] text-muted-foreground', className)}>
        <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
        <span data-engine-setup-status="ready" className="min-w-0 break-words">{copy.ready}{version ? ` · v${version}` : ''}</span>
      </div>
    )
  }

  const message = status === 'checking' ? copy.checking : status === 'limited' ? copy.limited.replace('{version}', LOCAL_ENGINE_REQUIRED_VERSION) : copy.offline
  return (
    <div className={cn('flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-[11px]', className)}>
      <span data-engine-setup-status={status} className="text-muted-foreground">{message}</span>
      <div className="flex shrink-0 items-center gap-0.5">
        <Button size="xs" variant="ghost" className="h-7 px-2" asChild>
          <a href={LOCAL_ENGINE_RELEASE_URL}>
            <HardDriveDownload className="h-3.5 w-3.5" aria-hidden="true" />
            {copy.download}
          </a>
        </Button>
        <Button size="xs" variant="ghost" className="h-7 px-2" type="button" onClick={launch}>
          <Play className="h-3.5 w-3.5" aria-hidden="true" />
          {copy.open}
        </Button>
        <Button
          size="icon"
          variant="ghost"
          className="h-7 w-7"
          type="button"
          onClick={retry}
          aria-label={copy.retry}
          title={copy.retry}
          disabled={status === 'checking'}
        >
          <RefreshCw className={cn('h-3.5 w-3.5', status === 'checking' && 'animate-spin')} aria-hidden="true" />
        </Button>
      </div>
    </div>
  )
}
