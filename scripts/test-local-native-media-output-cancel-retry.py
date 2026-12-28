"""R127: cancellation between legitimate publications must not lose safe retry identity.

Real production no-replace publisher and receipt store, actual disk files,
two self-generated silent WAVs. Cancellation at first observed final path is a
deterministic callback fixture, not an actual GUI click or network download.
No external requests, no protected media, no product edits.
"""
from __future__ import annotations
import argparse
import collections
import hashlib
import io
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
from contextlib import nullcontext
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
    actual=(git("rev-parse","HEAD"),git("rev-parse","HEAD^{tree}"))
    assert not a.expect_commit or actual[0]==a.expect_commit
    assert not a.expect_tree or actual[1]==a.expect_tree
    assert not git("status","--porcelain")
    assert not a.out.exists()
    sys.path.insert(0,str(source/"local-engine"))
    from native_media_output import MediaOutputSession,ReceiptStore,MediaOutputError
    def silent_wav(frames):
        stream=io.BytesIO()
        with wave.open(stream,"wb") as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000)
            w.writeframes(bytes(frames*2))
        return stream.getvalue()
    sha=lambda b: hashlib.sha256(b).hexdigest()
    data={"a":silent_wav(8000),"b":silent_wav(4000)}
    expected_hash={key:sha(v) for key,v in data.items()}
    report={"sourceCommit":actual[0],"sourceTree":actual[1],
            "scope":__doc__,"checks":{},"scenarios":{},"fixtures":{
                k:{"sha256":sha(v),"bytes":len(v),"silentFrames":8000 if k=="a" else 4000}
                for k,v in data.items()},"networkAttempts":[],"passed":False}
    def check(key,actual,expected):
        report["checks"][key]={"actual":actual,"expected":expected,"pass":actual==expected}
    def forbid(*_args,**_kwargs):
        report["networkAttempts"].append("forbidden connection attempt")
        raise AssertionError("No network allowed")
    def final_id(path):
        if not path.is_file(): return None
        st=path.stat()
        return {"sha256":sha(path.read_bytes()),"size":st.st_size,"device":st.st_dev,
                "inode":st.st_ino,"mtimeNs":st.st_mtime_ns}
    def wav_valid(path,key):
        if not path.is_file():return False
        with wave.open(str(path),"rb") as w:
            frames=w.readframes(w.getnframes())
            return w.getnchannels()==1 and w.getsampwidth()==2 and w.getframerate()==8000 and len(frames)==(16000 if key=="a" else 8000) and not any(frames) and sha(path.read_bytes())==expected_hash[key]
    def run_case(parent,scenario,mode):
        root=parent/scenario/"downloads";root.mkdir(parents=True)
        state=root.parent/"state";state.mkdir()
        guard=root/"unrelated-user-file.txt";guard.write_bytes(b"Fixture user's unrelated file must stay byte identical.\n")
        guard_identity=final_id(guard)
        source_url="https://owned-r127.example.invalid/media?list=owned"
        if mode=="signed-between":
            source_url+="&token=fixture-only"
        payload={"sourceUrl":source_url,
                 "browser":"edge" if mode=="private-between" else "none",
                 "collectionMode":"all","videoQuality":"best","audioQuality":"best"}
        if mode=="skip-between":
            payload["skipPreviouslyDownloaded"]=True
        cancel=threading.Event()
        observation=[]
        moved_original=None
        moved_identity=None
        def cancelled():
            nonlocal moved_original,moved_identity
            if mode.endswith("between") and (root/"owned-a.wav").is_file() and not cancel.is_set():
                # Fires when the first no-replace final path is actually
                # visible, before the second receipt may be published.
                observation.append({"aVisible":True,"bVisible":(root/"owned-b.wav").exists()})
                cancel.set()
                final_a=root/"owned-a.wav"
                if mode=="mutated-between":
                    # Simulated user changes a real published file's bytes
                    # and length at the safe cancellation checkpoint.
                    # Both media remain silent and test-owned.
                    final_a.write_bytes(data["b"])
                elif mode=="replaced-between":
                    # Replace the actual directory entry with another
                    # user-owned file while preserving the original inode.
                    moved_original=root.parent/"user-moved-original-a.wav"
                    moved_identity=final_id(final_a)
                    final_a.rename(moved_original)
                    final_a.write_bytes(data["b"])
            return cancel.is_set()
        first=MediaOutputSession(root,state,payload,"r127-fixture",cancelled)
        attempt=first.begin_attempt(str(root/"%(title)s.%(ext)s"),"embedded")
        archive=None
        archive_bytes=None
        if mode=="skip-between":
            archive=state/"owned-archive.txt"
            archive.write_bytes(b"generic prior\n")
            archive_bytes=archive.read_bytes()
            private_archive=first._archive_copy(archive,attempt)
            # Controlled extractor's transaction-local archive entries.
            # Cancelled publication must not commit these to user's archive.
            private_archive.write_bytes(archive_bytes+b"generic a\ngeneric b\n")
        def make_receipt(attempt,key,index):
            loc=attempt.directory/"items"/"Generic"/key/str(index)/(f"owned-{key}.wav")
            loc.parent.mkdir(parents=True,exist_ok=True)
            # If verified reuse supplied a preseeded copy, leave the
            # actual copy intact. Otherwise emulate fresh owned extraction.
            if not loc.exists():loc.write_bytes(data[key])
            assert wav_valid(loc,key)
            return {"filepath":loc,"id":key,"extractor_key":"Generic",
                    "playlist_index":index,"playlist_count":2}
        receipts=[make_receipt(attempt,"a",1),make_receipt(attempt,"b",2)]
        if mode=="before":cancel.set()
        interrupted=False
        published=[]
        store_attempts=[]
        def fail_store(records):
            store_attempts.extend({"target":r.target_relative.name,"sha":r.sha} for r in records)
            raise OSError("controlled receipt persistence failure")
        context=patch.object(first.store,"save",side_effect=fail_store) if mode=="store-failure-between" else nullcontext()
        with context:
            try:
                published=first.publish_receipts(receipts)
            except MediaOutputError as e:
                interrupted=True
                failure=str(e)
            else:failure=""
        final_a=root/"owned-a.wav";final_b=root/"owned-b.wav"
        saved_a=final_id(final_a)
        saved_b=final_id(final_b)
        first_records=ReceiptStore(state).load()
        first_receipts={r.target_relative.name:r.sha for r in first_records}
        first_observations={"firstCancelled":cancel.is_set(),"interrupted":interrupted,
            "failure":failure,"publisherReturned":[{"name":r["filepath"].name,"reused":r["reused"]} for r in published],
            "cancelObservations":observation,"finalA":saved_a,"finalB":saved_b,
            "privateAExists":receipts[0]["filepath"].exists(),"privateBExists":receipts[1]["filepath"].exists(),
            "durableReceipts":first_receipts,"reuseEligible":first.can_reuse,"warnings":list(first.warnings),
            "storeAttempts":store_attempts}
        retained=first.finish()
        first_observations["stageRetained"]=bool(retained and retained==first.recovery_directory())
        report["scenarios"][scenario]={"first":first_observations}
        if mode=="before":
            check(scenario+"_no_final_files",not final_a.exists() and not final_b.exists(),True)
            check(scenario+"_both_owned_staged",wav_valid(receipts[0]["filepath"],"a") and wav_valid(receipts[1]["filepath"],"b"),True)
            check(scenario+"_no_receipt_before_any_publish",first_receipts,{})
            check(scenario+"_recovery_retained",first_observations["stageRetained"],True)
            check(scenario+"_user_guard_preserved",final_id(guard),guard_identity)
            return
        if mode=="normal":
            check(scenario+"_first_two_final_files",wav_valid(final_a,"a") and wav_valid(final_b,"b"),True)
            check(scenario+"_both_durable_receipts",first_receipts,{"owned-a.wav":expected_hash["a"],"owned-b.wav":expected_hash["b"]})
            check(scenario+"_no_remaining_stage",retained is None,True)
        else:
            check(scenario+"_cancel_after_a_before_b",observation,[{"aVisible":True,"bVisible":False}])
            check(scenario+"_real_a_verified_file",wav_valid(final_a,"b" if mode in {"mutated-between","replaced-between"} else "a"),True)
            check(scenario+"_b_never_published_after_cancel",not final_b.exists(),True)
            check(scenario+"_private_b_original_bytes_retained",wav_valid(receipts[1]["filepath"],"b"),True)
            check(scenario+"_recovery_retained",first_observations["stageRetained"],True)
            # Critical: only an already verified final file may have a
            # durable identity. The unfinished B must never be recorded.
            check(scenario+"_only_confirmed_receipt_retained",first_receipts,
                  {"owned-a.wav":expected_hash["a"]} if mode=="between" else {})
            if mode=="store-failure-between":
                check(scenario+"_write_attempt_only_confirmed_a",store_attempts,[{"target":"owned-a.wav","sha":expected_hash["a"]}])
                check(scenario+"_persistence_error_preserves_cancel_exception",
                      interrupted and "任务已取消" in failure and any("未保存" in w for w in first.warnings),True)
            if mode in {"mutated-between","replaced-between"}:
                check(scenario+"_path_revalidation_denied_receipt",any("身份发生变化" in w for w in first.warnings),True)
            if mode=="skip-between":
                check(scenario+"_private_archive_not_committed",archive.read_bytes()==archive_bytes and private_archive.is_file(),True)
        retry=MediaOutputSession(root,state,payload,"r127-fixture",lambda:False)
        retry_attempt=retry.begin_attempt(str(root/"%(title)s.%(ext)s"),"embedded")
        preseeded=sorted(p.name for p in retry_attempt.preseeded)
        retried=[make_receipt(retry_attempt,"a",1),make_receipt(retry_attempt,"b",2)]
        outputs=retry.publish_receipts(retried)
        actual_names=sorted(r["filepath"].name for r in outputs)
        reused_names=sorted(r["filepath"].name for r in outputs if r["reused"])
        remaining=retry.finish()
        new_records={r.target_relative.name:r.sha for r in ReceiptStore(state).load()}
        report["scenarios"][scenario]["retry"]={"preseeded":preseeded,"publishedNames":actual_names,"reusedNames":reused_names,
            "conflicts":retry.conflicts,"durableReceipts":new_records,"retryStageRetained":bool(remaining),
            "finalA":final_id(final_a),"finalB":final_id(final_b),"originalCancelledStageStillRetained":bool(retained and retained.exists())}
        if mode in {"normal","between"}:
            check(scenario+"_retry_preseeded_verified_prior_files",preseeded,["owned-a.wav","owned-b.wav"] if mode=="normal" else ["owned-a.wav"])
            check(scenario+"_retry_confirms_both_actual_outputs",actual_names,["owned-a.wav","owned-b.wav"])
            check(scenario+"_retry_reuses_only_proven_prior",reused_names,["owned-a.wav","owned-b.wav"] if mode=="normal" else ["owned-a.wav"])
            check(scenario+"_retry_not_false_conflict",retry.conflicts,[])
            check(scenario+"_retry_receipts_both_verified",new_records,{"owned-a.wav":expected_hash["a"],"owned-b.wav":expected_hash["b"]})
            check(scenario+"_retry_no_uncertain_stage",remaining is None,True)
        else:
            check(scenario+"_private_scope_never_preseeds",preseeded,[])
            check(scenario+"_private_existing_a_correctly_conflicts",actual_names,["owned-b.wav"])
            check(scenario+"_private_no_false_reuse_records",new_records,
                  {"owned-b.wav":expected_hash["b"]} if mode in {"mutated-between","replaced-between","store-failure-between"} else {})
            check(scenario+"_private_not_overwrite",bool(retry.conflicts),True)
        check(scenario+"_existing_a_kept_exact_inode_bytes_mtime",final_id(final_a),saved_a)
        check(scenario+"_both_final_silent_decode",wav_valid(final_a,"b" if mode in {"mutated-between","replaced-between"} else "a") and wav_valid(final_b,"b"),True)
        if mode=="replaced-between":
            check(scenario+"_user_moved_original_inode_bytes_preserved",final_id(moved_original),moved_identity)
        if mode=="skip-between":
            check(scenario+"_prior_archive_original_bytes_preserved",archive.read_bytes()==archive_bytes,True)
        if mode=="normal":
            check(scenario+"_existing_b_kept_exact_inode_bytes_mtime",final_id(final_b),saved_b)
        else:
            check(scenario+"_old_canceled_private_b_not_removed",wav_valid(receipts[1]["filepath"],"b"),True)
        check(scenario+"_user_guard_preserved",final_id(guard),guard_identity)
    with tempfile.TemporaryDirectory(prefix="r127-publish-cancel-") as d,             patch("native_media_output.getproxies",return_value={}),             patch.object(socket,"create_connection",forbid),patch.object(socket,"getaddrinfo",forbid),             patch.object(socket.socket,"connect",forbid),patch.object(socket.socket,"connect_ex",forbid):
        parent=Path(d)
        for scenario,mode in (("normal-control","normal"),("cancel-before-control","before"),
                              ("public-cancel-between","between"),("private-cancel-between-control","private-between")):
            run_case(parent,scenario,mode)
        baseline_ids=list(report["checks"])
        for scenario,mode in (("changed-bytes-cancel-between","mutated-between"),
                              ("replaced-entry-cancel-between","replaced-between"),
                              ("write-failure-cancel-between","store-failure-between"),
                              ("signed-cancel-between-control","signed-between"),
                              ("archive-skip-cancel-between-control","skip-between")):
            run_case(parent,scenario,mode)
    check("source_unchanged",git("rev-parse","HEAD")==actual[0] and git("rev-parse","HEAD^{tree}")==actual[1] and not git("status","--porcelain"),True)
    check("no_network",report["networkAttempts"],[])
    baseline_ids += ["source_unchanged","no_network"]
    assert len(baseline_ids)==50
    report["baseline50"]={k:report["checks"][k] for k in baseline_ids}
    report["baselinePassed"]=sum(v["pass"] for v in report["baseline50"].values())
    report["extendedTotal"]=len(report["checks"])-len(baseline_ids)
    report["extendedPassed"]=sum(v["pass"] for k,v in report["checks"].items() if k not in report["baseline50"])
    report["failed"]=[k for k,v in report["checks"].items() if not v["pass"]]
    report["passed"]=not report["failed"]
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps({"passed":len(report["checks"])-len(report["failed"]),"total":len(report["checks"]),
                      "failed":report["failed"],"baselinePassed":report["baselinePassed"],"extendedPassed":report["extendedPassed"],"extendedTotal":report["extendedTotal"]},ensure_ascii=False))
    return int(not report["passed"])

if __name__=="__main__":raise SystemExit(main())
