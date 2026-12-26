"""Strict verification of real navigation scroll/focus and dispatch receipts."""
import json
from pathlib import Path
from visual_evidence_integrity import (digest_file,evidence_root,png_dimensions,read_json,require,verify_manifest)

LOCALES={'en':(1366,'light'),'zh':(320,'dark'),'zh-tw':(390,'light'),'ja':(390,'dark'),'es':(640,'light'),'ru':(320,'dark')}
CHECKS={'skipKeyboard','skipHeadingVisible','skipTargetVisible44','normalHistoryMotion','normalReturnMotion','reducedHistoryMotion','reducedReturnMotion','historyFocus','historyKeyboardExpands','historyTarget44','safeHeaderClearance','returnFocus','inlineRefill','actualSourceTab','noReplay','noUnexpectedWrites','noOverflow','noErrors'}
MOTIONS=('normalHistory','normalReturn','reducedHistory','reducedReturn')
SHOTS=('skip-before','skip-after','normal-history-destination-before','normal-history-destination','normal-reparse-destination-before','normal-reparse-destination','reduced-history-destination-before','reduced-history-destination','reduced-reparse-destination-before','reduced-reparse-destination')
PARSE_CALLS=['https://fixture.invalid/owned-post','https://fixture.invalid/owned-history-11']
RETURN_URL='https://fixture.invalid/owned-history-10'
MANIFEST='manifest.json'


def expected_shots(locale):return {f'{locale}-{tag}.png' for tag in SHOTS}


def expected_refill(locale):
    dictionary=Path(__file__).resolve().parents[1]/'src/lib/i18n/dictionaries'/f'{locale}.json'
    strings=json.loads(dictionary.read_text(encoding='utf-8'))['toast']
    return f"{strings['linkFilledForRedownload']} · {strings['clickToRedownloadDesc']}"


def inspect_motion(state,name,locale):
    require(state['focus'] is True and state['hit'] is True and state['sourceTabFocus'] is True,'Destination did not get real visible keyboard focus')
    require(state['calls'] and state['samples'],'Missing real scroll evidence')
    call=state['calls'][-1]
    require(call['kind'] in ('window','element') and isinstance(call['options'],dict),'Wrong real scroll dispatch')
    if name.startswith('normal'):
        require(call['options'].get('behavior')=='smooth' and abs(state['scrollY']-state['start'])>20 and
                any(min(state['scrollY'],state['start'])+1<y<max(state['scrollY'],state['start'])-1 for y in state['samples']),'No observable normal scroll animation')
    else:
        require(call['options'].get('behavior') in ('instant','auto') and abs(call['after']-call['before'])>20 and
                abs(call['after']-state['scrollY'])<=1 and all(min(abs(y-call['before']),abs(y-call['after']))<=1 for y in state['samples']),'Reduced motion did not jump immediately')
    if name.endswith('History'):
        require(state['activeTag']=='BUTTON' and state['top']>=state['headerBottom'] and state['width']>=44 and state['height']>=44,'History target obstructed or undersized')
    else:
        require(state['activeTag']=='TEXTAREA' and state['scrollY']<=1,'Re-parse did not return actual input focus')
        inline=state['inlineRefill'];require(inline['visible'] is True and inline['overlays']==0 and inline['text']==expected_refill(locale),'Re-parse confirmation is missing, obstructed or floating')


def inspect(root):
    root=evidence_root(root);rows=read_json(root/'report.json');files={'report.json'};seen=set()
    require(isinstance(rows,list) and len(rows)==len(LOCALES),'Incorrect navigation locale count')
    for row in rows:
        locale=row['locale'];require(locale in LOCALES and locale not in seen,'Missing or duplicate locale');seen.add(locale)
        width,theme=LOCALES[locale];require((row['width'],row['theme'])==(width,theme),'Unexpected viewport/theme')
        require(row['result']=='PASS' and set(row['checks'])==CHECKS and all(v is True for v in row['checks'].values()),'Missing or failed navigation assertion')
        require(row['errors']==[] and row['writes']==[] and row['parseCalls']==PARSE_CALLS and row['inputValue']==RETURN_URL,'Unexpected replay, write, or input')
        require(row['skipTab'] is True and row['skipNext']['inside'] is True and row['skipNext']['hit'] is True,'Skip navigation did not lead into the main content')
        skip=row['skipControl'];heading=row['skipHeading']
        require(skip['focus'] is True and skip['hit'] is True and skip['width']>=44 and skip['height']>=44 and skip['left']>=0 and skip['top']>=0 and skip['right']<=width and skip['bottom']<=844,'Skip control clipped or undersized')
        require(heading['hit'] is True and heading['top']>=heading['headerBottom'],'Skip heading obscured by sticky header')
        for name in MOTIONS:inspect_motion(row[name],name,locale)
        # The Chinese real browser scenario deliberately increases the actual
        # sticky header to emulate geometry stress, not claim a real iOS device.
        if locale=='zh':require(row['reducedHistory']['headerBottom']>=90,'Missing header height stress')
        shots=row['screens'];expected=expected_shots(locale)
        require(len(shots)==len(expected) and set(shots)==expected,'Missing or duplicate raw navigation screenshots')
        for path in expected:require(png_dimensions(root/path)==(width,844),'Wrong screenshot viewport')
        files.update(expected)
    require(seen==set(LOCALES) and {p.name for p in root.iterdir()}-{MANIFEST}==files,'Incomplete evidence inventory')
    return {name:digest_file(root/name) for name in sorted(files)}


def verify(root,create=False):return verify_manifest(root,inspect(root),create,'Raw navigation evidence changed')
