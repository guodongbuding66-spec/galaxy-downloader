"""Synthetic evidence-contract controls; not live-browser acceptance."""
import json,tempfile,unittest
from functools import lru_cache
from importlib import import_module
from pathlib import Path
from parse_result_label_fixture import LABELS,PROFILES,CASES,SEED,source,title,expected
from parse_result_label_evidence import CASE_CHECKS,CHECKS,verify
png=lru_cache(maxsize=3)(import_module('test-feedback-flow-evidence').png)


def make_fixture(root):
    root=Path(root);root.mkdir(parents=True);rows=[]
    for locale,(width,theme) in PROFILES.items():
        generic,unknown,_,youtube,_=LABELS[locale];cases=[]
        for case,(_,kind) in CASES.items():
            neutral=kind=='unconfirmed';text=expected(locale,case)
            geometry={'viewport':width,'documentWidth':width,'left':16,'right':width-16,'font':13,'line':20,'spanWidth':width-56,'spanScrollWidth':width-56,
                'role':'status','live':'polite','atomic':'true','kind':'unconfirmed' if neutral else 'identified','icon':'info' if neutral else 'success','iconTag':'svg','iconHidden':'true','iconClass':'text-muted-foreground' if neutral else 'text-[hsl(var(--success))]'}
            cases.append(dict(case=case,actual=text,expected=text,geometry=geometry,checks={k:True for k in CASE_CHECKS}))
        records=[SEED]+[dict(url=source(case),title=title(case),platform=provider,timestamp=1700000000001+i) for i,(case,(provider,_)) in enumerate(CASES.items())]
        badges={case:{'generic':generic,'unknown':unknown,'youtube':youtube}[provider] for case,(provider,_) in CASES.items()}
        shots=[f'{locale}-{case}.png' for case in (*CASES,'legacy-history')]
        for shot in shots:(root/shot).write_bytes(png(width))
        rows.append(dict(locale=locale,width=width,theme=theme,result='PASS',checks={k:True for k in CHECKS},cases=cases,
                         history=dict(legacyLabel=generic,legacySourceLabel=SEED['url'].split('?')[0],badges=badges,records=records),parseCalls=[source(c) for c in CASES],blockedRequests=[],errors=[],screens=shots))
    (root/'report.json').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8');return root


class StatusEvidence(unittest.TestCase):
    def test_raw_positive_and_negative_controls(self):
        for fault in ('ok','locale','case','wrong-status','unknown-success','bad-icon','legacy-video','history-schema','history-query','overflow','missing-png','bad-png','symlink','duplicate-key','sealed-tamper'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as tmp:
                root=make_fixture(Path(tmp)/'fixture')
                if fault=='ok':self.assertEqual(verify(root,create=True),verify(root));continue
                report=root/'report.json';rows=json.loads(report.read_text());r=rows[0];shot=root/r['screens'][0];unknown=next(c for c in r['cases'] if c['case']=='unknown')
                if fault=='locale':rows.pop()
                elif fault=='case':r['cases'].pop()
                elif fault=='wrong-status':r['cases'][0]['actual']='Successfully parsed · Web Video'
                elif fault=='unknown-success':unknown['geometry']['kind']='identified'
                elif fault=='bad-icon':unknown['geometry']['icon']='success'
                elif fault=='legacy-video':r['history']['legacyLabel']='Web Video'
                elif fault=='history-schema':r['history']['records'][0]['kind']='video'
                elif fault=='history-query':r['history']['legacySourceLabel']=SEED['url']
                elif fault=='overflow':r['cases'][0]['geometry']['spanScrollWidth']+=3
                elif fault=='missing-png':shot.unlink()
                elif fault=='bad-png':shot.write_bytes(shot.read_bytes()+b'extra')
                elif fault=='symlink':p=Path(tmp)/'outside.png';p.write_bytes(shot.read_bytes());shot.unlink();shot.symlink_to(p)
                elif fault=='sealed-tamper':verify(root,create=True);r['blockedRequests'].append('https://example.invalid/blocked')
                text=json.dumps(rows,ensure_ascii=False)
                if fault=='duplicate-key':text=text.replace('"locale": "en"','"locale":"en","locale":"en"',1)
                report.write_text(text,encoding='utf-8')
                with self.assertRaises(ValueError):verify(root,create=True)

if __name__=='__main__':unittest.main()
