"""Strict grouping, same-build handoff and evidence aggregation for CI browser tests."""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
from importlib import import_module
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import time
from urllib.parse import urlsplit

# All 24 browser entrypoints from the previous serial CI validation. Keep the
# list independent of shard membership so an accidentally removed test fails.
ORIGINAL_REQUIRED=(
    "navigation-accessibility", "locale-navigation", "platform-grid-layout",
    "web-hydration", "history-cross-tab", "browser-finished-file",
    "browser-douyin-export", "video-preview", "platform-directory",
    "batch-receipt", "public-photo-catalog", "image-relay-denial",
    "direct-raster", "local-image-converter", "local-image-layout",
    "local-image-size-target", "local-image-queue", "image-cross-admission",
    "collection-offline-reader", "collection-integrity", "collection-cancel",
    "collection-archive-denial", "collection-zip-packing", "collection-snapshot",
)
ADDITIONAL_REQUIRED=("audio-completeness","audio-dialog-state","local-engine-terminal-status","toast-interruption","advanced-controls","local-engine-presentation","back-to-top","downloader-visual-system","navigation-motion","batch-workbench-visual","recent-history-visual","recent-history-variant","feedback-flow","alert-dialog-motion","support-layout","document-actions","platform-directory-design","parse-result-label","final-video-source","local-image-workspace","platform-mark-visibility")
EVIDENCE_VERIFIERS={"audio-completeness":"audio_completeness_evidence", "audio-dialog-state":"audio_dialog_state_evidence",
                    "local-engine-terminal-status":"local_engine_terminal_evidence",
                    "toast-interruption":"toast_interruption_evidence", "advanced-controls":"advanced_controls_evidence",
                    "local-engine-presentation":"local_engine_presentation_evidence", "back-to-top":"back_to_top_evidence",
                    "downloader-visual-system":"downloader_visual_system_evidence", "navigation-motion":"navigation_motion_evidence",
                    "batch-workbench-visual":"batch_workbench_visual_evidence",
                    "recent-history-visual":"recent_history_visual_evidence", "recent-history-variant":"recent_history_variant_evidence","feedback-flow":"feedback_flow_evidence","alert-dialog-motion":"alert_dialog_motion_evidence","support-layout":"support_layout_evidence","document-actions":"document_actions_evidence","platform-directory-design":"platform_directory_design_evidence","parse-result-label":"parse_result_label_evidence","final-video-source":"final_video_source_evidence","local-image-workspace":"image_workspace_evidence","platform-mark-visibility":"platform_mark_evidence"}
REQUIRED=ORIGINAL_REQUIRED+ADDITIONAL_REQUIRED
SHARDS={
    "navigation": ("navigation-accessibility","locale-navigation","platform-grid-layout",
                   "web-hydration","history-cross-tab","platform-directory","toast-interruption","back-to-top","navigation-motion","recent-history-visual","recent-history-variant","feedback-flow","alert-dialog-motion"),
    "media": ("browser-finished-file","browser-douyin-export",
              "public-photo-catalog","image-relay-denial","direct-raster","downloader-visual-system","final-video-source"),
    # Keep the local document interaction flow on the lighter image runner
    # to balance wall time; the fixture does not request external content.
    "image-conversion": ("local-image-converter","local-image-layout","local-image-size-target","advanced-controls","document-actions","local-image-workspace"),
    # Video preview takes ~96 seconds on the measured cloud host. Running
    # it in the lighter queue shard balances the two independent runners.
    "queue": ("batch-receipt","local-image-queue","image-cross-admission","collection-snapshot","video-preview","local-engine-terminal-status","batch-workbench-visual"),
    "collection": ("collection-offline-reader","collection-integrity","collection-cancel",
                   "collection-archive-denial","collection-zip-packing","local-engine-presentation","platform-directory-design","platform-mark-visibility"),
    # Support and result-status interaction flows belong to this lighter
    # runner for wall-time balancing; both use only their own loopback fixtures.
    "audio": ("audio-completeness","audio-dialog-state","support-layout","parse-result-label"),
}

MAX_BUNDLE_BYTES=512*1024*1024

def require(ok,message):
    if not ok:raise ValueError(message)

def validate_plan(shards=SHARDS):
    require(all(isinstance(group,tuple) and group for group in shards.values()), "Empty or malformed shard")
    members=[item for group in shards.values() for item in group]
    require(len(ORIGINAL_REQUIRED)==24 and len(set(ORIGINAL_REQUIRED))==24, "Original browser test inventory changed")
    require(len(REQUIRED)==45 and len(set(REQUIRED))==45, "Original or added browser test inventory changed")
    require(Counter(members)==Counter(REQUIRED),"Browser CI plan contains missing, duplicate or unexpected tests")

def git(repo,*args):
    return subprocess.check_output(["git","-C",str(repo),*args],text=True).strip()

def source_identity(repo):
    require(not git(repo,"status","--porcelain","--untracked-files=no"),"Tracked source is not clean")
    return {"commit":git(repo,"rev-parse","HEAD"),"tree":git(repo,"rev-parse","HEAD^{tree}"),"trackedChanges":False}

def matches_source(data,identity):
    return (isinstance(data,dict) and isinstance(data.get("version"),str) and bool(data["version"])
            and data.get("trackedChanges") is False and all(data.get(k)==v for k,v in identity.items()))

def verify_build_info(repo,path):
    data=json.loads(path.read_text())
    require(matches_source(data,source_identity(repo)),"Worker build does not match the clean source")
    return data

def sha256(path):
    with path.open("rb") as stream:return hashlib.file_digest(stream,"sha256").hexdigest()

def verify_digest(digest):
    require(isinstance(digest,str) and re.fullmatch(r"[0-9a-f]{64}",digest) is not None,"Invalid bundle SHA-256")

def write_bundle(repo,archive):
    verify_build_info(repo,repo/"dist/client/build-info.json")
    files=list((repo/"dist").rglob("*"))
    require(all(not p.is_symlink() and (p.is_file() or p.is_dir()) for p in files),"Unsafe path in production bundle")
    require(sum(p.stat().st_size for p in files if p.is_file())<=MAX_BUNDLE_BYTES,"Production bundle too large")
    archive.parent.mkdir(parents=True,exist_ok=True)
    with tarfile.open(archive,"w:gz",compresslevel=3) as tar:
        tar.add(repo/"dist",arcname="dist")
    return sha256(archive)

def unpack_bundle(repo,archive,digest):
    verify_digest(digest)
    require(sha256(archive)==digest,"Build archive SHA-256 mismatch")
    require(archive.stat().st_size<=MAX_BUNDLE_BYTES,"Build archive too large")
    require(not (repo/"dist").exists(),"Refusing to unpack over an existing distribution")
    with tarfile.open(archive,"r:gz") as tar:
        seen=set();total=0
        for member in tar.getmembers():
            name=PurePosixPath(member.name)
            require(name.parts and name.parts[0]=="dist" and not name.is_absolute() and ".." not in name.parts
                    and member.name==name.as_posix() and name not in seen,"Unsafe or duplicate archive entry")
            require(member.isfile() or member.isdir(),"Non-regular archive entry")
            seen.add(name);total+=member.size
            require(total<=MAX_BUNDLE_BYTES,"Expanded bundle too large")
        tar.extractall(repo,filter="data")
    return verify_build_info(repo,repo/"dist/client/build-info.json")

def check_origin(origin):
    u=urlsplit(origin)
    require(u.scheme=="http" and u.hostname in {"localhost","127.0.0.1","::1"} and not u.username and not u.password
            and u.path in {"","/"} and not u.query and not u.fragment,"Browser CI requires an uncredentialed loopback HTTP origin")
    return origin.rstrip("/")

def perform_shard(repo,shard,origin,identity,bundle_sha,executor=subprocess.run,chromium=None,evidence_root=None):
    validate_plan();verify_digest(bundle_sha)
    origin=check_origin(origin)
    rows=[]
    for item in SHARDS[shard]:
        script=f"scripts/{item}-smoke.py"
        require((repo/script).is_file(),f"Missing original browser regression: {script}")
        t0=time.monotonic()
        print(f"::group::{shard} / {item}",flush=True)
        evidence_sha=None
        try:
            # Each test creates and closes its own isolated browser context.
            command=[sys.executable,script,"--origin",origin]
            if chromium:
                # Optional local real-browser binary; CI uses the pinned
                # Playwright installation and passes no override.
                command.extend(["--executable-path" if item=="video-preview" else "--chromium",chromium])
            if item in EVIDENCE_VERIFIERS:
                require(evidence_root is not None,"Browser regression must retain its raw evidence")
                item_root=evidence_root/item
                command.extend(["--evidence",str(item_root)])
            result=executor(command,cwd=repo,timeout=300,check=False)
            code=result.returncode
            if item in EVIDENCE_VERIFIERS and code==0:
                try:
                    evidence_sha=import_module(EVIDENCE_VERIFIERS[item]).verify(item_root,create=True)
                except Exception as exc:
                    code=1
                    print(f"Browser evidence verification failed: {exc}",flush=True)
        except subprocess.TimeoutExpired:
            code=124
            print(f"{item}: exceeded 300 seconds; marked failed",flush=True)
        finally:
            print("::endgroup::",flush=True)
        rows.append({"script":item,"exitCode":code,"seconds":round(time.monotonic()-t0,3)})
        if evidence_sha is not None: rows[-1]["evidenceSha256"]=evidence_sha
        print(f"{item}: exit={code}, seconds={rows[-1]['seconds']}",flush=True)
    return {"shard":shard,"build":identity,"bundleSha":bundle_sha,"tests":rows}

def validate_receipts(root,identity,bundle_sha):
    validate_plan();verify_digest(bundle_sha)
    expected={f"ci-browser-receipt-{shard}" for shard in SHARDS}
    require(root.is_dir() and {p.name for p in root.iterdir()}==expected,"Missing or unexpected browser shard artifacts")
    measured=[]
    for shard,group in SHARDS.items():
        path=root/f"ci-browser-receipt-{shard}"/"receipt.json"
        rec=json.loads(path.read_text())
        require(rec.get("shard")==shard and rec.get("build")==identity and rec["build"].get("trackedChanges") is False and rec.get("bundleSha")==bundle_sha,
                f"Wrong source/build identity for shard {shard}")
        rows=rec.get("tests")
        require(isinstance(rows,list) and [r.get("script") for r in rows]==list(group),f"Incomplete or duplicate tests in shard {shard}")
        require(all(type(r.get("exitCode")) is int and r["exitCode"]==0 for r in rows),f"A test in shard {shard} failed")
        require(all(type(r.get("seconds")) in (float,int) and 0<=r["seconds"]<86400 for r in rows),f"Invalid timing record for shard {shard}")
        for evidence_row in (r for r in rows if r["script"] in EVIDENCE_VERIFIERS):
            item=evidence_row["script"]
            verify_digest(evidence_row.get("evidenceSha256"))
            require(import_module(EVIDENCE_VERIFIERS[item]).verify(path.parent/item)==evidence_row["evidenceSha256"],f"Browser evidence does not match the shard receipt: {item}")
        measured.extend(rows)
    require(Counter(r["script"] for r in measured)==Counter(REQUIRED),"Regression coverage mismatch")
    return measured

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,default=Path(__file__).resolve().parents[1])
    sub=parser.add_subparsers(dest="action",required=True)
    p=sub.add_parser("pack");p.add_argument("--archive",type=Path,required=True)
    p=sub.add_parser("unpack");p.add_argument("--archive",type=Path,required=True);p.add_argument("--sha256",required=True)
    p=sub.add_parser("run");p.add_argument("--shard",choices=tuple(SHARDS),required=True);p.add_argument("--origin",required=True)
    p.add_argument("--chromium",help="Optional real Chromium binary for local acceptance only");p.add_argument("--served-build-info",type=Path,required=True);p.add_argument("--bundle-sha",required=True);p.add_argument("--receipt",type=Path,required=True)
    p=sub.add_parser("verify");p.add_argument("--evidence",type=Path,required=True);p.add_argument("--bundle-sha",required=True)
    args=parser.parse_args();repo=args.repo.resolve()
    if args.action=="pack":print(write_bundle(repo,args.archive))
    elif args.action=="unpack":print(json.dumps(unpack_bundle(repo,args.archive,args.sha256)))
    elif args.action=="run":
        identity=verify_build_info(repo,args.served_build_info)
        require(identity==verify_build_info(repo,repo/"dist/client/build-info.json"),"Served and extracted build-info differ")
        result=perform_shard(repo,args.shard,args.origin,identity,args.bundle_sha,chromium=args.chromium,evidence_root=args.receipt.parent)
        verify_build_info(repo,args.served_build_info)
        args.receipt.parent.mkdir(parents=True,exist_ok=True)
        # A failed test still leaves the complete shard record for investigation.
        args.receipt.write_text(json.dumps(result,indent=2)+"\n")
        require(all(type(row["exitCode"]) is int and row["exitCode"]==0 for row in result["tests"]),"At least one browser test failed")
    else:
        # Receipts contain version in addition to git identity. Validate that
        # all share the identical source and build rather than trusting one file.
        first=args.evidence/f"ci-browser-receipt-{next(iter(SHARDS))}"/"receipt.json"
        identity=json.loads(first.read_text())["build"]
        require(matches_source(identity,source_identity(repo)),"Browser receipts have wrong source fingerprint")
        rows=validate_receipts(args.evidence,identity,args.bundle_sha)
        print(f"Verified all {len(rows)} required browser tests (24 original + {len(ADDITIONAL_REQUIRED)} added regressions), exact bundle {args.bundle_sha}")
        print(json.dumps({"build":identity,"bundleSha":args.bundle_sha,"tests":rows},indent=2))

if __name__=="__main__":main()
