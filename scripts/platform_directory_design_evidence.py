"""Validate every platform directory design receipt and original screenshot."""
import argparse
from urllib.parse import urlsplit
from visual_evidence_integrity import require,evidence_root,read_json,digest_file,png_dimensions,verify_manifest

CASES={'zh':[(320,'light'),(1366,'dark')],'zh-tw':[(390,'dark'),(1366,'light')],'en':[(320,'dark'),(1366,'light')],'ja':[(390,'light'),(320,'dark')],'es':[(320,'light'),(1366,'dark')],'ru':[(320,'dark'),(1366,'light')]}
CHECKS=set('oneLazyCatalogNoParser allControlsMin44 allFivePointsHit visibleKeyboardFocus controlsFont14 bodyNoTinyText normalContrast45 noHorizontalOverflow searchLatestAndStatus keyboardPageAndReset noPageErrors normalAndReducedMotion'.split())
TARGETS=set('featured-search featured-toggle browse-search browse-toggle browse-category browse-status browse-next browse-previous category-reset filtered-reset'.split())
SHOTS=set('featured browse pagination filtered empty normal-press reduced-press'.split())
STATUS={'pinterest':'downloadVerified','odysee':'parseVerified','youtube':'attemptOnly'}
PARSER_PATHS=('/api/web-document','/api/parse','/api/local-parse','/api/download','/api/proxy-image','/api/proxy-media','/api/vimeo-native')

def seconds(value):
    return max(float(v.strip()[:-2])/1000 if v.strip().endswith('ms') else float(v.strip()[:-1]) for v in value.split(','))

def inspect(root):
    root=evidence_root(root);rows=read_json(root/'report.json')
    expected={(locale,w,t) for locale,cases in CASES.items() for w,t in cases}
    require(isinstance(rows,list) and len(rows)==12,'Missing directory profiles')
    seen=set();files={'report.json'}
    for row in rows:
        key=(row['locale'],row['width'],row['theme']);locale,width,theme=key
        require(key in expected and key not in seen,'Duplicate or wrong directory profile');seen.add(key)
        require(set(row['checks'])==CHECKS and all(v is True for v in row['checks'].values()),'Directory design gate failed')
        require(not row['pageErrors'] and len(row['indexRequests'])==1 and 'platform-extractor-catalog' in row['indexRequests'][0] and not any(any(urlsplit(url).path.startswith(path) for path in PARSER_PATHS) for url in row['blockedRequests']),'Wrong directory network evidence')
        require(row['statusSeen']==STATUS and all(str(token) in row['source'] for token in ('929','1121','98')),'Wrong evidence or scope')
        first,second=row['initialKeys'],row['secondKeys']
        require(len(first)==len(second)==len(set(first))==len(set(second))==12 and not set(first)&set(second),'Invalid pagination evidence')
        require(set(row['targets'])==TARGETS,'Missing actual controls')
        for target in row['targets'].values():
            n,f=target['normal'],target['focus']
            require(n['w']>=44 and n['h']>=44 and n['font']>=14 and len(n['points'])==5 and all(p['hit'] is True and 0<=p['x']<=width and 0<=p['y']<=844 for p in n['points']),'Obstructed or undersized control')
            require(n['disabled'] is True or (f['focused'] is True and f['focusVisible'] is True and ((f['outline']!='none' and f['outlineWidth']>=2) or f['shadow']!='none')),'Invisible keyboard focus')
        for name in ('featured','browse','filtered'):
            data=row[name]
            require(data['width']==width and data['documentWidth']<=width+1 and not data['overflow'] and len(data['rows'])>=12,'Overflow or missing typographic measurements')
            require(all(x['font']>=12 and x['contrast']>=4.5 and x['box']['w']>0 and x['box']['h']>0 for x in data['rows']),'Tiny or low contrast text')
        mn,mr=row['motion']['normal'],row['motion']['reduced']
        require(.08<=seconds(mn['before']['duration'])<=.18 and mn['before']['transform']!=mn['pressed']['transform'] and mn['before']['transform']==mn['after']['transform'] and mn['before']['layout']==mn['pressed']['layout']==mn['after']['layout'],'Wrong normal press motion')
        require(seconds(mr['before']['duration'])<=.001 and mr['before']['transform']==mr['pressed']['transform']==mr['after']['transform']=='none' and mr['before']['layout']==mr['pressed']['layout']==mr['after']['layout'],'Reduced motion not respected')
        shots={f'{locale}-{width}-{theme}-{tag}.png' for tag in SHOTS}
        require(len(row['screens'])==len(shots) and set(row['screens'])==shots,'Missing original screenshots')
        require(all(png_dimensions(root/name)==(width,844) for name in shots),'Wrong screenshot viewport')
        files.update(shots)
    require(seen==expected and {p.name for p in root.iterdir()}-{'manifest.json'}==files,'Unexpected evidence inventory')
    return {p:digest_file(root/p) for p in sorted(files)}

def verify(root,create=False):
    return verify_manifest(root,inspect(root),create,'Raw platform directory evidence changed')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('root');parser.add_argument('--create',action='store_true');args=parser.parse_args();print(verify(args.root,args.create))
