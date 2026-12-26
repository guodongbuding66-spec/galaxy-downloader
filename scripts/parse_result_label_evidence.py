"""Verify original localized status/legacy source badge receipts and PNGs.
This validates captured files; it is not a browser authenticity attestation."""
import argparse
from parse_result_label_fixture import LABELS,PROFILES,CASES,SEED,source,title,expected
from visual_evidence_integrity import digest_file,evidence_root,png_dimensions,read_json,require,verify_manifest

CASE_CHECKS={'correctSourceAndKind','inlineAccessibleStatus','noStatusOverflow','readableStatus','neutralUnknownNotSuccess'}
CHECKS={'allActualStatusChecks','legacyHistoryNeutral','parsedHistoryProviderOnly','legacySourceStillRedacted','oneParsePerExplicitAction','noPageErrors'}


def inspect(root):
    root=evidence_root(root);rows=read_json(root/'report.json');files={'report.json'};seen=set()
    require(isinstance(rows,list) and len(rows)==len(PROFILES),'Missing result-status locale profiles')
    for row in rows:
        locale,width,theme=row['locale'],row['width'],row['theme']
        require(locale in PROFILES and locale not in seen and (width,theme)==PROFILES[locale],'Unexpected locale/viewport/theme')
        seen.add(locale);require(row['result']=='PASS' and set(row['checks'])==CHECKS and all(v is True for v in row['checks'].values()) and row['errors']==[],'Failed status/history checks')
        cases=row['cases'];require([x['case'] for x in cases]==list(CASES),'Missing, duplicate or reordered result cases')
        for r in cases:
            case=r['case'];want=expected(locale,case);g=r['geometry'];neutral=CASES[case][1]=='unconfirmed'
            require(set(r['checks'])==CASE_CHECKS and all(v is True for v in r['checks'].values()) and r['actual']==r['expected']==want,'Wrong actual localized result status')
            require(g['role']=='status' and g['live']=='polite' and g['atomic']=='true' and g['viewport']==g['documentWidth']==width
                    and 0<=g['left']<=g['right']<=width+1 and g['spanScrollWidth']<=g['spanWidth']+1 and g['font']>=13 and g['line']/g['font']>=1.4,
                    'Unreachable or unreadable result status')
            require(g['kind']==('unconfirmed' if neutral else 'identified') and g['icon']==('info' if neutral else 'success')
                    and str(g['iconTag']).lower()=='svg' and g['iconHidden']=='true'
                    and ('text-muted-foreground' in g['iconClass'] if neutral else 'var(--success)' in g['iconClass']), 'Wrong neutral/success icon')
        history=row['history'];generic,unknown,_,youtube,_=LABELS[locale]
        badges={case:{'generic':generic,'unknown':unknown,'youtube':youtube}[provider] for case,(provider,_) in CASES.items()}
        require(history['legacyLabel']==generic and history['legacySourceLabel']==SEED['url'].split('?')[0] and history['badges']==badges,'Guessed or wrong historical provider badge')
        records=history['records'];require(isinstance(records,list) and len(records)==len(CASES)+1,'Missing or extra stored history rows')
        indexed={r['url']:r for r in records}
        require(set(indexed)=={SEED['url'],*[source(c) for c in CASES]} and indexed.get(SEED['url'])==SEED,'Original history source changed')
        for case,(provider,_) in CASES.items():
            record=indexed[source(case)];require(set(record)=={'url','title','timestamp','platform'} and record['platform']==provider and record['title']==title(case) and isinstance(record['timestamp'],int),'Stored history content/type schema changed')
        require(row['parseCalls']==[source(c) for c in CASES] and isinstance(row['blockedRequests'],list) and all(isinstance(x,str) for x in row['blockedRequests']), 'Unexpected parse or blocked network receipts')
        shots={f'{locale}-{case}.png' for case in (*CASES,'legacy-history')}
        require(len(row['screens'])==len(shots) and set(row['screens'])==shots,'Missing original result/history screenshots')
        for shot in shots:require(png_dimensions(root/shot)==(width,844),'Wrong status screenshot viewport')
        files.update(shots)
    require(seen==set(PROFILES) and {p.name for p in root.iterdir()}-{'manifest.json'}==files,'Wrong result-label evidence inventory')
    return {name:digest_file(root/name) for name in sorted(files)}


def verify(root,create=False):return verify_manifest(root,inspect(root),create,'Raw result-label evidence changed')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root');p.add_argument('--create',action='store_true');a=p.parse_args();print(verify(a.root,a.create))
