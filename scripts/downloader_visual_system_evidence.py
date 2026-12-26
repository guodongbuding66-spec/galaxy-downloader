"""Verify complete R45 actual browser evidence and hash the original screenshots.

A receipt verifier, not a replacement for the exact-build Playwright run.
"""
import argparse
from pathlib import Path

from local_engine_presentation_evidence import (
    close, exact, num, png_dimensions, read_json, require,
)

from visual_evidence_integrity import digest_file, verify_manifest

MANIFEST='manifest.json'
WIDTHS={'en':1600,'zh':320,'zh-tw':390,'ja':320,'es':390,'ru':320}
THEMES={'en':'light','zh':'dark','zh-tw':'light','ja':'dark','es':'light','ru':'dark'}
SOURCE='https://fixture.invalid/owned-one'
LONG_TITLE='Owned title · '+'long localized description and reference '*14+'UNBROKEN-'+('x'*120)+'-END-OWNED-TITLE'
QUALITY='Owned 1080p · exceptionally long profile '+('Q'*65)+'-END-QUALITY'
SUBTITLE='Owned French track'
CHECKS={
    'inputFirst','visibleInputLabel','intentionalTypography','intakeTargets','engineStatusSemantic',
    'pasteRealClipboard','inlinePasteSuccess','pasteDoesNotParseOrOverlay','clearRestoresFocus','clearResetsFeedback',
    'realPermissionDenied','inlinePasteDenied','denialDoesNotParseOrOverlay','permissionRestored','clipboardRestoredBytes',
    'engineRetryActual','parseClearsFeedback','titleReadableHierarchy','titleNoHorizontalClipping','resultTouchTargets',
    'durationVisible','actualDisclosureAvailable','titleDisclosureSemantic','fullTitleActual','expandedUsesWholeWidth',
    'toolbarBeforeDisclosure','purposefulMotion','keyboardCollapsesKeepsFocus','reducedMotionRespected','shareActionActual',
    'settingsHierarchy','settingsLabelReadable','selectedQualityNotClipped','qualityTextLeftAligned','qualityTarget',
    'flagTargets','audioToggleActual','subtitleAndCoverSemantics','planSummaryComplete','unchangedActualPlan',
    'noOverflow','shortResultNoStaleDisclosure','noPageErrors',
}
SHOT_KEYS=('intake','paste-inline','clipboard-denied','title-collapsed','title-pressed','title-expanded','settings-selected','short-result')
METRIC_KEYS={'x','y','w','h','clientW','clientH','scrollW','scrollH','text','font','weight','lineHeight',
             'overflowX','overflowY','ellipsis','align','visibility','display','transform','duration','hit'}
PLAN={'sourceUrl':SOURCE,'displayTitle':LONG_TITLE,'videoQuality':'1080','audioQuality':'192',
      'includeAudio':True,'includeSubtitle':True,'subtitleLanguage':'fr','includeCover':False,
      'skipPreviouslyDownloaded':False,'browser':'none','collectionMode':'single','playlist':False,
      'segmentStart':'','segmentEnd':'','splitChapters':False,'subtitleMode':'both',
      'subtitleLanguages':[],'audioLanguages':[],'sponsorBlockCategories':[],'useAria2c':False}


def expected_shots(locale):
    return {locale+'-'+key+'.png' for key in SHOT_KEYS}


def metric(m):
    exact(m,METRIC_KEYS,'visual metric')
    require(all(num(m[k]) for k in ('x','y','w','h','clientW','clientH','scrollW','scrollH','font'))
        and m['w']>0 and m['h']>0 and m['font']>0 and min(m[k] for k in ('clientW','clientH','scrollW','scrollH'))>=0,
        'Invalid measured geometry')
    require(all(isinstance(m[k],str) for k in METRIC_KEYS-{'x','y','w','h','clientW','clientH','scrollW','scrollH','font','hit'})
        and type(m['hit']) is bool,'Malformed visual measurement')
    return m


def duration_ms(value):
    try:
        durations=[float(x.strip()[:-2]) if x.strip().endswith('ms') else float(x.strip()[:-1])*1000 for x in value.split(',')]
        require(durations and all(num(x) and x>=0 for x in durations),'Invalid motion duration')
        return max(durations)
    except (ValueError,TypeError,IndexError):
        raise ValueError('Invalid motion duration') from None


def weight(m):
    try:
        value=int(m['weight'])
    except (ValueError,TypeError):
        raise ValueError('Invalid measured font weight') from None
    return value


def no_clip(m,vertical=True):
    require(m['scrollW']<=m['clientW']+1 and (not vertical or m['scrollH']<=m['clientH']+1),'Measured text clipping')


def target(m,minimum,both=False):
    require(m['h']>=minimum and (not both or m['w']>=minimum),'Measured touch target too small')


def on_screen_x(m,width):
    require(m['x']>=-1 and m['x']+m['w']<=width+1,'Measured control exceeds the viewport')


def contained(inner,outer):
    require(inner['x']>=outer['x']-1 and inner['x']+inner['w']<=outer['x']+outer['w']+1
        and inner['y']>=outer['y']-1 and inner['y']+inner['h']<=outer['y']+outer['h']+1,
        'Measured child text exceeds its control')


def inspect_row(row,mobile_all):
    exact(row,{'locale','width','theme','result','checks','evidence','errors','screens'},'visual-system row')
    locale=row['locale'];width=320 if mobile_all else WIDTHS[locale]
    require(row['width']==width and row['theme']==THEMES[locale],'Incorrect locale viewport or theme')
    exact(row['checks'],CHECKS,'visual assertion')
    require(all(v is True for v in row['checks'].values()) and row['result']=='PASS' and row['errors']==[],'Failed real browser assertion')
    ev=row['evidence']
    exact(ev,{'intake','clipboardPermission','titleCollapsed','resultControls','titleDisclosure','reduced','settingsTitle',
              'qualityLabels','qualitySelected','trackOptions','planSummary','requests'},'visual measurements')
    intake=ev['intake'];exact(intake,{'title','label','url','paste','clear','parse','engine'},'intake metrics')
    for m in intake.values():on_screen_x(metric(m),width)
    require(intake['url']['y']<intake['engine']['y'] and intake['label']['w']>40 and intake['label']['h']>=18
        and intake['label']['font']>=13 and intake['title']['font']>=(22 if width<640 else 26)
        and intake['url']['font']>=(16 if width<640 else 14) and intake['engine']['font']>=12,
        'Measured intake hierarchy or typography regressed')
    if width<768:
        for key in ('paste','clear','parse'):target(intake[key],44,True)
    contained(intake['paste'],intake['url'])
    require(intake['clear']['x']+intake['clear']['w']<=intake['parse']['x']+1,'Overlapping intake actions')
    exact(ev['clipboardPermission'],{'denied','restored'},'clipboard permission')
    require(ev['clipboardPermission']=={'denied':'denied','restored':'granted'},'Actual clipboard denial/recovery not observed')
    collapsed=metric(ev['titleCollapsed'])
    require(collapsed['text']==LONG_TITLE and collapsed['font']>=16 and weight(collapsed)>=600
        and collapsed['scrollH']>collapsed['clientH'],'Incomplete long-title measurement')
    no_clip(collapsed,False)
    controls=ev['resultControls'];exact(controls,{'share','close'},'header controls')
    for m in controls.values():
        target(metric(m),44 if width<768 else 36,True)
        on_screen_x(m,width)
    require(collapsed['x']+collapsed['w']<=controls['share']['x']+1
        and controls['share']['x']+controls['share']['w']<=controls['close']['x']+1,
        'Measured title and toolbar overlap')
    disclosure=ev['titleDisclosure'];exact(disclosure,{'before','pressed','expanded','arrow'},'title disclosure')
    for m in disclosure.values():metric(m)
    target(disclosure['before'],44 if width<768 else 32)
    expanded=disclosure['expanded']
    no_clip(expanded)
    on_screen_x(expanded,width)
    require(expanded['text']==LONG_TITLE and expanded['w']>collapsed['w']+45
        and disclosure['pressed']['transform'].startswith('matrix(0.96')
        and 0<duration_ms(disclosure['arrow']['duration'])<=200,'Long-title disclosure or purposeful motion regressed')
    reduced=ev['reduced'];exact(reduced,{'pressed','arrow'},'reduced motion')
    for m in reduced.values():metric(m)
    require(reduced['pressed']['transform']=='none' and duration_ms(reduced['arrow']['duration'])<=1,'Reduced motion not honored')
    h3=metric(ev['settingsTitle'])
    require(h3['font']>=16 and weight(h3)>=600,'Settings title hierarchy regressed')
    require(isinstance(ev['qualityLabels'],list) and len(ev['qualityLabels'])==2,'Missing quality labels')
    require(all(metric(m)['font']>=13 for m in ev['qualityLabels']),'Unreadable quality field label')
    selected=ev['qualitySelected'];exact(selected,{'trigger','value'},'selected quality')
    target(metric(selected['trigger']),44 if width<768 else 40)
    on_screen_x(selected['trigger'],width)
    value=metric(selected['value']);no_clip(value)
    contained(value,selected['trigger'])
    require(QUALITY in value['text'] and value['align'] in ('left','start'),'Long quality selection incomplete or misaligned')
    flags=ev['trackOptions'];exact(flags,{'merge','subtitle','cover'},'track options')
    for m in flags.values():target(metric(m),44 if width<768 else 40)
    summary=metric(ev['planSummary']);no_clip(summary);on_screen_x(summary,width)
    require(summary['font']>=12 and all(s in summary['text'] for s in (QUALITY,'192 kbps',SUBTITLE)),'Incomplete download plan summary')
    requests=ev['requests'];exact(requests,{'polls','parses','posts'},'actual requests')
    require(type(requests['polls']) is int and requests['polls']>=1 and requests['parses']==2
        and isinstance(requests['posts'],list) and len(requests['posts'])==1,'Missing or repeated actual request')
    sent=requests['posts'][0];exact(sent,PLAN.keys(),'submitted plan')
    require(sent==PLAN and all(sent[k] is PLAN[k] for k in PLAN if isinstance(PLAN[k],bool)),
        'Selected settings or original full title not preserved in real submission')
    return expected_shots(locale)


def inspect(root,mobile_all=False):
    root=Path(root)
    require(root.is_dir() and not root.is_symlink(),'Unsafe visual evidence directory')
    rows=read_json(root/'report.json')
    require(isinstance(rows,list) and len(rows)==6,'Expected six visual-system locales')
    seen=set();files={'report.json'}
    for row in rows:
        require(isinstance(row,dict) and isinstance(row.get('locale'),str) and row['locale'] in WIDTHS and row['locale'] not in seen,
            'Missing, duplicate or invalid visual locale')
        locale=row['locale'];seen.add(locale)
        expected=inspect_row(row,mobile_all)
        names=row['screens']
        require(isinstance(names,list) and len(names)==len(expected) and all(isinstance(n,str) for n in names)
            and set(names)==expected,'Incorrect visual-system screenshot inventory')
        dims={}
        for name in expected:
            w,h=png_dimensions(root/name)
            require(0<w<=row['width'] and 20<=h<16000,'Incorrect original visual screenshot dimensions')
            dims[name.removeprefix(locale+'-').removesuffix('.png')]=(w,h)
        require(close(dims['title-collapsed'][0],dims['title-expanded'][0],2)
            and dims['title-expanded'][1]>=row['evidence']['titleDisclosure']['expanded']['h']
            and dims['title-expanded'][1]>dims['title-collapsed'][1]
            and all(close(dims['intake'][0],dims[key][0],2) for key in ('paste-inline','clipboard-denied')),
            'Missing full title expansion or intake screenshot')
        files.update(expected)
    require(seen==set(WIDTHS) and len(files)==49 and {p.name for p in root.iterdir()}-{MANIFEST}==files,
        'Missing or unexpected visual original evidence files')
    return {name:digest_file(root/name) for name in sorted(files)}


def verify(root,create=False,mobile_all=False):
    root=Path(root);actual=inspect(root,mobile_all)
    return verify_manifest(root,actual,create,'Raw visual-system evidence changed')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path)
    p.add_argument('--create',action='store_true');p.add_argument('--mobile-all',action='store_true')
    a=p.parse_args();print(verify(a.root,a.create,a.mobile_all))
