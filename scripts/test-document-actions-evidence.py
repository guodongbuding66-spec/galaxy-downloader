"""Synthetic receipt contract only; actual browser acceptance is separate."""
import hashlib,json,tempfile,unittest
from functools import lru_cache
from importlib import import_module
from pathlib import Path
from document_actions_fixture import CASES,LOCALES,DOWNLOAD_FEEDBACK,A,B,C,TEXT_A,TEXT_B,expected
from document_actions_evidence import CHECKS,SHOTS,SAFE_TITLE,verify
png=lru_cache(maxsize=3)(import_module('test-feedback-flow-evidence').png)


def make_fixture(root):
    root=Path(root);root.mkdir(parents=True);rows=[]
    text={'text':TEXT_A,'font':15,'line':24,'visible':True,'clientWidth':250,'scrollWidth':250,'wrap':'anywhere'}
    size=len(TEXT_A.encode('utf-16-le'))//2
    manual={**text,'tag':'TEXTAREA','readOnly':True,'focus':True,'centerHit':True,'length':size,
            'selectionStart':0,'selectionEnd':size,'viewportTop':200,'viewportBottom':420}
    point={'rect':{'x':12,'y':100,'w':100,'h':44},'font':13,'header':45,
           'points':[{'x':x,'y':y,'hit':True,'toast':False} for x,y in [(62,122),(16,104),(108,104),(16,140),(108,140)]]}
    for locale,profiles in CASES.items():
        label,copy,txt,md,copied,failed,*_=LOCALES[locale];ref=locale in ('en','zh')
        def feedback(role,msg):return {'inline':True,'role':role,'inlineText':msg,'toast':False,'toastText':''}
        def export(prefix,source,fmt,tag):
            name=f'{prefix}-{tag}.{fmt}';data=expected(locale,source,fmt);sha=hashlib.sha256(data).hexdigest();(root/name).write_bytes(data)
            return {'feedback':{'role':'status','text':DOWNLOAD_FEEDBACK[locale][0].replace('{format}','TXT' if fmt=='txt' else 'Markdown')},
                    'file':name,'size':len(data),'sha256':sha,'expectedSha256':sha,'match':True,'suggested':f'{SAFE_TITLE}.{fmt}'}
        for width,theme in profiles:
            prefix=f'{locale}-{width}-{theme}'
            targets=[{'point':point,'before':{'shadow':'none'},'focus':{'focused':True,'focusVisible':True,'outline':'solid','outlineWidth':2},
                      'label':name if i else None,'text':name} for i,name in enumerate((label,copy,txt,md))]
            denied={'mode':'deny','value':TEXT_A,'selected':True,'result':False};legacy={'mode':'legacy','value':TEXT_A,'selected':True,'result':True}
            execs=([legacy] if ref else [])+[denied]
            writes=[{'mode':mode,'value':value} for mode,value in [('pass',TEXT_A)]+([('legacy',TEXT_A)] if ref else [])+[('deny',TEXT_A),('defer',TEXT_A),('pass',TEXT_B)]]
            body=[export(prefix,A,f,'body') for f in ('txt','md')];summary=[export(prefix,B,f,'summary') for f in ('txt','md')]
            q={'targets':targets,'visual':{'rows':[{'ratio':6,'font':15,'clipped':False}],'ratioMin':6,'fontMin':15,'clipped':[]},
               'collapsed':text,'expanded':text,'manual':manual,'clipboardAfterPrimary':TEXT_A,'success':feedback('status',copied),
               'denial':feedback('alert',failed),'nextAfterCopy':point,'persistentFailure':{'visible':True,'text':failed},
               'denialFallback':denied,'downloadFailure':{'before':2,'after':2,'text':DOWNLOAD_FEEDBACK[locale][1]},
               'pendingCopy':{'before':4 if ref else 3,'after':4 if ref else 3,'ariaDisabled':'true','ariaBusy':'true'},
               'stale':{'writes':writes,'execs':execs,'fallbackCountBefore':len(execs),'value':TEXT_B},'staleFeedback':{'toastErrors':0,'inlineAlerts':0},
               'geometry':{'document':width,'viewport':width},'bodyExports':body,'summaryExports':summary}
            exports=body+summary
            if ref:
                q['legacy']=legacy;q['legacyOutcome']={'clipboard':TEXT_A,'focus':True};q['markdownOnlyExport']=export(prefix,C,'md','summary-markdown-only');exports+=[q['markdownOnlyExport']]
            shots=[f'{prefix}-{tag}.png' for tag in SHOTS+(('summary-markdown-only',) if ref else ())]
            for name in shots:(root/name).write_bytes(png(width))
            rows.append({'locale':locale,'width':width,'theme':theme,'result':'PASS','checks':{k:True for k in CHECKS|({'legacyClipboardAndFocus','markdownOnlySummaryKeepsLiteralContent'} if ref else set())},
                         'errors':[],'receipts':q,'parseCalls':[A,B,C] if ref else [A,B],'blockedRequests':[],'files':[r['file'] for r in exports],
                         'downloadEvents':[r['suggested'] for r in exports],'screens':shots})
    (root/'report.json').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8');return root


class DocumentActionContract(unittest.TestCase):
    def test_positive_and_strict_negatives(self):
        for fault in ('ok','missing','tiny','wrong-corner','stale-old-clipboard','stale-fallback','manual-selection','language','file','download-count','missing-png','png-trailing','symlink','duplicate-key','sealed-tamper'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as tmp:
                root=make_fixture(Path(tmp)/'fixture')
                if fault=='ok':self.assertEqual(verify(root,create=True),verify(root));continue
                path=root/'report.json';rows=json.loads(path.read_text());r=rows[0];q=r['receipts'];shot=root/r['screens'][0]
                if fault=='missing':rows.pop()
                elif fault=='tiny':q['targets'][0]['point']['rect']['h']=43.99
                elif fault=='wrong-corner':q['targets'][0]['point']['points'][4]['hit']=False
                elif fault=='stale-old-clipboard':q['stale']['value']=TEXT_A
                elif fault=='stale-fallback':q['stale']['execs'].append(q['denialFallback'])
                elif fault=='manual-selection':q['manual']['selectionEnd']-=1
                elif fault=='language':q['denial']['inlineText']='Wrong text'
                elif fault=='file':(root/r['files'][0]).write_bytes(b'not the original')
                elif fault=='download-count':r['downloadEvents'].append('extra.txt')
                elif fault=='missing-png':shot.unlink()
                elif fault=='png-trailing':shot.write_bytes(shot.read_bytes()+b'extra')
                elif fault=='symlink':original=Path(tmp)/'outside.png';original.write_bytes(shot.read_bytes());shot.unlink();shot.symlink_to(original)
                elif fault=='sealed-tamper':verify(root,create=True);r['blockedRequests'].append('https://example.invalid/blocked')
                encoded=json.dumps(rows,ensure_ascii=False)
                if fault=='duplicate-key':encoded=encoded.replace('"locale": "en"','"locale":"en","locale":"en"',1)
                path.write_text(encoded,encoding='utf-8')
                with self.assertRaises(ValueError):verify(root,create=True)


if __name__=='__main__':unittest.main()
