"""Synthetic aggregation-contract controls, never browser/UI acceptance."""
import copy
import hashlib
import json
import tempfile
import unittest
from functools import lru_cache
from importlib import import_module
from pathlib import Path
from final_video_source_evidence import EXPECTED,VIDEO_CASES,STAGED,FIXTURES,PROFILES,SOURCE,POSTER,TITLE,expected_checks,inspect,verify
from visual_evidence_integrity import verify_manifest

png=lru_cache(maxsize=3)(import_module('test-feedback-flow-evidence').png)


def _digest(data):return hashlib.sha256(data).hexdigest()


def make_fixture(root):
    """Synthetic assertion records/screens, with owned real tiny media files.

    Do not use this as a real browser result. The actual browser shard runs
    final-video-source-smoke.py then the full decoding verifier --create.
    Aggregate contract tests may seal the synthetic structure using
    seal_fixture below without installing or invoking a decoder.
    """
    root=Path(root);root.mkdir(parents=True)
    rows=[]
    for locale,case in sorted(EXPECTED):
        width,theme=PROFILES[locale];name=f'{locale}-{case}'
        stage='receipt' if case=='local-attempt' else 'image' if case=='cover-save' else 'terminal'
        shots=[name+'-initial.png',name+'-'+stage+'.png']
        for shot in shots:(root/shot).write_bytes(png(width))
        row={'locale':locale,'case':case,'width':width,'theme':theme,'checks':{key:True for key in expected_checks(case)},
             'result':'PASS','parseCalls':[SOURCE],'imageCalls':[{'method':'GET','target':POSTER}],
             'blockedRequests':[],'pageErrors':[],'screens':shots,'posts':[],'calls':[],'coreRequests':[],
             'segmentCalls':[{'method':'GET','range':None}] if case.startswith('hls-') else []}
        if case=='local-attempt':
            row['posts']=[{'path':'/download','body':{'sourceUrl':SOURCE,'displayTitle':TITLE,'videoQuality':'best',
                'audioQuality':'best','browser':'none','includeAudio':True,'playlist':False,'skipPreviouslyDownloaded':False}}]
        else:row['downloads']=[]
        if case not in ('local-attempt','cover-save'):
            methods=['HEAD'] if case=='denied' else ['HEAD','GET','GET'] if case.startswith('hls-') else ['HEAD','GET']
            row['calls']=[{'method':m,'type':'video','quality':'best','range':None,'host':'fixture.invalid'} for m in methods]
            row['opfs']={'available':True,'stop':True,'samples':12,'maxFiles':int(case in STAGED),'lastFiles':0,'errors':[]}
            if case in VIDEO_CASES or case=='covered-audio':
                row['coreRequests']=['/ffmpeg-core/ffmpeg-core.js','/ffmpeg-core/ffmpeg-core.wasm.part-0','/ffmpeg-core/ffmpeg-core.wasm.part-1']
        if case not in VIDEO_CASES and case not in ('cover-save','local-attempt'):
            row['errorFeedback']={'inlineCount':1,'toastCount':0,'attached':True,'atomic':True,'enabled':True,'overflow':False,
                                  'font':13,'line':20,'hits':[True]*5,'focus':True}
        if case in VIDEO_CASES:
            _,count,duration=VIDEO_CASES[case]
            source='video-source-one-frame-with-cover.mp4' if case=='hls-one-cover' else 'video-source-single-frame.mp4' if count==1 else 'media-queue-A.mp4'
            data=(FIXTURES/source).read_bytes();file=name+'-0.mp4';(root/file).write_bytes(data)
            streams=[{'codec_name':'h264','codec_type':'video','width':96,'height':64,
                'duration':f'{duration:.6f}','nb_frames':str(count),'disposition':{'attached_pic':0}}]
            if case=='hls-one-cover':
                streams.append({'codec_name':'mjpeg','codec_type':'video','width':12,'height':8,
                    'duration':f'{duration:.6f}','disposition':{'attached_pic':1}})
            row['downloads']=[{'file':file,'name':TITLE+'.mp4','bytes':len(data),'sha256':_digest(data),
                'probe':{'streams':streams,'format':{'duration':f'{duration:.6f}'}}}]
        elif case=='cover-save':
            data=(FIXTURES/'video-source-poster.png').read_bytes();file=name+'.png.download';(root/file).write_bytes(data)
            row['downloads']=[{'file':file,'name':TITLE+'-cover.png','bytes':len(data),'sha256':_digest(data)}]
        rows.append(row)
    (root/'report.json').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
    return root


def seal_fixture(root):
    """Only an orchestration/manifest unit fixture. No decoder/browser claim."""
    return verify_manifest(root,inspect(root,decode=False),True)


class FinalVideoEvidence(unittest.TestCase):
    def test_structural_fixture_and_rejections(self):
        cases=('ok','missing-case','duplicate-case','false-check','omitted-check','wrong-post','retry-denial','bad-range','wrong-segment',
            'never-staged','not-cleaned','bad-engine','missing-png','bad-png','symlink-png','missing-file','wrong-hash','unexpected-save',
            'wrong-stream','fake-cover','symlink-file','report-duplicate-key','extra-file','sealed-tamper','sealed-download-tamper','duplicate-notice','detached-retry','unreadable-error','unreachable-retry')
        for fault in cases:
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as tmp:
                root=make_fixture(Path(tmp)/'synthetic');report=root/'report.json';rows=json.loads(report.read_text())
                browser=next(r for r in rows if r['case']=='browser-connected')
                cover=next(r for r in rows if r['case']=='hls-one-cover')
                negative=next(r for r in rows if r['case']=='denied')
                segment=next(r for r in rows if r['case']=='hls-poster')
                shot=root/browser['screens'][0];media=root/browser['downloads'][0]['file']
                if fault=='ok':self.assertEqual(seal_fixture(root),verify(root));continue
                if fault=='missing-case':rows.pop()
                elif fault=='duplicate-case':rows[-1]=copy.deepcopy(rows[0])
                elif fault=='false-check':browser['checks']['actualPlayableVideo']=False
                elif fault=='omitted-check':del browser['checks']['actualCompletedDisplay']
                elif fault=='duplicate-notice':negative['errorFeedback']['toastCount']=1
                elif fault=='detached-retry':negative['errorFeedback']['attached']=False
                elif fault=='unreadable-error':negative['errorFeedback']['overflow']=True
                elif fault=='unreachable-retry':negative['errorFeedback']['hits'][3]=False
                elif fault=='wrong-post':browser['posts']=[{'path':'/download','body':{'sourceUrl':SOURCE}}]
                elif fault=='retry-denial':negative['calls'].append({**negative['calls'][0],'method':'GET'})
                elif fault=='bad-range':browser['calls'][0]['range']='bytes=0-10'
                elif fault=='wrong-segment':segment['segmentCalls']=[]
                elif fault=='never-staged':browser['opfs']['maxFiles']=0
                elif fault=='not-cleaned':browser['opfs']['lastFiles']=1
                elif fault=='bad-engine':browser['coreRequests']=[]
                elif fault=='missing-png':shot.unlink()
                elif fault=='bad-png':shot.write_bytes(shot.read_bytes()+b'extra')
                elif fault=='symlink-png':outside=Path(tmp)/'outside.png';outside.write_bytes(shot.read_bytes());shot.unlink();shot.symlink_to(outside)
                elif fault=='missing-file':media.unlink()
                elif fault=='wrong-hash':browser['downloads'][0]['sha256']='0'*64
                elif fault=='unexpected-save':negative['downloads']=[copy.deepcopy(browser['downloads'][0])]
                elif fault=='wrong-stream':browser['downloads'][0]['probe']['streams'][0]['disposition']['attached_pic']=1
                elif fault=='fake-cover':cover['downloads'][0]['probe']['streams'].pop()
                elif fault=='symlink-file':outside=Path(tmp)/'outside.mp4';outside.write_bytes(media.read_bytes());media.unlink();media.symlink_to(outside)
                elif fault=='extra-file':(root/'extra').write_bytes(b'not evidence')
                elif fault=='sealed-tamper':seal_fixture(root);browser['blockedRequests'].append('https://fixture.invalid/blocked')
                elif fault=='sealed-download-tamper':
                    seal_fixture(root);data=media.read_bytes()+b'extra';media.write_bytes(data)
                    browser['downloads'][0].update(bytes=len(data),sha256=_digest(data))
                    # Preserve equality checks, so the manifest still has to
                    # protect all the actual media bytes from resealing.
                    for r in rows:
                        if r['case'] in ('real-video','real-no-mime'):
                            d=r['downloads'][0];(root/d['file']).write_bytes(data);d.update(bytes=len(data),sha256=_digest(data))
                raw=json.dumps(rows,ensure_ascii=False)
                if fault=='report-duplicate-key':raw=raw.replace('"locale": "en"','"locale":"en","locale":"en"',1)
                report.write_text(raw,encoding='utf-8')
                with self.assertRaises(ValueError):
                    seal_fixture(root)


if __name__=='__main__':unittest.main()
