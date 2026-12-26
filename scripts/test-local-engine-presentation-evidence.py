"""Synthetic unit tests of evidence admission, not browser test substitutes."""
import copy
import json
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
import zlib

from local_engine_presentation_evidence import (
    LOCALES, TONES, AD_CHECKS, ad_shots, status_checks, status_shots, inspect, verify, png_dimensions,
)


def png(w,h,pixel=0):
    def chunk(kind,data):
        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,0,0,0,0))+chunk(
        b'IDAT',zlib.compress((b'\0'+bytes([pixel])*w)*h))+chunk(b'IEND',b'')


def rect(w=100,h=44):
    return {'x':10,'y':20,'width':w,'height':h}


def metric(width,height,top,page,scroll=0,cls=.005,ins_height=None,script='loaded'):
    show=height>0
    def box(h,display='block'):
        return {'top':top,'bottom':top+h,'height':h,'width':width-24 if show else 0,'display':display}
    return {'ins':box(height if ins_height is None else ins_height),
            'reservation':box(height,'block' if show else 'none'),
            'outer':box(height,'block' if show else 'none'),
            'pageHeight':page,'scrollY':scroll,'viewport':844,
            'mark':None if show else 'true','scriptState':script,'pageWidth':width,'cls':cls}


def make_fixture(root,mobile_all=False):
    """Generate synthetic exact contract files in an empty temporary directory."""
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    rows=[]
    for locale,(width,title,connected,folder,partial) in LOCALES.items():
        if mobile_all:width=320
        w=width-42
        ev={'header': {'text':f'{title}\n{connected} · v1.7.0-fixture-20261226-release\n7/42\n{folder}',
                       'geometry':{'w':w,'h':90},'clips':[],'truncated':[],
                       'textSizes':[{'text':text,'size':12} for text in (title,connected,'7/42',folder)]},
            'folderRect':rect(),'ctaRect':rect(w,44),'warningRect':rect(w,44),
            'stats':{'adScript':1,'folders':1,'posts':1,'polls':3}}
        for case,tone in TONES.items():
            if locale!='en' and case!='partial':continue
            text=f'Owned {case} detail'
            if case=='partial':text=f'{partial} 1/2 {text}'
            if case=='complete':text='2/2 '+text
            ev[case]={'tone':tone,'border':tone,'background':tone,'icon':True,'role':'status',
                      'text':text,'whiteSpace':'normal'}
        names=sorted(status_shots(locale))
        rows.append({'group':'status','locale':locale,'width':width,'checks':dict.fromkeys(status_checks(locale),True),
                     'evidence':ev,'pageErrors':[],'screens':names,'result':'PASS'})
        for name in names:
            (root/name).write_bytes(png(w,90))
    for case in ('mobile-success','mobile-error','desktop-success'):
        desktop=case=='desktop-success';width=1366 if desktop else 320;height=90 if desktop else 250
        if case=='mobile-error':
            ev={'network-error':metric(width,0,0,2100,script='error')}
        else:
            before=metric(width,height,1200,2350)
            visible=metric(width,height,350,2350,scroll=850)
            zero=metric(width,height,350,2350,scroll=850,ins_height=0)
            hidden=metric(width,0,0,2100)
            ev={'pending':before,'filled':copy.deepcopy(before),'optimized':copy.deepcopy(before),
                'before-visible-unfill':visible,'visible-zero-ins':zero,'top-before-collapse':hidden,
                'late-fill':copy.deepcopy(before)}
            if desktop:
                ev['desktop-final-unfill']=copy.deepcopy(hidden)
            else:
                ev['below-before-collapse']=metric(width,height,-274,3950,scroll=2200)
                ev['below-after-collapse']=metric(width,0,0,3700,scroll=1950)
                ev['anchor']={'before':{'text':'Owned scroll-anchor stress fixture','top':331,'hit':True},
                              'after':{'text':'Owned scroll-anchor stress fixture','top':331}}
        names=sorted(ad_shots(case))
        rows.append({'group':'ad','case':case,'locale':'en' if desktop else 'zh','width':width,
                     'checks':dict.fromkeys(AD_CHECKS[case],True),'evidence':ev,'pageErrors':[],
                     'screens':names,'result':'PASS'})
        for name in names:
            (root/name).write_bytes(png(width,2100 if name.endswith('-full.png') else 844))
    (root/'report.json').write_text(json.dumps(rows),encoding='utf8')
    return rows


class EvidenceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store=tempfile.TemporaryDirectory()
        cls.base=Path(cls.store.name)/'base';cls.base.mkdir()
        cls.rows=make_fixture(cls.base)
    @classmethod
    def tearDownClass(cls):
        cls.store.cleanup()
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.root=Path(self.directory.name)/'case';shutil.copytree(self.base,self.root)
        self.rows=copy.deepcopy(self.__class__.rows)
    def tearDown(self):
        self.directory.cleanup()
    def write(self):
        (self.root/'report.json').write_text(json.dumps(self.rows),encoding='utf8')
    def reject(self):
        self.write()
        with self.assertRaises(ValueError):
            inspect(self.root)
    def test_complete_inventory_and_manifest(self):
        self.assertEqual(len(self.rows),9)
        self.assertEqual(sum(len(r['checks']) for r in self.rows),107)
        self.assertEqual(sum(len(r['screens']) for r in self.rows),33)
        digest=verify(self.root,create=True)
        self.assertEqual(len(digest),64)
        self.assertEqual(verify(self.root),digest)
        self.assertEqual(len(inspect(self.root)),34)
    def test_mobile_all_explicit_variant(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);make_fixture(root,mobile_all=True)
            self.assertEqual(len(verify(root,create=True,mobile_all=True)),64)
            with self.assertRaises(ValueError):verify(root)
    def test_missing_duplicate_or_unexpected_case(self):
        original=copy.deepcopy(self.rows)
        self.rows.pop();self.reject()
        self.rows=copy.deepcopy(original);self.rows[-1]=copy.deepcopy(self.rows[-2]);self.reject()
        self.rows=copy.deepcopy(original);self.rows[0]['locale']='unknown';self.reject()
    def test_missing_false_extra_or_nonboolean_check(self):
        original=copy.deepcopy(self.rows[0]['checks'])
        for action in ('missing','false','extra','integer'):
            with self.subTest(action=action):
                c=self.rows[0]['checks']=copy.deepcopy(original)
                if action=='missing':c.pop('receiptNoAutoRepeat')
                elif action=='false':c['receiptNoAutoRepeat']=False
                elif action=='integer':c['receiptNoAutoRepeat']=1
                else:c['inventedPass']=True
                self.reject()
    def test_misleading_status_raw_metrics_fail_even_with_true_checks(self):
        original=copy.deepcopy(self.rows[0]['evidence'])
        for action in ('clipping','fontsize','queue','posts','tone','touch','surface','partial-count'):
            with self.subTest(action=action):
                e=self.rows[0]['evidence']=copy.deepcopy(original)
                if action=='clipping':e['header']['clips']=['cut']
                elif action=='fontsize':e['header']['textSizes'][0]['size']=10
                elif action=='queue':e['header']['text']=e['header']['text'].replace('7/42','7')
                elif action=='posts':e['stats']['posts']=2
                elif action=='tone':e['partial']['tone']='success'
                elif action=='touch':self.rows[1]['evidence']['folderRect']['height']=28
                elif action=='surface':e['empty']['background']=e['complete']['background']
                else:e['partial']['text']=e['partial']['text'].replace('1/2','2/2')
                self.reject()
                self.rows[1]['evidence']['folderRect']['height']=44
    def test_ad_state_and_scroll_raw_metrics(self):
        original=copy.deepcopy(self.rows[6]['evidence'])
        for action in ('fill','visible-zero','collapse','anchor','scroll','cls'):
            with self.subTest(action=action):
                e=self.rows[6]['evidence']=copy.deepcopy(original)
                if action=='fill':e['filled']['reservation']['height']=0
                elif action=='visible-zero':e['visible-zero-ins']['ins']['height']=250
                elif action=='collapse':e['top-before-collapse']['reservation']['display']='block'
                elif action=='anchor':e['anchor']['before']['hit']=False
                elif action=='scroll':e['below-after-collapse']['scrollY']+=250
                else:e['below-after-collapse']['cls']+=.2
                self.reject()
    def test_missing_extra_or_unsafe_screenshot(self):
        p=self.root/'en-header.png';original=p.read_bytes();p.unlink()
        with self.assertRaises(ValueError):inspect(self.root)
        p.write_bytes(original)
        extra=self.root/'not-expected.png';extra.write_bytes(original)
        with self.assertRaises(ValueError):inspect(self.root)
        extra.unlink()
        self.rows[0]['screens'][0]='../escape.png';self.reject()
    def test_png_corruption_and_dimensions(self):
        p=self.root/'en-header.png';p.write_bytes(png(100,100))
        with self.assertRaises(ValueError):inspect(self.root)
        p.write_bytes(png(1324,90)[:-1]+b'X')
        with self.assertRaises(ValueError):png_dimensions(p)
    def test_original_hash_and_no_manifest_recreation(self):
        first=verify(self.root,create=True)
        p=self.root/'en-header.png';p.write_bytes(png(1324,90,pixel=120))
        self.assertEqual(png_dimensions(p),(1324,90))
        with self.assertRaises(ValueError):verify(self.root)
        with self.assertRaises(ValueError):verify(self.root,create=True)
        self.assertNotEqual(len(first),0)
    def test_tampered_report_and_duplicate_json_property(self):
        verify(self.root,create=True)
        self.rows[0]['evidence']['stats']['polls']+=1;self.write()
        with self.assertRaises(ValueError):verify(self.root)
        p=self.root/'report.json'
        p.write_text(p.read_text().replace('"result": "PASS"','"result": "PASS", "result": "PASS"',1))
        with self.assertRaises(ValueError):inspect(self.root)
    def test_symlink_original_rejected(self):
        # Symlinks are not original files contained by the evidence directory.
        path=self.root/'en-header.png';target=Path(self.directory.name)/'outside.png'
        target.write_bytes(path.read_bytes());path.unlink()
        try:path.symlink_to(target)
        except OSError:self.skipTest('Symlink unavailable on this runner')
        with self.assertRaises(ValueError):inspect(self.root)


if __name__=='__main__':
    unittest.main(verbosity=2)
