"""Strict inventory, measured geometry, actual motion and raw screenshot hashes."""
from visual_evidence_integrity import (digest_file, evidence_root, png_dimensions, read_json, require, verify_manifest)

CASES={'zh320':('zh',320,'dark'),'zh-tw390':('zh-tw',390,'light'),'ja640':('ja',640,'dark'),'es1024':('es',1024,'light'),'ru1366':('ru',1366,'dark'),'en1599':('en',1599,'light'),'en1600':('en',1600,'light'),'en1920':('en',1920,'dark')}
COMMON={'edgeAllHit','edgeRealClick','safePlacement','target44','normalMotion','reducedMotion','keyboardFocusRestored','noOverflow','noUnexpectedWrites','noErrors'}
SHOTS=('edge-before','edge-after','normal-before','normal-top','reduced-before','reduced-top')
MANIFEST='manifest.json'



def expected_shots(case):
    return {f'{case}-{tag}.png' for tag in SHOTS+(('resize-1600','resize-1599') if case=='en1599' else ())}


def expected_checks(case):
    return COMMON|({'resizeSafety'} if case=='en1599' else set())


def geometry(geo,width):
    require(geo['width']>=44 and geo['height']>=44 and geo['visibleCenter'] is True,'Undersized or unreachable return action')
    if width>=1600:require(geo['position']=='fixed' and geo['left']>=geo['contentRight']+8 and geo['right']<=geo['clientWidth'],'Floating return action intersects content')
    else:require(geo['position'] not in ('fixed','sticky'),'Narrow viewport return action overlays content')


def inspect(root):
    root=evidence_root(root);rows=read_json(root/'report.json')
    require(isinstance(rows,list) and len(rows)==len(CASES),'Wrong number of browser back-to-top cases')
    files={'report.json'};seen=set()
    for row in rows:
        case=row['case'];require(case in CASES and case not in seen,'Missing or duplicate case');seen.add(case)
        require((row['locale'],row['width'],row['theme'])==CASES[case],'Incorrect locale/size/theme')
        width=row['width'];checks=row['checks'];require(set(checks)==expected_checks(case) and all(v is True for v in checks.values()) and row['result']=='PASS','Missing or failed browser assertion')
        require(row['errors']==[] and row['writes']==[],'Unexpected error or write')
        require(row['before']=='false' and row['after']=='true' and len(row['edge']['points'])==5 and all(p['hit'] is True for p in row['edge']['points']),'Edge click did not select the real underlying format')
        for name in ('normal','reduced'):
            motion=row[name];geometry(motion['geometry'],width)
            require(motion['start']>800 and motion['y']<=1 and motion['tabFocus'] is True and motion['focus'] is True and motion['headingVisible'] is True and motion['activeTag']=='H1','Return action did not restore actual keyboard focus')
            require(motion['calls'] and motion['samples'],'Missing measured scroll data')
            behavior=motion['calls'][-1].get('behavior')
            if name=='normal':require(behavior=='smooth' and any(0<y<motion['start'] for y in motion['samples']),'No actual normal scroll animation')
            else:require(behavior in ('instant','auto') and all(y<=1 or abs(y-motion['start'])<=1 for y in motion['samples']),'Unexpected reduced-motion scroll animation')
        if case=='en1599':
            require(len(row['resize'])==2,'Missing threshold resize states');geometry(row['resize'][0],1600);geometry(row['resize'][1],1599)
        else:require(row['resize'] is None,'Unexpected resize states')
        expected=expected_shots(case);shots=row['screens'];require(len(shots)==len(expected) and set(shots)==expected,'Missing or duplicate raw viewport screenshot')
        for file in expected:
            expected_width=1600 if file.endswith('resize-1600.png') else width
            require(png_dimensions(root/file)==(expected_width,844),'Wrong capture dimensions')
        files.update(expected)
    require(seen==set(CASES) and {p.name for p in root.iterdir()}-{MANIFEST}==files,'Incomplete or unexpected evidence inventory')
    return {name:digest_file(root/name) for name in sorted(files)}


def verify(root,create=False):
    return verify_manifest(root,inspect(root),create,'Back-to-top evidence changed')
