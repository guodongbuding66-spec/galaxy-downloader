"""Synthetic verifier contracts, not browser acceptance."""
import csv,hashlib,io,json,struct,tempfile,unittest,zlib
from pathlib import Path
import batch_workbench_visual_evidence as e


def png(width):
    def chunk(k,v):return struct.pack('>I',len(v))+k+v+struct.pack('>I',zlib.crc32(k+v)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,844,8,0,0,0,0))+chunk(b'IDAT',zlib.compress(b'\0'*(width+1)*844))+chunk(b'IEND',b'')


def make_batch_visual_fixture(root):
    root.mkdir(parents=True);rows=[]
    for locale,(width,theme,best) in e.LOCALES.items():
        primary=locale in ('en','zh');shots=sorted(e.expected_shots(locale))
        for name in shots:(root/name).write_bytes(png(width))
        f=io.StringIO();w=csv.writer(f);w.writerow(['row','state','code','http_status'])
        for i in range(1,102):
            if i<4:w.writerow([i,'accepted','ACCEPTED',202])
            elif i<100:w.writerow([i,'issue','INVALID_URL',''])
            elif i==100:w.writerow([i,'accepted','QUEUED',202])
            else:w.writerow([i,'rejected','QUEUE_FULL',409])
        data=f.getvalue().encode('utf-8-sig');(root/f'{locale}-receipt.csv').write_bytes(data)
        visual={'fontMin':12,'ratioMin':4.5,'clipped':[],'rows':[{'font':12,'ratio':4.5,'disabledAction':False,'clipped':False}], 'targets':[{'w':44,'h':44}]}
        over={'document':width,'viewport':width,'cardScroll':width-24,'cardWidth':width-24,'inner':[]}
        hit={'rect':{'w':64,'h':44},'points':[{'hit':True,'toast':False} for _ in range(5)]}
        marker='a'*32;other='b'*32;payload={'input':e.TEXT,'format':'txt','options':{'videoQuality':'best','audioQuality':'best','includeAudio':True,'includeSubtitle':True,'includeCover':False,'skipPreviouslyDownloaded':False}}
        rows.append({'locale':locale,'width':width,'theme':theme,'result':'PASS','checks':{k:True for k in e.expected_checks(locale)},'errors':[],'defaultLabels':[best,best],
                     'inputEvidence':{'importedValue':e.CSV,'importPostCount':0,'fileNameCount':1,'clearFeedbackCount':0,'importFeedback':{'count':1,'role':'status','text':e.IMPORT_TEXT[locale]},'pasteFeedback':{'count':1,'role':'status','text':e.PASTED_TEXT[locale]},'deniedFeedback':{'count':1,'role':'alert','text':e.denied_text(locale)},'pasteValue':e.TEXT,'denied':'denied','restored':'granted','inputUnchanged':True},
                     **{k:visual for k in ('importVisual','planVisual','receiptVisual','confirmedVisual','unknownVisual')},'importOverflow':over,'receiptOverflow':over,'targetHits':[hit]*6,'receiptEdge':hit,
                     'receiptState':{'partialTone':'warning','rowBeforeEdge':'1','rowAfterEdge':'21','filteredRow':'99','rejectedRow':'101','unknownMessage':e.UNKNOWN_TEXT[locale],'rejectedTone':'error' if primary else None},
                     'toastRects':{k:[] for k in ('import','paste','clipboard-denied','receipt','unknown')+(('rejected',) if primary else ())},
                     'posts':[{'mode':mode,'host':'localhost','payload':payload} for mode in ['receipt','unknown']+(['rejected'] if primary else [])],
                     'markers':{'before':marker,'known':None,'unknown':other,'afterEdit':other,'reload':other if primary else None,'afterRejected':None},'export':{'name':'galaxy-batch-receipt.csv','rows':101,'sha256':hashlib.sha256(data).hexdigest()},'screens':shots})
    (root/'report.json').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8');return e.verify(root,create=True)


class Contract(unittest.TestCase):
    def test_raw_batch_evidence_cannot_be_rehashed_or_hide_wrong_receipts(self):
        for fault in ('missing-shot','bad-csv','valid-report-change','english-best','changed-best-payload','lost-guard','bad-unknown-message','fake-overlay','tiny-font','edge-covered','filename-repeated','wrong-tone','replayed-post'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name)/'evidence';good=make_batch_visual_fixture(root);self.assertEqual(e.verify(root),good);manifest=root/e.MANIFEST;before=manifest.read_bytes();report=root/'report.json'
                if fault=='missing-shot':(root/'zh-long-import.png').unlink()
                elif fault=='bad-csv':(root/'zh-receipt.csv').write_bytes(b'wrong')
                elif fault=='valid-report-change':report.write_bytes(report.read_bytes()+b'\n')
                else:
                    rows=json.loads(report.read_text());r=rows[1]
                    if fault=='english-best':r['defaultLabels']=['Best available']*2
                    elif fault=='changed-best-payload':r['posts'][0]['payload']['options']['videoQuality']='最佳可用'
                    elif fault=='lost-guard':r['markers']['afterEdit']=None
                    elif fault=='bad-unknown-message':r['receiptState']['unknownMessage']='False success'
                    elif fault=='fake-overlay':r['toastRects']['receipt']=[{'visible':True}]
                    elif fault=='tiny-font':r['planVisual']['rows'][0]['font']=9
                    elif fault=='edge-covered':r['receiptEdge']['points'][-1]['hit']=False
                    elif fault=='filename-repeated':r['inputEvidence']['fileNameCount']=2
                    elif fault=='wrong-tone':r['receiptState']['partialTone']='success'
                    else:r['posts'].append(r['posts'][0])
                    report.write_text(json.dumps(rows),encoding='utf-8')
                with self.assertRaises((ValueError,OSError)):e.verify(root,create=True)
                self.assertEqual(manifest.read_bytes(),before)
                if fault!='valid-report-change':
                    with self.assertRaises((ValueError,OSError)):e.inspect(root)


if __name__=='__main__':unittest.main()
