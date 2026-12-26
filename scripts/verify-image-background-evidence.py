"""Verify the original image-background acceptance evidence (not a substitute for running the UI)."""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import zipfile
from importlib import import_module
from pathlib import Path

png_dimensions=import_module("verify-qa-evidence").png_dimensions
image_smoke=import_module("local-image-background-smoke")

LOCALES=("en","zh","zh-tw","ja","es","ru")
DESKTOP_SCREENSHOTS=("invalid-color","custom-controls","custom-png","custom-bmp","custom-jpg","custom-webp","zip","default-restored","valid-exif-oriented","duplicate-exif-rejected","exif-odd-safe","exif-outside-safe","exif-cycle-safe")
MOBILE_SCREENSHOTS=("invalid-color","custom-controls","mobile-saved")
DESKTOP_FILES=("alpha.png","alpha.bmp","alpha.jpg","alpha.webp","alpha.png","second.png","galaxy-images.zip","alpha.png","alpha.bmp","oriented.png","big-1.png","big-2.png","big-3.png","big-4.png","big-5.png","big-6.png","big-7.png","big-8.png","odd.png","outside.png","cycle.png")

def verify(root:Path,browser:str):
    sha=lambda data:hashlib.sha256(data).hexdigest()
    build=json.loads((root/"build-info.json").read_text())
    assert re.fullmatch(r"[0-9a-f]{40}",build["commit"]) and re.fullmatch(r"[0-9a-f]{40}",build["tree"]) and build["trackedChanges"] is False
    screens=root/"screens"
    expected={("en",1366)}|{(locale,320) for locale in LOCALES}
    assert {p.stem for p in screens.glob("*.json")}=={f"{locale}-{width}" for locale,width in expected}
    seen_screens=set(); seen_files=set(); records=[]; versions=set()
    for locale,width in sorted(expected):
        prefix=f"{locale}-{width}"
        row=json.loads((screens/f"{prefix}.json").read_text())
        assert (row["browser"],row["locale"],row["width"],row["outcome"])==(browser,locale,width,"PASS")
        assert row["uploads"]==row["pageErrors"]==0
        versions.add(row["browserVersion"])
        desktop=width==1366
        downloads=row["actualDownloads"]
        filenames=DESKTOP_FILES if desktop else ("alpha.png",)
        assert [d["download"] for d in downloads]==list(filenames)
        for i,d in enumerate(downloads,1):
            assert type(d["bytes"]) is int and d["bytes"]>0 and re.fullmatch(r"[0-9a-f]{64}",d["sha256"])
            if desktop:
                name=f"{i:02d}-{filenames[i-1]}"
                file=screens/"downloaded-files"/name
                data=file.read_bytes()
                assert len(data)==d["bytes"] and sha(data)==d["sha256"]
                seen_files.add(name)
            records.append({"locale":locale,"width":width,"download":d["download"],"bytes":d["bytes"],"sha256":d["sha256"]})
        if desktop:
            diag=row["diagnostics"]
            assert diag["nativeEncoders"]=={mime:mime for mime in ("image/png","image/jpeg","image/webp")}
            assert diag["nativePngOrientation6"] in ([2,3],[3,2])
            assert all(diag["malformed-"+kind] in ([2,3],[3,2],None) for kind in ("odd","outside","cycle"))
            # Independently decode the saved files, not just the self-reported hash.
            for number,name in enumerate(DESKTOP_FILES,1):
                orientation = 6 if name=="oriented.png" else int(name[4:-4]) if name.startswith("big-") else 1 if name in ("odd.png","outside.png","cycle.png") else None
                if orientation is not None:
                    raw=(screens/"downloaded-files"/f"{number:02d}-{name}").read_bytes()
                    assert image_smoke.read_png(raw)==image_smoke.oriented_rows(orientation),name
            with zipfile.ZipFile(screens/"downloaded-files"/"07-galaxy-images.zip") as z:
                assert z.testzip() is None and z.namelist()==["alpha.png","second.png"]
                assert z.read("alpha.png")==((screens/"downloaded-files"/"05-alpha.png").read_bytes())
                assert z.read("second.png")==((screens/"downloaded-files"/"06-second.png").read_bytes())
        for label in DESKTOP_SCREENSHOTS if desktop else MOBILE_SCREENSHOTS:
            name=f"{prefix}-{label}.png"
            data=(screens/name).read_bytes()
            assert png_dimensions(data)==(width,844),name
            seen_screens.add(name)
    assert len(versions)==1 and all(versions)
    assert {p.name for p in screens.glob("*.png")}==seen_screens
    assert {p.name for p in (screens/"downloaded-files").iterdir()}==seen_files
    assert len(seen_screens)==31 and len(records)==27
    indexed=[]
    for path in sorted(screens.rglob("*")):
        if path.is_file():
            indexed.append({"file":path.relative_to(root).as_posix(),"sha256":sha(path.read_bytes())})
    (root/"completion.json").write_text(json.dumps({
        "allAssertionsPassed":True,"build":build,"browser":browser,"browserVersion":versions.pop(),
        "scope":"generated offline image conversion (not external platform acceptance)",
        "downloads":records,"screenshots":len(seen_screens),"files":indexed,
    },indent=2)+"\n")
    print(f"{browser}: {len(records)} downloads, {len(seen_screens)} original screenshots, build {build['commit']}")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path);p.add_argument("--browser",choices=("chromium","firefox","webkit"),required=True)
    a=p.parse_args();verify(a.root,a.browser)
