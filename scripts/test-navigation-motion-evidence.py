"""Structural navigation receipt tests, not actual browser acceptance."""
import json,struct,tempfile,unittest,zlib
from pathlib import Path
import navigation_motion_evidence as e


def fixture_png(width):
    def chunk(kind,body):return struct.pack('>I',len(body))+kind+body+struct.pack('>I',zlib.crc32(kind+body)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,844,8,0,0,0,0))+chunk(b'IDAT',zlib.compress(b'\0'*(width+1)*844))+chunk(b'IEND',b'')


def make_navigation_fixture(root):
    root.mkdir(parents=True);rows=[]
    for locale,(width,theme) in e.LOCALES.items():
        shots=sorted(e.expected_shots(locale))
        for name in shots:(root/name).write_bytes(fixture_png(width))
        def motion(name):
            history=name.endswith('History');reduced=name.startswith('reduced');start=0 if history else 1200;end=1200 if history else 0
            header=93 if locale=='zh' and reduced else 45
            return {'focus':True,'hit':True,'sourceTabFocus':True,'activeTag':'BUTTON' if history else 'TEXTAREA','top':header+12,'headerBottom':header,'width':120,'height':44,'scrollY':end,'start':start,
                    'calls':[{'kind':'window','options':{'behavior':'instant' if reduced else 'smooth'},'before':start,'after':end if reduced else start}],
                    'samples':[start,end] if reduced else [start,600,end], 'inlineRefill':{'visible':True,'overlays':0,'text':e.expected_refill(locale)}}
        rows.append({'locale':locale,'width':width,'theme':theme,'result':'PASS','checks':{k:True for k in e.CHECKS},'parseCalls':e.PARSE_CALLS,'inputValue':e.RETURN_URL,'errors':[],'writes':[],'screens':shots,
                     'skipTab':True,'skipNext':{'inside':True,'hit':True},'skipHeading':{'hit':True,'top':74,'headerBottom':45},'skipControl':{'focus':True,'hit':True,'width':110,'height':44,'left':12,'top':12,'right':122,'bottom':56},
                     **{name:motion(name) for name in e.MOTIONS}})
    (root/'report.json').write_text(json.dumps(rows),encoding='utf-8')
    return e.verify(root,create=True)


class Evidence(unittest.TestCase):
    def test_navigation_evidence_rejects_focus_motion_replay_and_tampering(self):
        for fault in ('missing-shot','png-trailing','report-whitespace','reduced-smooth','reduced-intermediate','no-source-focus','missing-history-focus','obscured-skip','bad-url','automatic-reparse','wrong-geometry','floating-refill','wrong-refill-language'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name)/'evidence';good=make_navigation_fixture(root);self.assertEqual(e.verify(root),good)
                manifest=root/e.MANIFEST;before=manifest.read_bytes();report=root/'report.json';shot=root/'en-skip-before.png'
                if fault=='missing-shot':shot.unlink()
                elif fault=='png-trailing':shot.write_bytes(shot.read_bytes()+b'extra')
                elif fault=='report-whitespace':report.write_bytes(report.read_bytes()+b'\n')
                else:
                    rows=json.loads(report.read_text());row=rows[0]
                    if fault=='reduced-smooth':row['reducedHistory']['calls'][-1]['options']['behavior']='smooth'
                    elif fault=='reduced-intermediate':row['reducedReturn']['samples']=[1200,700,0]
                    elif fault=='no-source-focus':row['normalReturn']['sourceTabFocus']=False
                    elif fault=='missing-history-focus':row['normalHistory']['focus']=False
                    elif fault=='obscured-skip':row['skipHeading']['top']=20
                    elif fault=='bad-url':row['inputValue']='https://fixture.invalid/wrong'
                    elif fault=='automatic-reparse':row['parseCalls'].append('https://fixture.invalid/extra')
                    elif fault=='wrong-refill-language':row['normalReturn']['inlineRefill']['text']='Wrong language'
                    elif fault=='floating-refill':row['normalReturn']['inlineRefill']['overlays']=1
                    elif fault=='wrong-geometry':rows[1]['reducedHistory']['headerBottom']=45
                    report.write_text(json.dumps(rows),encoding='utf-8')
                with self.assertRaises((ValueError,OSError)):e.verify(root,create=True)
                self.assertEqual(manifest.read_bytes(),before)
                if fault!='report-whitespace':
                    with self.assertRaises((ValueError,OSError)):e.inspect(root)


if __name__=='__main__':unittest.main()
