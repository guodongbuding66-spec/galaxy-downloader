"""Verify the original controlled final-video/browser-local receipts.
A seal verifies stored evidence, not external platform support or authenticity.
The shard creates it only after full FFmpeg decode and frame/pixel equality;
the aggregate rechecks the immutable hashes and every raw assertion.
"""
from __future__ import annotations
import argparse
import json
import subprocess
from pathlib import Path
from parse_result_label_fixture import PROFILES
from visual_evidence_integrity import digest_file,evidence_root,png_dimensions,read_file,read_json,require,verify_manifest

SOURCE='https://fixture.invalid/owned-unconfirmed'
POSTER='https://fixture.invalid/owned-cover.png'
TITLE='Owned unconfirmed source'
FIXTURES=Path(__file__).resolve().parents[1]/'fixtures'
CASES=('poster-type','poster-mislabeled','poster-no-mime','covered-audio','hls-poster','missing','denied','real-video','real-no-mime','single-frame','hls-real','hls-one-cover','cover-save','local-attempt','browser-connected')
EXPECTED={(locale,'poster-type') for locale in PROFILES}|{('en',case) for case in CASES}
VIDEO_CASES={
 'real-video':('media-queue-A.mp4',8,1.0),
 'real-no-mime':('media-queue-A.mp4',8,1.0),
 'single-frame':('video-source-single-frame.mp4',1,.125),
 'hls-real':('video-source-real-hls.mpegts',8,1.0),
 'hls-one-cover':('video-source-one-frame-hls.mpegts',1,.125),
 'browser-connected':('media-queue-A.mp4',8,1.0),
}
STAGED={'covered-audio','real-video','real-no-mime','single-frame','browser-connected'}
COMMON={'neutralMetadataOnly','noPretendDirectMediaButtons','noAutomaticMediaOrEngineWrite','exactSegmentRequests','exactOneParse','noHorizontalOverflow','noPageErrors'}
FALLBACK={'completedTerminalState','onlyExactVideoRequest','noRetryAfterAccessDenial','actualStagingCleaned','primaryPathUsesActualStorage'}


def expected_checks(case):
    if case=='cover-save':return COMMON|{'coverSaveNotFakeVideo'}
    if case=='local-attempt':return COMMON|{'explicitOriginalSourceOneAdmission','admissionNotDownload'}
    result=COMMON|FALLBACK
    if case in VIDEO_CASES:
        result|={'actualPlayableVideo','actualCompletedDisplay'}
        if case=='hls-one-cover':result.add('separateCoverRetained')
        if case=='browser-connected':result.add('separateLocalAndBrowserButtons')
    else:result|={'truthfulFailureAndNoFile','noCoreForNonVideoInputs','singleReadableFailure','reachableRetryDescribesFailure'}
    return result


def check_streams(probe,case):
    _,frames,duration=VIDEO_CASES[case]
    streams=probe['streams']
    require(isinstance(streams,list) and len(streams)==(2 if case=='hls-one-cover' else 1),'Unexpected media streams')
    main=[s for s in streams if s.get('codec_type')=='video' and s.get('disposition',{}).get('attached_pic')==0]
    require(len(main)==1 and main[0]['codec_name']=='h264' and main[0]['width']==96 and main[0]['height']==64
            and main[0]['nb_frames']==str(frames) and abs(float(main[0]['duration'])-duration)<.01
            and abs(float(probe['format']['duration'])-duration)<.01,'Wrong primary video stream or duration')
    if case=='hls-one-cover':
        art=[s for s in streams if s.get('codec_type')=='video' and s.get('disposition',{}).get('attached_pic')==1]
        require(len(art)==1 and art[0]['codec_name']=='mjpeg' and (art[0]['width'],art[0]['height'])==(12,8),'Separate cover no longer exists')


def frames(path):
    raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(path),'-map','0:V:0','-f','framemd5','-'],timeout=30,text=True)
    return [line.split(',')[-1].strip() for line in raw.splitlines() if line and not line.startswith('#')]


def rgb(path,stream):
    return subprocess.check_output(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(path),'-map',stream,'-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-'],timeout=30)


def decode_output(path,case,reported):
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries',
        'stream=codec_type,codec_name,width,height,nb_frames,duration:stream_disposition=attached_pic:format=duration','-of','json',str(path)],timeout=20))
    check_streams(probe,case)
    require(probe['streams']==reported['streams'] and probe['format']==reported['format'],'Actual ffprobe receipt mismatch')
    reference,count,_=VIDEO_CASES[case]
    ref=frames(FIXTURES/reference)
    require(len(ref)==count and frames(path)==ref,'Actual full decoded frames differ from original fixture')
    if case=='hls-one-cover':
        actual=rgb(path,'0:v:1');want=rgb(FIXTURES/'video-source-poster.png','0:v:0')
        require(len(actual)==len(want)==12*8*3 and max(abs(a-b) for a,b in zip(actual,want))<=4,'Embedded cover pixels differ')


def inspect(root,*,decode=False):
    root=evidence_root(root);rows=read_json(root/'report.json');files={'report.json'};seen=set();output_digests={}
    require(isinstance(rows,list) and len(rows)==len(EXPECTED),'Missing or extra final-video cases')
    for row in rows:
        locale,case=row['locale'],row['case'];identity=(locale,case);name=f'{locale}-{case}'
        require(identity in EXPECTED and identity not in seen and (row['width'],row['theme'])==PROFILES[locale],'Wrong locale, case or viewport')
        seen.add(identity);checks=row['checks']
        require(row['result']=='PASS' and set(checks)==expected_checks(case) and all(v is True for v in checks.values()) and 'harnessError' not in row,'A real assertion failed or was omitted')
        require(row['parseCalls']==[SOURCE] and row['pageErrors']==[] and isinstance(row['blockedRequests'],list)
                and all(isinstance(x,str) for x in row['blockedRequests']),'Wrong parser/network receipt')
        require(row['segmentCalls']==([{'method':'GET','range':None}] if case.startswith('hls-') else []),'Wrong full HLS segment request')
        if case not in VIDEO_CASES and case not in ('cover-save','local-attempt'):
            f=row['errorFeedback']
            require(f['inlineCount']==1 and f['toastCount']==0 and f['attached'] is True and f['atomic'] is True
                    and f['enabled'] is True and f['overflow'] is False and f['font']>=13 and f['line']>=18
                    and isinstance(f['hits'],list) and len(f['hits'])==5 and all(v is True for v in f['hits'])
                    and (identity!=('en','poster-type') or f['focus'] is True),'Failure announcement duplicated, unreadable or retry unreachable')
        calls,posts,cores=row['calls'],row['posts'],row['coreRequests']
        require(isinstance(cores,list) and all(isinstance(x,str) and x.startswith('/ffmpeg-core/') for x in cores),'Unrecognized engine request')
        if case in VIDEO_CASES or case=='covered-audio':
            require({'/ffmpeg-core/ffmpeg-core.js','/ffmpeg-core/ffmpeg-core.wasm.part-0','/ffmpeg-core/ffmpeg-core.wasm.part-1'}<=set(cores),'Actual local WASM core not observed')
        else:require(not cores,'Unexpected engine startup')
        require(isinstance(row['imageCalls'],list) and all(c['target']==POSTER and c['method'] in ('GET','HEAD') for c in row['imageCalls']),'Unexpected image requests')
        if case=='local-attempt':
            require(len(posts)==1 and posts[0]['path']=='/download' and posts[0]['body']['sourceUrl']==SOURCE
                    and posts[0]['body']['displayTitle']==TITLE and posts[0]['body']['browser']=='none' and posts[0]['body']['videoQuality']=='best'
                    and posts[0]['body']['includeAudio'] is True and posts[0]['body']['playlist'] is False
                    and posts[0]['body']['skipPreviouslyDownloaded'] is False and not calls and 'opfs' not in row,'Wrong or extra explicit local admission')
        else:require(posts==[],'Browser fallback issued a local-engine POST')
        if case in ('local-attempt','cover-save'):require(calls==[] and 'opfs' not in row,'Unexpected media request')
        else:
            methods=[c['method'] for c in calls]
            for c in calls:
                require(c['type']=='video' and c['quality']=='best' and c['range'] is None and isinstance(c['host'],str) and bool(c['host']),'Wrong source-aware video request')
            if case=='denied':require(methods==['HEAD'],'Access refusal retried')
            elif case.startswith('hls-'):require(methods==['HEAD','GET','GET'],'Wrong HLS compatibility-path request count')
            elif case=='missing':require(methods in (['HEAD','GET'],['HEAD','GET','HEAD','GET']),'Unexpected missing-source retry pattern')
            else:require(methods==['HEAD','GET'],'Unexpected media request count')
            opfs=row['opfs']
            require(opfs['available'] is True and opfs['stop'] is True and type(opfs['samples']) is int and opfs['samples']>0
                    and type(opfs['maxFiles']) is int and opfs['maxFiles']>=int(case in STAGED)
                    and type(opfs['lastFiles']) is int and opfs['lastFiles']==0 and opfs['errors']==[],'Actual staging not observed/cleaned')
        stage='receipt' if case=='local-attempt' else 'image' if case=='cover-save' else 'terminal'
        shots=[name+'-initial.png',name+'-'+stage+'.png']
        require(row['screens']==shots,'Missing/altered original screenshots')
        for shot in shots:require(png_dimensions(root/shot)==(row['width'],844),'Wrong screenshot size or corrupt PNG')
        files.update(shots)
        downloads=row.get('downloads',[])
        require(isinstance(downloads,list) and len(downloads)==int(case in VIDEO_CASES or case=='cover-save'),'Wrong actual file count')
        if downloads:
            d=downloads[0]
            expected_file=name+('.png.download' if case=='cover-save' else '-0.mp4')
            require(d['file']==expected_file and d['name']==TITLE+('-cover.png' if case=='cover-save' else '.mp4'),'Wrong downloaded filename')
            path=root/expected_file;data=read_file(path,20*1024*1024)
            require(type(d['bytes']) is int and len(data)==d['bytes'] and digest_file(path)==d['sha256'],'Wrong original downloaded bytes or SHA')
            files.add(expected_file)
            if case=='cover-save':
                require(data==(FIXTURES/'video-source-poster.png').read_bytes() and png_dimensions(path)==(12,8),'The standalone original cover changed')
            else:
                require(data[4:8]==b'ftyp','Output is not an MP4')
                check_streams(d['probe'],case)
                if decode:decode_output(path,case,d['probe'])
                output_digests[case]=d['sha256']
    require(seen==EXPECTED and {p.name for p in root.iterdir()}-{'manifest.json'}==files,'Wrong original result evidence inventory')
    require(len({output_digests[case] for case in ('real-video','real-no-mime','browser-connected')})==1,'Same selected video bytes differ on browser source paths')
    return {name:digest_file(root/name) for name in sorted(files)}


def verify(root,create=False):
    return verify_manifest(root,inspect(root,decode=create),create,'Raw final-video-source evidence changed')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root');p.add_argument('--create',action='store_true')
    a=p.parse_args();print(verify(a.root,a.create))
