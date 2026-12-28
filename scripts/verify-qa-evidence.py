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
        "hls-container": outcomes(("ts", "fmp4"), ("ts-mismatch", "map-mismatch", "fragment-mismatch", "wrong-range")),
        "hls-range": outcomes(("right",), ("wrong", "ignored", "hidden", "short", "malformed", "malformed-offset")),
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
    if suite in ("hls-container","hls-range","video-export"):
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
        if suite == "video-export":
            assert positive(checks.get("requestCount"))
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


# Frozen from both actual desktop/mobile reports. The sorted key digest binds
# the exact assertion ID inventory, not only a count of arbitrary green keys.
COLLECTION_EXPORT_CHECKS = (143, "e91740c70042bbcf2193f264ef5dc08b685496624f281cc5ac2d3b4b682d8eda")
COLLECTION_NATIVE_CHECKS = (52, "5b65a77491c5f3fed1f597ae150ef90edf46c1e82dc3dedd4827e100047bf283")
COLLECTION_ROW_CORE_CHECKS = (47, "e2a182c5fe43221edc2321f53cb5c4942b0440a287f5d1c89cdc684805c30f39")
COLLECTION_ROW_EXPANDED_CHECKS = (99, "d9675f3b2d7581012e2923b3910947616da80b802a1270f3d402d3dd015eb3e0")
COLLECTION_ALERT_CHECKS = (28, "75751f1a6dbbcffa9109b6043be9fe77df6cb4e88e911199da1c98d9c8c26507")
COLLECTION_ALERT_TEXT = "无法确认此条目的下载来源，未发起下载。请重新解析原链接。"


def verify_check_inventory(checks, expected):
    assert isinstance(checks, dict) and len(checks)==expected[0] and all(v is True for v in checks.values())
    assert hashlib.sha256("\n".join(sorted(checks)).encode()).hexdigest()==expected[1], "Exact collection assertion IDs changed"


def verify_collection_row_transfer(scene, backend, expected_query, fixture_field, expected_item, kind):
    from urllib.parse import parse_qs, urlsplit
    requests=scene["actualDownloadGETs"]
    assert len(requests)==1 and requests==[r for r in scene["downloadRequests"] if r["method"]=="GET"]
    for request in scene["downloadRequests"]:
        assert request["method"] in ("GET","HEAD") and request["origin"]==backend and request["path"]=="/api/download" and request["phase"]=="row-download"
        assert request["status"]==200 and request["forwarded"] is False and request["kind"]==kind and request[fixture_field]==expected_item and request["query"]==expected_query
    anchors=scene["generatedAnchors"]
    assert len(anchors)==1 and anchors==[x for x in scene["clicks"] if x["kind"]=="anchor"]
    anchor=anchors[0]; url=urlsplit(anchor["href"])
    assert f"{url.scheme}://{url.netloc}"==backend and url.path=="/api/download" and not url.fragment
    assert parse_qs(url.query,keep_blank_values=True)==expected_query and anchor.get("download") is not None and not anchor.get("fixturePreventedUnsafeLocal")
    return requests[0]


def verify_collection_alert_measurement(record, theme, state, dims):
    """Independently recompute the persisted actual CSS RGBA measurements."""
    import math
    assert theme in ("dark","light") and state in ("hover","rest")
    assert record["themeDark"] is (theme=="dark") and record["colorScheme"]==theme and record["rowHover"] is (state=="hover")
    assert record["text"]==COLLECTION_ALERT_TEXT and record["viewport"]==list(dims)
    assert re.fullmatch(r"[0-9]+(?:\.[0-9]+)?px",record["fontSize"]) and float(record["fontSize"][:-2])>0
    assert isinstance(record["fontWeight"],str) and record["fontWeight"]

    def finite(x):
        return type(x) in (int,float) and math.isfinite(x)

    def rgba(value):
        return isinstance(value,list) and len(value)==4 and all(type(x) is int and 0<=x<=255 for x in value)

    layers=record["layers"]; fg_raw=record["foregroundRGBA"]
    assert layers and rgba(fg_raw) and isinstance(record["foregroundCSS"],str) and record["foregroundCSS"]
    assert all(rgba(x["rgba"]) and x["opacity"]=="1" and x["filter"]=="none" and x["blend"]=="normal" for x in layers)
    opaque=next((i for i,x in enumerate(layers) if x["rgba"][3]==255),None)
    assert opaque is not None and record["opaqueLayerIndex"]==opaque and record["supportedComposition"] is True
    assert all(x["image"]=="none" for x in layers[:opaque+1])

    def composite(top,bottom):
        a,b=top[3]/255,bottom[3]/255
        combined=a+b*(1-a)
        if not combined:return [0,0,0,0]
        return [(top[i]*a+bottom[i]*b*(1-a))/combined for i in range(3)]+[combined*255]

    background=[0,0,0,0]
    for layer in reversed(layers[:opaque+1]):background=composite(layer["rgba"],background)
    foreground=composite(fg_raw,background)

    def same_color(a,b):
        return len(a)==len(b)==4 and all(finite(x) and math.isclose(x,y,rel_tol=1e-9,abs_tol=1e-8) for x,y in zip(a,b))

    assert same_color(record["effectiveBackground"],background) and same_color(record["effectiveForeground"],foreground)
    def luminance(color):
        channels=[x/255 for x in color[:3]]
        channels=[x/12.92 if x<=0.04045 else ((x+0.055)/1.055)**2.4 for x in channels]
        return sum(x*y for x,y in zip(channels,(0.2126,0.7152,0.0722)))
    low,high=sorted((luminance(foreground),luminance(background))); ratio=(high+0.05)/(low+0.05)
    assert finite(record["contrast"]) and math.isclose(record["contrast"],ratio,rel_tol=1e-9,abs_tol=1e-8) and ratio>=4.5

    def rect(r):
        return isinstance(r,list) and len(r)==4 and all(finite(x) for x in r) and r[2]>0 and r[3]>0
    def contained(a,b):
        assert rect(a) and rect(b)
        x,y,w,h=a; bx,by,bw,bh=b
        return x>=bx-1.5 and y>=by-1.5 and x+w<=bx+bw+1.5 and y+h<=by+bh+1.5
    def overlap(a,b):
        assert rect(a) and rect(b)
        x,y,w,h=a; bx,by,bw,bh=b
        return max(0,min(x+w,bx+bw)-max(x,bx))*max(0,min(y+h,by+bh)-max(y,by))

    alert,row=record["alert"],record["row"]; viewport=[0,0,*dims]
    assert contained(alert,row) and contained(alert,viewport) and record["textRects"]
    assert all(contained(r,alert) and contained(r,viewport) for r in record["textRects"])
    cw,sw,ch,sh=record["alertScroll"]; rw,rsw=record["rowScroll"]; dw,dsw=record["documentWidth"]
    assert all(finite(x) and x>0 for x in (cw,sw,ch,sh,rw,rsw,dw,dsw))
    assert sw<=cw+1 and sh<=ch+1 and rsw<=rw+1 and dsw<=dw+1 and dw<=dims[0]
    buttons=record["buttons"]
    assert {x["name"] for x in buttons}=={"播放音频: Owned P2 Green","下载视频: Owned P2 Green","下载音频: Owned P2 Green"} and len(buttons)==3
    assert all(contained(x["rect"],row) and contained(x["rect"],viewport) and overlap(alert,x["rect"])<=1 for x in buttons)
    return ratio


def verify_collection_alert_evidence(root: Path, build: dict, expected_chunk=None, expected_origin=None):
    """Admit four real theme/viewport alert reports for ONE exact build.

    Also usable for an isolated read-only audit of this new gate. The full CI
    collection verifier supplies its previously checked build, origin and
    served chunk so historical reports from different builds cannot mix.
    """
    from importlib import import_module
    from urllib.parse import urlsplit
    fixture=import_module("test-web-row-unknown-alert-contrast")
    case="nonbili-p2-unknown-job"
    assert tuple(fixture.CASES)==(case,)
    repo=Path(__file__).resolve().parents[1]; product_blobs={}
    for path in fixture.PRODUCTS:
        data=fixture.command("git","-C",str(repo),"show",build["commit"]+":"+path)
        product_blobs[path]={"gitBlob":fixture.git(repo,"rev-parse",build["commit"]+":"+path),"sha256":hashlib.sha256(data).hexdigest()}
    identity={"artifactCommit":build["commit"],"artifactTree":build["tree"],"actualHead":build["commit"],"actualHeadTree":build["tree"],
              "trackedClean":True,"ciOnlyHeadDelta":[],"productBlobs":product_blobs}
    build_raw=(root/"build-info.json").read_bytes()
    assert json.loads(build_raw)==build and build["trackedChanges"] is False
    build_sha=hashlib.sha256(build_raw).hexdigest()
    records=[]; ratios=[]; chunk=expected_chunk; app_origin=expected_origin
    for width,dims in (("wide",(1440,900)),("mobile",(390,844))):
        for theme in ("dark","light"):
            folder=root/f"collection-alert-{width}-{theme}"
            raw=(folder/"report.json").read_bytes(); report=json.loads(raw)
            assert report["passed"] is True and not report.get("exception") and report["viewport"]==list(dims) and report["themeRequested"]==theme
            assert report["build"]==build and report["buildInfoSha256"]==build_sha and report["sourceBefore"]==report["sourceAfter"]==identity
            current=report["servedChunk"]
            assert current["path"].startswith("/assets/") and current["path"].endswith(".js") and hex_digest(current["sha256"],64)
            assert chunk is None or chunk==current; chunk=current
            assert tuple(report["cases"])==(case,); verify_check_inventory(report["checks"],COLLECTION_ALERT_CHECKS)
            assert sum(k.startswith(case+"/") for k in report["checks"])==27 and report["checks"]["scope/unchanged_artifact_source_and_bundle"] is True
            s=report["cases"][case]; assert not s.get("exception") and not s["pageErrors"] and not s["downloadRequests"] and not s["generatedAnchors"]
            assert not any(x["kind"]=="anchor" for x in s["clicks"])
            assert any(x["kind"]=="button" and x["trusted"] is True and x["name"]=="下载视频: Owned P2 Green" for x in s["clicks"])
            assert len(s["hitProbes"])==3 and all(x["stable"] is True and len(x["samples"])>=2 and all(z["ok"] is True for z in x["samples"][-2:]) for x in s["hitProbes"])
            origins={x["origin"] for x in s["continued"]}; assert len(origins)==1
            value=next(iter(origins)); origin=urlsplit(value)
            assert origin.scheme=="http" and origin.hostname in ("127.0.0.1","localhost") and origin.port and not origin.username and not origin.password and not origin.path and not origin.query and not origin.fragment
            assert app_origin is None or app_origin==value; app_origin=value
            assert all(x["method"] in ("GET","HEAD") and not x["path"].startswith("/api/") for x in s["continued"])
            # A bodyless own-app parse-statistics logical POST is observed and
            # blocked, not a download/engine dispatch. Do not claim zero
            # browser requests: only zero actual or logical download attempts.
            posts=[x for x in s["optional"] if x["method"]=="POST"]; assert len(posts)==1
            post=posts[0]; assert post["origin"]==app_origin and post["path"]=="/api/site-stats" and post["phase"]=="parse" and post["query"]=={} and post["bodyAbsent"] is True and post["forwarded"] is False
            assert not any(x["method"] not in ("GET","HEAD","OPTIONS") for x in s["blocked"])
            forbidden_paths={"/api/download","/api/play","/download","/download-batch"}
            assert not any(x["path"] in forbidden_paths for x in s["blocked"])
            for request in s["cdp"]:
                target=urlsplit(request["url"])
                assert target.scheme!="galaxy-downloader" and target.path not in forbidden_paths
                if request["method"]=="POST":
                    assert f"{target.scheme}://{target.netloc}"==app_origin and target.path=="/api/site-stats" and not target.query and not target.fragment
            assert set(s["measurements"])=={"hover","rest"}
            for state in ("hover","rest"):ratios.append(verify_collection_alert_measurement(s["measurements"][state],theme,state,dims))
            wanted=[f"{case}-{suffix}.png" for suffix in ("before","hover-contrast","rest-contrast","after")]
            assert s["screens"]==wanted and {p.name for p in folder.iterdir()}=={"report.json",*wanted}
            records.append({"file":f"{folder.name}/report.json","sha256":hashlib.sha256(raw).hexdigest()})
            for file in wanted:
                png=(folder/file).read_bytes(); assert png_dimensions(png)==dims
                records.append({"file":f"{folder.name}/{file}","sha256":hashlib.sha256(png).hexdigest()})
    assert len(records)==20 and len(ratios)==8
    return records,min(ratios)


def verify_collection_export(root: Path, build: dict) -> int:
    """Re-admit the persisted browser exports and controlled bridge receipts.

    Real browser scripts are an independent prerequisite. In particular a
    bridge fixture rejects the actual POST, never downloads natively.
    """
    from importlib import import_module
    from urllib.parse import urlsplit
    media = import_module("test-web-collection-export-identity")
    native = import_module("test-web-native-collection-dispatch")
    counts = {"standalone-p2":18,"both-page2":23,"both-season2":33,
              media.MISSING:19,media.WRONG_JOB:24,media.GENERIC_PAGE:25}
    expected_shots = {k:("selected","before","after") for k in counts}
    expected_shots["standalone-p2"] = ("before","after")
    expected_shots["both-season2"] = ("local-settings-changed","selected","before","after","scope-returned")
    native_counts = {"ordinary":17,"bili-p2":20,"nonbili-p2":14}
    identity = {"commit":build["commit"],"tree":build["tree"],"cleanTracked":True}
    build_sha=hashlib.sha256((root/"build-info.json").read_bytes()).hexdigest()
    records=[]; chunk=None; app_origin=None; total_screens=total_outputs=0

    def read_report(folder, dims, chunk_key, sha_key, expected_counts, inventory):
        nonlocal chunk
        raw=(folder/"report.json").read_bytes(); report=json.loads(raw)
        assert report["passed"] is True and not report.get("exception") and report["viewport"]==list(dims)
        assert report["sourceBefore"]==report["sourceAfter"]==identity and report["build"]==build
        assert report[sha_key]==build_sha
        current=report[chunk_key]
        assert current["path"].startswith("/assets/") and current["path"].endswith(".js") and hex_digest(current["sha256"],64)
        assert chunk is None or chunk==current
        chunk=current
        assert tuple(report["cases"])==tuple(expected_counts)
        verify_check_inventory(report["checks"],inventory)
        for case,n in expected_counts.items():
            assert sum(k.startswith(case+"/") for k in report["checks"])==n
        records.append({"file":f"{folder.name}/report.json","sha256":hashlib.sha256(raw).hexdigest()})
        return report

    def screenshots(folder, case, actual, suffixes, dims, files):
        nonlocal total_screens
        assert actual==[f"{case}-{suffix}.png" for suffix in suffixes]
        for file in actual:
            png=(folder/file).read_bytes(); assert png_dimensions(png)==dims; files.add(file)
            records.append({"file":f"{folder.name}/{file}","sha256":hashlib.sha256(png).hexdigest()})
            total_screens+=1

    def verify_continuations(scene):
        nonlocal app_origin
        assert scene["continued"]
        origins={x["origin"] for x in scene["continued"]}; assert len(origins)==1
        value=next(iter(origins)); origin=urlsplit(value)
        assert origin.scheme=="http" and origin.hostname in ("127.0.0.1","localhost") and origin.port and not origin.username and not origin.password and not origin.path and not origin.query and not origin.fragment
        assert app_origin is None or app_origin==value; app_origin=value
        assert all(x["method"] in ("GET","HEAD") and not x["path"].startswith("/api/") for x in scene["continued"])

    def verify_blocked_stats(rows):
        assert len(rows)==1; row=rows[0]
        assert row["origin"]==app_origin and row["path"]=="/api/site-stats" and row["method"]=="POST" and row["phase"]=="parse"
        assert row["bodyAbsent"] is True and row["forwarded"] is False

    for name,dims in (("wide",(1440,900)),("mobile",(390,844))):
        folder=root/f"collection-export-{name}"
        report=read_report(folder,dims,"servedExportChunk","localBuildInfoSha256",counts,COLLECTION_EXPORT_CHECKS)
        assert tuple(counts)==tuple(media.CASES)
        fixture_data=report["ownedFixture"]
        assert set(fixture_data)==set(media.ITEMS)
        assert len({x["video"]["decodedHash"] for x in fixture_data.values()})==4
        assert len({x["audio"]["sampleRate"] for x in fixture_data.values()})==4
        files={"report.json"}
        for case,s in report["cases"].items():
            wanted=media.CASES[case]
            assert s["expectedItem"]==wanted and not s.get("exception") and not s.get("blockedPrecondition")
            assert not s["pageErrors"] and not s["forbiddenMutatingAttempts"]
            verify_continuations(s)
            verify_blocked_stats(s["blockedOwnedParseStats"])
            assert not s["attemptedResolvers"]
            screenshots(folder,case,s["screenshots"],expected_shots[case],dims,files)
            if case==media.MISSING:
                assert s["downloadCount"]==0 and not s["actualExportMedia"] and s["missingSelectedVideoNoArtifact"] is True and not s["selectedResolverResolution"]
                assert [(x["method"],x["sourceUrl"],x["type"],x["status"]) for x in s["selectedResolverRefusals"]]==[("HEAD",media.PAGE2_SOURCE,"video",405),("GET",media.PAGE2_SOURCE,"video",404)]
                continue
            assert not s["selectedResolverRefusals"]
            if case==media.WRONG_JOB:
                assert [(x["method"],x["sourceUrl"],x["type"],x["status"]) for x in s["selectedResolverResolution"]]==[("HEAD",media.PAGE2_SOURCE,"video",405),("GET",media.PAGE2_SOURCE,"video",200)]
            else:
                assert not s["selectedResolverResolution"]
            assert s["downloadCount"]==1 and s["actualDecodedIdentityMatches"]==[wanted] and s["actualName"]==media.ITEMS[wanted]["title"]+".mp4"
            fixture=fixture_data[wanted]; req=s["actualExportMedia"]
            assert len(req)==2 and {(x["item"],x["kind"],x["status"],x["range"]) for x in req}=={(wanted,"video",200,None),(wanted,"audio",200,None)}
            assert all(x["bodySha256"]==fixture[x["kind"]]["sha256"] for x in req)
            file=f"{case}-actual-output.mp4"; p=folder/file; files.add(file)
            v=media.stream_meta(p,"video"); a=media.stream_meta(p,"audio")
            assert s["actualProbe"]=={"video":v,"audio":a} and v["sha256"]==s["actualFileSha256"] and v["size"]==s["actualFileSize"]
            assert v["decodedHash"]==fixture["video"]["decodedHash"] and v["firstRgb"]==fixture["video"]["firstRgb"]
            assert (v["width"],v["height"])==media.ITEMS[wanted]["size"] and v["codec"]=="h264" and v["frames"]==24 and abs(v["duration"]-3)<.1
            assert a["codec"]=="aac" and abs(a["duration"]-3)<.1 and a["sampleRate"]==media.ITEMS[wanted]["rate"] and a["pcm"]["peak"]<=1
            ff=media.probe(p); source=None if case==media.GENERIC_PAGE else "Source: "+(media.SOURCE if case=="standalone-p2" else media.SEASON2_SOURCE if case=="both-season2" else media.PAGE2_SOURCE)
            assert len(ff["streams"])==2 and ff["format"].get("tags",{}).get("comment")==s["actualSourceComment"]==source
            records.append({"file":f"{folder.name}/{file}","sha256":v["sha256"]}); total_outputs+=1
        assert {p.name for p in folder.iterdir()}==files

        folder=root/f"collection-native-{name}"
        report=read_report(folder,dims,"servedChunk","buildInfoSha256",native_counts,COLLECTION_NATIVE_CHECKS)
        assert tuple(native_counts)==tuple(native.CASES)
        files={"report.json"}
        for case,s in report["cases"].items():
            assert not s.get("exception") and not s.get("clickReadError") and not s["pageErrors"] and not s["downloads"]
            assert not any(x["method"] not in ("GET","HEAD","OPTIONS") for x in s["blocked"])
            assert not any(str(x.get("url","")).startswith("galaxy-downloader:") for x in s["cdp"]+s["navigation"])
            verify_continuations(s)
            verify_blocked_stats([x for x in s["optional"] if x["method"]=="POST"])
            assert s["bridgeStatus"] and all(x["path"]=="/status" and x["method"]=="GET" for x in s["bridgeStatus"])
            hit=s["hitProbes"]
            assert len(hit)==(3 if case=="bili-p2" else 2) and all(x["stableCenterHit"] is True for x in hit)
            if case!="ordinary":
                assert any(x["trusted"] is True and x["name"]=="播放音频: "+native.P2 for x in s["clicks"])
            if case=="nonbili-p2":
                assert not s["nativePosts"] and s["actualNativeControls"]=={"headingCount":0,"launch":0,"enabledVisibleLaunch":[],"enabledVisibleModes":[]}
                suffixes=("selected-browser-control","unavailable-native")
            else:
                posts=s["nativePosts"]; assert len(posts)==1
                post=posts[0]; target=urlsplit(post["origin"])
                assert target.scheme=="http" and target.hostname in ("127.0.0.1","localhost") and target.port==17836 and post["path"]=="/download" and post["method"]=="POST" and post["phase"]=="native"
                assert post["status"]==400 and post["forwarded"] is False and post["body"]==s["actualPost"]
                body=post["body"]; multipart=case=="bili-p2"
                assert body["sourceUrl"]==(native.BILI+"?p=2" if multipart else native.ORDINARY)
                assert body["displayTitle"]==(native.P2 if multipart else "Owned ordinary result") and body["collectionMode"]==("selected" if multipart else "single") and body["playlist"] is False
                assert (body.get("selectedItems")==[2] if multipart else body.get("selectedItems") in (None,[]))
                assert body["browser"]=="none" and body["includeAudio"] is True
                assert any(x["trusted"] is True and x["name"]=="下载最终成品" for x in s["clicks"])
                suffixes=("selected-browser-control","native-before","native-rejected")
            # CDP may report logical OPTIONS. They are not a native download;
            # only the actual intercepted POST receipts above prove rejection.
            screenshots(folder,case,s["screens"],suffixes,dims,files)
        assert {p.name for p in folder.iterdir()}==files

    # Never lower the complete original R143 gate when adding the adjacent
    # row-download regression. The two suites exercise different buttons.
    assert total_screens==54 and total_outputs==10
    core=import_module("test-web-row-download-identity-v2")
    expanded=import_module("test-web-row-download-expanded")
    core_counts={"p2-stale-absolute":15,"p2-direct":15,"s2-direct":16}
    expanded_counts={"p2-audio-wrong-type":16,"p2-audio-wrong-source":16,"s2-video-stale-job":17,
                     "nonbili-p2-unknown-job":16,"p2-valid-scoped-typed":16,"s2-valid-raw-proxy":17}
    assert tuple(core_counts)==core.RUNNABLE_CASES and tuple(expanded_counts)==expanded.RUNNABLE_CASES
    # Each evidence report identifies the actual artifact and current checkout.
    # CI builds this exact commit, never uses the historical CI-only exception.
    repo=Path(__file__).resolve().parents[1]
    assert tuple(core.PRODUCTS)==tuple(expanded.PRODUCTS)
    product_blobs={}
    for path in core.PRODUCTS:
        data=core.command("git","-C",str(repo),"show",build["commit"]+":"+path)
        product_blobs[path]={"gitBlob":core.git(repo,"rev-parse",build["commit"]+":"+path),"sha256":hashlib.sha256(data).hexdigest()}
    row_identity={"artifactCommit":build["commit"],"artifactTree":build["tree"],"actualHead":build["commit"],
                  "actualHeadTree":build["tree"],"trackedClean":True,"ciOnlyHeadDelta":[],"productBlobs":product_blobs}
    exact_refusal="无法确认此条目的下载来源，未发起下载。请重新解析原链接。"
    for name,dims in (("wide",(1440,900)),("mobile",(390,844))):
        for mode,fixture_script,case_counts,inventory in (
            ("core",core,core_counts,COLLECTION_ROW_CORE_CHECKS),
            ("expanded",expanded,expanded_counts,COLLECTION_ROW_EXPANDED_CHECKS)):
            folder=root/f"collection-row-{mode}-{name}"
            raw=(folder/"report.json").read_bytes(); report=json.loads(raw)
            assert report["passed"] is True and not report.get("exception") and report["viewport"]==list(dims)
            assert report["sourceBefore"]==report["sourceAfter"]==row_identity and report["build"]==build
            assert report["buildInfoSha256"]==build_sha and report["servedChunk"]==chunk
            assert tuple(report["cases"])==tuple(case_counts)
            verify_check_inventory(report["checks"],inventory)
            for case,n in case_counts.items():
                assert sum(k.startswith(case+"/") for k in report["checks"])==n
            files={"report.json"}; records.append({"file":f"{folder.name}/report.json","sha256":hashlib.sha256(raw).hexdigest()})
            proof=report["ownedFixture"]
            expected_keys={"p1","p2","s2"} if mode=="core" else {f"{item}-{track}" for item in ("p1","p2","s2") for track in ("video","audio")}
            assert set(proof)==expected_keys and len({x["sha256"] for x in proof.values()})==len(expected_keys)
            for case,s in report["cases"].items():
                if mode=="core": item=core.CASES[case]; track="video"
                else: item,track,_=expanded.CASES[case]
                assert not s.get("exception") and not s["pageErrors"]
                assert not any(x["method"] not in ("GET","HEAD","OPTIONS") for x in s["blocked"])
                assert not any(x["url"].startswith("galaxy-downloader:") for x in s["cdp"])
                verify_continuations(s)
                verify_blocked_stats([x for x in s["optional"] if x["method"]=="POST"])
                assert all(x["stable"] is True and len(x["samples"])>=2 and all(z["ok"] is True for z in x["samples"][-2:]) for x in s["hitProbes"])
                label=("下载音频: " if track=="audio" else "下载视频: ")+fixture_script.ITEMS[item][0]
                assert any(x["kind"]=="button" and x["trusted"] is True and x.get("name")==label for x in s["clicks"])
                screenshots(folder,case,s["screens"],("before","after"),dims,files)
                if case=="nonbili-p2-unknown-job":
                    # Intentional failure: a physically reachable row produced
                    # its explicit alert, and no anchor, transfer or artifact.
                    assert s["visibleFeedback"]==[exact_refusal] and len(s["hitProbes"])==3
                    assert not s["generatedAnchors"] and not any(x["kind"]=="anchor" for x in s["clicks"])
                    assert not s["actualDownloadGETs"] and not s["downloadRequests"] and "actualFile" not in s
                    continue
                assert len(s["hitProbes"])==(2 if item=="s2" else 1)
                raw_cases={"p2-direct","s2-direct","s2-valid-raw-proxy"}
                if case in raw_cases:
                    media_url=core.media_url(item) if mode=="core" else expanded.media_url(item,track)
                    query={"url":[media_url]}; kind="raw-proxy"
                else:
                    source=core.P2_SOURCE if mode=="core" else expanded.CASES[case][2]
                    query={"url":[source],"type":[track],"quality":["720" if case=="p2-valid-scoped-typed" else "best"]}
                    if case=="p2-valid-scoped-typed":query["formatId"]=["137"]
                    kind="typed-resolver"
                expected=item if mode=="core" else f"{item}-{track}"
                request=verify_collection_row_transfer(s,expanded.BACKEND,query,"item" if mode=="core" else "fixtureKey",expected,kind)
                assert s["matchingItem" if mode=="core" else "matching"]==[expected]
                assert s["actualFilename"]==f"owned-{expected}."+("wav" if track=="audio" else "mp4")
                file=f"{case}-actual."+("mp4" if mode=="core" else "bin"); files.add(file)
                actual=fixture_script.media_info(folder/file)
                assert actual==s["actualFile"]==proof[expected] and actual["sha256"]==request["sha256"] and actual["bytes"]==request["bytes"]
                assert actual["duration"]==2
                if track=="audio":
                    assert actual["track"]=="audio" and actual["codec"]=="pcm_s16le" and actual["sampleRate"]==16000 and actual["frames"]==32000 and actual["channels"]==1 and actual["silent"] is True
                else:
                    assert actual["codec"]=="h264" and actual["frames"]==16 and (actual["width"],actual["height"])==fixture_script.ITEMS[item][1:3]
                records.append({"file":f"{folder.name}/{file}","sha256":actual["sha256"]}); total_outputs+=1
            assert {p.name for p in folder.iterdir()}==files
    assert total_screens==90 and total_outputs==26 and len(records)==124
    # Preserve all preceding 682 actual checks and their exact build identity.
    alert_records,min_contrast=verify_collection_alert_evidence(root,build,chunk,app_origin)
    records.extend(alert_records); total_screens+=16
    assert total_screens==106 and total_outputs==26 and len(records)==144
    (root/"collection-export-hashes.json").write_text(json.dumps(records,indent=2)+"\n")
    print(f"collection-export: 682 existing real/controlled checks plus 112 real alert checks; 106 complete screenshots, 26 re-read media files (22 MP4, 4 silent WAV), min text contrast {min_contrast:.3f}:1; 2 missing-media and 6 unknown-row refusals; 4 native POST fixtures rejected, not native downloads")
    return total_screens


def verify(root: Path, suite: str) -> int:
    build = json.loads((root / "build-info.json").read_text())
    assert hex_digest(build.get("commit"),40) and hex_digest(build.get("tree"),40) and build.get("trackedChanges") is False, build
    if suite=="collection-export":
        return verify_collection_export(root,build)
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
        for path in rows:
            row = json.loads(path.read_text())
            assert row["case"] == path.stem and row["suite"] == name
            assert row["outcome"] == expected[path.stem], row
            verify_checks(name,path.stem,row["outcome"],row["checks"])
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
    parser.add_argument("--suite", choices=(*EXPECTED,"batch","readiness","collection-export"), required=True)
    args = parser.parse_args()
    verify(args.root, args.suite)
