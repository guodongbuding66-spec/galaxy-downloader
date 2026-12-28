"""R127 independent late-cancel test: production native worker, real disk and history.

The actual EngineWindow's worker/status/cancel/finish/open_folder methods and
production history + library wrappers execute on a headless callback holder.
The controlled extractor emits its normal post-move callback for self-authored
silent WAV; the real publisher persists it. No real GUI, extractor subprocess,
media download, external network, player or OS file-manager launch.
"""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from types import MethodType,SimpleNamespace
from unittest.mock import patch
import wave

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--expect-commit")
    p.add_argument("--expect-tree")
    a=p.parse_args()
    source=a.source.resolve()
    def git(*args):
        return subprocess.check_output(["git","-C",str(source),*args],text=True).strip()
    commit,tree=git("rev-parse","HEAD"),git("rev-parse","HEAD^{tree}")
    assert not a.expect_commit or commit==a.expect_commit
    assert not a.expect_tree or tree==a.expect_tree
    assert not git("status","--porcelain")
    assert not a.out.exists()
    sys.path[:0]=[str(source/"local-engine"),str(source/"scripts")]
    from native_test_runtime import isolated_runtime
    stream=io.BytesIO()
    with wave.open(stream,"wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(bytes(16000))
    fixture=stream.getvalue()
    digest=hashlib.sha256(fixture).hexdigest()
    second_stream=io.BytesIO()
    with wave.open(second_stream,"wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(bytes(8000))
    second_fixture=second_stream.getvalue()
    second_digest=hashlib.sha256(second_fixture).hexdigest()
    sha=lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    report={"sourceCommit":commit,"sourceTree":tree,"scope":__doc__,"checks":{},
            "cases":{},"forbiddenCalls":[],"fixture": {"bytes":len(fixture),"sha256":digest,"silentFrames":8000}}
    def check(key,actual,expected):
        report["checks"][key]={"actual":actual,"expected":expected,"pass":actual==expected}
    def forbidden(*_args,**_kwargs):
        report["forbiddenCalls"].append("Unexpected GUI/network/subprocess")
        raise AssertionError("No GUI, network or actual subprocess allowed")
    def identity(path):
        if not path.is_file():return None
        st=path.stat()
        return {"sha256":sha(path),"size":st.st_size,"inode":st.st_ino,"device":st.st_dev,"mtimeNs":st.st_mtime_ns}
    class Var:
        def __init__(self,value=None):self.value=value
        def get(self):return self.value
        def set(self,value):self.value=value
    with tempfile.TemporaryDirectory(prefix="r127-engine-cancel-") as d:
        root=Path(d)
        # Guard any runtime appearance/settings access before engine imports.
        os.environ.update(isolated_runtime(root/"initial-runtime"))
        for key in ("HOME","XDG_CACHE_HOME","XDG_CONFIG_HOME","XDG_DATA_HOME","XDG_STATE_HOME"):
            where=root/key.lower();where.mkdir();os.environ[key]=str(where)
        with (patch.object(tk.Tk,"__init__",forbidden),
              patch.object(tk.Toplevel,"__init__",forbidden),
              patch.object(socket,"create_connection",forbidden),
              patch.object(socket,"getaddrinfo",forbidden),
              patch.object(socket.socket,"connect",forbidden),
              patch.object(socket.socket,"connect_ex",forbidden)):
            import engine
            import native_media_output
            from native_media_output import current_session,ReceiptStore,MediaOutputSession
            from job_history import install_history_policy,load_history
            from media_library import install_media_library,list_media_items
            from desktop_extras import _current_file
            from runtime_storage import state_dir
            # These are real terminal history/index wrapper functions in the
            # application's install chain, with no queue or Tk construction.
            install_history_policy(engine)
            install_media_library(engine)
            assert engine.EngineWindow._galaxy_history_installed
            assert engine.EngineWindow._galaxy_media_library_installed
            real_publish=MediaOutputSession.publish_receipts
            real_publish_one=MediaOutputSession._publish_one
            baseline_ids=[]
            for scenario in ("normal","cancel-before-publish","cancel-after-last-publish",
                             "cancel-between-publications","cancel-after-last-with-residue",
                             "cancel-after-last-path-replaced","cancel-after-stage-replaced",
                             "cancel-after-nested-parent-replaced","cancel-after-nested-intact",
                             "cancel-after-file-symlink","cancel-after-download-root-replaced",
                             "cancel-after-root-and-stage-replaced","cancel-after-stage-replaced-final-moved"):
                nested_profile = scenario in {
                    "cancel-after-nested-parent-replaced","cancel-after-nested-intact",
                    "cancel-after-file-symlink","cancel-after-download-root-replaced",
                    "cancel-after-root-and-stage-replaced","cancel-after-stage-replaced-final-moved"}
                if nested_profile and not getattr(engine,"_galaxy_download_profile_policy_installed",False):
                    # Run this new scenario last so the 96 established gates
                    # remain on their exact prior wrapper chain. Install the
                    # actual profile policy for this one production journey.
                    from download_profile_policy import install_download_profile_policy
                    install_download_profile_policy(engine)
                case_dir=root/scenario;case_dir.mkdir()
                program=case_dir/"program";program.mkdir()
                downloads=case_dir/"downloads";downloads.mkdir()
                guard=downloads/"unrelated-user.txt";guard.write_bytes(b"Original self-authored guard; do not alter.")
                guard_before=identity(guard)
                profile_directory=Path("Owned profile")/"Collected audio" if nested_profile else Path()
                target=downloads/profile_directory/"Owned final [owned].wav"
                metadata={}
                status_updates=[]
                cancel_trigger=[]
                private_paths=[]
                opened=[]
                folder_messages=[]
                moved_target=downloads/"user-preserved-original.wav"
                second_target=downloads/"Owned second [other].wav"
                replaced_before=None
                residue=None
                holder=SimpleNamespace(job=engine.Job(source_url="https://owned-r127.example.invalid/file?id=owned",
                    video_quality="audio",include_audio=False,browser="none",
                    collection_mode="all" if scenario=="cancel-between-publications" else "single",
                    **({"download_profile_id":"owned-r127-folder",
                        "download_profile_name":"Owned QA profile",
                        "profile_directory":profile_directory.as_posix()} if nested_profile else {})),
                    cancel_event=threading.Event(),running=True,
                    _state_lock=threading.RLock(),_bridge_snapshot={},_output_receipts=[],
                    cancel_button=SimpleNamespace(state=lambda *_:None))
                for name in ("status_var","detail_var","percent_var","speed_var","eta_var","size_var"):
                    setattr(holder,name,Var())
                holder.ui=lambda fn,*args:fn(*args)
                # Bind the actual production methods. No substitution for
                # terminal status, cancellation, validation or folder routing.
                for name in ("_update_bridge","bridge_status","set_status","_reset_job_ui","progress_hook",
                             "postprocessor_hook","_record_output","build_options","_finish_job","cancel",
                             "open_folder","_run_job"):
                    setattr(holder,name,MethodType(getattr(engine.EngineWindow,name),holder))
                holder._positive_index=engine.EngineWindow._positive_index
                actual_set_status=holder.set_status
                def traced_status(title,detail=None):
                    status_updates.append({"title":title,"detail":detail})
                    return actual_set_status(title,detail)
                holder.set_status=traced_status
                holder._reset_job_ui()
                source_url=holder.job.source_url
                class FixtureExtractor:
                    def __init__(self,options):self.options=options
                    def __enter__(self):return self
                    def __exit__(self,*_args):return False
                    def extract_info(self,url,download):
                        assert download is True and url==source_url
                        session=current_session()
                        assert session is not None and session.current is not None
                        attempt=session.current
                        if nested_profile:
                            assert isinstance(self.options["outtmpl"], dict)
                            assert attempt.relative_template.parent == profile_directory
                            planned=Path(self.options["outtmpl"]["default"])
                            expected_parent=attempt.directory/"items"/"%(extractor_key)s"/"%(id)s"/"%(playlist_index|single)s"/profile_directory
                            assert planned.parent == expected_parent
                            metadata["actualProfileTemplate"]=str(attempt.relative_template)
                            metadata["actualPrivateTemplate"]=str(planned)
                        nonlocal residue
                        multi=scenario=="cancel-between-publications"
                        items=[("owned","1" if multi else "single",target,fixture)]
                        if multi:items.append(("other","2",second_target,second_fixture))
                        for ident,index,dest,data in items:
                            loc=attempt.directory/"items"/"Generic"/ident/index/dest.relative_to(downloads)
                            loc.parent.mkdir(parents=True,exist_ok=True)
                            assert not loc.exists() and not dest.exists()
                            loc.write_bytes(data)
                            private_paths.append(loc)
                            for hook in self.options["progress_hooks"]:
                                hook({"status":"finished","filename":str(loc)})
                            info={"id":ident,"extractor_key":"Generic","filepath":str(loc)}
                            if multi:info.update(playlist_index=int(index),playlist_count=2)
                            for hook in self.options["postprocessor_hooks"]:
                                hook({"status":"finished","postprocessor":"MoveFiles","info_dict":info})
                        if scenario=="cancel-before-publish":
                            holder.cancel()
                            cancel_trigger.append({"at":"after-controlled-post-move-before-publication",
                                                   "privateExists":loc.is_file(),"finalExists":target.exists()})
                        if scenario=="cancel-after-last-with-residue":
                            residue=attempt.directory/"unplaced"/"owned-residue.part"
                            residue.parent.mkdir(parents=True,exist_ok=True)
                            residue.write_bytes(b"Self-authored uncertain retained partial.")
                        return {"playlist_count":2} if multi else info
                def one_boundary(session,src,*,primary):
                    result=real_publish_one(session,src,primary=primary)
                    if scenario=="cancel-between-publications" and primary and result[0]==target:
                        assert target.is_file() and sha(target)==digest and not second_target.exists()
                        cancel_trigger.append({"at":"between-real-atomic-publications","finalIdentity":identity(target),
                                               "secondStillPrivate":private_paths[1].is_file()})
                        holder.cancel()
                    return result
                def publish_boundary(session,receipts):
                    nonlocal replaced_before
                    result=real_publish(session,receipts)
                    if nested_profile or scenario in {"cancel-after-last-publish","cancel-after-last-with-residue","cancel-after-last-path-replaced","cancel-after-stage-replaced"}:
                        assert target.is_file() and sha(target)==digest and len(result)==1
                        assert result[0]["filepath"]==target and not private_paths[0].exists()
                        session.verify_published(target)
                        recorded=ReceiptStore(state_dir(engine)).load()
                        cancel_trigger.append({"at":"after-real-atomic-publication-before-engine-final-status",
                            "published":True,"sha256":sha(target),"finalIdentity":identity(target),
                            "privateExists":private_paths[0].exists(),
                            "receiptNames":[str(r.target_relative) for r in recorded],
                            "bridgeBefore":dict(holder._bridge_snapshot),"lastPathBefore":str(holder.last_path or "")})
                        holder.cancel()  # exact native cancellation method, not fake state
                        if scenario=="cancel-after-last-path-replaced":
                            replaced_before=identity(target)
                            target.rename(moved_target)
                            target.write_bytes(second_fixture)
                    return result
                with (patch.object(engine,"app_dir",return_value=program),
                      patch.object(engine,"default_download_dir",return_value=downloads),
                      patch.object(engine,"ffmpeg_dir",return_value=None),
                      patch.object(engine,"external_ytdlp_path",return_value=None),
                      patch.object(engine,"YoutubeDL",FixtureExtractor),
                      patch.object(native_media_output,"getproxies",return_value={}),
                      patch.object(MediaOutputSession,"publish_receipts",publish_boundary),
                      patch.object(MediaOutputSession,"_publish_one",one_boundary),
                      patch.object(subprocess,"Popen",forbidden)):
                    # The only controlled external boundary is the extractor
                    # callback. Final publication and all receipts are real.
                    holder._run_job()
                    snap=holder.bridge_status()
                    history=load_history(engine)
                    indexed=list_media_items(engine,limit=500)
                    state=state_dir(engine)
                    assert state.resolve().is_relative_to(case_dir.resolve())
                    records=ReceiptStore(state).load()
                    records_public={r.target_relative.name:r.sha for r in records}
                    receipt_current_path=_current_file(holder)
                replacement_stage_guard=None
                moved_stage=None
                if scenario=="cancel-after-stage-replaced":
                    recovery_path=holder._media_recovery_dir
                    assert recovery_path and recovery_path.is_dir()
                    moved_stage=case_dir/"user-moved-original-stage"
                    recovery_path.rename(moved_stage)
                    recovery_path.mkdir()
                    replacement_stage_guard=recovery_path/"user-unrelated-guard.txt"
                    replacement_stage_guard.write_bytes(b"User replacement stage guard remains untouched.")
                moved_nested=None
                moved_root=None
                moved_final=None
                moved_stage_nested=None
                replacement_stage_nested_guard=None
                external_dir=None
                replacement_file=None
                external_guard=None
                replacement_before=None
                external_guard_before=None
                resolved_opened=[]
                original_location=target
                if nested_profile:
                    # All added cases start with real cancelled-terminal
                    # publication and a legitimate immutable profile receipt.
                    # Replacements are entirely within our own temporary case.
                    assert snap["state"]=="cancelled" and snap["verifiedOutputCount"]==1
                    assert holder.last_path==target and target.is_file()
                    assert {r.target_relative.as_posix():r.sha for r in records}=={target.relative_to(downloads).as_posix():digest}
                    recovery_path=holder._media_recovery_dir
                    assert recovery_path and recovery_path.is_dir()
                    assert all(not entry.is_file() for entry in recovery_path.rglob("*"))
                    metadata.update(nestedFinalOriginal=identity(target),
                                    nestedParentIdentity=[target.parent.stat().st_dev,target.parent.stat().st_ino],
                                    nestedOwnerBefore=str(holder.last_path),
                                    nestedOriginalReceipt={r.target_relative.as_posix():r.sha for r in records},
                                    expectedSafeFolders=[str(downloads),str(recovery_path)],
                                    recoveryIdentityBefore=[recovery_path.stat().st_dev,recovery_path.stat().st_ino])
                    if scenario!="cancel-after-nested-intact":
                        external_dir=case_dir/"owned-unrelated-fixture-folder"
                        external_dir.mkdir()
                        root_replaced=scenario in {"cancel-after-download-root-replaced","cancel-after-root-and-stage-replaced"}
                        replacement_file=(external_dir/profile_directory if root_replaced else external_dir)/target.name
                        replacement_file.parent.mkdir(parents=True,exist_ok=True)
                        replacement_file.write_bytes(second_fixture)
                        external_guard=external_dir/"unrelated-user-guard.txt"
                        external_guard.write_bytes(b"Self-authored unrelated directory guard.")
                        replacement_before=identity(replacement_file)
                        external_guard_before=identity(external_guard)
                        alias=None
                        if root_replaced:
                            moved_root=case_dir/"owned-moved-original-download-root"
                            downloads.rename(moved_root)
                            original_location=moved_root/target.relative_to(downloads)
                            downloads.symlink_to(external_dir,target_is_directory=True)
                            alias=downloads
                        elif scenario=="cancel-after-nested-parent-replaced":
                            moved_nested=case_dir/"owned-moved-original-profile-folder"
                            target.parent.rename(moved_nested)
                            original_location=moved_nested/target.name
                            target.parent.symlink_to(external_dir,target_is_directory=True)
                            alias=target.parent
                        else:
                            moved_final=case_dir/"owned-moved-original-final.wav"
                            target.rename(moved_final)
                            original_location=moved_final
                            target.symlink_to(replacement_file)
                            alias=target
                        assert alias.is_symlink() and target.resolve(strict=True)==replacement_file
                        assert identity(original_location)==metadata["nestedFinalOriginal"]
                        metadata.update(nestedSymlink=str(alias),nestedSymlinkTarget=str(alias.resolve(strict=True)),
                                        replacementDiskIdentity=identity(replacement_file),
                                        movedOriginalDirectory=str(original_location.parent),
                                        originalLocationAfterReplacement=str(original_location))
                        if scenario in {"cancel-after-root-and-stage-replaced","cancel-after-stage-replaced-final-moved"}:
                            moved_stage_nested=case_dir/"owned-moved-original-stage"
                            recovery_path.rename(moved_stage_nested)
                            replacement_stage_dir=case_dir/"owned-unrelated-stage-folder"
                            replacement_stage_dir.mkdir()
                            replacement_stage_nested_guard=replacement_stage_dir/"unrelated-stage-guard.txt"
                            replacement_stage_nested_guard.write_bytes(b"Self-authored replacement stage guard.")
                            recovery_path.symlink_to(replacement_stage_dir,target_is_directory=True)
                            assert recovery_path.is_symlink()
                            metadata.update(replacedRecoveryAlias=str(recovery_path),
                                            replacedRecoveryTarget=str(recovery_path.resolve(strict=True)),
                                            movedOriginalRecovery=str(moved_stage_nested),
                                            replacementStageGuardBefore=identity(replacement_stage_nested_guard))
                def capture_open(argv,*_args,**_kwargs):
                    opened.append(list(argv))
                    if nested_profile:
                        # Resolve the captured folder argument only in our own
                        # synthetic case directory, proving where OS navigation
                        # would lead without launching the file manager.
                        resolved=Path(argv[1]).resolve(strict=True)
                        assert resolved.is_relative_to(case_dir)
                        resolved_opened.append(str(resolved))
                    return None
                def capture_folder_warning(title,detail,**_kwargs):
                    folder_messages.append({"kind":"warning","title":title,"detail":detail})
                def capture_folder_error(title,detail,**_kwargs):
                    folder_messages.append({"kind":"error","title":title,"detail":detail})
                with (patch.object(engine,"default_download_dir",return_value=downloads),
                      patch.object(engine.subprocess,"Popen",side_effect=capture_open),
                      patch.object(engine.messagebox,"showwarning",side_effect=capture_folder_warning),
                      patch.object(engine.messagebox,"showerror",side_effect=capture_folder_error)):
                    # Linux managed environment only. Actual OS file manager
                    # and modal presentation boundaries remain intercepted.
                    assert sys.platform.startswith("linux")
                    holder.open_folder()
                recovery=holder._media_recovery_dir
                remaining=[str(f.relative_to(recovery)) for f in recovery.rglob("*") if f.is_file() and not f.is_symlink()] if recovery and recovery.is_dir() else []
                meta={"state":snap.get("state"),"detail":snap.get("detail"),"progress":snap.get("progress"),
                      "verifiedOutputCount":snap.get("verifiedOutputCount"),"verifiedItemCount":snap.get("verifiedItemCount"),
                      "outputOutcome":snap.get("outputOutcome"),"lastPath":str(holder.last_path or ""),
                      "directOpenableCurrentFile":str(receipt_current_path or ""),
                      "terminalHistory":[{"state":i.get("state"),"fileName":i.get("fileName"),"filePath":i.get("filePath")} for i in history],
                      "libraryListedNames":[i.get("fileName") for i in indexed],"receiptNames":records_public,
                      "actualFinal":identity(target),"statusUpdates":status_updates,"cancelTrigger":cancel_trigger,
                      "recoveryDirectory":str(recovery or ""),"actualRecoveryFiles":remaining,
                      "openFolderArgs":opened,
                      "guardPreserved":identity((moved_root/guard.name) if moved_root else guard)==guard_before,
                      "running":holder.running,"folderMessages":folder_messages}
                if nested_profile:
                    meta.update(metadata)
                    meta["resolvedOpenFolderArgs"]=resolved_opened
                    meta["directOpenableAfterReplacement"]=str(_current_file(holder) or "")
                report["cases"][scenario]=meta
                check(scenario+"_unrelated_guard_preserved",meta["guardPreserved"],True)
                check(scenario+"_worker_stopped",not holder.running,True)
                check(scenario+"_one_history_record",len(history),1)
                if scenario=="normal":
                    check(scenario+"_actual_final_MediaSHA",meta["actualFinal"]["sha256"],digest)
                    check(scenario+"_completed_verified", (meta["state"],meta["progress"],meta["verifiedOutputCount"]),("completed",100.0,1))
                    check(scenario+"_lastpath_and_openable",(meta["lastPath"],meta["directOpenableCurrentFile"]),(str(target),str(target)))
                    check(scenario+"_folder_downloads",opened,[["xdg-open",str(downloads)]])
                    check(scenario+"_library_real_index",meta["libraryListedNames"],[target.name])
                    check(scenario+"_receipt",records_public,{target.name:digest})
                else:
                    check(scenario+"_cancelled_not_false_success",meta["state"]=="cancelled" and meta["progress"]<100 and not any(x["title"]=="Completed" for x in status_updates),True)
                    check(scenario+"_history_cancelled",history[0]["state"],"cancelled")
                    if scenario=="cancel-before-publish":
                        check(scenario+"_nothing_final_or_receipted",not target.exists() and records_public=={},True)
                        check(scenario+"_private_fixture_retained",private_paths[0].is_file() and sha(private_paths[0])==digest,True)
                        check(scenario+"_folder_real_recovery",bool(remaining) and opened==[["xdg-open",str(recovery)]],True)
                        check(scenario+"_verified_count_zero",meta["verifiedOutputCount"],0)
                    elif scenario=="cancel-after-last-publish":
                        check(scenario+"_cancel_after_real_final_confirmed_boundary",len(cancel_trigger)==1 and cancel_trigger[0]["published"] and not cancel_trigger[0]["privateExists"],True)
                        check(scenario+"_actual_final_kept_byte_inode_mtime",meta["actualFinal"],cancel_trigger[0]["finalIdentity"])
                        check(scenario+"_verified_receipt_kept",records_public,{target.name:digest})
                        # Important UX contract: a completed atomic file must
                        # not be hidden by a cancellation that won the terminal
                        # race. Do not infer a successful JOB; disclose the
                        # verified output truth and point to its actual folder.
                        check(scenario+"_honest_count_even_when_cancelled",meta["verifiedOutputCount"],1)
                        check(scenario+"_actual_final_path_disclosed",meta["lastPath"],str(target))
                        check(scenario+"_folder_points_to_actual_final_not_empty_stage",opened,[["xdg-open",str(downloads)]])
                        # We report history/index visibility separately since
                        # the deliberate policy may not index canceled jobs.
                    elif scenario=="cancel-between-publications":
                        check(scenario+"_actual_first_only",(target.is_file(),second_target.exists()),(True,False))
                        check(scenario+"_first_real_content_unchanged",meta["actualFinal"],cancel_trigger[0]["finalIdentity"])
                        check(scenario+"_second_real_bytes_retained",private_paths[1].is_file() and sha(private_paths[1])==second_digest,True)
                        check(scenario+"_only_first_receipt_retained",records_public,{target.name:digest})
                        check(scenario+"_honest_count_item_expected",(meta["verifiedOutputCount"],meta["verifiedItemCount"],snap.get("expectedItemCount")),(1,1,2))
                        check(scenario+"_actual_final_path_disclosed",meta["lastPath"],str(target))
                        check(scenario+"_folder_precedes_actual_nonempty_recovery",bool(remaining) and opened==[["xdg-open",str(recovery)]],True)
                    elif scenario=="cancel-after-last-with-residue":
                        check(scenario+"_actual_final_kept_byte_inode_mtime",meta["actualFinal"],cancel_trigger[0]["finalIdentity"])
                        check(scenario+"_honest_count",meta["verifiedOutputCount"],1)
                        check(scenario+"_actual_final_path_disclosed",meta["lastPath"],str(target))
                        check(scenario+"_original_residue_preserved",residue.is_file() and residue.read_bytes()==b"Self-authored uncertain retained partial.",True)
                        check(scenario+"_folder_prefers_real_residue_to_final",bool(remaining) and opened==[["xdg-open",str(recovery)]],True)
                    elif scenario=="cancel-after-stage-replaced":
                        check(scenario+"_real_final_bytes_identity_preserved",meta["actualFinal"],cancel_trigger[0]["finalIdentity"])
                        check(scenario+"_verified_final_count_path",(meta["verifiedOutputCount"],meta["lastPath"]),(1,str(target)))
                        check(scenario+"_replaced_stage_guard_untouched",replacement_stage_guard.read_bytes()==b"User replacement stage guard remains untouched.",True)
                        check(scenario+"_original_stage_not_deleted",moved_stage.is_dir(),True)
                        check(scenario+"_folder_never_opens_replacement_stage",opened,[["xdg-open",str(downloads)]])
                    elif nested_profile:
                        check(scenario+"_real_profile_template_and_nested_receipt",(
                            Path(meta["actualProfileTemplate"]).parent.as_posix(),meta["nestedOriginalReceipt"]),
                            (profile_directory.as_posix(),{target.relative_to(downloads).as_posix():digest}))
                        check(scenario+"_prior_verified_count_and_path",(meta["verifiedOutputCount"],meta["nestedOwnerBefore"]),(1,str(target)))
                        check(scenario+"_original_final_bytes_inode_mtime_preserved",identity(original_location),meta["nestedFinalOriginal"])
                        check(scenario+"_no_direct_file_after_replacement",meta["directOpenableAfterReplacement"],"")
                        if scenario=="cancel-after-nested-intact":
                            check(scenario+"_actual_nested_final_folder",opened,[["xdg-open",str(target.parent)]])
                            check(scenario+"_resolved_is_genuine_nested_final_folder",resolved_opened,[str(target.parent)])
                            check(scenario+"_still_preserves_empty_owned_recovery",bool(recovery and recovery.is_dir() and not remaining),True)
                            check(scenario+"_no_spurious_warning",folder_messages,[])
                        else:
                            check(scenario+"_replacement_file_unchanged",identity(replacement_file),replacement_before)
                            check(scenario+"_unrelated_directory_guard_unchanged",identity(external_guard),external_guard_before)
                            check(scenario+"_actual_nested_alias_points_to_owned_unrelated_fixture",
                                  Path(meta["nestedSymlink"]).is_symlink() and target.resolve(strict=True)==replacement_file,True)
                            if moved_stage_nested:
                                check(scenario+"_replacement_stage_guard_unchanged",
                                      identity(replacement_stage_nested_guard),meta["replacementStageGuardBefore"])
                                check(scenario+"_original_recovery_preserved",
                                      [moved_stage_nested.stat().st_dev,moved_stage_nested.stat().st_ino],
                                      meta["recoveryIdentityBefore"])
                                if scenario=="cancel-after-root-and-stage-replaced":
                                    check(scenario+"_neither_original_folder_valid_no_opener",opened,[])
                                    check(scenario+"_actual_warning_at_os_handoff_boundary",
                                          len(folder_messages)==1 and folder_messages[0]["kind"]=="warning"
                                          and "无法确认" in folder_messages[0]["detail"]
                                          and "未打开替代目录" in folder_messages[0]["detail"],True)
                                else:
                                    check(scenario+"_safe_root_only_when_final_and_stage_invalid",
                                          (opened,resolved_opened),([["xdg-open",str(downloads)]],[str(downloads)]))
                                    check(scenario+"_no_spurious_warning",folder_messages,[])
                            else:
                                check(scenario+"_still_preserves_empty_owned_recovery",
                                      bool(recovery and recovery.is_dir() and not recovery.is_symlink() and not remaining
                                           and [recovery.stat().st_dev,recovery.stat().st_ino]==meta["recoveryIdentityBefore"]),True)
                                check(scenario+"_folder_fails_closed_after_terminal_parent_replacement",
                                      len(opened)==1 and opened[0][0]=="xdg-open"
                                      and opened[0][1] in meta["expectedSafeFolders"]
                                      and resolved_opened==[str(Path(opened[0][1]).resolve(strict=True))]
                                      and resolved_opened[0] in meta["expectedSafeFolders"],True)
                                # When a safe original stage exists but final
                                # identity is gone, it should remain reachable.
                                check(scenario+"_actual_owned_stage_preferred_over_invalid_final",
                                      (opened,resolved_opened),([["xdg-open",str(recovery)]],[str(recovery)]))
                                check(scenario+"_no_spurious_warning",folder_messages,[])
                    else:
                        check(scenario+"_moved_original_including_inode_preserved",identity(moved_target),replaced_before)
                        check(scenario+"_replacement_unmodified",sha(target),second_digest)
                        check(scenario+"_replaced_path_not_claimed_verified",(meta["verifiedOutputCount"],meta["lastPath"]),(0,""))
                        check(scenario+"_no_incorrect_current_file",meta["directOpenableCurrentFile"],"")
                        check(scenario+"_do_not_mislead_empty_stage_as_verified_final",
                              opened==[["xdg-open",str(recovery)]] and records_public=={target.name:digest},True)
                if scenario=="cancel-after-last-publish":
                    baseline_ids=list(report["checks"])
                    check(scenario+"_empty_stage_kept_for_diagnostics",bool(recovery and recovery.is_dir() and not remaining),True)
                if scenario!="normal":
                    # A cancelled job must not become an indexed completed
                    # download or a falsely enabled completed-file button.
                    check(scenario+"_history_not_promoted_to_completed",all(i["state"]=="cancelled" and not i["filePath"] for i in history),True)
                    check(scenario+"_library_not_falsely_completed",meta["libraryListedNames"],[])
                    check(scenario+"_no_fake_completed_current_file",meta["directOpenableCurrentFile"],"")
                    if meta["verifiedOutputCount"]:
                        check(scenario+"_actual_cancelled_detail_and_outcome",
                              "已核对并保留" in meta["detail"] and "未确认整个任务完成" in meta["detail"] and meta["outputOutcome"]=="cancelled",True)
    check("no_gui_or_network",report["forbiddenCalls"],[])
    check("source_unchanged",(git("rev-parse","HEAD"),git("rev-parse","HEAD^{tree}"))==(commit,tree) and not git("status","--porcelain"),True)
    # The original 31 named checks are preserved; added safety assertions
    # and scenarios have separate counts instead of inflating that baseline.
    baseline_ids=[k for k in baseline_ids if not any(k.endswith(s) for s in
                  ("_empty_stage_kept_for_diagnostics","_history_not_promoted_to_completed","_library_not_falsely_completed","_no_fake_completed_current_file","_actual_cancelled_detail_and_outcome"))]
    baseline_ids += ["no_gui_or_network","source_unchanged"]
    assert len(baseline_ids)==31
    report["baseline31"]={k:report["checks"][k] for k in baseline_ids}
    report["baselinePassed"]=sum(v["pass"] for v in report["baseline31"].values())
    report["extendedTotal"]=len(report["checks"])-31
    report["extendedPassed"]=sum(v["pass"] for k,v in report["checks"].items() if k not in report["baseline31"])
    report["failed"]=[k for k,v in report["checks"].items() if not v["pass"]]
    report["passed"]=not report["failed"]
    with a.out.open("x",encoding="utf-8") as f:json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps({"passed":len(report["checks"])-len(report["failed"]),"total":len(report["checks"]),"baselinePassed":report["baselinePassed"],"extendedPassed":report["extendedPassed"],"extendedTotal":report["extendedTotal"],"failed":report["failed"]},ensure_ascii=False))
    return int(not report["passed"])

if __name__=="__main__":raise SystemExit(main())
