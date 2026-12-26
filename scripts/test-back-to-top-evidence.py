"""Synthetic evidence-contract tests, not simulated browser acceptance."""
import json,struct,tempfile,unittest,zlib
from pathlib import Path
import back_to_top_evidence as e


def fixture_png(width,height=844):
    def chunk(kind,body):return struct.pack('>I',len(body))+kind+body+struct.pack('>I',zlib.crc32(kind+body))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,0,0,0,0))+chunk(b'IDAT',zlib.compress(b'\0'*(width+1)*height))+chunk(b'IEND',b'')


def fixture_geometry(width):
    return {'width':44,'height':44,'visibleCenter':True,'position':'fixed' if width>=1600 else 'static',
            'left':width-60,'right':width-16,'clientWidth':width,'contentRight':width-80}


def make_backtop_fixture(root):
    """Build a verifier structure-only fixture, never a UI test result."""
    root.mkdir(parents=True);rows=[]
    for case,(locale,width,theme) in e.CASES.items():
        shots=sorted(e.expected_shots(case))
        for name in shots:(root/name).write_bytes(fixture_png(1600 if name.endswith('resize-1600.png') else width))
        state={'geometry':fixture_geometry(width),'start':1500,'y':0,'tabFocus':True,'focus':True,'headingVisible':True,'activeTag':'H1'}
        rows.append({'case':case,'locale':locale,'width':width,'theme':theme,'checks':{k:True for k in e.expected_checks(case)},'result':'PASS','errors':[],'writes':[],'before':'false','after':'true',
                     'edge':{'points':[{'hit':True} for _ in range(5)]},'normal':{**state,'calls':[{'behavior':'smooth'}],'samples':[1500,750,0]},
                     'reduced':{**state,'calls':[{'behavior':'instant'}],'samples':[1500,0]},
                     'resize':[fixture_geometry(1600),fixture_geometry(1599)] if case=='en1599' else None,'screens':shots})
    (root/'report.json').write_text(json.dumps(rows),encoding='utf-8')
    return e.verify(root,create=True)


class Evidence(unittest.TestCase):
    def test_complete_fixture_and_tampering(self):
        for fault in ('missing-shot','wrong-width','tampered-shot','missing-case','covered-edge','reduced-animation','bad-focus','wide-overlay','narrow-overlay'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name)/'evidence';digest=make_backtop_fixture(root);self.assertEqual(e.verify(root),digest)
                shot=root/'zh320-edge-before.png';report=root/'report.json'
                if fault=='missing-shot':shot.unlink()
                elif fault=='wrong-width':shot.write_bytes(fixture_png(390))
                elif fault=='tampered-shot':shot.write_bytes(shot.read_bytes()+b'changed')
                else:
                    rows=json.loads(report.read_text());r=rows[0]
                    if fault=='missing-case':rows.pop()
                    elif fault=='covered-edge':r['edge']['points'][-1]['hit']=False
                    elif fault=='reduced-animation':r['reduced']['samples']=[1500,750,0]
                    elif fault=='bad-focus':r['normal']['focus']=False
                    elif fault=='wide-overlay':next(x for x in rows if x['case']=='en1600')['normal']['geometry']['left']=1000
                    elif fault=='narrow-overlay':r['normal']['geometry']['position']='fixed'
                    report.write_text(json.dumps(rows),encoding='utf-8')
                # Reject even if someone tries to create a fresh manifest
                # from structurally invalid evidence (or changed raw hash).
                with self.assertRaises((ValueError,OSError)):e.verify(root)
                with self.assertRaises((ValueError,OSError)):e.inspect(root)
                before=(root/e.MANIFEST).read_bytes()
                with self.assertRaises((ValueError,OSError)):e.verify(root,create=True)
                self.assertEqual((root/e.MANIFEST).read_bytes(),before)


if __name__=='__main__':unittest.main()
