"""Verify advanced-panel actual browser reports and untouched raw screenshots."""
from visual_evidence_integrity import (digest_file, evidence_root, png_dimensions, read_json, require, verify_manifest)

LOCALES={'en':(1366,'light'),'zh':(320,'dark'),'zh-tw':(320,'light'),'ja':(390,'dark'),'es':(390,'light'),'ru':(320,'dark')}
MANIFEST='manifest.json'
COMMON={'fontReadable','contrastReadable','noClippedText','targets44','semanticGroups','presetReplacementExplained','noOverflow','reachableTargets','keyboardFocus','purposefulMotion','presetState','presetBehaviors','presetResetsDraft','danmakuGuard','unavailableAria2','commaEditing','chipReconcile','timeKeyboard','singlePayload','noErrors'}
PRIMARY={'batchCommaEditing','batchVisual','batchPayload'}
SHOTS=('advanced-panel-full','keyboard-focus','pressed-preset','language-entry')
TYPED={'afterComma':'en,','subtitleTyped':'en,zh-Hans','audioTyped':'en, ja'}



def expected_checks(locale):
    return COMMON | (PRIMARY if locale in ('en','zh') else set())


def expected_shots(locale):
    return {f'{locale}-{tag}.png' for tag in SHOTS+(('batch-language-entry',) if locale in ('en','zh') else ())}


def valid_visual(visual):
    # Raw measured rows, not just booleans in the assertion summary.
    rows=visual['rows']; targets=visual['targets']
    require(isinstance(rows,list) and len(rows)>15 and isinstance(targets,list) and len(targets)>15,'Missing visual measurements')
    require(visual['fontMin']==min(r['font'] for r in rows)>=12,'Unacceptable font size')
    require(visual['ratioMin']==min(r['ratio'] for r in rows if not r['disabledAction'])>=4.5,'Unacceptable text contrast')
    require(visual['clipped']==[] and all(r['clipped'] is False for r in rows),'Clipped text')
    require(visual['headingCount']>=3 and all(t['w']>=44 and t['h']>=44 for t in targets),'Missing hierarchy or undersized target')


def valid_payload(payload):
    return payload['subtitleLanguages']==['en','zh-Hans'] and payload['audioLanguages']==['en','ja']


def inspect(root):
    root=evidence_root(root);rows=read_json(root/'report.json')
    require(isinstance(rows,list) and len(rows)==len(LOCALES),'Incorrect advanced-control locale count')
    seen=set();files={'report.json'}
    for row in rows:
        locale=row['locale'];require(locale in LOCALES and locale not in seen,'Missing or duplicate advanced-control locale')
        seen.add(locale);width,theme=LOCALES[locale]
        require((row['width'],row['theme'])==(width,theme),'Unexpected viewport/theme')
        checks=row['checks'];require(set(checks)==expected_checks(locale) and all(v is True for v in checks.values()),'Missing or failed advanced-control assertion')
        require(row['result']=='PASS' and row['errors']==[],'Browser errors or failed assertions')
        valid_visual(row['visual']);require(row['hitRows'] and all(hit['hit'] is True for hit in row['hitRows']),'Obscured target')
        require(row['focused']['inside'] is True and row['focused']['visible'] is True,'Keyboard focus obscured')
        require(.9<row['motion']['scale']<.99 and row['reduced']['scale']==1,'Invalid motion or reduced-motion evidence')
        require(row['typed']=={**TYPED,'afterChip':'en,zh-Hans,fr'},'Wrong editing buffer or selection state')
        posts=row['singlePayload'];require(len(posts)==1 and valid_payload(posts[0]),'Wrong single-task payload')
        p=posts[0];require(p['segmentStart']=='01:20' and p['segmentEnd']=='03:45' and p['splitChapters'] is True and p['includeDanmaku'] is True and p['danmakuFormats']==['ass','json'] and p['keepCoverSidecar'] is True and p['includeNfo'] is True and p['useAria2c'] is False,'Incorrect advanced single-task options')
        if locale in ('en','zh'):
            require(row['batchTyped']=={**TYPED,'afterChip':None},'Wrong batch editing buffer')
            valid_visual(row['batchVisual']);posts=row['batchPayload']
            require(len(posts)==1 and valid_payload(posts[0]['options']),'Wrong batch payload')
        else:require(row['batchTyped'] is None and row['batchVisual'] is None and row['batchPayload']==[],'Unexpected batch evidence')
        shots=row['screens'];expected=expected_shots(locale)
        require(len(shots)==len(expected) and set(shots)==expected,'Incorrect screenshot inventory')
        for name in expected:
            w,height=png_dimensions(root/name)
            require(w==width and (height>844 if name.endswith('panel-full.png') else height==844),'Wrong screenshot size')
        files.update(expected)
    require(seen==set(LOCALES) and {p.name for p in root.iterdir()}-{MANIFEST}==files,'Missing or unexpected evidence files')
    return {name:digest_file(root/name) for name in sorted(files)}


def verify(root,create=False):
    return verify_manifest(root,inspect(root),create,'Advanced-control raw evidence changed')
