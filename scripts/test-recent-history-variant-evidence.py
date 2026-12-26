"""Verification-contract fixtures only, never represented as actual UI results."""
import copy,json,tempfile,unittest
from importlib import import_module
from pathlib import Path
import recent_history_variant_evidence as e
from recent_history_visual_evidence import LOCALES
base=import_module('test-recent-history-visual-evidence')

def make_fixture(root):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    rows=[]
    for loc,(width,theme) in LOCALES.items():
        desired=e.expected(loc);shots=sorted(e.expected_shots(loc))
        geometry=dict(documentWidth=width,viewport=width,overflow=[],nestedVertical=[],rows=[dict(scrollWidth=width-24,width=width-24,actionSizes=[{}, {}, {}]) for _ in range(4)])
        visual=dict(rows=[dict(font=12,ratio=7,disabled=False,clipped=False) for _ in range(20)],targets=[{'w':90,'h':44} for _ in range(15)],clipped=[],fontMin=12,ratioMin=7)
        rows.append(dict(locale=loc,width=width,theme=theme,result='PASS',checks={k:True for k in e.CHECKS},before=desired,unfiltered=desired,afterParse=desired,filtered={u:desired[u] if u==e.B else None for u in e.URLS},storageOrder=[e.B,e.D,e.A,e.C],storageRevision={'present':True,'rawCount':5,'keys':['__galaxyStorageRevision']},labels=e.LABELS,defaultText='\n'.join(e.LABELS+[v for v in desired.values() if v]),geometry=geometry,visual=visual,target=base.target(),copied=e.B,refill=dict(url=e.B,tabbed=True,noAutoParse=True),parseCalls=[e.B],writes=[],errors=[],screens=shots))
        for name in shots:(root/name).write_bytes(base.png(width,844))
    (root/'report.json').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
    return root

class Contract(unittest.TestCase):
    def test_real_contract_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as t:
            root=make_fixture(t)
            valid=e.verify(root,create=True);original=(root/'report.json').read_bytes();rows=json.loads(original)
            for name,fn in {
                'missing-locale':lambda r:r.pop(),
                'filter-renumbered':lambda r:r[0]['filtered'].__setitem__(e.B,'Source variant 1/1'),
                'reparse-renumbered':lambda r:r[0]['afterParse'].__setitem__(e.B,'Source variant 1/3'),
                'wrong-storage-order':lambda r:r[0]['storageOrder'].reverse(),
                'wrong-revision':lambda r:r[0]['storageRevision'].__setitem__('rawCount',6),
                'unneeded-variant':lambda r:r[0]['before'].__setitem__(e.C,'Source variant 4/4'),
                'private-query':lambda r:r[0].__setitem__('defaultText',r[0]['defaultText']+' private-b'),
                'wrong-original':lambda r:r[0].__setitem__('copied',e.A),
                'unexpected-parse':lambda r:r[0]['parseCalls'].append(e.A),
                'hidden-control':lambda r:r[0]['target']['points'][4].__setitem__('hit',False),
                'low-contrast':lambda r:r[0]['visual']['rows'][0].__setitem__('ratio',2.1),
                'structural-only-change':lambda r:r[0]['visual']['targets'][0].__setitem__('w',91),
            }.items():
                with self.subTest(name=name):
                    report=copy.deepcopy(rows);fn(report);(root/'report.json').write_text(json.dumps(report),encoding='utf-8')
                    with self.assertRaises(ValueError):e.verify(root,create=True)
            (root/'report.json').write_bytes(original);self.assertEqual(valid,e.verify(root))
            shot=root/next(iter(e.expected_shots('en')));raw=shot.read_bytes();shot.write_bytes(raw+b'garbage')
            with self.assertRaises(ValueError):e.verify(root,create=True)

if __name__=='__main__':unittest.main()
