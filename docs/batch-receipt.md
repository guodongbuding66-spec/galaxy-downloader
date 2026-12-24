# Batch submission receipts

In the Batch download workbench, submit to a compatible local engine. The receipt
is an admission record, not a download-completion report or a live queue. It
lists the original row number and the engine's code for each input issue,
rejection, or accepted task. Unattempted items have counts only. Row zero is
a batch-wide diagnostic, and CSV row identifiers use the engine's numbering,
not necessarily physical line numbers when records span lines.

Choose a status and enter an exact row number or a case-insensitive part of a
code. Filters apply to every returned record, not just the current 20-row page.
The CSV action exports all matching records (row, state, code, HTTP status),
without input URLs, titles, or free-form engine messages. Nothing is sent by
searching, paging, or exporting. No receipts are persisted.

A status probe may try two loopback addresses. A batch submission is sent
only once, with no address or redirect replay. The ordinary single download,
cancel, pause, resume, discard, and open-folder controls use the same rule. A lost reply does not mean that
the engine rejected the jobs. Check its queue before intentionally resubmitting.
While a submission is in flight its input is locked. Repeating the most
recently accepted or uncertain input in this mounted workbench requires an
explicit acknowledgment. This is not historical or cross-tab deduplication:
after a different accepted submission or a page reload, check the queue yourself.

Design reference: [TanStack Table's client-side pagination guide](https://tanstack.com/table/v8/docs/guide/pagination)
and [filtering guide](https://tanstack.com/table/latest/docs/framework/react/guide/column-filtering)
([MIT license](https://github.com/TanStack/table/blob/main/LICENSE)). Galaxy uses its
own narrow receipt model and native controls; no third-party table code, assets
or additional runtime dependencies are included.

Browser regression (loopback site only, the local-engine responses are synthetic):
`python scripts/batch-receipt-smoke.py --origin http://127.0.0.1:8787`.
