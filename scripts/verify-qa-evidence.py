"""Check the consistency of controlled QA screenshot receipts.

This is not independent proof of UI success: the actual browser tests and
their assertions must also run, against the verified clean build.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import struct
import zlib
from pathlib import Path


def outcomes(passed, rejected=()):
    return {**dict.fromkeys(passed, "PASS"), **dict.fromkeys(rejected, "EXPECTED_REJECTION")}


EXPECTED = {
    "media": {
        "hls-default-audio": outcomes(("final-default","final-explicit","final-audio-off"),("final-denied","final-partial","final-ambiguous","final-missing","final-inband-missing","final-inband-missing-off","raw-external","raw-missing")),
        "hls-container": outcomes(("ts", "fmp4", "ts-whole-206"), ("ts-mismatch", "map-mismatch", "fragment-mismatch", "wrong-range", "ts-partial-206", "child-partial-206")),
        "hls-range": outcomes(("right","whole-206"), ("wrong", "ignored", "hidden", "short", "malformed", "malformed-offset", "partial-whole-206")),
        "video-export": outcomes(("muxed-direct", "muxed-job", "separate-match", "full-206", "retry-complete"),
          ("separate-short", "direct-denial", "resolver-denial", "transport-unknown", "resolver-get-unknown",
           "resolver-private-url", "resolver-source-url", "resolver-nested-denial", "partial-206",
           "partial-200", "opaque-range", "corrupt-200", "error-document")),
        "parser-refusal": outcomes(("ordinary-unsupported",), ("http-429-html", "http-429-masked",
           "http-403-html", "http-401-json", "body-rate-limited", "wrapped-status", "wrapped-success")),
    },
    "converter": {
        "image-layout": outcomes(("desktop-downloads", *(locale+"-320" for locale in ("en","zh","zh-tw","ja","es","ru")))),
        "image-layout-downloads": outcomes(tuple(f"download-{i:02d}" for i in range(1,20))),
    },
}


def hex_digest(value, length):
    return isinstance(value, str) and re.fullmatch(f"[0-9a-f]{{{length}}}", value) is not None


def positive(value):
    return type(value) is int and value > 0


def png_dimensions(data: bytes) -> tuple[int, int]:
    """Validate chunk bounds/CRCs and screenshot dimensions without Pillow."""
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    offset = 8
    dims = None
    idat = False
    while offset + 12 <= len(data):
        length = struct.unpack_from(">I", data, offset)[0]
        end = offset + length + 12
        assert end <= len(data)
        kind = data[offset+4:offset+8]
        payload = data[offset+8:end-4]
        assert zlib.crc32(kind+payload) & 0xffffffff == struct.unpack_from(">I",data,end-4)[0]
        if kind == b"IHDR":
            assert offset == 8 and length == 13
            dims = struct.unpack_from(">II", payload)
            assert all(positive(n) for n in dims)
        elif kind == b"IDAT":
            idat = idat or bool(payload)
        elif kind == b"IEND":
            assert length == 0 and end == len(data) and dims and idat
            return dims
        offset = end
    raise AssertionError("Incomplete PNG")


def verify_checks(suite, case, outcome, checks):
    assert isinstance(checks, dict)
    if suite == "hls-default-audio":
        assert EXPECTED["media"][suite].get(case)==outcome
        required=["master.m3u8"]+([] if case.startswith("raw-") else ["video/child.m3u8","video/v.ts"])
        if case in ("final-default","final-partial"): required+=["audio/default.m3u8","audio/tracks/silence.ts"]
        if case=="final-denied": required+=["audio/default.m3u8"]
        if case=="final-explicit": required+=["explicit.ts"]
        assert checks.get("mediaRequests")==required and checks.get("pageErrors")==0
        if outcome=="PASS":
            assert checks.get("downloads")==1 and checks.get("fullDecode") is True and positive(checks.get("bytes")) and hex_digest(checks.get("sha256"),64)
            assert checks.get("fullVideoSha256")=="8ea21d32a2b137fa64b10c928a59f1046d2c776b02a10ef9db91699ab63da3fc"
            streams=checks["streams"]; assert len(streams)==(1 if case=="final-audio-off" else 2)
            assert streams[0]["codec_name"]=="h264" and streams[0]["nb_frames"]=="8" and float(streams[0]["duration"])==1
            if case=="final-audio-off":assert checks.get("fullPcmSha256") is None
            else:assert checks["fullPcmSha256"]==hashlib.sha256(bytes(98304)).hexdigest() and streams[1]["codec_name"]=="aac" and streams[1]["sample_rate"]=="48000" and abs(float(streams[1]["duration"])-1.024)<0.002
        else:
            assert checks.get("downloads")==0 and checks.get("retryAvailable") is True
    elif suite in ("hls-container","hls-range","video-export"):
        assert checks.get("pageErrors") == 0
        if outcome == "PASS":
            assert positive(checks.get("bytes")) and hex_digest(checks.get("sha256"),64) and checks.get("fullDecode") is True
            if suite == "hls-container":
                assert checks.get("actualDownload") is True and checks.get("container")
            elif suite == "video-export":
                assert checks.get("downloads") == 1 and [s.get("codec_type") for s in checks.get("streams",[])] == ["video","audio"]
            else:
                assert checks.get("downloads") == 1
        else:
            assert checks.get("downloads") == 0
        if suite == "hls-container" and case == "child-partial-206":
            assert checks.get("childRequests") == 1 and checks.get("requests") == 0 and checks.get("retryAvailable") is True
        if suite == "hls-container" and case == "ts-partial-206":
            assert checks.get("requests") == 1 and checks.get("retryAvailable") is True
        if suite == "hls-range" and case in ("whole-206","partial-whole-206"):
            assert checks.get("requests") == 1
        if suite == "video-export":
            assert positive(checks.get("requestCount"))
            if case == "retry-complete":
                assert checks.get("retryClearedFailure") is True and checks.get("exactAttempts")==2
    elif suite == "parser-refusal":
        fallback = outcome == "PASS"
        calls = checks.get("parserCalls")
        assert isinstance(calls,list) and calls[:1]==["document"] and ("next-parser" in calls)==fallback
        assert checks.get("fakeResult")==0 and checks.get("expectedFallback") is fallback
    elif suite == "image-layout-downloads":
        assert checks.get("actualDownload") is True and checks.get("matchesBrowserBlob") is True
        assert positive(checks.get("bytes")) and hex_digest(checks.get("sha256"),64) and checks.get("filename")
    elif suite == "image-layout":
        assert checks.get("uploads")==checks.get("pageErrors")==0
        if case == "desktop-downloads":
            assert checks.get("desktopDownloads")==13 and checks.get("actualPixelChecks") is True and checks.get("cancelRetry") is True
        else:
            assert checks.get("actualDownload") is True and hex_digest(checks.get("pixelSha256"),64)
    else:
        raise AssertionError(f"Unexpected suite {suite}")


def verify_batch(root: Path) -> int:
    """Validate the batch script's explicit real UI results and original PNGs."""
    locales = {"en","zh","zh-tw","ja","es","ru"}
    records = []
    for mode in ("normal","read","quota","noop"):
        path = root / ("batch-green.json" if mode=="normal" else f"batch-green-{mode}.json")
        rows = json.loads(path.read_text())
        expected = {(locale,width) for locale in locales for width in (390,1366)} if mode=="normal" else {(locale,390) for locale in ("zh","en")}
        assert len(rows)==len(expected) and {(r["locale"],r["width"]) for r in rows}==expected
        for row in rows:
            prefix=f'{row["locale"]}-{row["width"]}-green'
            assert row["result"]=="PASS"
            if mode=="normal":
                assert row["posts"]==2
                wanted=[prefix+ending+".png" for ending in ("-home","-lost-receipt","-protected","-reload-protected")]
                assert row["screens"]==wanted
            else:
                assert row["posts"]==0 and row["storageFailure"]==mode
                wanted=[f"{prefix}-{mode}-storage-blocked.png"]
                assert row["screens"]==wanted[0]
            for name in wanted:
                png=(root/name).read_bytes()
                assert png_dimensions(png)==(row["width"],844)
                records.append({"file":name,"sha256":hashlib.sha256(png).hexdigest(),"locale":row["locale"],"width":row["width"],"mode":mode})
    (root/"batch-screenshot-hashes.json").write_text(json.dumps(records,indent=2)+"\n")
    return len(records)


def verify_readiness(root: Path) -> int:
    rows=json.loads((root/"separate-readiness.json").read_text())
    expected={(locale,width) for locale in ("zh","en","zh-tw","ja","es","ru") for width in (390,1366)}
    assert len(rows)==len(expected) and {(r["locale"],r["width"]) for r in rows}==expected
    records=[]
    for row in rows:
        assert row["result"]=="PASS" and row["playback"]=="actual generated silent audio track only" and row["engine"]=="partial then confirmed ready"
        prefix=f'{row["locale"]}-{row["width"]}-separate'
        wanted=[prefix+"-"+part+".png" for part in ("engine-partial","engine-ready","notice","audio")]
        assert row["screens"]==wanted
        for name in wanted:
            png=(root/name).read_bytes()
            assert png_dimensions(png)==(row["width"],844)
            records.append({"file":name,"sha256":hashlib.sha256(png).hexdigest(),"locale":row["locale"],"width":row["width"]})
    (root/"readiness-screenshot-hashes.json").write_text(json.dumps(records,indent=2)+"\n")
    return len(records)


def verify(root: Path, suite: str) -> int:
    build = json.loads((root / "build-info.json").read_text())
    assert hex_digest(build.get("commit"),40) and hex_digest(build.get("tree"),40) and build.get("trackedChanges") is False, build
    if suite in ("batch","readiness"):
        total = verify_batch(root) if suite=="batch" else verify_readiness(root)
        print(f"{suite}: {total} consistent screenshots; build {build['commit']}")
        return total
    total = 0
    for name, expected in EXPECTED[suite].items():
        folder = root / name
        rows = list(folder.glob("*.json"))
        pictures = list(folder.glob("*.png"))
        assert {p.stem for p in rows} == {p.stem for p in pictures} == set(expected), (name, sorted(p.stem for p in rows), sorted(expected))
        if name=="hls-default-audio":
            assert {p.stem for p in folder.glob("*.mp4")}=={k for k,v in expected.items() if v=="PASS"}
        for path in rows:
            row = json.loads(path.read_text())
            assert row["case"] == path.stem and row["suite"] == name
            assert row["outcome"] == expected[path.stem], row
            verify_checks(name,path.stem,row["outcome"],row["checks"])
            if name=="hls-default-audio" and row["outcome"]=="PASS":
                actual=path.with_suffix(".mp4").read_bytes()
                assert row["checks"]["bytes"]==len(actual) and row["checks"]["sha256"]==hashlib.sha256(actual).hexdigest()
            viewport = row["viewport"]
            assert positive(viewport["width"]) and positive(viewport["height"])
            assert row["screenshot"] == path.stem + ".png"
            png = (folder / row["screenshot"]).read_bytes()
            assert hashlib.sha256(png).hexdigest() == row["screenshotSha256"]
            assert png_dimensions(png)==(viewport["width"],viewport["height"])
            total += 1
    if suite == "media":
        # The audio regression retains raw downloaded bytes and screenshots,
        # not generic qa_evidence pairs. Check their independent manifest.
        from audio_completeness_evidence import EXPECTED as AUDIO_CASES, verify as verify_audio
        verify_audio(root / "audio-completeness")
        total += len(AUDIO_CASES)
    print(f"{suite}: {total} consistent screenshot receipts; build {build['commit']}")
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--suite", choices=(*EXPECTED,"batch","readiness"), required=True)
    args = parser.parse_args()
    verify(args.root, args.suite)
