"""Actual no-replace local cleanup regressions with self-authored test media.

Linux exercises real FFmpeg static and tracked cleanup. Other operating systems
can run --filesystem-only for actual Pillow image, comparison, audit, and
multiprocess publication. No external media or network; timing/failure hooks
only synchronize real rendering or injection of fixture-owned neighboring files.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"local-engine"))
import media_cleanup as cleanup
import media_cleanup_inpainting as inp
from media_cleanup_comparison import compose_comparison_png,render_cleanup_comparison
from media_cleanup_tracking import cleanup_tracked_visible_overlay,OverlayTrack,TrackKeyframe
from media_cleanup_output import CleanupPublication, manifest_path
from media_cleanup_batch import MediaCleanupBatchCenter, execute_cleanup_batch_request

REGION=cleanup.CleanupRegion(30,20,18,12)
TRACK=OverlayTrack(96,64,(TrackKeyframe(0,REGION,1),TrackKeyframe(1,REGION,1)))
GUARD=b"self-owned late user file: must stay byte-identical"
sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()


def owned_image(path, color=(40,80,130)):
    image=Image.new("RGB",(96,64),color)
    ImageDraw.Draw(image).rectangle((30,20,47,31),fill=(255,220,20))
    image.save(path)


def worker(source,destination,barrier,queue):
    def progress(percent,_message):
        if percent==92:
            barrier.wait(timeout=15)
    try:
        result=inp.inpaint_visible_overlay_image(Path(source),(REGION,),output_path=Path(destination),progress_callback=progress)
        queue.put({"state":"success","sha":result.output_sha256,"source":result.source_sha256})
    except cleanup.MediaCleanupError as exc:
        queue.put({"state":"failed","stage":getattr(exc,"retained_stage_name","")})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence",type=Path,required=True)
    parser.add_argument("--filesystem-only",action="store_true")
    parser.add_argument("--ffmpeg-dir",type=Path)
    args=parser.parse_args()
    evidence=args.evidence.resolve();evidence.mkdir(parents=True,exist_ok=True)
    records=[];skips=[]
    report={"checks":records,"explicitCapabilitySkips":skips,"platform":sys.platform,
            "videoCases":not args.filesystem_only}
    def add(name,**details):
        records.append({"case":name,**details});print(json.dumps(records[-1],ensure_ascii=False),flush=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-cleanup-output-qa-") as temporary:
        # On Windows tempfile may return a DOS short-name alias while
        # product publication canonicalizes its parent. Compare fixture
        # targets using that same lexical parent identity, never the final
        # entry (which is deliberately a link in other cases).
        base=Path(temporary).resolve()
        source=base/"owned.png";owned_image(source)
        other=base/"owned-other.png";owned_image(other,(120,40,80))
        original={source:sha(source),other:sha(other)}
        def isolated(name):
            folder=base/name;folder.mkdir();return folder
        def stages(folder):
            return sorted(folder.glob(".galaxy-cleanup-*"))
        def failure(action,kind=cleanup.MediaCleanupError):
            try:
                action()
            except kind as exc:
                return exc
            raise AssertionError("unverified cleanup did not fail")
        def ensure_guard(path):
            assert path.is_file() and path.read_bytes()==GUARD, path.name
        def clean_png(path,initial=source):
            with Image.open(initial) as before,Image.open(path) as after:
                a,b=before.convert("RGB"),after.convert("RGB")
                assert a.size==b.size==(96,64)
                diff=ImageChops.difference(a,b)
                mask=Image.new("L",a.size,255)
                ImageDraw.Draw(mask).rectangle((30,20,47,31),fill=0)
                outside=Image.new("RGB",a.size);outside.paste(diff,mask=mask)
                assert outside.getbbox() is None and diff.getbbox() is not None
        def manifest(result,method,initial):
            output=result.output_path
            payload=json.loads(result.manifest_path.read_text(encoding="utf-8"))
            assert payload["method"]==method and payload["sourceFile"]==initial.name
            assert payload["outputFile"]==output.name and payload["sourceSha256"]==sha(initial)
            assert payload["outputSha256"]==sha(output)==result.output_sha256
            assert str(base) not in result.manifest_path.read_text(encoding="utf-8")
            return payload
        def retained_pair(folder,expected_suffix,method):
            dirs=stages(folder);assert len(dirs)==1,dirs
            stage=dirs[0];media=stage/("media"+expected_suffix);audit=stage/"audit.json"
            assert media.is_file() and audit.is_file()
            data=json.loads(audit.read_text(encoding="utf-8"))
            assert data["method"]==method and data["outputSha256"]==sha(media)
            return media,data

        try:
            # An existing directory entry or audit, including case aliases,
            # is occupied even before any rendering begins.
            folder=isolated("preexisting")
            target=folder/"owned.inpainted.png"
            target.write_bytes(GUARD)
            failure(lambda:inp.inpaint_visible_overlay_image(source,(REGION,),output_path=target))
            ensure_guard(target);assert not stages(folder)
            upper=folder/"ALIAS.PNG";upper.write_bytes(GUARD)
            failure(lambda:inp.inpaint_visible_overlay_image(source,(REGION,),output_path=folder/"alias.png"))
            ensure_guard(upper);assert not stages(folder)
            side=folder/"side.png";manifest_path(side).write_bytes(GUARD)
            failure(lambda:inp.inpaint_visible_overlay_image(source,(REGION,),output_path=side))
            ensure_guard(manifest_path(side));assert not side.exists() and not stages(folder)
            add("preexisting output, audit and portable case alias preserved")

            # The actual old 92% late-occupant path, plus the audit path and
            # the real inpaint save-failure cleanup branch.
            for name,which in (("late-image","media"),("late-audit","audit"),("write-failure","failure")):
                folder=isolated(name);target=folder/"result.png"
                occupant=manifest_path(target) if which=="audit" else target
                def progress(percent,_message):
                    if percent==92:occupant.write_bytes(GUARD)
                if which=="failure":
                    with patch("media_cleanup_inpainting._save_image",side_effect=OSError("owned fixture disk error")):
                        error=failure(lambda:inp.inpaint_visible_overlay_image(source,(REGION,),output_path=target,progress_callback=progress))
                    assert not stages(folder)
                else:
                    error=failure(lambda:inp.inpaint_visible_overlay_image(source,(REGION,),output_path=target,progress_callback=progress))
                    retained,data=retained_pair(folder,".png","pillow-diffusion-inpaint")
                    clean_png(retained)
                    assert getattr(error,"retained_stage_name","")==retained.parent.name
                    shutil.copyfile(retained,evidence/(name+"-retained.png"))
                ensure_guard(occupant)
                if which=="audit":assert not target.exists()
                else:assert not manifest_path(target).exists()
                add(name,occupantSha=sha(occupant),privateStageRetained=bool(stages(folder)))

            # Real cancellation before publishing, without erasing a late
            # user entry; the empty stage is cleaned.
            folder=isolated("inpaint-cancel");target=folder/"result.png";event=threading.Event()
            def cancel_image(percent,_message):
                if percent==92:
                    target.write_bytes(GUARD);event.set()
            failure(lambda:inp.inpaint_visible_overlay_image(source,(REGION,),output_path=target,
                    progress_callback=cancel_image,cancel_event=event),cleanup.MediaCleanupCancelled)
            ensure_guard(target);assert not manifest_path(target).exists() and not stages(folder)
            add("inpaint cancel retains late user entry and cleans empty stage")

            # Auto-name after conflict uses a new suffix, not the old bytes.
            folder=isolated("retry");local=folder/"owned.png";shutil.copyfile(source,local)
            target=folder/"owned.inpainted.png"
            failure(lambda:inp.inpaint_visible_overlay_image(local,(REGION,),
                    progress_callback=lambda pct,_:target.write_bytes(GUARD) if pct==92 else None))
            result=inp.inpaint_visible_overlay_image(local,(REGION,))
            assert result.output_path.name=="owned.inpainted-2.png";ensure_guard(target)
            clean_png(result.output_path,local);manifest(result,"pillow-diffusion-inpaint",local)
            assert len(stages(folder))==1  # Previous complete losing attempt preserved; new success cleaned.
            shutil.copyfile(result.output_path,evidence/"retry-actual.png")
            shutil.copyfile(result.manifest_path,evidence/"retry-actual.png.cleanup.json")
            add("real conflict retry publishes independent output",sha=sha(result.output_path),retainedAttempts=1)

            # No final-name link traversal, including explicit batch output.
            folder=isolated("dangling");target=folder/"result.png";bystander=folder/"untouched.png"
            try:
                target.symlink_to(bystander.name)
            except OSError:
                skips.append("OS does not permit creating a symbolic link; link creation gate not executed")
            else:
                failure(lambda:inp.inpaint_visible_overlay_image(source,(REGION,),output_path=target))
                assert target.is_symlink() and not bystander.exists()
                center=MediaCleanupBatchCenter()
                try:
                    accepted=center.submit_many(({"inputPath":str(source),"outputPath":str(target),
                                                   "mode":"image-inpaint","regions":[REGION]},))
                    center.start(lambda req,event,cb:execute_cleanup_batch_request(base,req,event,cb))
                    assert center.wait_for_idle(10)
                    row=center.status(accepted[0]["id"]);assert row["state"]=="failed",row
                    assert target.is_symlink() and not bystander.exists()
                finally:
                    center.shutdown()
                add("dangling link final and batch both fail without following target")

            # Move the original destination directory after admission:
            # replacement contains only its pre-existing fixture.
            folder=isolated("directory-swap");target=folder/"result.png";old=base/"directory-original"
            def swap(percent,_message):
                if percent==92:
                    folder.rename(old);folder.mkdir();(folder/"guard.txt").write_bytes(GUARD)
            failure(lambda:inp.inpaint_visible_overlay_image(source,(REGION,),output_path=target,progress_callback=swap))
            assert sorted(p.name for p in folder.iterdir())==["guard.txt"];ensure_guard(folder/"guard.txt")
            add("replacement directory untouched",originalStageCount=len(stages(old)))

            # Replace the private stage with another directory: never delete
            # the replacement's own entries nor publish its contents.
            folder=isolated("stage-swap");target=folder/"result.png";saved=base/"stage-original"
            def stage_swap(percent,_message):
                if percent==92:
                    stage=stages(folder)[0];stage.rename(saved);stage.mkdir();(stage/"media.png").write_bytes(GUARD)
            failure(lambda:inp.inpaint_visible_overlay_image(source,(REGION,),output_path=target,progress_callback=stage_swap))
            assert not target.exists() and not manifest_path(target).exists()
            ensure_guard(stages(folder)[0]/"media.png")
            add("replacement private stage never used or removed")

            # A late audit occupant after atomic media commit cannot be
            # rolled back by unlinking an arbitrary final name. Preserve
            # real media and the uncommitted audit; report failure.
            folder=isolated("audit-commit-window");target=folder/"result.png"
            original_publish=CleanupPublication._publish
            audit_injected=[]
            def audit_occupy(publication,src,dst,stamp,**kw):
                original_publish(publication,src,dst,stamp,**kw)
                if dst==target.parent.resolve()/target.name:
                    audit_injected.append(dst.name)
                    manifest_path(target).write_bytes(GUARD)
            with patch.object(CleanupPublication,"_publish",audit_occupy):
                error=failure(lambda:inp.inpaint_visible_overlay_image(source,(REGION,),output_path=target))
            assert audit_injected==[target.name], "late audit fixture must actually fire"
            clean_png(target);ensure_guard(manifest_path(target))
            remaining=stages(folder)[0]/"audit.json"
            audit=json.loads(remaining.read_text(encoding="utf-8"))
            assert audit["outputSha256"]==sha(target) and "已提交" in str(error)
            shutil.copyfile(target,evidence/"partial-commit-real-media.png")
            shutil.copyfile(remaining,evidence/"partial-commit-retained-audit.json")
            add("late audit after media commit: real media retained, audit conflict not success",sha=sha(target))

            # A genuine commit completed before cancellation arrived.
            # Actual batch state must keep the result rather than fake a
            # CANCELLED row for a file already safely published.
            folder=isolated("batch-commit");target=folder/"result.png"
            cancel_injected=[]
            def cancel_after_commit(publication,src,dst,stamp,**kw):
                original_publish(publication,src,dst,stamp,**kw)
                if dst==target.parent.resolve()/target.name:
                    cancel_injected.append(dst.name)
                    publication.cancel_event.set()
            center=MediaCleanupBatchCenter()
            try:
                accepted=center.submit_many(({"inputPath":str(source),"outputPath":str(target),
                                               "mode":"image-inpaint","regions":[REGION]},))
                with patch.object(CleanupPublication,"_publish",cancel_after_commit):
                    center.start(lambda req,event,cb:execute_cleanup_batch_request(base,req,event,cb))
                    assert center.wait_for_idle(10)
                row=center.status(accepted[0]["id"]);assert row["state"]=="succeeded",row
                assert cancel_injected==[target.name], "post-commit cancellation fixture must actually fire"
                payload=json.loads(manifest_path(target).read_text(encoding="utf-8"))
                assert row["progress"]==100 and payload["outputSha256"]==sha(target) and not stages(folder)
            finally:
                center.shutdown()
            add("batch real committed media+audit despite late cancel",sha=sha(target))

            # Actual comparison draw, injected late user entry between
            # validation and Pillow save. No fake output renderer.
            folder=isolated("comparison");target=folder/"comparison.png"
            original_draw=ImageDraw.Draw
            def comparison_late(im,*a,**kw):
                if not target.exists():target.write_bytes(GUARD)
                return original_draw(im,*a,**kw)
            with patch("media_cleanup_comparison.ImageDraw.Draw",side_effect=comparison_late):
                failure(lambda:compose_comparison_png(source,other,target))
            ensure_guard(target)
            retained=stages(folder)[0]/"media.png"
            with Image.open(retained) as combined:
                assert combined.size==(204,92);combined.load()
            retry=folder/"retry.png";compose_comparison_png(source,other,retry)
            with Image.open(retry) as combined:assert combined.size==(204,92)
            shutil.copyfile(retry,evidence/"comparison-actual.png")
            add("actual comparison conflict and retry",sha=sha(retry))

            # Two independent actual processing processes prepare the same
            # explicit destination at 92%. Precisely one may publish.
            folder=isolated("two-process");target=folder/"result.png"
            ctx=mp.get_context("spawn");barrier=ctx.Barrier(2);queue=ctx.Queue()
            workers=[ctx.Process(target=worker,args=(str(p),str(target),barrier,queue)) for p in (source,other)]
            for process in workers:process.start()
            for process in workers:
                process.join(30)
                if process.is_alive():process.terminate();process.join();raise AssertionError("worker did not finish")
                assert process.exitcode==0
            outcomes=[queue.get(timeout=5),queue.get(timeout=5)]
            assert sorted(row["state"] for row in outcomes)==["failed","success"]
            winner=next(row for row in outcomes if row["state"]=="success")
            audit=json.loads(manifest_path(target).read_text(encoding="utf-8"))
            assert winner["sha"]==sha(target)==audit["outputSha256"] and winner["source"]==audit["sourceSha256"]
            assert len(stages(folder))==1
            shutil.copyfile(target,evidence/"multiprocess-winner.png")
            shutil.copyfile(manifest_path(target),evidence/"multiprocess-winner.png.cleanup.json")
            add("two independent real writers exactly one wins",outcomes=outcomes,finalSHA=sha(target))

            if not args.filesystem_only:
                ffmpeg=(args.ffmpeg_dir/("ffmpeg.exe" if os.name=="nt" else "ffmpeg")) if args.ffmpeg_dir else Path(shutil.which("ffmpeg") or "")
                ffmpeg=ffmpeg.resolve();ffprobe=ffmpeg.with_name("ffprobe.exe" if os.name=="nt" else "ffprobe")
                assert ffmpeg.is_file() and ffprobe.is_file(),"real FFmpeg/FFprobe required"
                video=base/"owned-silent.mp4"
                subprocess.run([str(ffmpeg),"-hide_banner","-loglevel","error","-f","lavfi","-i",
                                "color=c=blue:s=96x64:r=10:d=1.5","-vf","drawbox=x=30:y=20:w=18:h=12:color=yellow:t=fill",
                                "-an","-c:v","libx264","-pix_fmt","yuv420p",str(video)],check=True,timeout=30)
                original[video]=sha(video)
                def decode(path):
                    data=json.loads(subprocess.check_output([str(ffprobe),"-v","error","-show_entries","stream=codec_type,width,height:format=duration","-of","json",str(path)],text=True,timeout=10))
                    assert data["streams"]==[{"codec_type":"video","width":96,"height":64}]
                    assert abs(float(data["format"]["duration"])-1.5)<0.2
                    subprocess.run([str(ffmpeg),"-v","error","-i",str(path),"-f","null","-"],check=True,timeout=20)
                backends=(
                    ("static","ffmpeg-delogo",lambda target,cb=None,event=None:cleanup.cleanup_visible_overlay(
                        ffmpeg.parent,video,(REGION,),output_path=target,progress_callback=cb,cancel_event=event)),
                    ("tracked","ffmpeg-delogo-temporal-track",lambda target,cb=None,event=None:cleanup_tracked_visible_overlay(
                        ffmpeg.parent,video,TRACK,output_path=target,progress_callback=cb,cancel_event=event)),
                )
                for name,method,run in backends:
                    for kind in ("output","audit","cancel"):
                        folder=isolated(name+"-"+kind);target=folder/"result.mp4"
                        occupant=manifest_path(target) if kind=="audit" else target
                        event=threading.Event()
                        def occupy(percent,_message):
                            if percent==0:
                                occupant.write_bytes(GUARD)
                                if kind=="cancel":event.set()
                        failure(lambda:run(target,occupy,event),cleanup.MediaCleanupCancelled if kind=="cancel" else cleanup.MediaCleanupError)
                        ensure_guard(occupant)
                        if kind=="cancel":assert not stages(folder) and not manifest_path(target).exists()
                        else:
                            retained,data=retained_pair(folder,".mp4",method);decode(retained)
                            shutil.copyfile(retained,evidence/(name+"-"+kind+"-retained.mp4"))
                        if kind=="audit":assert not target.exists()
                        else:assert not manifest_path(target).exists()
                        add(name+" actual FFmpeg "+kind+" late occupant preserved",sha=sha(occupant))
                    folder=isolated(name+"-success");target=folder/"result.mp4"
                    result=run(target);manifest(result,method,video);decode(target)
                    assert not stages(folder)
                    shutil.copyfile(target,evidence/(name+"-actual.mp4"))
                    shutil.copyfile(result.manifest_path,evidence/(name+"-actual.mp4.cleanup.json"))
                    add(name+" real successful silent video complete and decoded",sha=sha(target))

                # Directly exercise the actual FFmpeg -n exit-zero pitfall
                # after the final private-stage preflight, not just by
                # returning a fake exit status or output file.
                folder=isolated("stage-occupied");target=folder/"result.mp4"
                real_popen=subprocess.Popen
                def stage_occupant(command,*a,**kw):
                    if "-progress" in command:
                        staged=Path(command[-1]);staged.write_bytes(GUARD)
                    return real_popen(command,*a,**kw)
                with patch("media_cleanup.subprocess.Popen",side_effect=stage_occupant):
                    failure(lambda:backends[0][2](target))
                ensure_guard(stages(folder)[0]/"media.mp4")
                assert not target.exists() and not manifest_path(target).exists()
                add("live FFmpeg private-stage -n collision cannot falsely complete")

                # Mid-process cancellation after actual progress. Throttle
                # input in the fixture only so the real FFmpeg writer is
                # definitely running when the user cancels.
                for kind in ("cancel","exception"):
                    folder=isolated("mid-"+kind);target=folder/"result.mp4";event=threading.Event();started=[]
                    def timed_popen(command,*a,**kw):
                        if "-progress" in command:
                            command=list(command);command.insert(command.index("-i"),"-re")
                            process=real_popen(command,*a,**kw);started.append(process);return process
                        return real_popen(command,*a,**kw)
                    observed=[]
                    def progress(percent,_message):
                        if 0<percent<99 and not observed:
                            assert started and started[0].poll() is None
                            observed.append(percent);target.write_bytes(GUARD)
                            if kind=="cancel":event.set()
                            else:raise OSError("owned fixture exception during real FFmpeg")
                    with patch("media_cleanup.subprocess.Popen",side_effect=timed_popen):
                        failure(lambda:backends[0][2](target,progress,event),
                                cleanup.MediaCleanupCancelled if kind=="cancel" else cleanup.MediaCleanupError)
                    assert observed and started[0].poll() is not None,observed
                    ensure_guard(target);assert not manifest_path(target).exists()
                    assert stages(folder), "nonempty incomplete stage must be retained, not recursively deleted"
                    add("real FFmpeg mid-"+kind+" stopped and late user occupation preserved",progress=observed[0])

                folder=isolated("comparison-render");target=folder/"comparison.png"
                cleaned=evidence/"retry-actual.png"
                original_draw=ImageDraw.Draw
                def comparison_render_late(im,*a,**kw):
                    if not target.exists():target.write_bytes(GUARD)
                    return original_draw(im,*a,**kw)
                with patch("media_cleanup_comparison.ImageDraw.Draw",side_effect=comparison_render_late):
                    failure(lambda:render_cleanup_comparison(ffmpeg.parent,source,cleaned,output_path=target))
                ensure_guard(target)
                result=render_cleanup_comparison(ffmpeg.parent,source,cleaned,output_path=folder/"retry.png")
                with Image.open(result.comparison_path) as composed:assert composed.size==(204,92)
                add("real FFmpeg comparison render conflict and retry",sha=sha(result.comparison_path))
            else:
                skips.append("explicit --filesystem-only: no FFmpeg video/preview cases claimed")
            assert all(sha(path)==digest for path,digest in original.items())
            add("all original fixture inputs retain exact SHA256",sha={path.name:digest for path,digest in original.items()})
        finally:
            (evidence/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"Passed {len(records)} actual cleanup safety scenarios")


if __name__=="__main__":
    main()
