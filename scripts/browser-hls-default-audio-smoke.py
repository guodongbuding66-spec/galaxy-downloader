"""Real browser UI on a verified local build, with owned H.264 and generated silent AAC.
Remote parser and all media requests are intercepted. No external media or native engine.
Both raw compatibility and final mux are exercised. Optional output receipts retain actual bytes.
"""
import argparse, asyncio, hashlib, json, subprocess, tempfile
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from playwright.async_api import async_playwright
from qa_evidence import capture, capture_failure, target

CASES=('final-default','final-explicit','final-audio-off','final-denied','final-partial','final-ambiguous','final-missing','final-inband-missing','final-inband-missing-off','raw-external','raw-missing')
ROOT=Path(__file__).resolve().parents[1]/'fixtures'
BASE='https://owned.example.invalid/'
SRC=BASE+'post'
MASTER=BASE+'assets/master.m3u8'
def sha(b):return hashlib.sha256(b).hexdigest()
def run(*args):return subprocess.check_output(args,timeout=20)
def decoded(path,stream,fmt):return run('ffmpeg','-nostdin','-v','error','-xerror','-i',str(path),'-map',stream,'-f',fmt,'-')
def manifest(name):
    return '#EXTM3U\n#EXT-X-VERSION:6\n#EXT-X-TARGETDURATION:2\n#EXTINF:1,\n'+name+'\n#EXT-X-ENDLIST\n'
def master(case):
    missing=case in ('final-missing','raw-missing')
    arms='#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="primary",NAME="Unavailable alternative",DEFAULT=NO,AUTOSELECT=YES,URI="never.m3u8"\n'
    arms+='#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="primary",NAME="Owned silence",DEFAULT='+('NO' if case=='final-ambiguous' else 'YES')+',AUTOSELECT=YES,URI="audio/default.m3u8"\n'
    if case.startswith('final-inband-missing'):
        arms='#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="primary",NAME="Embedded",DEFAULT=YES,AUTOSELECT=YES\n'
    return '#EXTM3U\n#EXT-X-VERSION:6\n'+arms+'#EXT-X-STREAM-INF:BANDWIDTH=300000,CODECS="avc1.64000a,mp4a.40.2",AUDIO="'+('missing' if missing else 'primary')+'"\nvideo/child.m3u8\n'

async def exercise(browser,origin,case,folder):
    width=320 if case in ('raw-external','final-ambiguous') else 390
    ctx=await browser.new_context(viewport={'width':width,'height':844},service_workers='block',accept_downloads=True,reduced_motion='reduce')
    page=await ctx.new_page();calls=[];rejects=[];errors=[];downloads=[]
    page.on('download',lambda d:downloads.append(d));page.on('pageerror',lambda e:errors.append(str(e)))
    video=ROOT/'video-source-real-hls.mpegts';audio=ROOT/'hls-external-silence-48k.mpegts'
    separate=case in ('final-explicit','final-audio-off','final-inband-missing-off')
    raw=case.startswith('raw-')
    async def route(r):
        req=r.request; bits=urlsplit(req.url);cors={'Access-Control-Allow-Origin':'*','Cross-Origin-Resource-Policy':'cross-origin'}
        if bits.path=='/api/web-document':
            payload={'id':'owned-audio','sourceUrl':SRC,'url':SRC,'title':'Owned default audio','platform':'web','kind':'video','noteType':'video','duration':1,'videoAudioMode':'separate' if separate else 'muxed','downloadVideoUrl':MASTER,'originDownloadVideoUrl':MASTER}
            if raw:payload['mediaActions']={'video':'browser-hls-download','audio':'hide'}
            if separate:payload.update(downloadAudioUrl=BASE+'assets/explicit.ts',originDownloadAudioUrl=BASE+'assets/explicit.ts')
            return await r.fulfill(json={'success':True,'data':payload},headers=cors)
        url=parse_qs(bits.query).get('url',[''])[0] if bits.path=='/api/download' else req.url
        if url.startswith(BASE+'assets/'):
            name=url[len(BASE+'assets/'):]; calls.append(name)
            if name=='audio/default.m3u8' and case=='final-denied':return await r.fulfill(status=403,headers=cors)
            if name=='audio/tracks/silence.ts' and case=='final-partial':
                size=audio.stat().st_size
                return await r.fulfill(status=206,body=audio.read_bytes()[:188],headers={**cors,'content-type':'video/mp2t','content-range':f'bytes 0-187/{size}','access-control-expose-headers':'Content-Range'})
            files={'master.m3u8':master(case),'video/child.m3u8':manifest('v.ts'),'video/v.ts':video.read_bytes(),'audio/default.m3u8':manifest('tracks/silence.ts'),'audio/tracks/silence.ts':audio.read_bytes(),'explicit.ts':audio.read_bytes()}
            if name not in files:rejects.append(name);return await r.abort()
            return await r.fulfill(body=files[name],headers={**cors,'content-type':'application/vnd.apple.mpegurl' if name.endswith('.m3u8') else 'video/mp2t'})
        if req.url.startswith(origin+'/') and (bits.path in ('/zh','/zh.rsc') or bits.path.startswith(('/assets/','/ffmpeg-core/','/icons/','/fonts/'))):return await r.continue_()
        return await r.abort()
    ok=case in ('final-default','final-explicit','final-audio-off')
    try:
        await ctx.route('**/*',route);await page.goto(origin+'/zh',wait_until='domcontentloaded')
        inp=page.locator('#url');await inp.fill(SRC);await page.locator('form').filter(has=inp).locator('button[type=submit]').click()
        start=page.get_by_role('button',name='浏览器下载' if raw else '浏览器备用下载',exact=True)
        await start.wait_for(timeout=30000)
        if case in ('final-audio-off','final-inband-missing-off'):await page.get_by_role('checkbox',name='合并音频',exact=True).uncheck(timeout=8000)
        if ok:
            async with page.expect_download(timeout=90000) as event:await start.press('Enter')
            dest=folder/(case+'.mp4');await (await event.value).save_as(dest)
            info=json.loads(run('ffprobe','-v','error','-show_entries','stream=codec_name,codec_type,sample_rate,duration,nb_frames','-of','json',str(dest)))['streams']
            v=decoded(dest,'0:v:0','rawvideo');assert v==decoded(video,'0:v:0','rawvideo')
            assert info[0]['codec_name']=='h264' and info[0]['nb_frames']=='8' and float(info[0]['duration'])==1
            assert len(info)==(1 if case=='final-audio-off' else 2)
            pcm=None
            if case!='final-audio-off':
                pcm=decoded(dest,'0:a:0','s16le')
                assert pcm==decoded(audio,'0:a:0','s16le') and len(pcm)==98304 and not any(pcm)
                assert info[1]['codec_name']=='aac' and info[1]['sample_rate']=='48000' and abs(float(info[1]['duration'])-1.024)<0.002
            body=dest.read_bytes();proof={'bytes':len(body),'sha256':sha(body),'fullDecode':True,'fullVideoSha256':sha(v),'fullPcmSha256':sha(pcm) if pcm else None,'streams':info}
            dest_target=target('hls-default-audio',case,page.url)
            if dest_target is not None:
                with dest_target.with_suffix('.mp4').open('xb') as fp:fp.write(body)
        else:
            await start.press('Enter')
            needle='原始分片无法确认' if raw else '无法访问媒体或确认访问权限' if case=='final-denied' else '来源未返回完整的媒体文件' if case=='final-partial' else '生成最终视频失败' if case.startswith('final-inband-missing') else '此播放列表无法确定唯一的默认音轨'
            await page.get_by_role('alert').filter(has_text=needle).wait_for(timeout=35000)
            retry=page.get_by_role('button',name='重试' if raw else '浏览器备用下载',exact=True)
            assert await retry.is_enabled();proof={'retryAvailable':True}
        expected=['master.m3u8']+([] if raw else ['video/child.m3u8','video/v.ts'])
        if case in ('final-default','final-partial'):expected+=['audio/default.m3u8','audio/tracks/silence.ts']
        if case=='final-denied':expected+=['audio/default.m3u8']
        if case=='final-explicit':expected+=['explicit.ts']
        assert calls==expected and not rejects and not errors and len(downloads)==int(ok),(calls,expected,rejects,errors,downloads)
        proof.update(mediaRequests=calls,downloads=len(downloads),pageErrors=len(errors))
        await capture(page,'hls-default-audio',case,outcome='PASS' if ok else 'EXPECTED_REJECTION',checks=proof)
        print(case,('saved '+str(proof['bytes'])+'B' if ok else 'zero files'),calls,flush=True)
    except Exception as e:
        await capture_failure(page,'hls-default-audio',case,e);raise
    finally:await ctx.close()

async def main(args):
    origin=args.origin.rstrip('/');assert urlsplit(origin).hostname in ('127.0.0.1','localhost')
    cases=args.cases.split(',');assert cases and len(set(cases))==len(cases) and set(cases)<=set(CASES)
    with tempfile.TemporaryDirectory() as temp:
        async with async_playwright() as p:
            browser=await p.chromium.launch(executable_path=args.chromium)
            try:
                for case in cases:await exercise(browser,origin,case,Path(temp))
            finally:await browser.close()
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--origin',required=True);p.add_argument('--chromium');p.add_argument('--cases',default=','.join(CASES));asyncio.run(main(p.parse_args()))
