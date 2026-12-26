"""Synthetic unit contract for R45 screenshot evidence; not UI test evidence."""
import copy
import json
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
import zlib

from downloader_visual_system_evidence import (
    CHECKS, LONG_TITLE, PLAN, QUALITY, SHOT_KEYS, SUBTITLE, THEMES, WIDTHS,
    expected_shots, inspect, verify,
)


def png(w,h,pixel=0):
    def chunk(kind,data):
        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,0,0,0,0))+chunk(
        b'IDAT',zlib.compress((b'\0'+bytes([pixel])*w)*h))+chunk(b'IEND',b'')


def metric(w=100,h=44,font=13,text='Owned fixture',y=100,weight='500',**extra):
    return {'x':10,'y':y,'w':w,'h':h,'clientW':w,'clientH':h,'scrollW':w,'scrollH':h,'text':text,
            'font':font,'weight':weight,'lineHeight':'20px','overflowX':'visible','overflowY':'visible',
            'ellipsis':'clip','align':'left','visibility':'visible','display':'block','transform':'none',
            'duration':'0s','hit':True,**extra}


def make_fixture(root,mobile_all=False):
    """Build synthetic valid inventory for a temporary CI contract directory."""
    root=Path(root);root.mkdir(parents=True,exist_ok=True);rows=[]
    for locale,width in WIDTHS.items():
        if mobile_all:width=320
        w=width-50
        ev={'intake':{'title':metric(w,28,28 if width>=640 else 22),
                      'label':metric(w,20,13),'url':metric(w,60,16,y=160),
                      'paste':metric(44,44,x=width-94,y=164),'clear':metric(100,48),'parse':metric(120,48,x=118),
                      'engine':metric(w,40,12,y=350)},
            'clipboardPermission':{'denied':'denied','restored':'granted'},
            'titleCollapsed':metric(w-90,72,16,LONG_TITLE,weight='600',scrollH=320),
            'resultControls':{'share':metric(44,44,x=width-122),'close':metric(44,44,x=width-76)},
            'titleDisclosure':{'before':metric(100,44),'pressed':metric(100,44,transform='matrix(0.96, 0, 0, 0.96, 0, 0)'),
                               'expanded':metric(w,600,16,LONG_TITLE,weight='600'),
                               'arrow':metric(16,16,duration='0.12s')},
            'reduced':{'pressed':metric(100,44),'arrow':metric(16,16,duration='0.00001s')},
            'settingsTitle':metric(w,24,16,weight='600'),
            'qualityLabels':[metric(w,44,13),metric(w,44,13)],
            'qualitySelected':{'trigger':metric(w,100),'value':metric(w-30,80,13,QUALITY)},
            'trackOptions':{k:metric(100,44,13) for k in ('merge','subtitle','cover')},
            'planSummary':metric(w,80,12,QUALITY+' · 192 kbps · '+SUBTITLE),
            'requests':{'polls':8,'parses':2,'posts':[copy.deepcopy(PLAN)]}}
        shots=sorted(expected_shots(locale))
        rows.append({'locale':locale,'width':width,'theme':THEMES[locale],'result':'PASS',
                     'checks':dict.fromkeys(CHECKS,True),'evidence':ev,'errors':[],'screens':shots})
        for key in SHOT_KEYS:
            h=680 if key=='title-expanded' else 140 if key in ('title-collapsed','title-pressed') else 200
            (root/(locale+'-'+key+'.png')).write_bytes(png(width-24,h))
    (root/'report.json').write_text(json.dumps(rows),encoding='utf8')
    return rows


class EvidenceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store=tempfile.TemporaryDirectory()
        cls.base=Path(cls.store.name)/'base';cls.rows=make_fixture(cls.base)
    @classmethod
    def tearDownClass(cls):
        cls.store.cleanup()
    def setUp(self):
        self.store=tempfile.TemporaryDirectory()
        self.root=Path(self.store.name)/'copy';shutil.copytree(self.base,self.root)
        self.rows=copy.deepcopy(self.__class__.rows)
    def tearDown(self):
        self.store.cleanup()
    def write(self):
        (self.root/'report.json').write_text(json.dumps(self.rows),encoding='utf8')
    def reject(self):
        self.write()
        with self.assertRaises(ValueError):inspect(self.root)
    def test_exact_inventory(self):
        self.assertEqual(len(self.rows),6)
        self.assertEqual(sum(len(r['checks']) for r in self.rows),258)
        self.assertEqual(sum(len(r['screens']) for r in self.rows),48)
        receipt=verify(self.root,create=True)
        self.assertEqual(len(receipt),64)
        self.assertEqual(verify(self.root),receipt)
        self.assertEqual(len(inspect(self.root)),49)
    def test_mobile_all_explicit(self):
        with tempfile.TemporaryDirectory() as d:
            make_fixture(d,mobile_all=True)
            self.assertEqual(len(verify(d,create=True,mobile_all=True)),64)
            with self.assertRaises(ValueError):inspect(d)
    def test_missing_duplicate_extra_case(self):
        original=copy.deepcopy(self.rows)
        self.rows.pop();self.reject()
        self.rows=copy.deepcopy(original);self.rows[-1]=copy.deepcopy(self.rows[-2]);self.reject()
        self.rows=copy.deepcopy(original);self.rows[1]['locale']='invented';self.reject()
    def test_assertion_inventory_and_boolean(self):
        original=copy.deepcopy(self.rows[0]['checks'])
        for kind in ('missing','extra','false','integer'):
            with self.subTest(kind=kind):
                c=self.rows[0]['checks']=copy.deepcopy(original)
                if kind=='missing':c.pop('unchangedActualPlan')
                elif kind=='extra':c['invented']=True
                elif kind=='false':c['fullTitleActual']=False
                else:c['fullTitleActual']=1
                self.reject()
    def test_false_true_visual_metrics(self):
        original=copy.deepcopy(self.rows[1]['evidence'])
        for kind in ('wrong-order','font','touch','hidden-title','narrow-expanded','quality-clipped','quality-overflow','summary','motion','reduced'):
            with self.subTest(kind=kind):
                e=self.rows[1]['evidence']=copy.deepcopy(original)
                if kind=='wrong-order':e['intake']['engine']['y']=0
                elif kind=='font':e['intake']['label']['font']=10
                elif kind=='touch':e['resultControls']['share']['h']=28
                elif kind=='hidden-title':e['titleDisclosure']['expanded']['text']='Truncated'
                elif kind=='narrow-expanded':e['titleDisclosure']['expanded']['w']=e['titleCollapsed']['w']
                elif kind=='quality-clipped':e['qualitySelected']['value']['scrollW']+=40
                elif kind=='quality-overflow':e['qualitySelected']['trigger']['w']=959
                elif kind=='summary':e['planSummary']['text']='192 kbps'
                elif kind=='motion':e['titleDisclosure']['arrow']['duration']='2s'
                else:e['reduced']['pressed']['transform']='matrix(0.96, 0, 0, 0.96, 0, 0)'
                self.reject()
    def test_permission_and_explicit_payload(self):
        original=copy.deepcopy(self.rows[0]['evidence'])
        for kind in ('denied','post','title','quality','extra-post','bool'):
            with self.subTest(kind=kind):
                e=self.rows[0]['evidence']=copy.deepcopy(original)
                if kind=='denied':e['clipboardPermission']['denied']='granted'
                elif kind=='post':e['requests']['posts'][0]['sourceUrl']='https://fixture.invalid/wrong'
                elif kind=='title':e['requests']['posts'][0]['displayTitle']='Truncated title'
                elif kind=='quality':e['requests']['posts'][0]['videoQuality']='720'
                elif kind=='extra-post':e['requests']['posts'].append(copy.deepcopy(PLAN))
                else:e['requests']['posts'][0]['includeAudio']=1
                self.reject()
    def test_screenshot_missing_wrong_name_and_extra(self):
        p=self.root/'en-title-expanded.png';original=p.read_bytes();p.unlink()
        with self.assertRaises(ValueError):inspect(self.root)
        p.write_bytes(original)
        extra=self.root/'extra.png';extra.write_bytes(original)
        with self.assertRaises(ValueError):inspect(self.root)
        extra.unlink()
        self.rows[0]['screens'][0]='../outside.png';self.reject()
    def test_wrong_png_size_crc_and_symlink(self):
        p=self.root/'en-title-expanded.png';p.write_bytes(png(1576,80))
        with self.assertRaises(ValueError):inspect(self.root)
        p.write_bytes(png(1576,680)[:-2]+b'xx')
        with self.assertRaises(ValueError):inspect(self.root)
        p.unlink();external=Path(self.store.name)/'external.png';external.write_bytes(png(1576,680))
        try:p.symlink_to(external)
        except OSError:self.skipTest('Symlink unavailable')
        with self.assertRaises(ValueError):inspect(self.root)
    def test_manifest_refuses_changed_valid_png_even_on_create(self):
        verify(self.root,create=True)
        p=self.root/'en-title-expanded.png';p.write_bytes(png(1576,680,pixel=75))
        self.assertEqual(len(inspect(self.root)),49)
        with self.assertRaises(ValueError):verify(self.root)
        with self.assertRaises(ValueError):verify(self.root,create=True)
    def test_manifest_refuses_tampered_report(self):
        verify(self.root,create=True)
        self.rows[0]['evidence']['requests']['polls']+=1;self.write()
        with self.assertRaises(ValueError):verify(self.root)
        p=self.root/'report.json'
        p.write_text(p.read_text().replace('"result": "PASS"','"result": "PASS", "result": "PASS"',1))
        with self.assertRaises(ValueError):inspect(self.root)


if __name__=='__main__':
    unittest.main(verbosity=2)
