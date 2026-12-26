"""Strict actual batch workspace browser evidence and exported CSV verification."""
import csv,hashlib,io,re
from pathlib import Path
from visual_evidence_integrity import (digest_file,evidence_root,png_dimensions,read_file,read_json,require,verify_manifest)

LOCALES={'en':(1366,'light','Best available'),'zh':(320,'dark','最佳可用'),'zh-tw':(390,'light','最佳可用'),'ja':(390,'dark','最高品質'),'es':(640,'light','Mejor disponible'),'ru':(320,'dark','Лучшее доступное')}
CHECKS={'actualImport','inlineImport','singleFilename','partialTone','clearResetsFeedback','realClipboardPaste','inlinePaste','localizedClipboardDenial','bestLocalized','importNoOverflow','importVisual','planVisual','targetsCenterHit','edgeNoOverlay','edgeActualPagination','receiptVisual','receiptNoOverflow','exportExact','unknownVisual','opaqueGuard','noAutoReplayExactDispatch','bestPayloadPreserved','noFloatingFeedback','noErrors'}
PRIMARY={'reloadGuard','definiteRejection'}
SHOTS=('long-import','clipboard-paste','clipboard-denied','batch-plan','receipt-edge-before','receipt-edge-after','receipt-status','receipt-filtered','unknown-review')
LONG_NAME='QA-'+('LongUnbrokenSourceToken'*7)+'-精确尾部.csv'
CSV='url,title\nhttps://fixture.invalid/owned-csv-a,"A, quoted"\nhttps://fixture.invalid/owned-csv-b,"B\ncontinued"\nhttps://fixture.invalid/owned-csv-c,C\n'
TEXT='\n'.join(f'https://example.invalid/{n}.png?token=test-only' if n<4 or n>=100 else 'invalid' for n in range(1,105))
IMPORT_TEXT={'en':f'Imported {LONG_NAME}','zh':f'已导入 {LONG_NAME}','zh-tw':f'已匯入 {LONG_NAME}','ja':f'{LONG_NAME} を読み込みました','es':f'{LONG_NAME} importado','ru':f'Импортирован {LONG_NAME}'}
PASTED_TEXT={'en':'Batch input pasted','zh':'已粘贴批量输入','zh-tw':'已貼上批次輸入','ja':'一括入力を貼り付けました','es':'Entrada del lote pegada','ru':'Пакетный ввод вставлен'}
UNKNOWN_TEXT={
 'en':'No reliable receipt was received. Some tasks may already be in the local queue. Check the engine before submitting again. Review is retained in this browser tab only; other tabs do not verify the queue.',
 'zh':'未收到可靠回执，部分任务可能已经入队。请先核对本地引擎，再决定是否重新提交。 复核状态仅保留在当前浏览器标签页；其他标签页不会自动核对队列。',
 'zh-tw':'未收到可靠回執，部分工作可能已在佇列中。請先檢查本機引擎，再決定是否重新提交。 複核狀態僅保留在目前瀏覽器分頁；其他分頁不會自動核對佇列。',
 'ja':'確実な受付結果を取得できませんでした。一部はすでにキューに入っている可能性があります。再送信前にローカルエンジンを確認してください。 確認状態は現在のブラウザータブにのみ保持されます。他のタブではキューを確認できません。',
 'es':'No se recibió un comprobante fiable. Algunas tareas podrían estar ya en la cola. Revisa el motor local antes de volver a enviarlas. La revisión se conserva solo en esta pestaña; las demás no verifican la cola.',
 'ru':'Нет достоверного отчёта. Некоторые задания могли попасть в очередь. Перед повторной отправкой проверьте локальный движок. Проверка сохраняется только в текущей вкладке; другие вкладки не проверяют очередь.'}
MANIFEST='manifest.json'


def expected_checks(locale):return CHECKS|(PRIMARY if locale in ('en','zh') else set())
def expected_shots(locale):return {f'{locale}-{tag}.png' for tag in SHOTS+(('unknown-reload','definite-rejection') if locale in ('en','zh') else ())}
def denied_text(locale):
    d=read_json(Path(__file__).resolve().parents[1]/'src/lib/i18n/dictionaries'/f'{locale}.json')['errors']
    return f"{d['clipboardFailed']} · {d['clipboardPermission']}"


def visual(v):
    rows=v['rows'];targets=v['targets'];require(rows and targets,'Missing measured visual rows')
    require(v['fontMin']==min(r['font'] for r in rows)>=12,'Unreadable batch text')
    require(v['ratioMin']==min(r['ratio'] for r in rows if not r['disabledAction'])>=4.5,'Insufficient text contrast')
    require(v['clipped']==[] and all(r['clipped'] is False for r in rows),'Clipped copy')
    require(all(t['w']>=44 and t['h']>=44 for t in targets),'Undersized target')


def overflow(v):
    require(v['document']<=v['viewport']+1 and v['cardScroll']<=v['cardWidth']+2 and v['inner']==[],'Horizontal batch overflow')


def marker(value):return isinstance(value,str) and re.fullmatch('[a-f0-9]{32}',value) is not None


def inspect(root):
    root=evidence_root(root);rows=read_json(root/'report.json');seen=set();files={'report.json'}
    require(isinstance(rows,list) and len(rows)==len(LOCALES),'Incorrect batch locale count')
    for row in rows:
        locale=row['locale'];require(locale in LOCALES and locale not in seen,'Missing or duplicate locale');seen.add(locale)
        width,theme,best=LOCALES[locale];primary=locale in ('en','zh')
        require((row['width'],row['theme'])==(width,theme) and row['result']=='PASS','Unexpected viewport or failure')
        require(set(row['checks'])==expected_checks(locale) and all(v is True for v in row['checks'].values()) and row['errors']==[],'Missing or failed batch assertion')
        require(row['defaultLabels']==[best,best],'Wrong localized best quality')
        input_e=row['inputEvidence'];require(input_e['importedValue']==CSV and input_e['importPostCount']==0 and input_e['fileNameCount']==1 and input_e['clearFeedbackCount']==0,'Wrong actual import/clear state')
        require(input_e['importFeedback']=={'count':1,'role':'status','text':IMPORT_TEXT[locale]} and input_e['pasteFeedback']=={'count':1,'role':'status','text':PASTED_TEXT[locale]} and input_e['deniedFeedback']=={'count':1,'role':'alert','text':denied_text(locale)},'Missing or wrong localized inline input feedback')
        require(input_e['pasteValue']==TEXT and input_e['denied']=='denied' and input_e['restored']=='granted' and input_e['inputUnchanged'] is True,'Incorrect real clipboard behavior')
        for key in ('importVisual','planVisual','receiptVisual','confirmedVisual','unknownVisual'):visual(row[key])
        for key in ('importOverflow','receiptOverflow'):overflow(row[key])
        require(len(row['targetHits'])==6 and all(h['points'][0]['hit'] is True and h['rect']['w']>=44 and h['rect']['h']>=44 for h in row['targetHits']),'Unreachable main input/plan control')
        edge=row['receiptEdge'];require(len(edge['points'])==5 and all(p['hit'] is True and p['toast'] is False for p in edge['points']) and edge['rect']['w']>=44 and edge['rect']['h']>=44,'Receipt control was obscured')
        state=row['receiptState'];require(state['partialTone']=='warning' and state['rowBeforeEdge']=='1' and state['rowAfterEdge']=='21' and state['filteredRow']=='99' and state['rejectedRow']=='101' and state['unknownMessage']==UNKNOWN_TEXT[locale],'Incorrect real receipt or queue review state')
        require(state['rejectedTone']==('error' if primary else None),'Incorrect definite rejection tone')
        expected_toasts={'import','paste','clipboard-denied','receipt','unknown'}|({'rejected'} if primary else set())
        require(set(row['toastRects'])==expected_toasts and all(t==[] for t in row['toastRects'].values()),'Floating overlay found')
        posts=row['posts'];require([p['mode'] for p in posts]==['receipt','unknown']+(['rejected'] if primary else []),'Duplicate or missing actual POST')
        for p in posts:
            require(p['host'] in ('localhost','127.0.0.1') and p['payload']['input']==TEXT and p['payload']['format']=='txt','Unexpected local destination or source payload')
            o=p['payload']['options'];require(o['videoQuality']=='best' and o['audioQuality']=='best' and o['includeAudio'] is True and o['includeCover'] is False and o['skipPreviouslyDownloaded'] is False,'Translated display text leaked into quality values')
        require(posts[0]['payload']['options']['includeSubtitle'] is True,'Actual batch plan selection lost')
        m=row['markers'];require(marker(m['before']) and m['known'] is None and marker(m['unknown']) and m['afterEdit']==m['unknown'] and m['afterRejected'] is None,'Unknown-receipt marker was lost or leaked')
        require(m['reload']==(m['unknown'] if primary else None),'Reload review fence missing')
        export_name=f'{locale}-receipt.csv';raw=read_file(root/export_name,1024*1024);body=raw.decode('utf-8-sig');reader=csv.DictReader(io.StringIO(body));data=list(reader)
        require(reader.fieldnames==['row','state','code','http_status'] and len(data)==101 and [r['row'] for r in data]==[str(n) for n in range(1,102)] and [r['state'] for r in data].count('accepted')==4 and [r['state'] for r in data].count('issue')==96 and [r['state'] for r in data].count('rejected')==1 and 'example.invalid' not in body and 'test-only' not in body,'Incorrect or leaking real CSV export')
        require(row['export']=={'name':'galaxy-batch-receipt.csv','rows':101,'sha256':hashlib.sha256(raw).hexdigest()},'CSV hash/count mismatch')
        shots=row['screens'];expected=expected_shots(locale);require(len(shots)==len(expected) and set(shots)==expected,'Missing raw batch screenshots')
        for name in expected:require(png_dimensions(root/name)==(width,844),'Wrong screenshot viewport')
        files.update(expected);files.add(export_name)
    require(seen==set(LOCALES) and {p.name for p in root.iterdir()}-{MANIFEST}==files,'Wrong original evidence inventory')
    return {name:digest_file(root/name) for name in sorted(files)}


def verify(root,create=False):return verify_manifest(root,inspect(root),create,'Raw batch workbench evidence changed')
