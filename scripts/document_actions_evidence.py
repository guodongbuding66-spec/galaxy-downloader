"""Strict verifier of actual document-action screenshots, clipboard and downloads.
Validates recorded evidence and original files, not the browser's authenticity.
"""
import argparse
import hashlib
from document_actions_fixture import CASES, LOCALES, DOWNLOAD_FEEDBACK, A, B, C, TITLE, TEXT_A, TEXT_B, expected
from visual_evidence_integrity import digest_file, evidence_root, png_dimensions, read_file, read_json, require, verify_manifest

CHECKS={'normalSupportTextContrast','physicalTargetsAndKeyboard','readableTypography','explicitDownloadMarkdownName',
        'expandedTextNoHorizontalOverflow','realClipboardExact','inlineLocalizedSuccess','noCopyToastObstruction',
        'localizedBodyExportsExact','controlledDownloadFailureAccurate','clipboardDenialLocalized',
        'clipboardFailureManualRecovery','clipboardDenialNoFalseSuccess','persistentInlineFailure',
        'singlePendingCopyActivation','staleCopyNoFallback','staleCopyNoWrongFeedback','localizedSummaryExportsExact',
        'summaryNeverPromotesUnconfirmedMarkdown','allActualDownloadEventsAccounted','noHorizontalDocumentOverflow',
        'singleParsePerExplicitSource','noPageErrors'}
SHOTS=('initial','expanded','copy-feedback','clipboard-denial','clipboard-denial-after-delay','new-document-after-late-rejection')
SAFE_TITLE=TITLE.translate(str.maketrans({c:'-' for c in '<>:"/\\|?*'}))


def _points(p,width):
    r=p['rect'];pts=p['points']
    want=[(r['x']+r['w']/2,r['y']+r['h']/2),(r['x']+4,r['y']+4),(r['x']+r['w']-4,r['y']+4),
          (r['x']+4,r['y']+r['h']-4),(r['x']+r['w']-4,r['y']+r['h']-4)]
    require(r['w']>=44 and r['h']>=44 and len(pts)==5 and p['font']>=13 and all(
        pt['hit'] is True and pt['toast'] is False and 0<=pt['x']<=width and p['header']<=pt['y']<=844
        and abs(pt['x']-x)<.01 and abs(pt['y']-y)<.01 for pt,(x,y) in zip(pts,want)), 'Document action obstructed or too small')


def _target(t,width):
    _points(t['point'],width)
    state,before=t['focus'],t['before']
    require(state['focused'] is True and state['focusVisible'] is True and ((state['outline'] not in ('none','hidden') and state['outlineWidth']>=2)
            or state['shadow']!='none' and state['shadow']!=before['shadow']), 'Missing visible keyboard focus')


def _text(v):
    require(v['text']==TEXT_A and v['font']>=15 and v['line']/v['font']>=1.45 and v['visible'] is True
            and v['scrollWidth']<=v['clientWidth']+1 and v['wrap'] in ('anywhere','break-word'), 'Document text clipped or altered')


def _manual(v):
    _text(v)
    char_count=len(TEXT_A.encode('utf-16-le'))//2
    require(v['tag']=='TEXTAREA' and v['readOnly'] is True and v['focus'] is True and v['centerHit'] is True
            and v['length']==char_count and v['selectionStart']==0 and v['selectionEnd']==char_count
            and 0<=v['viewportTop']<844 and v['viewportBottom']>v['viewportTop'], 'Manual copy recovery is not fully selected/reachable')


def _feedback(v,role,text):
    require(v['inline'] is True and v['role']==role and v['inlineText'].strip()==text and v['toast'] is False, 'Wrong or obstructive document feedback')


def _export(root,locale,prefix,record,source,fmt,tag):
    name=f'{prefix}-{tag}.{fmt}'
    content=expected(locale,source,fmt)
    digest=hashlib.sha256(content).hexdigest()
    require(record['file']==name and record['size']==len(content) and record['sha256']==record['expectedSha256']==digest
            and record['match'] is True and record['suggested']==f'{SAFE_TITLE}.{fmt}' and read_file(root/name,1024*1024)==content,
            'Wrong actual localized document export bytes or name')
    wanted=DOWNLOAD_FEEDBACK[locale][0].replace('{format}','TXT' if fmt=='txt' else 'Markdown')
    require(record['feedback']=={'role':'status','text':wanted},'Wrong export request feedback')
    return name


def inspect(root):
    root=evidence_root(root);rows=read_json(root/'report.json')
    wanted={(locale,width,theme) for locale,profiles in CASES.items() for width,theme in profiles}
    require(isinstance(rows,list) and len(rows)==len(wanted),'Missing document-action profiles')
    files={'report.json'};seen=set()
    for row in rows:
        locale,width,theme=row['locale'],row['width'],row['theme'];key=(locale,width,theme)
        require(key in wanted and key not in seen,'Duplicate/unexpected document-action profile');seen.add(key)
        reference=locale in ('en','zh')
        checks=CHECKS|({'legacyClipboardAndFocus','markdownOnlySummaryKeepsLiteralContent'} if reference else set())
        require(row['result']=='PASS' and set(row['checks'])==checks and all(v is True for v in row['checks'].values()) and row['errors']==[], 'Failed or missing document-action checks')
        label,copy_label,txt,md,copied,failed,*_=LOCALES[locale];q=row['receipts'];targets=q['targets']
        require(len(targets)==4 and targets[0]['text'].splitlines()[0].strip()==label and [t['label'] for t in targets[1:]]==[copy_label,txt,md]
                and [t['text'].strip() for t in targets[1:]]==[copy_label,txt,md], 'Wrong localized visible document action names')
        for target in targets:_target(target,width)
        visual=q['visual'];require(visual['rows'] and not visual['clipped'] and visual['ratioMin']==min(t['ratio'] for t in visual['rows'])>=4.5
            and visual['fontMin']==min(t['font'] for t in visual['rows'])>=13 and all(t['clipped'] is False for t in visual['rows']), 'Invalid actual document typography/contrast')
        _text(q['collapsed']);_text(q['expanded']);_manual(q['manual'])
        require(q['clipboardAfterPrimary']==TEXT_A, 'Wrong actual clipboard primary content');_feedback(q['success'],'status',copied);_feedback(q['denial'],'alert',failed);_points(q['nextAfterCopy'],width)
        require(q['persistentFailure']=={'visible':True,'text':failed},'Manual recovery feedback disappeared')
        require(q['denialFallback']=={'mode':'deny','value':TEXT_A,'selected':True,'result':False},'Invalid controlled fallback denial')
        fail=q['downloadFailure'];require(fail['before']==fail['after']==2 and fail['text']==DOWNLOAD_FEEDBACK[locale][1],'Unexpected file from failed preparation')
        pending=q['pendingCopy'];require(pending['before']==pending['after']==(4 if reference else 3) and pending['ariaDisabled']==pending['ariaBusy']=='true','Pending copy admitted another activation')
        stale=q['stale'];execs=stale['execs'];writes=stale['writes']
        expected_writes=[('pass',TEXT_A)]+([('legacy',TEXT_A)] if reference else [])+[('deny',TEXT_A),('defer',TEXT_A),('pass',TEXT_B)]
        require([(w['mode'],w['value']) for w in writes]==expected_writes and stale['value']==TEXT_B
                and len(execs)==stale['fallbackCountBefore']==(2 if reference else 1) and execs[-1]==q['denialFallback']
                and q['staleFeedback']=={'toastErrors':0,'inlineAlerts':0},'Stale clipboard fallback or response leaked into new document')
        if reference:
            legacy=q['legacy'];require(legacy==execs[0] and legacy['mode']=='legacy' and legacy['value']==TEXT_A and legacy['selected'] is True,'Wrong native legacy copy receipt')
            if legacy['result'] is True:require(q['legacyOutcome']=={'clipboard':TEXT_A,'focus':True},'Legacy copy lost focus or clipboard bytes')
            else:
                require(legacy['result'] is False,'Invalid legacy clipboard state');_manual(q['legacyOutcome']['manual'])
        require(row['parseCalls']==([A,B,C] if reference else [A,B]) and q['geometry']=={'document':width,'viewport':width}
                and isinstance(row['blockedRequests'],list) and all(isinstance(x,str) for x in row['blockedRequests']), 'Wrong request or viewport receipt')
        prefix=f'{locale}-{width}-{theme}';body=q['bodyExports'];summary=q['summaryExports']
        require(len(body)==len(summary)==2,'Missing actual document exports')
        actual=[];downloads=[]
        for source,records,tag in ((A,body,'body'),(B,summary,'summary')):
            for fmt,record in zip(('txt','md'),records):actual.append(_export(root,locale,prefix,record,source,fmt,tag));downloads.append(record['suggested'])
        if reference:
            record=q['markdownOnlyExport'];actual.append(_export(root,locale,prefix,record,C,'md','summary-markdown-only'));downloads.append(record['suggested'])
        require(row['files']==actual and row['downloadEvents']==downloads,'Unexpected document download events');files.update(actual)
        shots={f'{prefix}-{tag}.png' for tag in SHOTS+(('summary-markdown-only',) if reference else ())}
        require(len(row['screens'])==len(shots) and set(row['screens'])==shots,'Missing original document-action screenshot')
        for shot in shots:require(png_dimensions(root/shot)==(width,844),'Wrong document screenshot viewport')
        files.update(shots)
    require(seen==wanted and {p.name for p in root.iterdir()}-{'manifest.json'}==files,'Wrong document-action evidence inventory')
    return {name:digest_file(root/name) for name in sorted(files)}


def verify(root,create=False):return verify_manifest(root,inspect(root),create,'Raw document-action evidence changed')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root');p.add_argument('--create',action='store_true');a=p.parse_args();print(verify(a.root,a.create))
