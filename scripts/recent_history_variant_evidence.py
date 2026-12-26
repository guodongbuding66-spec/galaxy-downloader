"""Validate raw same-visible-address history evidence without rehashing changes."""
from recent_history_visual_evidence import LOCALES,check_hit
from visual_evidence_integrity import digest_file,evidence_root,png_dimensions,read_json,require,verify_manifest

A='https://source.fixture.invalid/watch?v=owned-a&token=private-a#marker-a'
B='https://source.fixture.invalid/watch?v=owned-b&token=private-b#marker-b'
D='https://source.fixture.invalid/watch?v=owned-c&token=private-c#marker-c'
C='https://other.fixture.invalid/article?token=private-d'
URLS=[D,A,C,B]
VARIANT_TEXT={
'en':'Source variant {index}/{total}','zh':'同址链接 {index}/{total}','zh-tw':'同址連結 {index}/{total}',
'ja':'同じアドレス {index}/{total}','es':'Variante de origen {index}/{total}','ru':'Вариант источника {index}/{total}',
}
CHECKS={'sameAddressRecordsDistinguished','filterKeepsOrdinal','reparseReorderKeepsOrdinal','distinctAddressNoExtraVariant','safeDefaultLabels','noLayoutOverflow','readableAndReachable','exactCopyAndOneExplicitParse','noBridgeWritesOrErrors'}
SHOTS=('same-address-original','filtered-exact-b','copy-exact-b','exact-reparse-b','after-explicit-parse')
LABELS=['https://source.fixture.invalid/watch','https://source.fixture.invalid/watch','https://other.fixture.invalid/article','https://source.fixture.invalid/watch']
MANIFEST='manifest.json'

def expected(locale):
    return {u:VARIANT_TEXT[locale].format(index=i,total=3) for i,u in enumerate([A,B,D],1)}|{C:None}

def expected_shots(locale):
    return {f'{locale}-{s}.png' for s in SHOTS}

def inspect(root):
    root=evidence_root(root);rows=read_json(root/'report.json')
    require(isinstance(rows,list) and len(rows)==6,'Missing locale evidence')
    seen=set();files={'report.json'}
    for r in rows:
        locale=r['locale'];require(locale in LOCALES and locale not in seen,'Duplicate locale');seen.add(locale)
        width,theme=LOCALES[locale]
        require((r['width'],r['theme'],r['result'])==(width,theme,'PASS') and set(r['checks'])==CHECKS and all(v is True for v in r['checks'].values()),'Failed or missing variant check')
        desired=expected(locale)
        require(r['before']==r['unfiltered']==r['afterParse']==desired and r['filtered']=={u:desired[u] if u==B else None for u in URLS} and r['storageOrder']==[B,D,A,C] and r['storageRevision']=={'present':True,'rawCount':5,'keys':['__galaxyStorageRevision']},'Unstable source variant across filter or re-order')
        require(r['labels']==LABELS and all(label in r['defaultText'] for label in LABELS) and all(text in r['defaultText'] for text in desired.values() if text) and not any(x in r['defaultText'] for x in ('private-a','private-b','private-c','private-d','owned-a','owned-b','owned-c','marker-a','marker-b','marker-c')),'Visible source label or privacy lost')
        g=r['geometry'];require(g['documentWidth']<=width==g['viewport'] and g['overflow']==[] and g['nestedVertical']==[] and len(g['rows'])==4,'Source variant layout overflow')
        for row in g['rows']:require(row['scrollWidth']<=row['width']+2 and len(row['actionSizes'])==3,'Wrong row action or overflow')
        v=r['visual'];require(len(v['rows'])>=16 and len(v['targets'])==15 and v['clipped']==[],'Missing actual visual detail')
        require(v['fontMin']==min(x['font'] for x in v['rows'])>=12 and v['ratioMin']==min(x['ratio'] for x in v['rows'] if not x['disabled'])>=4.5,'Visual font/contrast below threshold')
        require(all(x['clipped'] is False and x['font']>=12 and (x['disabled'] or x['ratio']>=4.5) for x in v['rows']) and all(t['w']>=44 and t['h']>=44 for t in v['targets']),'Unusable row controls')
        check_hit(r['target'],width)
        require(r['copied']==B and r['refill']=={'url':B,'tabbed':True,'noAutoParse':True} and r['parseCalls']==[B] and r['writes']==[] and r['errors']==[],'Wrong original source or unexpected parse')
        shots=expected_shots(locale)
        require(set(r['screens'])==shots and len(r['screens'])==len(shots),'Wrong screenshot set')
        for name in shots:require(png_dimensions(root/name)==(width,844),'Wrong screenshot viewport')
        files.update(shots)
    require(seen==set(LOCALES) and {p.name for p in root.iterdir()}-{MANIFEST}==files,'Wrong raw evidence inventory')
    return {name:digest_file(root/name) for name in sorted(files)}

def verify(root,create=False):return verify_manifest(root,inspect(root),create,'Raw source variant evidence changed')
