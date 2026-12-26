"""Strict evidence validation for real history UI and explicit local clipboard."""
from datetime import datetime,timezone
from urllib.parse import urlsplit
from visual_evidence_integrity import (digest_file,evidence_root,png_dimensions,read_json,require,verify_manifest)

LOCALES={'en':(1366,'light'),'zh':(320,'dark'),'zh-tw':(390,'light'),'ja':(390,'dark'),'es':(640,'light'),'ru':(320,'dark')}
PRIMARY={'en','zh'}
CHECKS={'noDocumentOverflow','noInternalOverflow','noUnnecessaryMobileInnerScroll','fullTitleReadable','compactTitleActualDisclosure','dateVisibleLocalized','rowTargets44','targetCornerHits','sourceIdentityVisible','noPrivateQueryShown','knownURLSearchExact','exactReparseKeyboard','noBridgeWritesOrErrors','allFiveControlsCornerHits','visualTypographyContrast','realClipboardExactB','realClipboardDeniedLocalized','exactExplicitCredentialCopy','actualSourceLinksPreserved','clearCancelPreservesStorage'}
SHOTS=('initial','same-title-target','known-url-search','expanded-full-title','expanded-title-control','clear-confirmation','copy-original-b','copy-permission-denied','credential-source-explicit-copy','exact-b-refill','explicit-parse')
TITLE='Owned-history-same-title-'+'VeryLongFileTitleWithNoSpaces'*8
URL_A='https://source-a.fixture.invalid/owned-source-a?private-token=test-only-aaa#fixture-a'
URL_B='https://source-b.fixture.invalid/owned-source-b?private-token=test-only-bbb#fixture-b'
URL_C='https://fixture-user:fixture-password@credentials.fixture.invalid/owned-credential-source?private-token=test-only-ccc#fixture-c'
URLS=[URL_A,URL_B,URL_C]+[f'https://other.fixture.invalid/owned-{i:02d}' for i in range(12)]
COPY_TEXT={
'en':('Original link copied','Could not copy the link. Check clipboard permissions.'),
'zh':('已复制原始链接','无法复制链接，请检查剪贴板权限。'),
'zh-tw':('已複製原始連結','無法複製連結，請檢查剪貼簿權限。'),
'ja':('元のリンクをコピーしました','リンクをコピーできません。クリップボードの権限を確認してください。'),
'es':('Enlace original copiado','No se pudo copiar el enlace. Revisa los permisos del portapapeles.'),
'ru':('Исходная ссылка скопирована','Не удалось скопировать ссылку. Проверьте разрешения буфера обмена.'),
}
EMPTY_TEXT={
'en':'No matching recent parses','zh':'没有匹配的最近解析记录','zh-tw':'沒有符合的最近解析記錄',
'ja':'一致する解析履歴はありません','es':'No hay análisis recientes que coincidan','ru':'Совпадающих недавних разборов нет',
}
DATES={'en':'11/14/2023, 22:13','zh':'2023/11/14 22:13','zh-tw':'2023/11/14 22:13','ja':'2023/11/14 22:13','es':'14/11/2023, 22:13','ru':'14.11.2023, 22:13'}
TIMESTAMPS=[1700000000000,1700000010000,1700000015000]+[1700000020000+i for i in range(12)]
MANIFEST='manifest.json'


def expected_checks(locale):return CHECKS|({'rowSafePending'} if locale in PRIMARY else set())
def expected_shots(locale):return {f'{locale}-{shot}.png' for shot in SHOTS+(('pending-other-row-disabled',) if locale in PRIMARY else ())}


def source_label(url):
    u=urlsplit(url)
    return f'{u.scheme}://{u.hostname}{u.path}'


def check_hit(value,width):
    r=value['rect'];ps=value['points']
    require(r['w']>=44 and r['h']>=44 and len(ps)==5,'Small or incomplete target')
    expected=((r['x']+r['w']/2,r['y']+r['h']/2),(r['x']+4,r['y']+4),(r['x']+r['w']-4,r['y']+4),(r['x']+4,r['y']+r['h']-4),(r['x']+r['w']-4,r['y']+r['h']-4))
    for p,(x,y) in zip(ps,expected):
        require(abs(p['x']-x)<=1 and abs(p['y']-y)<=1 and p['hit'] is True and p['y']>=value['headerBottom'] and p['y']<=844 and 0<=p['x']<=width,'Target is obstructed or wrong sample geometry')


def check_visual(value):
    rows=value['rows'];targets=value['targets']
    require(len(rows)>=45 and len(targets)>=50 and value['clipped']==[],'Missing or clipped visual rows')
    require(value['fontMin']==min(r['font'] for r in rows)>=12 and value['ratioMin']==min(r['ratio'] for r in rows if not r['disabled'])>=4.5,'Text size or contrast lost')
    require(all(r['clipped'] is False and r['font']>=12 and (r['disabled'] is True or r['ratio']>=4.5) for r in rows),'Invalid rendered text')
    require(all(t['w']>=44 and t['h']>=44 for t in targets),'Small control in history')


def timestamp_iso(index):
    return datetime.fromtimestamp(TIMESTAMPS[index]/1000,timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')


def check_geometry(value,width):
    require(value['documentWidth']<=width==value['viewport'] and value['overflow']==[] and value['nestedVertical']==[] and len(value['rows'])==len(URLS),'Overflow or unexpected records')
    for index,r in enumerate(value['rows']):
        t=r['title'];time=r['time']
        require(r['scrollWidth']<=r['width']+2 and t['scrollWidth']<=t['width']+2 and t['font']>=13 and time['visible'] is True and time['font']>=12 and time['dateTime']==timestamp_iso(index),'Wrong row/title/time geometry')
        require(len(r['actionSizes'])==(4 if index<2 else 3) and all(a['font']>=12 and a['rect']['width']>=44 and a['rect']['height']>=44 for a in r['actionSizes']),'Lost or small row action')


def inspect(root):
    root=evidence_root(root);rows=read_json(root/'report.json')
    require(isinstance(rows,list) and len(rows)==len(LOCALES),'Wrong locale inventory')
    files={'report.json'};seen=set()
    for row in rows:
        locale=row['locale'];require(locale in LOCALES and locale not in seen,'Duplicated or unsupported locale');seen.add(locale)
        width,theme=LOCALES[locale]
        require((row['width'],row['theme'],row['result'])==(width,theme,'PASS') and set(row['checks'])==expected_checks(locale) and all(x is True for x in row['checks'].values()),'Failed or omitted history check')
        check_geometry(row['initial'],width);check_geometry(row['afterScroll'],width)
        title=row['titleProof'];exp=title['expanded'];collapsed=title['collapsed'];initial=row['initial']['rows'][1]['title']
        require(initial['lineClamp']=='2' and initial['height']<=2*initial['lineHeight']+2 and collapsed['lineClamp']=='2' and collapsed['height']<collapsed['scrollHeight'] and collapsed['text']==TITLE,'Missing two-line disclosure')
        require(exp['text']==TITLE and exp['lineClamp']=='none' and exp['scrollWidth']<=exp['width']+2 and exp['height']>=exp['scrollHeight']-2 and title['finalToggleCount']==1,'Full title or normal short-row disclosure is incorrect')
        check_hit(title['beforeHits'],width);check_hit(title['afterHits'],width);check_hit(row['edge'],width)
        require(set(row['hits'])=={'search','clear','source','copy','reparse'} and set(row['dialogHits'])=={'cancel','clear'},'Missing history controls')
        for hit in [*row['hits'].values(),*row['dialogHits'].values()]:check_hit(hit,width)
        require(set(row['visual'])=={'initial','copy','denied'},'Missing real typography data')
        for value in row['visual'].values():check_visual(value)
        # exact visible source identity: no credentials/query/fragment text;
        # underlying href and explicit clipboard remain original raw values.
        require(row['sourceLabels']==[source_label(u) for u in URLS] and all(label in row['sourceText'] for label in row['sourceLabels']),'Source identity changed')
        require(not any(x in row['sourceText'] for x in ('test-only-aaa','test-only-bbb','test-only-ccc','fixture-a','fixture-b','fixture-c','fixture-user','fixture-password')),'Secret displayed by default')
        require(row['hrefs']==[{'href':u,'target':'_blank','rel':'noopener noreferrer'} for u in URLS] and row['storedAfterCancel']==URLS,'Source opening or clear cancellation lost')
        require(row['search']=={'query':'source-b.fixture.invalid','count':1,'a':0,'b':1,'exactURL':[0,1],'title':[1,1],'noMatchText':EMPTY_TEXT[locale]},'Wrong title/source filter or empty state')
        require(row['initial']['rows'][1]['time']['text']==row['dateExpected']==DATES[locale],'Wrong displayed timestamp')
        copied,denied=COPY_TEXT[locale]
        require(row['copyState']=={'text':copied,'role':'status','value':URL_B},'Real clipboard copied wrong row')
        require(row['deniedCopy']=={'text':denied,'role':'alert','permission':'denied','retainedValue':URL_B,'bFeedback':0} and row['restored']=='granted','Permission denial changed clipboard or row feedback')
        require(row['pendingGate']==({'calls':[URL_A],'value':URL_A,'wrongFeedback':0} if locale in PRIMARY else None),'Overlapping explicit clipboard write')
        require(row['explicitCredentialCopy']==URL_C,'Explicit original source copy was not exact')
        require(row['refill']=={'input':URL_B,'focused':True,'fromActualTab':True,'noAutoParse':True} and row['parseCalls']==[URL_B] and row['writes']==[] and row['errors']==[],'Wrong exact re-parse, unexpected request or error')
        shots=set(row['screens'])
        require(shots==expected_shots(locale) and len(row['screens'])==len(shots),'Missing raw screenshot')
        for shot in shots:require(png_dimensions(root/shot)==(width,844),'Wrong screenshot viewport')
        files.update(shots)
    require(seen==set(LOCALES) and {p.name for p in root.iterdir()}-{MANIFEST}==files,'Wrong raw evidence inventory')
    return {name:digest_file(root/name) for name in sorted(files)}


def verify(root,create=False):return verify_manifest(root,inspect(root),create,'Raw recent-history evidence changed')
