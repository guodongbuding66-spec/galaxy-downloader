"""Orchestration contract tests. These simulate failures, not browser acceptance."""
from __future__ import annotations
from importlib import import_module
import io
from itertools import product
import os
import json
import re
from pathlib import Path
import shutil
import struct
import zlib
from unittest.mock import patch
import audio_completeness_evidence as audio
import audio_dialog_state_evidence as audio_state
import local_engine_terminal_evidence as terminal_ui
import toast_interruption_evidence as toast_ui
import advanced_controls_evidence as advanced_ui
import local_engine_presentation_evidence as presentation_ui
import back_to_top_evidence as backtop_ui
import downloader_visual_system_evidence as visual_ui
import navigation_motion_evidence as motion_ui
import recent_history_visual_evidence as recent_ui
import recent_history_variant_evidence as variant_ui
import feedback_flow_evidence as feedback_ui
import alert_dialog_motion_evidence as alert_motion_ui
import support_layout_evidence as support_ui
import document_actions_evidence as document_ui
import subprocess
import sys
import tarfile
import tempfile
import unittest

ci=import_module("ci-browser-shards")
presentation_fixture=import_module("test-local-engine-presentation-evidence").make_fixture
backtop_fixture=import_module("test-back-to-top-evidence").make_backtop_fixture
visual_fixture=import_module("test-downloader-visual-system-evidence").make_fixture
motion_fixture=import_module("test-navigation-motion-evidence").make_navigation_fixture
batch_visual_fixture=import_module("test-batch-workbench-visual-evidence").make_batch_visual_fixture
recent_visual_fixture=import_module("test-recent-history-visual-evidence").make_recent_history_visual_fixture
variant_fixture=import_module("test-recent-history-variant-evidence").make_fixture
feedback_fixture=import_module("test-feedback-flow-evidence").make_fixture
alert_motion_fixture=import_module("test-alert-dialog-motion-evidence").make_fixture
support_fixture=import_module("test-support-layout-evidence").make_fixture
document_fixture=import_module("test-document-actions-evidence").make_fixture
import platform_directory_design_evidence as directory_ui
import parse_result_label_evidence as parse_label_ui
directory_fixture=import_module("test-platform-directory-design-evidence").make_fixture
parse_label_fixture=import_module("test-parse-result-label-evidence").make_fixture
SHA="3"*64
IDENTITY={"version":"2.0.0","commit":"1"*40,"tree":"2"*40,"trackedChanges":False}

# Lightweight regression lint for the repository's conventional block-style
# environment mappings, not a complete YAML or GitHub expression evaluator.
# Context allowlists: GitHub's contexts reference / context availability table.
def audit_env_blocks(text):
    available={
        0:{"github","secrets","inputs","vars"},
        4:{"github","needs","strategy","matrix","vars","secrets","inputs"},
        8:{"github","needs","strategy","matrix","job","runner","env","vars","secrets","steps","inputs"},
    }
    lines=text.splitlines()
    problems=[]
    for i,line in enumerate(lines):
        head=re.fullmatch(r"( *)(- )?env:\s*(?:#.*)?",line)
        if not head:continue
        indent=len(head[1])+(2 if head[2] else 0)
        if indent not in available:continue
        block=[]
        for child in lines[i+1:]:
            if child.strip() and not child.lstrip().startswith("#") and len(child)-len(child.lstrip())<=indent:break
            block.append(child)
        # Mapping keys are one indentation level below env. Support quoted
        # simple variable names; never compare keys across different scopes.
        keys=[]
        for child in block:
            match=re.match(rf"^ {{{indent+2}}}(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1:",child)
            if match:
                key=match[2].casefold()
                keys.append(key)
                # A deliberately dead proxy is a useful per-test network
                # guard. At workflow/job scope it also blocks checkout, pip,
                # apt and uploads before any actual acceptance can run.
                value=child[match.end():].split("#",1)[0].strip().strip("'\"")
                if indent in {0,4} and key in {"http_proxy","https_proxy","all_proxy"} and re.fullmatch(
                    r"https?://(?:127\.0\.0\.1|localhost|\[::1\]):9/?",value,re.I
                ):
                    problems.append(f"line {i+1}: loopback-only test proxy must be step-scoped")
        if len(keys)!=len(set(keys)):problems.append(f"line {i+1}: case-insensitive environment key collision")
        for expression in re.findall(r"\$\{\{(.*?)\}\}","\n".join(block),re.S):
            expression=re.sub(r"'(?:[^']|'')*'","",expression)
            contexts=set(re.findall(r"(?<![\w.-])([A-Za-z_][\w-]*)\s*\.",expression))
            unexpected=contexts-available[indent]
            if unexpected:problems.append(f"line {i+1}: unavailable context(s) {sorted(unexpected)} in env")
    return problems


# PowerShell's default ErrorActionPreference does not stop on a nonzero
# external process. This lightweight lint catches the conventional Windows
# runner blocks used here; not a general YAML parser or PowerShell evaluator.
def audit_windows_native_steps(text):
    problems=[]
    lines=text.splitlines()
    jobs_index=next((i for i,l in enumerate(lines) if re.fullmatch(r"jobs:\s*",l)),None)
    if jobs_index is None:return problems
    starts=[i for i in range(jobs_index+1,len(lines)) if re.fullmatch(r"  [\w-]+:\s*(?:#.*)?",lines[i])]
    for first,last in zip(starts,starts[1:]+[len(lines)]):
        job=lines[first:last]
        runs_on=next((l for l in job if re.match(r"^    runs-on:",l)), "")
        if "windows" not in runs_on.lower() and not ("matrix." in runs_on and any("windows" in l.lower() for l in job[:next((i for i,l in enumerate(job) if re.match(r"^    steps:",l)),len(job))])):continue
        steps=[i for i,l in enumerate(job) if re.match(r"^      - ",l)]
        for a,b in zip(steps,steps[1:]+[len(job)]):
            step=job[a:b]
            if any(re.match(r"^        shell:\s*(?:bash|sh)\b",l) for l in step):continue
            run=next((i for i,l in enumerate(step) if re.match(r"^ {6,8}(?:- )?run:\s*\|[-+]?\s*$",l)),None)
            if run is None:continue
            # Collapse conventional PowerShell backtick continuations into a
            # single logical command, so the immediately following guard can
            # still be recognized for a multiline py_compile or native check.
            body=[]
            pending=""
            for line in step[run+1:]:
                line=line.strip()
                if not line or line.startswith("#"):continue
                pending+=line
                if pending.endswith("`"):
                    pending=pending[:-1].rstrip()+" "
                else:
                    body.append(pending);pending=""
            if pending:body.append(pending)
            native=[i for i,l in enumerate(body) if re.match(r"(?:&\s*)?(?:python(?:3|\.exe)?|py|pytest|node|pnpm|npm)\s+",l,re.I)]
            if len(native)<2:continue
            # Accept the documented hosted-runner preference idiom only as
            # unconditional leading assignments. A search anywhere in the
            # prefix (for example, in `if ($false) { ... }`) is not a guard.
            expected={"ErrorActionPreference":r"['\"]Stop['\"]",
                      "PSNativeCommandUseErrorActionPreference":r"\$true"}
            prefix=body[:native[0]]
            leading=set()
            for line in prefix:
                name=next((k for k,v in expected.items() if re.fullmatch(rf"\${k}\s*=\s*{v}",line,re.I)),None)
                if name is None:break
                leading.add(name)
            # A later direct rewrite of either setting invalidates this
            # narrow proof; require explicit guards instead in such a block.
            rewrites=[l for l in body[len(leading):] if re.search(r"\$(?:ErrorActionPreference|PSNativeCommandUseErrorActionPreference)\s*=",l,re.I)]
            if leading==set(expected) and not rewrites:continue
            guard=r"if\s*\(\$LASTEXITCODE\s*-ne\s*0\)\s*\{\s*(?:exit|throw)\b"
            for i in native[:-1]:
                # Check the first statement after the native command, not an
                # arbitrary later guard: another executable could overwrite
                # LASTEXITCODE before the check. Inline and two-line guard
                # forms are both supported, including multiline commands.
                inline=re.match(rf"^[^;]+;\s*{guard}",body[i],re.I)
                next_lines="\n".join(body[i+1:i+3])
                if not inline and not re.match(guard,next_lines,re.I):
                    problems.append(f"line {first+a+1}: unguarded Windows native command before another check: {body[i]}")
    return problems


def fixture_png(width,height=844):
    def chunk(kind, value):
        return struct.pack(">I",len(value))+kind+value+struct.pack(">I",zlib.crc32(kind+value))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",width,height,8,0,0,0,0))+
            chunk(b"IDAT",zlib.compress((b"\0"*(width+1))*height))+chunk(b"IEND",b""))

def make_audio_fixture(root, *, manifest=True):
    """Synthetic structural test fixture, never a browser or codec acceptance."""
    root.mkdir(parents=True)
    png=fixture_png(1366)
    payload=b"synthetic receipt bytes, not an MP3"
    (root/"part00.ts").write_bytes(b"test0");(root/"part01.ts").write_bytes(b"test1")
    rows=[]
    for locale,case in sorted(audio.EXPECTED):
        dictionary=json.loads((Path(__file__).resolve().parents[1]/"src/lib/i18n/dictionaries"/f"{locale}.json").read_text())
        labels=dictionary["extractAudio"];success=(locale,case) in audio.SUCCESS;name=f"{locale}-{case}"
        status=dictionary["audioTool"]["statusCompleted"] if success else labels["errorRestricted" if case=="denied" else "errorIncomplete"]+"\n"+labels["retry"]
        downloads=[]
        if success:
            (root/(name+".mp3")).write_bytes(payload)
            downloads=[{"name":"fixture.mp3","bytes":len(payload),"sha256":audio.digest(payload),"duration_seconds":4.0}]
        (root/(name+".png")).write_bytes(png)
        rows.append({"case":case,"locale":locale,"dialog":status,"core_requests":3 if success else 0,
                     "calls":[{"url":audio.MEDIA,"method":"GET","range":None}]*(2 if case=="retry-complete" else 1),
                     "page_errors":[],"downloads":downloads})
    (root/"report.json").write_text(json.dumps({"source_partial_bytes":5,"source_full_bytes":10,"cases":rows}))
    if manifest:
        # Only the real browser shard can create its manifest with actual
        # decoder verification. Unit fixture records structural consistency.
        (root/audio.MANIFEST).write_text(json.dumps(audio.inspect(root,decode=False),sort_keys=True))
        return audio.verify(root)


def make_audio_state_fixture(root, *, manifest=True):
    """Synthetic lifecycle receipt contract only, not actual media or UI."""
    root.mkdir(parents=True)
    payload=b"synthetic lifecycle output for testing"
    (root/"owned-silence.mp4").write_bytes(payload);(root/"owned-silence.wav").write_bytes(payload)
    desktop=fixture_png(1366);mobile=fixture_png(390);rows=[]
    for locale in audio.LOCALES:
        strings=json.loads((Path(__file__).resolve().parents[1]/"src/lib/i18n/dictionaries"/f"{locale}.json").read_text())
        (root/(locale+"-localized-close.png")).write_bytes(desktop if locale=="en" else mobile)
        if locale!="en":(root/(locale+"-localized-error.png")).write_bytes(mobile)
        row={"locale":locale,"close":strings["audioTool"]["closeButton"],"generic_error":strings["errors"]["downloadError"],"downloads":0,"page_errors":[]}
        if locale=="en":
            row.update({"downloads":[],"remote_requests":2,"unexpected_posts":[]})
            for tag,ext in audio_state.OUTPUTS.items():
                name=tag+"."+ext;(root/name).write_bytes(payload);(root/(tag+".png")).write_bytes(desktop)
                row["downloads"].append({"tag":tag,"name":name,"bytes":len(payload),"sha256":audio.digest(payload),"duration_seconds":2.0})
            for tag in audio_state.EXTRA_SHOTS:(root/(tag+".png")).write_bytes(desktop)
        rows.append(row)
    (root/"report.json").write_text(json.dumps({"browser":"chromium","synthetic_video_sha":audio.digest(payload),"synthetic_audio_sha":audio.digest(payload),"cases":rows}))
    if manifest:
        (root/audio.MANIFEST).write_text(json.dumps(audio_state.inspect(root,decode=False),sort_keys=True))
        return audio_state.verify(root)


def make_terminal_fixture(root):
    """Synthetic receipt integrity contract only; not a real UI acceptance."""
    root.mkdir(parents=True)
    png=fixture_png(1366)
    rows=[]
    for locale,case in sorted(terminal_ui.EXPECTED):
        shot=f"{locale}-{case}.png"
        (root/shot).write_bytes(png)
        rows.append({"locale":locale,"case":case,"result":"PASS","screenshot":shot,
                     "pageErrors":[],"checks":{k:True for k in terminal_ui.required_checks(case)}})
    (root/"report.json").write_text(json.dumps(rows))
    return terminal_ui.verify(root,create=True)



def make_toast_fixture(root):
    """Synthetic receipt-integrity contract only, not actual UI acceptance."""
    root.mkdir(parents=True)
    rows=[]
    for locale,width in toast_ui.LOCALES.items():
        shots=sorted(toast_ui.expected_shots(locale))
        for shot in shots:(root/shot).write_bytes(fixture_png(width))
        rows.append({"locale":locale,"width":width,"result":"PASS","errors":[],"successToastRect":None,
                     "postCount":3 if locale in ("en","zh") else 1,"cancelCount":1 if locale in ("en","zh") else 0,
                     "screens":shots,"checks":{name:True for name in toast_ui.expected_checks(locale)}})
    (root/"report.json").write_text(json.dumps(rows))
    return toast_ui.verify(root,create=True)



def make_advanced_fixture(root):
    """Synthetic structural receipt for verifier tests, not browser acceptance."""
    root.mkdir(parents=True)
    rows=[]
    payload={"subtitleLanguages":["en","zh-Hans"],"audioLanguages":["en","ja"],
             "segmentStart":"01:20","segmentEnd":"03:45","splitChapters":True,
             "includeDanmaku":True,"danmakuFormats":["ass","json"],"keepCoverSidecar":True,
             "includeNfo":True,"useAria2c":False}
    visual={"fontMin":12,"ratioMin":4.5,"clipped":[],"headingCount":4,
            "rows":[{"font":12,"ratio":4.5,"clipped":False,"disabledAction":False}]*16,
            "targets":[{"w":44,"h":44}]*16}
    for locale,(width,theme) in advanced_ui.LOCALES.items():
        shots=sorted(advanced_ui.expected_shots(locale))
        for shot in shots:
            (root/shot).write_bytes(fixture_png(width,1000 if shot.endswith('panel-full.png') else 844))
        primary=locale in ('en','zh')
        rows.append({"locale":locale,"width":width,"theme":theme,"result":"PASS","errors":[],
                     "checks":{name:True for name in advanced_ui.expected_checks(locale)},"visual":visual,
                     "hitRows":[{"hit":True}],"focused":{"inside":True,"visible":True},
                     "motion":{"scale":0.96},"reduced":{"scale":1},
                     "typed":{**advanced_ui.TYPED,"afterChip":"en,zh-Hans,fr"},"singlePayload":[payload],
                     "batchTyped":{**advanced_ui.TYPED,"afterChip":None} if primary else None,
                     "batchVisual":visual if primary else None,"batchPayload":[{"options":payload}] if primary else [],"screens":shots})
    (root/'report.json').write_text(json.dumps(rows))
    return advanced_ui.verify(root,create=True)


class Shards(unittest.TestCase):
    def make_repo(self,folder):
        repo=folder/"source";repo.mkdir()
        def git(*args):
            return subprocess.check_output(["git","-C",str(repo),*args],text=True).strip()
        git("init","-q");(repo/"README").write_text("fixture\n")
        git("add","README");git("-c","user.name=QA","-c","user.email=qa@localhost","commit","-qm","fixture")
        info={"version":"2.0.0",**ci.source_identity(repo)}
        (repo/"dist/client").mkdir(parents=True);(repo/"dist/client/build-info.json").write_text(json.dumps(info))
        (repo/"dist/client/test.txt").write_bytes(b"generated local fixture")
        return repo,info

    def make_receipts(self,root):
        for shard,group in ci.SHARDS.items():
            d=root/f"ci-browser-receipt-{shard}";d.mkdir()
            row={"shard":shard,"build":IDENTITY,"bundleSha":SHA,
                 "tests":[{"script":item,"exitCode":0,"seconds":1.0} for item in group]}
            for test in row["tests"]:
                if test["script"]=="audio-completeness":test["evidenceSha256"]=make_audio_fixture(d/"audio-completeness")
                if test["script"]=="audio-dialog-state":test["evidenceSha256"]=make_audio_state_fixture(d/"audio-dialog-state")
                if test["script"]=="local-engine-terminal-status":test["evidenceSha256"]=make_terminal_fixture(d/"local-engine-terminal-status")
                if test["script"]=="toast-interruption":test["evidenceSha256"]=make_toast_fixture(d/"toast-interruption")
                if test["script"]=="advanced-controls":test["evidenceSha256"]=make_advanced_fixture(d/"advanced-controls")
                if test["script"]=="local-engine-presentation":
                    folder=d/"local-engine-presentation";presentation_fixture(folder)
                    test["evidenceSha256"]=presentation_ui.verify(folder,create=True)
                if test["script"]=="back-to-top":test["evidenceSha256"]=backtop_fixture(d/"back-to-top")
                if test["script"]=="downloader-visual-system":
                    folder=d/"downloader-visual-system";visual_fixture(folder)
                    test["evidenceSha256"]=visual_ui.verify(folder,create=True)
                if test["script"]=="navigation-motion":test["evidenceSha256"]=motion_fixture(d/"navigation-motion")
                if test["script"]=="batch-workbench-visual":test["evidenceSha256"]=batch_visual_fixture(d/"batch-workbench-visual")
                if test["script"]=="recent-history-visual":
                    folder=recent_visual_fixture(d/"recent-history-visual")
                    test["evidenceSha256"]=recent_ui.verify(folder,create=True)
                if test["script"]=="recent-history-variant":
                    test["evidenceSha256"]=variant_ui.verify(variant_fixture(d/"recent-history-variant"),create=True)
                if test["script"]=="feedback-flow":
                    test["evidenceSha256"]=feedback_ui.verify(feedback_fixture(d/"feedback-flow"),create=True)
                if test["script"]=="alert-dialog-motion":
                    test["evidenceSha256"]=alert_motion_ui.verify(alert_motion_fixture(d/"alert-dialog-motion"),create=True)
                if test["script"]=="support-layout":
                    test["evidenceSha256"]=support_ui.verify(support_fixture(d/"support-layout"),create=True)
                if test["script"]=="document-actions":
                    test["evidenceSha256"]=document_ui.verify(document_fixture(d/"document-actions"),create=True)
                if test["script"]=="platform-directory-design":
                    test["evidenceSha256"]=directory_ui.verify(directory_fixture(d/"platform-directory-design"),create=True)
                if test["script"]=="parse-result-label":
                    test["evidenceSha256"]=parse_label_ui.verify(parse_label_fixture(d/"parse-result-label"),create=True)
            (d/"receipt.json").write_text(json.dumps(row))

    def test_no_test_lost_or_duplicated(self):
        ci.validate_plan()
        self.assertEqual(len(ci.ORIGINAL_REQUIRED),24)
        self.assertEqual(sum(len(v) for v in ci.SHARDS.values()),42)
        for group in ((),ci.SHARDS["navigation"][:-1],ci.SHARDS["navigation"]+("browser-finished-file",),("unknown",)):
            with self.assertRaises(ValueError):
                ci.validate_plan({**ci.SHARDS,"navigation":group})

    def test_terminal_ui_missing_or_tampered_evidence_rejected(self):
        for corruption in ("missing","screenshot","failed-check","missing-case"):
            with self.subTest(corruption=corruption),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                folder=root/"ci-browser-receipt-queue"/"local-engine-terminal-status"
                if corruption=="missing":(folder/"en-partial.png").unlink()
                elif corruption=="screenshot":
                    shot=folder/"en-partial.png";shot.write_bytes(shot.read_bytes()+b"changed")
                else:
                    path=folder/"report.json";rows=json.loads(path.read_text())
                    if corruption=="failed-check":rows[0]["checks"]["detail"]=False
                    else:rows.pop()
                    path.write_text(json.dumps(rows))
                with self.assertRaises((ValueError,OSError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_toast_ui_missing_or_tampered_evidence_rejected(self):
        for bad in ("missing","png","duplicate-post","missing-check"):
            with self.subTest(bad=bad),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                folder=root/"ci-browser-receipt-navigation"/"toast-interruption"
                shot=folder/"zh-parse-next-control.png"
                if bad=="missing":shot.unlink()
                elif bad=="png":shot.write_bytes(shot.read_bytes()+b"tampered")
                else:
                    path=folder/"report.json";rows=json.loads(path.read_text())
                    if bad=="duplicate-post":rows[0]["postCount"]=4
                    else:rows[0]["checks"].pop("retryFence")
                    path.write_text(json.dumps(rows))
                with self.assertRaises((ValueError,OSError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_advanced_evidence_rejects_raw_payload_font_and_screenshot_tampering(self):
        for fault in ('missing','data','small-font','no-payload','failure'):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                folder=root/'ci-browser-receipt-image-conversion'/'advanced-controls'
                shot=folder/'zh-language-entry.png'
                if fault=='missing':shot.unlink()
                elif fault=='data':shot.write_bytes(shot.read_bytes()+b'changed')
                else:
                    path=folder/'report.json';rows=json.loads(path.read_text())
                    if fault=='small-font':rows[0]['visual']['rows'][0]['font']=9
                    elif fault=='no-payload':rows[0]['singlePayload']=[]
                    else:rows[0]['checks']['commaEditing']=False
                    path.write_text(json.dumps(rows))
                with self.assertRaises((ValueError,OSError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_visual_receipts_never_recreate_manifest_or_accept_corrupt_files(self):
        # These are real on-disk structural mutations, not browser evidence.
        # The legacy four verifiers accepted all trailing PNG, repeated JSON
        # key, or symlink mutations with create=True and often rehashed them.
        def make_presentation(folder):
            presentation_fixture(folder)
            return presentation_ui.verify(folder,create=True)
        suites=((terminal_ui,make_terminal_fixture),(toast_ui,make_toast_fixture),
                (advanced_ui,make_advanced_fixture),(backtop_ui,backtop_fixture),
                (presentation_ui,make_presentation))
        faults=('valid-png-change','valid-report-change','png-crc','png-trailing',
                'png-missing-iend','duplicate-report-key','nonfinite-report',
                'report-symlink','png-symlink','manifest-symlink','duplicate-manifest-key')
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            for verifier,make in suites:
                fixture=base/verifier.__name__;good=make(fixture)
                original=(fixture/'manifest.json').read_bytes()
                # Idempotent initial-creation calls must read and match, not
                # overwrite even a valid pre-existing manifest.
                original_mtime=(fixture/'manifest.json').stat().st_mtime_ns
                self.assertEqual(verifier.verify(fixture,create=True),good)
                self.assertEqual((fixture/'manifest.json').read_bytes(),original)
                self.assertEqual((fixture/'manifest.json').stat().st_mtime_ns,original_mtime)
                for fault in faults:
                    with self.subTest(verifier=verifier.__name__,fault=fault):
                        root=base/'modified';shutil.copytree(fixture,root)
                        shot=min(root.glob('*.png'));report=root/'report.json';manifest=root/'manifest.json'
                        external=base/'external';watched=manifest
                        try:
                            if fault=='valid-png-change':
                                # Valid ancillary chunk plus correct CRC and
                                # original dimensions; old create=True could
                                # conceal altered but well-formed raw evidence.
                                data=shot.read_bytes();chunk=b'tEXt'+b'QA\0modified'
                                extra=struct.pack('>I',len(chunk)-4)+chunk+struct.pack('>I',zlib.crc32(chunk)&0xffffffff)
                                shot.write_bytes(data[:-12]+extra+data[-12:])
                                self.assertNotEqual(verifier.inspect(root),json.loads(original))
                            elif fault=='valid-report-change':
                                report.write_bytes(report.read_bytes()+b'\n')
                                self.assertNotEqual(verifier.inspect(root),json.loads(original))
                            elif fault=='png-crc':
                                data=shot.read_bytes();shot.write_bytes(data[:-1]+bytes([data[-1]^1]))
                            elif fault=='png-trailing':shot.write_bytes(shot.read_bytes()+b'extra')
                            elif fault=='png-missing-iend':shot.write_bytes(shot.read_bytes()[:-12])
                            elif fault=='duplicate-report-key':
                                report.write_text(report.read_text().replace('{','{"result":"PASS",',1))
                            elif fault=='nonfinite-report':
                                report.write_text(report.read_text().replace('{','{"invalidNumber":1e999,',1))
                            elif fault.endswith('-symlink'):
                                target={'report-symlink':report,'png-symlink':shot,'manifest-symlink':manifest}[fault]
                                target.rename(external);target.symlink_to(external)
                                if target==manifest:watched=external
                            else:
                                value=json.loads(manifest.read_text());key=next(iter(value))
                                manifest.write_text('{'+json.dumps(key)+':'+json.dumps(value[key])+','+manifest.read_text()[1:])
                            before=watched.read_bytes();stamp=watched.stat().st_mtime_ns
                            with self.assertRaises((ValueError,OSError)):
                                verifier.verify(root,create=True)
                            self.assertEqual(watched.read_bytes(),before)
                            self.assertEqual(watched.stat().st_mtime_ns,stamp)
                            # Invalid raw evidence is rejected before a fresh
                            # initial manifest can be created, too.
                            if fault in ('png-crc','png-trailing','png-missing-iend','duplicate-report-key','nonfinite-report','report-symlink','png-symlink'):
                                manifest.unlink()
                                with self.assertRaises((ValueError,OSError)):
                                    verifier.verify(root,create=True)
                                self.assertFalse(manifest.exists())
                        finally:
                            shutil.rmtree(root);external.unlink(missing_ok=True)
                alias=base/'root-symlink';alias.symlink_to(fixture,target_is_directory=True)
                with self.assertRaises((ValueError,OSError)):verifier.verify(alias,create=True)
                alias.unlink()

    def test_presentation_evidence_rejects_missing_case_and_tampered_screenshot(self):
        for fault in ("missing-row", "image", "manifest", "false-check"):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                folder=root/"ci-browser-receipt-collection"/"local-engine-presentation"
                if fault=="manifest":(folder/presentation_ui.MANIFEST).unlink()
                elif fault=="image":
                    shot=next(folder.glob("*.png"));shot.write_bytes(shot.read_bytes()+b"modified")
                else:
                    path=folder/"report.json";rows=json.loads(path.read_text())
                    if fault=="missing-row":rows.pop()
                    else:rows[0]["checks"][next(iter(rows[0]["checks"]))]=False
                    path.write_text(json.dumps(rows))
                with self.assertRaises((ValueError,OSError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_backtop_evidence_requires_exact_case_edge_and_manifest(self):
        for fault in ("missing-row", "edge", "manifest", "image"):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                folder=root/"ci-browser-receipt-navigation"/"back-to-top"
                if fault=="manifest":(folder/"manifest.json").unlink()
                elif fault=="image":
                    shot=next(folder.glob("*.png"));shot.write_bytes(shot.read_bytes()+b"modified")
                else:
                    path=folder/"report.json";rows=json.loads(path.read_text())
                    if fault=="missing-row":rows.pop()
                    else:rows[0]["edge"]["points"][-1]["hit"]=False
                    path.write_text(json.dumps(rows))
                with self.assertRaises((ValueError,OSError,AssertionError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_visual_system_evidence_is_mandatory_and_cannot_be_recreated(self):
        for fault in ("missing", "image", "report"):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                folder=root/"ci-browser-receipt-media"/"downloader-visual-system"
                if fault=="missing":(folder/"manifest.json").unlink()
                elif fault=="image":
                    shot=next(folder.glob("*.png"));shot.write_bytes(shot.read_bytes()+b"modified")
                else:
                    path=folder/"report.json";rows=json.loads(path.read_text());rows.pop();path.write_text(json.dumps(rows))
                with self.assertRaises((ValueError,OSError)):
                    ci.validate_receipts(root,IDENTITY,SHA)
                if fault!="missing":
                    with self.assertRaises((ValueError,OSError)):visual_ui.verify(folder,create=True)

    def test_navigation_motion_evidence_is_mandatory(self):
        for fault in ("missing", "image", "report"):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                folder=root/"ci-browser-receipt-navigation"/"navigation-motion"
                if fault=="missing":(folder/"manifest.json").unlink()
                elif fault=="image":
                    shot=next(folder.glob("*.png"));shot.write_bytes(shot.read_bytes()+b"modified")
                else:
                    path=folder/"report.json";rows=json.loads(path.read_text());rows[0]["normalHistory"]["focus"]=False;path.write_text(json.dumps(rows))
                with self.assertRaises((ValueError,OSError)):
                    ci.validate_receipts(root,IDENTITY,SHA)
                if fault!="missing":
                    with self.assertRaises((ValueError,OSError)):motion_ui.verify(folder,create=True)

    def test_workflows_cannot_mask_windows_native_test_failures(self):
        workflows=sorted((Path(__file__).resolve().parents[1]/".github/workflows").glob("*.y*ml"))
        self.assertGreater(len(workflows),100)
        errors=[f"{p.name}:{error}" for p in workflows for error in audit_windows_native_steps(p.read_text())]
        self.assertEqual(errors,[])

    def test_release_tag_verification_with_real_local_git(self):
        # Real local bare Git repository; no protected remote operations.
        script=Path(__file__).resolve().parent/"verify-release-tag.py"
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp);repo=home/"source";remote=home/"origin.git";repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git",*args],cwd=repo,text=True,stderr=subprocess.STDOUT).strip()
            git("init","-q");git("config","user.name","Fixture")
            git("config","user.email","fixture@example.invalid")
            (repo/"fixture.txt").write_text("first");git("add","fixture.txt");git("commit","-qm","first");old=git("rev-parse","HEAD")
            (repo/"fixture.txt").write_text("second");git("commit","-qam","second");head=git("rev-parse","HEAD")
            subprocess.run(["git","init","-q","--bare",str(remote)],check=True)
            git("remote","add","origin",str(remote))
            def verify(tag,sha=head,*extra):
                return subprocess.run([sys.executable,str(script),tag,sha,*extra],cwd=repo,text=True,capture_output=True)
            self.assertEqual(verify("local-engine-v1.0.0",head,"--allow-missing").stdout.strip(),"missing")
            self.assertNotEqual(verify("local-engine-v1.0.0").returncode,0)
            for tag,args in (("local-engine-v1.0.1",("local-engine-v1.0.1",head)),
                             ("local-engine-v1.0.2",("-a","local-engine-v1.0.2",head,"-m","fixture")),
                             ("local-engine-v1.0.3",("local-engine-v1.0.3",old))):
                git("tag",*args);git("push","origin",f"refs/tags/{tag}:refs/tags/{tag}")
            for tag in ("local-engine-v1.0.1","local-engine-v1.0.2"):
                result=verify(tag);self.assertEqual((result.returncode,result.stdout.strip()),(0,"verified"),result.stderr)
            self.assertNotEqual(verify("local-engine-v1.0.3").returncode,0)
            self.assertNotEqual(verify("local-engine-v1.0.3",old).returncode,0)
            self.assertNotEqual(verify("invalid/release").returncode,0)
            git("remote","set-url","origin",str(home/"missing.git"))
            self.assertNotEqual(verify("local-engine-v1.0.1").returncode,0)

    def test_windows_native_guard_contract(self):
        bad="""jobs:
  qa:
    runs-on: windows-latest
    steps:
      - name: Test
        run: |
          python first.py
          python second.py
"""
        self.assertEqual(len(audit_windows_native_steps(bad)),1)
        self.assertEqual(audit_windows_native_steps(bad.replace("          python first.py","          python first.py\n          if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }")),[])
        self.assertEqual(audit_windows_native_steps(bad.replace("        run: |","        shell: bash\n        run: |")),[])
        self.assertEqual(audit_windows_native_steps(bad.replace("          python first.py","          $ErrorActionPreference = 'Stop'\n          $PSNativeCommandUseErrorActionPreference = $true\n          python first.py")),[])
        self.assertEqual(len(audit_windows_native_steps(bad.replace("          python first.py","          $ErrorActionPreference = 'Stop'\n          python first.py"))),1)

    def test_windows_native_guard_is_immediate_and_unconditional(self):
        prefix="""jobs:
  qa:
    runs-on: windows-latest
    steps:
      - name: Test
        run: |
"""
        def audit(*lines):
            return audit_windows_native_steps(prefix+"\n".join("          "+line for line in lines))
        guard="if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }"
        self.assertTrue(audit("python first.py","git status",guard,"python second.py"))
        self.assertTrue(audit("if ($false) {", "  $ErrorActionPreference = 'Stop'",
                              "  $PSNativeCommandUseErrorActionPreference = $true", "}",
                              "python first.py", "python second.py"))
        self.assertTrue(audit("$ErrorActionPreference = 'Stop'", "$PSNativeCommandUseErrorActionPreference = $true",
                              "python first.py", "$PSNativeCommandUseErrorActionPreference = $false",
                              "python second.py", "python third.py"))
        self.assertEqual(audit("python first.py",guard,"python second.py"),[])
        self.assertEqual(audit("python first.py; "+guard,"python second.py"),[])
        self.assertEqual(audit("python -m py_compile `", "  first.py `", "  second.py",
                               "if ($LASTEXITCODE -ne 0) {", "  throw 'compile failed'", "}",
                               "python second.py"),[])
        self.assertEqual(audit("$ErrorActionPreference = 'Stop'", "$PSNativeCommandUseErrorActionPreference = $true",
                               "python -m py_compile `", "  first.py `", "  second.py", "python second.py"),[])

    def test_workflow_env_context_without_runner_and_no_case_collisions(self):
        root=Path(__file__).resolve().parents[1]/".github/workflows"
        workflows=sorted([*root.glob("*.yml"),*root.glob("*.yaml")])
        self.assertTrue(workflows)
        errors=[f"{p.name}:{error}" for p in workflows for error in audit_env_blocks(p.read_text())]
        self.assertFalse(errors,"\n".join(errors))
        # Synthetic invalid fixtures ensure this low-cost guard is not inert.
        invalid="""jobs:
  demo:
    env:
      EVIDENCE: ${{ runner.temp }}/qa
      PATH: one
      path: two
    steps:
      - name: okay
        env:
          EVIDENCE: ${{ runner.temp }}/qa
"""
        self.assertEqual(len(audit_env_blocks(invalid)),2)
        step="""jobs:
  demo:
    steps:
      - env:
          EVIDENCE: ${{ runner.temp }}/qa
        run: echo ok
"""
        self.assertEqual(audit_env_blocks(step),[])

    def test_dead_proxy_cannot_block_checkout_or_dependency_setup(self):
        root="env:\n  HTTPS_PROXY: 'http://127.0.0.1:9'\njobs:\n  demo:\n    steps:\n      - uses: actions/checkout@v4\n"
        job="jobs:\n  demo:\n    env:\n      all_proxy: http://localhost:9 # isolate test only\n    steps:\n      - uses: actions/checkout@v4\n"
        step="jobs:\n  demo:\n    steps:\n      - uses: actions/checkout@v4\n      - env:\n          HTTP_PROXY: http://127.0.0.1:9\n        run: python owned_fixture.py\n"
        for bad in (root,job):
            errors=audit_env_blocks(bad)
            self.assertEqual(len(errors),1)
            self.assertIn("step-scoped",errors[0])
        self.assertEqual(audit_env_blocks(step),[])
        self.assertEqual(audit_env_blocks(job.replace(":9 #",":9000 #")),[])

    def test_named_required_gate_and_exact_matrix_status_contract(self):
        # Check the conventional CI workflow skeleton and execute the actual
        # status gate, not a mock of the success predicate.
        whole=(Path(__file__).resolve().parents[1]/".github/workflows/ci.yml").read_text()
        validate=whole[whole.index("  validate:\n"):whole.index("  codeql:\n")]
        self.assertIn("    name: validate\n",validate)
        self.assertIn("    if: ${{ always() }}\n",validate)
        self.assertIn("    needs: [native-policy, web-build, browser-shards]\n",validate)
        self.assertNotIn("continue-on-error:",whole)
        matrix=re.search(r"^        shard: \[([^\n]+)\]$",whole,re.M)
        self.assertIsNotNone(matrix)
        self.assertEqual([x.strip() for x in matrix[1].split(",")],list(ci.SHARDS))
        for required in ("run --shard", "verify --evidence"):
            self.assertIn(required,whole)
        guard=re.search(r"- name: Reject any non-successful upstream group\n        run: \|\n((?:          [^\n]+\n)+)",validate)
        self.assertIsNotNone(guard)
        script="\n".join(line[10:] for line in guard[1].splitlines())
        names=("NATIVE_RESULT","WEB_RESULT","BROWSER_RESULT")
        for values in product(("success","failure","cancelled","skipped"),repeat=3):
            result=subprocess.run(["bash","-c",script],env={**os.environ,**dict(zip(names,values))},capture_output=True)
            self.assertEqual(result.returncode==0,values==("success",)*3,values)

    def test_nonlocal_origins_never_run(self):
        for u in ("https://example.invalid","http://example.invalid","http://user@localhost","http://localhost/path"):
            with self.assertRaises(ValueError):ci.check_origin(u)

    def test_failure_and_timeout_are_not_receipt_success(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);(root/"scripts").mkdir()
            group=ci.SHARDS["image-conversion"]
            for item in group:(root/"scripts"/f"{item}-smoke.py").write_text("# fixture")
            called=[]
            def run(args,**kw):
                called.append(args[1])
                if len(called)==2:raise subprocess.TimeoutExpired(args,300)
                if "--evidence" in args:
                    folder=Path(args[args.index("--evidence")+1])
                    if args[1]=="scripts/document-actions-smoke.py":document_fixture(folder)
                    else:make_advanced_fixture(folder)
                return subprocess.CompletedProcess(args,5 if len(called)==1 else 0)
            r=ci.perform_shard(root,"image-conversion","http://127.0.0.1:8787",IDENTITY,SHA,executor=run,evidence_root=root/"out")
            self.assertEqual([row["exitCode"] for row in r["tests"]],[5,124,0,0,0])
            self.assertEqual(len(called),5)
            self.assertEqual(called,[f"scripts/{item}-smoke.py" for item in group])
            self.assertEqual(r["tests"][-1]["evidenceSha256"],document_ui.verify(root/"out"/"document-actions"))

    def test_receipts_strictly_require_every_shard_and_each_test_success(self):
        for case in ("ok","missing","unexpected","failed","cancelled","skip","wrong-sha","wrong-tree","dirty","zero-trackedChanges","duplicate","short"):
            with self.subTest(case=case),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                shard=root/"ci-browser-receipt-media";p=shard/"receipt.json";r=json.loads(p.read_text())
                if case=="missing":shutil.rmtree(shard)
                elif case=="unexpected":(root/"ci-browser-receipt-extra").mkdir()
                elif case!="ok":
                    if case=="failed":r["tests"][0]["exitCode"]=1
                    elif case=="cancelled":r["tests"][0]["exitCode"]=-15
                    elif case=="skip":r["tests"][0]["exitCode"]="skipped"
                    elif case=="wrong-sha":r["bundleSha"]="4"*64
                    elif case=="wrong-tree":r["build"]["tree"]="5"*40
                    elif case=="dirty":r["build"]["trackedChanges"]=True
                    elif case=="zero-trackedChanges":r["build"]["trackedChanges"]=0
                    elif case=="duplicate":r["tests"][0]=r["tests"][1]
                    elif case=="short":r["tests"].pop()
                    p.write_text(json.dumps(r))
                if case=="ok":self.assertEqual(len(ci.validate_receipts(root,IDENTITY,SHA)),42)
                else:
                    with self.assertRaises((ValueError,FileNotFoundError)):ci.validate_receipts(root,IDENTITY,SHA)

    def test_batch_visual_raw_receipt_is_mandatory(self):
        for fault in ("missing", "modified-csv", "wrong-shard-hash"):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                shard=root/"ci-browser-receipt-queue";folder=shard/"batch-workbench-visual"
                if fault=="missing":(folder/"manifest.json").unlink()
                elif fault=="modified-csv":(folder/"en-receipt.csv").write_text("wrong")
                else:
                    p=shard/"receipt.json";rec=json.loads(p.read_text())
                    next(r for r in rec["tests"] if r["script"]=="batch-workbench-visual")["evidenceSha256"]="9"*64;p.write_text(json.dumps(rec))
                with self.assertRaises((ValueError,AssertionError,FileNotFoundError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_recent_history_raw_receipt_is_mandatory(self):
        for fault in ("missing", "modified-report", "wrong-shard-hash"):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                shard=root/"ci-browser-receipt-navigation";folder=shard/"recent-history-visual"
                if fault=="missing":(folder/"manifest.json").unlink()
                elif fault=="modified-report":(folder/"report.json").write_text("{}")
                else:
                    p=shard/"receipt.json";rec=json.loads(p.read_text())
                    next(r for r in rec["tests"] if r["script"]=="recent-history-visual")["evidenceSha256"]="9"*64;p.write_text(json.dumps(rec))
                with self.assertRaises((ValueError,AssertionError,FileNotFoundError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_recent_history_variant_raw_receipt_is_mandatory(self):
        for fault in ("missing", "modified-report", "wrong-shard-hash"):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                shard=root/"ci-browser-receipt-navigation";folder=shard/"recent-history-variant"
                if fault=="missing":(folder/"manifest.json").unlink()
                elif fault=="modified-report":(folder/"report.json").write_text("{}")
                else:
                    p=shard/"receipt.json";rec=json.loads(p.read_text())
                    next(r for r in rec["tests"] if r["script"]=="recent-history-variant")["evidenceSha256"]="9"*64;p.write_text(json.dumps(rec))
                with self.assertRaises((ValueError,AssertionError,FileNotFoundError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_feedback_flow_raw_receipt_is_mandatory(self):
        for fault in ("missing", "modified-report", "wrong-shard-hash"):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                shard=root/"ci-browser-receipt-navigation";folder=shard/"feedback-flow"
                if fault=="missing":(folder/"manifest.json").unlink()
                elif fault=="modified-report":(folder/"report.json").write_text("{}")
                else:
                    p=shard/"receipt.json";rec=json.loads(p.read_text())
                    next(r for r in rec["tests"] if r["script"]=="feedback-flow")["evidenceSha256"]="9"*64;p.write_text(json.dumps(rec))
                with self.assertRaises((ValueError,AssertionError,FileNotFoundError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_alert_dialog_motion_raw_receipt_is_mandatory(self):
        for fault in ("missing", "modified-report", "wrong-shard-hash"):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                shard=root/"ci-browser-receipt-navigation";folder=shard/"alert-dialog-motion"
                if fault=="missing":(folder/"manifest.json").unlink()
                elif fault=="modified-report":(folder/"report.json").write_text("{}")
                else:
                    p=shard/"receipt.json";rec=json.loads(p.read_text())
                    next(r for r in rec["tests"] if r["script"]=="alert-dialog-motion")["evidenceSha256"]="9"*64;p.write_text(json.dumps(rec))
                with self.assertRaises((ValueError,AssertionError,FileNotFoundError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_support_layout_raw_receipt_is_mandatory(self):
        for fault in ("missing", "modified-report", "wrong-shard-hash"):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                shard=root/"ci-browser-receipt-audio";folder=shard/"support-layout"
                if fault=="missing":(folder/"manifest.json").unlink()
                elif fault=="modified-report":(folder/"report.json").write_text("{}")
                else:
                    p=shard/"receipt.json";rec=json.loads(p.read_text())
                    next(r for r in rec["tests"] if r["script"]=="support-layout")["evidenceSha256"]="9"*64;p.write_text(json.dumps(rec))
                with self.assertRaises((ValueError,AssertionError,FileNotFoundError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_document_actions_raw_receipt_is_mandatory(self):
        for fault in ("missing", "modified-report", "wrong-file", "wrong-shard-hash"):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                shard=root/"ci-browser-receipt-image-conversion";folder=shard/"document-actions"
                if fault=="missing":(folder/"manifest.json").unlink()
                elif fault=="modified-report":(folder/"report.json").write_text("{}")
                elif fault=="wrong-file":next(folder.glob("*.txt")).write_bytes(b"changed document")
                else:
                    p=shard/"receipt.json";rec=json.loads(p.read_text())
                    next(r for r in rec["tests"] if r["script"]=="document-actions")["evidenceSha256"]="9"*64;p.write_text(json.dumps(rec))
                with self.assertRaises((ValueError,AssertionError,FileNotFoundError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_parse_result_label_raw_receipt_is_mandatory(self):
        for fault in ("missing", "modified-status", "modified-screenshot", "wrong-shard-hash"):
            with self.subTest(fault=fault),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                shard=root/"ci-browser-receipt-audio";folder=shard/"parse-result-label"
                if fault=="missing":(folder/"manifest.json").unlink()
                elif fault=="modified-status":
                    p=folder/"report.json";rows=json.loads(p.read_text());rows[0]["cases"][0]["actual"]="Successfully parsed · Web Video";p.write_text(json.dumps(rows))
                elif fault=="modified-screenshot":
                    shot=next(folder.glob("*.png"));shot.write_bytes(shot.read_bytes()+b"changed")
                else:
                    p=shard/"receipt.json";rec=json.loads(p.read_text())
                    next(r for r in rec["tests"] if r["script"]=="parse-result-label")["evidenceSha256"]="9"*64;p.write_text(json.dumps(rec))
                with self.assertRaises((ValueError,AssertionError,FileNotFoundError)):
                    ci.validate_receipts(root,IDENTITY,SHA)

    def test_audio_manifest_and_raw_artifacts_are_mandatory(self):
        for case in ("ok","missing-audio-shard","missing-manifest","missing-png","bad-png","missing-mp3","changed-mp3","duplicate-case","ranged-request","unexpected-engine","wrong-duration","wrong-receipt-hash","missing-evidence-hash"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root)
                shard=root/"ci-browser-receipt-audio";folder=shard/"audio-completeness";p=folder/"report.json"
                if case=="missing-audio-shard":shutil.rmtree(shard)
                elif case=="missing-manifest":(folder/audio.MANIFEST).unlink()
                elif case=="missing-png":(folder/"en-denied.png").unlink()
                elif case=="bad-png":(folder/"en-denied.png").write_bytes(b"\x89PNG\r\n\x1a\ntruncated")
                elif case=="missing-mp3":(folder/"en-full.mp3").unlink()
                elif case=="changed-mp3":
                    f=folder/"en-full.mp3";f.write_bytes(b"x"*f.stat().st_size)
                elif case in ("wrong-receipt-hash","missing-evidence-hash"):
                    q=shard/"receipt.json";r=json.loads(q.read_text())
                    if case=="wrong-receipt-hash":r["tests"][0]["evidenceSha256"]="9"*64
                    else:r["tests"][0].pop("evidenceSha256")
                    q.write_text(json.dumps(r))
                elif case!="ok":
                    r=json.loads(p.read_text());denied=next(x for x in r["cases"] if x["case"]=="denied")
                    if case=="duplicate-case":r["cases"][0]=r["cases"][1]
                    elif case=="ranged-request":denied["calls"][0]["range"]="bytes=0-1"
                    elif case=="unexpected-engine":denied["core_requests"]=1
                    elif case=="wrong-duration":next(x for x in r["cases"] if x["case"]=="full")["downloads"][0]["duration_seconds"]=1.9
                    p.write_text(json.dumps(r))
                if case=="ok":self.assertEqual(len(ci.validate_receipts(root,IDENTITY,SHA)),42)
                else:
                    with self.assertRaises((ValueError,AssertionError,FileNotFoundError)):
                        ci.validate_receipts(root,IDENTITY,SHA)

    def test_audio_executor_zero_exit_without_raw_evidence_fails(self):
        for present in (False, True):
            with self.subTest(present=present),tempfile.TemporaryDirectory() as name:
                root=Path(name);(root/"scripts").mkdir()
                for item in ci.SHARDS["audio"]:(root/"scripts"/f"{item}-smoke.py").write_text("# fixture")
                output=root/"out";output.mkdir()
                calls=[]
                def run(args,**_kw):
                    calls.append(args)
                    if present:
                        folder=Path(args[args.index("--evidence")+1])
                        if args[1]=="scripts/support-layout-smoke.py":support_fixture(folder)
                        elif args[1]=="scripts/parse-result-label-smoke.py":parse_label_fixture(folder)
                        else:
                            make=make_audio_state_fixture if "audio-dialog-state" in args[1] else make_audio_fixture
                            make(folder,manifest=False)
                    return subprocess.CompletedProcess(args,0)
                with patch.object(audio,"probe_media") as probe, patch.object(audio_state,"probe_media") as probe_state:
                    result=ci.perform_shard(root,"audio","http://localhost:8787",IDENTITY,SHA,executor=run,evidence_root=output)
                    self.assertEqual(len(calls),4)
                    self.assertEqual([row["script"] for row in result["tests"]],list(ci.SHARDS["audio"]))
                    for call,row in zip(calls,result["tests"]):
                        self.assertIn("--evidence",call)
                        self.assertEqual(row["exitCode"],0 if present else 1)
                        self.assertEqual("evidenceSha256" in row,present)
                    self.assertEqual(probe.call_count,3 if present else 0)
                    self.assertEqual(probe_state.call_count,5 if present else 0)

    def test_audio_state_cannot_be_omitted_or_replayed(self):
        for case in ("ok","missing-state","no-screenshot","no-merge","extra-output","third-request","missing-locale","wrong-close","wrong-error","missing-error-shot","wrong-repeat","state-hash"):
            with self.subTest(case=case),tempfile.TemporaryDirectory() as name:
                root=Path(name);self.make_receipts(root);shard=root/"ci-browser-receipt-audio";state=shard/"audio-dialog-state"
                p=state/"report.json"
                if case=="missing-state":shutil.rmtree(state)
                elif case=="no-screenshot":(state/"toolbar-fresh-reopen.png").unlink()
                elif case=="no-merge":(state/"local-merge.mp4").unlink()
                elif case=="missing-error-shot":(state/"ru-localized-error.png").unlink()
                elif case=="extra-output":(state/"stale.mp3").write_bytes(b"stale")
                elif case=="state-hash":
                    q=shard/"receipt.json";r=json.loads(q.read_text());r["tests"][1]["evidenceSha256"]="9"*64;q.write_text(json.dumps(r))
                elif case!="ok":
                    r=json.loads(p.read_text());en=next(x for x in r["cases"] if x["locale"]=="en")
                    if case=="third-request":en["remote_requests"]=3
                    elif case=="missing-locale":r["cases"].pop()
                    elif case=="wrong-close":r["cases"][0]["close"]="wrong"
                    elif case=="wrong-error":r["cases"][1]["generic_error"]="Wrong"
                    elif case=="wrong-repeat":en["downloads"][1]["sha256"]="9"*64
                    p.write_text(json.dumps(r))
                if case=="ok":self.assertEqual(len(ci.validate_receipts(root,IDENTITY,SHA)),42)
                else:
                    with self.assertRaises((ValueError,AssertionError,FileNotFoundError)):
                        ci.validate_receipts(root,IDENTITY,SHA)

    def test_clean_build_archive_is_exact_and_no_overwrite_or_tamper(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);repo,info=self.make_repo(root)
            archive=root/"bundle.tar.gz";digest=ci.write_bundle(repo,archive)
            self.assertEqual(ci.sha256(archive),digest)
            with self.assertRaises(ValueError): ci.unpack_bundle(repo,archive,digest)
            shutil.rmtree(repo/"dist")
            with self.assertRaises(ValueError): ci.unpack_bundle(repo,archive,"a"*64)
            self.assertFalse((repo/"dist").exists())
            self.assertEqual(ci.unpack_bundle(repo,archive,digest),info)
            self.assertEqual((repo/"dist/client/test.txt").read_bytes(),b"generated local fixture")
            (repo/"README").write_text("dirty")
            with self.assertRaises(ValueError):ci.verify_build_info(repo,repo/"dist/client/build-info.json")

    def test_archive_refuses_escape_and_links(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);repo,_=self.make_repo(root);shutil.rmtree(repo/"dist")
            for case in ("escape","symlink","duplicate"):
                archive=root/(case+".tgz")
                with tarfile.open(archive,"w:gz") as f:
                    if case=="escape":
                        t=tarfile.TarInfo("dist/../../outside");t.size=1;f.addfile(t,io.BytesIO(b"x"))
                    elif case=="symlink":
                        t=tarfile.TarInfo("dist/link");t.type=tarfile.SYMTYPE;t.linkname="../outside";f.addfile(t)
                    else:
                        for _ in range(2):
                            t=tarfile.TarInfo("dist/dup");t.size=1;f.addfile(t,io.BytesIO(b"x"))
                with self.assertRaises(ValueError):ci.unpack_bundle(repo,archive,ci.sha256(archive))
                self.assertFalse((repo/"dist").exists())
                self.assertFalse((root/"outside").exists())

if __name__=="__main__":unittest.main()
