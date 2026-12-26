"""Structural contract negatives; synthetic fixtures only, not actual browser evidence."""
import copy,json,struct,sys,tempfile,unittest,zlib
from pathlib import Path
if not Path(__file__).with_name('recent_history_visual_evidence.py').exists():
    sys.path.insert(0,str(Path(__file__).resolve().parent/'source/scripts'))
import recent_history_visual_evidence as e


def png(w,h):
    def chunk(kind,payload):
        return struct.pack('>I',len(payload))+kind+payload+struct.pack('>I',zlib.crc32(kind+payload)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\x00'+b'\x20\x40\x60'*w)*h))+chunk(b'IEND',b'')


def target():
    return dict(rect={'x':30,'y':150,'w':100,'h':44},headerBottom=44,
        points=[{'x':x,'y':y,'hit':True} for x,y in [(80,172),(34,154),(126,154),(34,190),(126,190)]])


def make_row(locale):
    width,theme=e.LOCALES[locale];date=e.DATES[locale]
    labels=[e.source_label(u) for u in e.URLS]
    def geometry():
        return dict(documentWidth=width,viewport=width,overflow=[],nestedVertical=[],rows=[
            dict(scrollWidth=width-24,width=width-24,
                 title=dict(scrollWidth=width-24,width=width-24,font=14,lineClamp='2',height=38,lineHeight=19,scrollHeight=120 if i<2 else 38),
                 time=dict(visible=True,font=12,text=date,dateTime=e.timestamp_iso(i)),
                 actionSizes=[dict(font=13,rect={'width':100,'height':44}) for _ in range(4 if i<2 else 3)])
            for i in range(len(e.URLS))])
    def visual():
        return dict(rows=[dict(font=13,ratio=7,disabled=False,clipped=False) for _ in range(55)],
            targets=[{'w':100,'h':44} for _ in range(50)],fontMin=13,ratioMin=7,clipped=[])
    return dict(locale=locale,width=width,theme=theme,result='PASS',checks={k:True for k in e.expected_checks(locale)},
        initial=geometry(),afterScroll=geometry(),
        titleProof=dict(expanded=dict(text=e.TITLE,lineClamp='none',height=120,scrollHeight=120,width=width-24,scrollWidth=width-24),
            collapsed=dict(text=e.TITLE,lineClamp='2',height=38,scrollHeight=120),beforeHits=target(),afterHits=target(),finalToggleCount=1),
        edge=target(),hits={k:target() for k in ('search','clear','source','copy','reparse')},dialogHits={k:target() for k in ('cancel','clear')},
        visual={k:visual() for k in ('initial','copy','denied')},sourceLabels=labels,sourceText='\n'.join(labels),
        hrefs=[{'href':u,'target':'_blank','rel':'noopener noreferrer'} for u in e.URLS],storedAfterCancel=e.URLS[:],
        search=dict(query='source-b.fixture.invalid',count=1,a=0,b=1,exactURL=[0,1],title=[1,1],noMatchText=e.EMPTY_TEXT[locale]),
        dateExpected=date,copyState=dict(text=e.COPY_TEXT[locale][0],role='status',value=e.URL_B),
        deniedCopy=dict(text=e.COPY_TEXT[locale][1],role='alert',permission='denied',retainedValue=e.URL_B,bFeedback=0),
        restored='granted',pendingGate=({'calls':[e.URL_A],'value':e.URL_A,'wrongFeedback':0} if locale in e.PRIMARY else None),
        explicitCredentialCopy=e.URL_C,refill=dict(input=e.URL_B,focused=True,fromActualTab=True,noAutoParse=True),
        parseCalls=[e.URL_B],writes=[],errors=[],screens=sorted(e.expected_shots(locale)))


def make_recent_history_visual_fixture(directory):
    root=Path(directory);root.mkdir(parents=True,exist_ok=True)
    rows=[make_row(loc) for loc in e.LOCALES]
    for row in rows:
        image=png(row['width'],844)
        for name in row['screens']:(root/name).write_bytes(image)
    (root/'report.json').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
    return root


class EvidenceContract(unittest.TestCase):
    def test_valid_and_negative(self):
        with tempfile.TemporaryDirectory() as td:
            root=make_recent_history_visual_fixture(td)
            original=(root/'report.json').read_bytes();rows=json.loads(original)
            first=e.verify(root,create=True);self.assertEqual(first,e.verify(root,create=True))
            def mutate(fn):
                modified=copy.deepcopy(rows);fn(modified)
                (root/'report.json').write_text(json.dumps(modified),encoding='utf-8')
            cases={
              'missing-locale':lambda r:r.pop(),
              'false-check':lambda r:r[0]['checks'].__setitem__('noInternalOverflow',False),
              'source-leak':lambda r:r[0].__setitem__('sourceText',r[0]['sourceText']+' fixture-password'),
              'wrong-source':lambda r:r[0]['sourceLabels'].__setitem__(1,e.URL_B),
              'unexpected-open':lambda r:r[0]['hrefs'][1].__setitem__('rel',''),
              'wrong-clipboard':lambda r:r[0]['copyState'].__setitem__('value',e.URL_A),
              'denied-changed':lambda r:r[0]['deniedCopy'].__setitem__('retainedValue',e.URL_A),
              'race':lambda r:r[0]['pendingGate']['calls'].append(e.URL_B),
              'wrong-reparse':lambda r:r[0]['parseCalls'].append(e.URL_A),
              'wrong-search':lambda r:r[0]['search'].__setitem__('count',2),
              'wrong-localized-date':lambda r:r[0].__setitem__('dateExpected','2023/11/14 22:13'),
              'wrong-source-timestamp':lambda r:r[0]['initial']['rows'][1]['time'].__setitem__('dateTime',e.timestamp_iso(0)),
              'cancel-cleared':lambda r:r[0]['storedAfterCancel'].clear(),
              'title-still-clipped':lambda r:r[0]['titleProof']['expanded'].__setitem__('height',38),
              'ordinary-toggles':lambda r:r[0]['titleProof'].__setitem__('finalToggleCount',4),
              'overflow':lambda r:r[0]['initial']['overflow'].append({'tag':'DIV'}),
              'low-contrast':lambda r:r[0]['visual']['copy']['rows'][0].__setitem__('ratio',3),
              'corner-obscured':lambda r:r[0]['hits']['copy']['points'][4].__setitem__('hit',False),
              'tiny-target':lambda r:r[0]['hits']['clear']['rect'].__setitem__('h',28),
              'missing-shot':lambda r:r[0]['screens'].pop(),
              'still-structural-valid-mutated':lambda r:r[0]['visual']['copy']['rows'][0].__setitem__('font',14),
            }
            for name,fn in cases.items():
                with self.subTest(name=name):
                    mutate(fn)
                    with self.assertRaises((ValueError,KeyError,TypeError)):e.verify(root,create=True)
            (root/'report.json').write_bytes(original)
            self.assertEqual(e.verify(root,create=True),first)
            shot=root/next(iter(e.expected_shots('en')));data=shot.read_bytes()
            for payload in (data+b'garbage',data[:-10],data[:32]+bytes([data[32]^1])+data[33:]):
                shot.write_bytes(payload)
                with self.assertRaises(ValueError):e.verify(root,create=True)
            shot.write_bytes(data);self.assertEqual(e.verify(root),first)
            (root/'report.json').write_bytes(b'[{"locale":"en","locale":"en"}]')
            with self.assertRaises(ValueError):e.verify(root,create=True)
            (root/'report.json').write_bytes(original)
            shot.unlink();shot.symlink_to(root/next(x for x in e.expected_shots('en') if x!=shot.name))
            with self.assertRaises(ValueError):e.verify(root,create=True)
            shot.unlink();shot.write_bytes(data)
            report=root/'report.json';report.unlink()
            other=root/'other-report.json';other.write_bytes(original);report.symlink_to(other)
            with self.assertRaises(ValueError):e.verify(root,create=True)
            report.unlink();other.unlink();report.write_bytes(original)
            manifest=root/'manifest.json';saved=manifest.read_bytes();manifest.unlink()
            other=root/'other-manifest.json';other.write_bytes(saved);manifest.symlink_to(other)
            with self.assertRaises(ValueError):e.verify(root,create=True)


if __name__=='__main__':unittest.main()
