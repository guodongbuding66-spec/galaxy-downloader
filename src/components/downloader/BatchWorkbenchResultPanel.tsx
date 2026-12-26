'use client'

import { useId, useMemo, useState } from 'react'
import { usePathname } from 'next/navigation'
import { AlertTriangle, CheckCircle2 } from 'lucide-react'

import type { LocalEngineBatchSubmissionResult } from '@/lib/local-engine-bridge'

import { Button } from '@/components/ui/button'
import {batchReceiptCopy, issueHint} from './batch-receipt-copy'
import {batchReceiptCsv, buildBatchReceipt, filterBatchReceipt, receiptCode, receiptPage, type ReceiptFilter} from './batch-receipt'

type Copy = {
  accepted: string
  partial: string
  rejected: string
  stopped: string
  acceptedCount: string
  startedCount: string
  queuedCount: string
  rejectedCount: string
  remainingCount: string
  inputIssues: string
  stoppedCode: string
}

const COPY: Record<string, Copy> = {
  zh: {
    accepted: '批量任务已接收', partial: '部分任务已接收', rejected: '批量任务未接收', stopped: '批量提交已停止', acceptedCount: '已接收', startedCount: '已开始', queuedCount: '已排队', rejectedCount: '被拒绝', remainingCount: '未尝试', inputIssues: '输入问题', stoppedCode: '停止原因：{code}',
  },
  'zh-tw': {
    accepted: '批次工作已接收', partial: '部分工作已接收', rejected: '批次工作未接收', stopped: '批次提交已停止', acceptedCount: '已接收', startedCount: '已開始', queuedCount: '已排隊', rejectedCount: '被拒絕', remainingCount: '未嘗試', inputIssues: '輸入問題', stoppedCode: '停止原因：{code}',
  },
  en: {
    accepted: 'Batch accepted', partial: 'Batch partially accepted', rejected: 'Batch rejected', stopped: 'Batch submission stopped', acceptedCount: 'Accepted', startedCount: 'Started', queuedCount: 'Queued', rejectedCount: 'Rejected', remainingCount: 'Not attempted', inputIssues: 'Input issues', stoppedCode: 'Stopped: {code}',
  },
  ja: {
    accepted: '一括ジョブを受け付けました', partial: '一部のジョブを受け付けました', rejected: '一括ジョブは受け付けられませんでした', stopped: '一括送信を停止しました', acceptedCount: '受付済み', startedCount: '開始', queuedCount: '待機中', rejectedCount: '拒否', remainingCount: '未試行', inputIssues: '入力の問題', stoppedCode: '停止理由：{code}',
  },
  es: {
    accepted: 'Lote aceptado', partial: 'Lote aceptado parcialmente', rejected: 'Lote rechazado', stopped: 'Envío del lote detenido', acceptedCount: 'Aceptadas', startedCount: 'Iniciadas', queuedCount: 'En cola', rejectedCount: 'Rechazadas', remainingCount: 'Sin intentar', inputIssues: 'Problemas de entrada', stoppedCode: 'Detenido: {code}',
  },
  ru: {
    accepted: 'Пакет принят', partial: 'Пакет принят частично', rejected: 'Пакет отклонён', stopped: 'Пакетная отправка остановлена', acceptedCount: 'Принято', startedCount: 'Запущено', queuedCount: 'В очереди', rejectedCount: 'Отклонено', remainingCount: 'Не проверено', inputIssues: 'Проблемы ввода', stoppedCode: 'Остановлено: {code}',
  },
}

function copyFor(pathname: string | null): Copy {
  const locale = pathname?.split('/').filter(Boolean)[0] || 'en'
  return Object.hasOwn(COPY,locale) ? COPY[locale] : COPY.en
}

function statusTitle(result: LocalEngineBatchSubmissionResult, copy: Copy): string {
  if (result.code === 'BATCH_ACCEPTED') return copy.accepted
  if (result.code === 'BATCH_PARTIAL') return copy.partial
  if (result.code === 'BATCH_STOPPED') return copy.stopped
  return copy.rejected
}

export function BatchWorkbenchResultPanel({ result }: { result: LocalEngineBatchSubmissionResult | null }) {
  const pathname = usePathname()
  const copy = copyFor(pathname)
  if (!result) return null

  const tone = result.code === 'BATCH_ACCEPTED' ? 'success' : result.code === 'BATCH_PARTIAL' || result.code === 'BATCH_STOPPED' ? 'warning' : 'error'
  const metrics = [
    [copy.acceptedCount, result.acceptedCount],
    [copy.startedCount, result.startedCount],
    [copy.queuedCount, result.queuedCount],
    [copy.rejectedCount, result.rejectedCount],
    [copy.remainingCount, result.remainingCount],
    [copy.inputIssues, result.inputIssueCount],
  ] as const

  return (
    <div className="mt-3 min-w-0 border-t pt-3">
      <div role="status" data-batch-receipt-tone={tone} className="flex items-start gap-2">
        {tone === 'success' ? (
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[hsl(var(--success))]" aria-hidden="true" />
        ) : (
          <AlertTriangle className={`mt-0.5 h-4 w-4 shrink-0 ${tone === 'warning' ? 'text-[hsl(var(--warning))]' : 'text-destructive'}`} aria-hidden="true" />
        )}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-sm font-semibold leading-snug [overflow-wrap:anywhere]">{statusTitle(result, copy)}</span>
            <span className="rounded border px-1.5 py-0.5 text-xs font-medium text-muted-foreground break-all">{receiptCode(result.code)}</span>
            <span className="text-xs uppercase text-muted-foreground">{result.format}</span>
          </div>
          {result.stoppedCode ? (
            <div className="mt-1 text-xs leading-relaxed text-muted-foreground [overflow-wrap:anywhere]">
              {copy.stoppedCode.replace('{code}', receiptCode(result.stoppedCode))}
            </div>
          ) : null}
        </div>
      </div>

      <div className="mt-2 grid min-w-0 grid-cols-2 gap-x-3 gap-y-2 border-y py-3 @min-[520px]/batch:grid-cols-3 @min-[840px]/batch:grid-cols-6">
        {metrics.map(([label, value]) => (
          <div key={label} className="min-w-0 px-1">
            <div className="text-xs leading-relaxed text-muted-foreground [overflow-wrap:anywhere]">{label}</div>
            <div className="mt-1 text-sm font-semibold tabular-nums">{value}</div>
          </div>
        ))}
      </div>

      <Receipt result={result} pathname={pathname} />
    </div>
  )
}

function Receipt({result, pathname}: {result: LocalEngineBatchSubmissionResult; pathname: string | null}) {
  const copy = batchReceiptCopy(pathname)
  const [filter, setFilter] = useState<ReceiptFilter>('all')
  const [query, setQuery] = useState('')
  const [pageIndex, setPageIndex] = useState(0)
  const rows = useMemo(() => buildBatchReceipt(result), [result])
  const matching = useMemo(() => filterBatchReceipt(rows, filter, query), [rows, filter, query])
  const {page, pages, first, last, visible} = receiptPage(matching, pageIndex)
  const titleId = useId()
  const exportRows = () => {
    if (!matching.length) return
    const url = URL.createObjectURL(new Blob([batchReceiptCsv(matching)], {type:'text/csv;charset=utf-8'}))
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = 'galaxy-batch-receipt.csv'
    anchor.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 30_000)
  }
  return (
    <section aria-labelledby={titleId} className="mt-3 min-w-0 space-y-2">
      <h3 id={titleId} className="text-sm font-medium">{copy.title}</h3>
      <p className="text-xs text-muted-foreground">{copy.note}</p>
      <div className="grid min-w-0 gap-3 @min-[440px]/batch:grid-cols-2">
        <label className="grid min-w-0 gap-1.5 text-[13px] font-medium">
          {copy.filter}
          <select value={filter} className="h-11 w-full min-w-0 rounded-md border bg-background px-2 text-[13px]" onChange={event => {setFilter(event.target.value as ReceiptFilter); setPageIndex(0)}}>
            {(['all', 'issue', 'rejected', 'accepted'] as const).map(kind => <option key={kind} value={kind}>{copy[kind]}</option>)}
          </select>
        </label>
        <label className="grid min-w-0 gap-1.5 text-[13px] font-medium">
          {copy.search}
          <input type="search" maxLength={64} value={query} className="h-11 w-full min-w-0 rounded-md border bg-background px-2 text-[13px]" onChange={event => {setQuery(event.target.value); setPageIndex(0)}} />
        </label>
      </div>
      <table className="w-full table-fixed text-start text-xs [overflow-wrap:anywhere]">
        <caption className="sr-only">{copy.title}</caption>
        <thead className="border-y text-muted-foreground"><tr>
          <th scope="col" className="w-1/5 px-1 py-1.5 text-start font-medium">{copy.row}</th>
          <th scope="col" className="w-1/3 px-1 py-1.5 text-start font-medium">{copy.status}</th>
          <th scope="col" className="px-1 py-1.5 text-start font-medium">{copy.code}</th>
        </tr></thead>
        <tbody className="divide-y">
          {visible.map((entry, i) => <tr key={first+i}>
            <th scope="row" className="break-words px-1 py-1.5 text-start align-top font-medium tabular-nums">{entry.row || copy.batch}</th>
            <td className="break-words px-1 py-1.5 align-top">{copy[entry.kind]}</td>
            <td className="px-1 py-1.5 align-top">
              <span className="break-all font-mono">{entry.code}</span>
              {entry.kind === 'issue' && issueHint(entry.code, copy) ? <span className="block break-words text-muted-foreground">{issueHint(entry.code, copy)}</span> : null}
            </td>
          </tr>)}
        </tbody>
      </table>
      <p role="status" className="text-xs tabular-nums text-muted-foreground">
        {matching.length ? copy.range.replace('{first}', String(first)).replace('{last}', String(last)).replace('{total}', String(matching.length)) : copy.empty}
      </p>
      <div className="flex min-w-0 flex-wrap gap-2">
        <Button type="button" variant="outline" className="h-auto min-h-11 max-w-full whitespace-normal px-3 text-[13px] leading-snug" disabled={page === 0} onClick={() => setPageIndex(page-1)}>{copy.prev}</Button>
        <Button type="button" variant="outline" className="h-auto min-h-11 max-w-full whitespace-normal px-3 text-[13px] leading-snug" disabled={page+1 >= pages} onClick={() => setPageIndex(page+1)}>{copy.next}</Button>
        <Button type="button" variant="outline" className="h-auto min-h-11 max-w-full whitespace-normal px-3 text-[13px] leading-snug" disabled={!matching.length} onClick={exportRows}>{copy.export}</Button>
      </div>
    </section>
  )
}
