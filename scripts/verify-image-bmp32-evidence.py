"""Validate raw BMP32 compatibility evidence, including actual saved pixels."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import zipfile
from importlib import import_module
from pathlib import Path

smoke=import_module("local-image-bmp32-smoke")
png_dimensions=import_module("verify-qa-evidence").png_dimensions
DESKTOP=("alpha.bmp","alpha.bmp","own.bmp","foreign.bmp","foreign.png","top.bmp",
         "alpha.bmp","alpha.bmp","alpha.bmp","same.bmp","same (2).bmp","galaxy-images.zip")
SHOTS=("alpha-choice","alpha-export","foreign-32-roundtrip","foreign-to-png",
       "opaque-custom-matte","legacy-restored","mixed-batch")
FOREIGN_SHA="66e55930789f1e382f0c39653784d93c16d4f502894a15c58354fecead3a094e"


def verify(root:Path,browser:str):
    expected={("en",1366)}|{(locale,320) for locale in smoke.LABELS}
    assert {p.stem for p in root.glob("*.json")}=={f"{locale}-{width}" for locale,width in expected}
    seen_shots=set();seen_files=set();versions=set();records=[]
    sha=lambda data:hashlib.sha256(data).hexdigest()
    for locale,width in sorted(expected):
        prefix=f"{locale}-{width}"
        row=json.loads((root/f"{prefix}.json").read_text())
        assert (row["browser"],row["locale"],row["width"])==(browser,locale,width)
        assert row["uploads"]==row["pageErrors"]==0 and row["foreignFixtureSha"]==FOREIGN_SHA
        versions.add(row["version"])
        names=DESKTOP if width==1366 else ("alpha.bmp",)
        downloads=row["downloads"]
        assert [d["download"] for d in downloads]==list(names)
        for i,d in enumerate(downloads,1):
            assert type(d["bytes"]) is int and d["bytes"]>0
            assert re.fullmatch(r"[a-f0-9]{64}",d["sha256"])
            if width==1366:
                name=f"{i:02d}-{names[i-1]}"
                data=(root/"downloaded-files"/name).read_bytes()
                assert len(data)==d["bytes"] and sha(data)==d["sha256"]
                seen_files.add(name)
            records.append({"locale":locale,"width":width,**d})
        for label in SHOTS if width==1366 else SHOTS[:2]:
            name=f"{prefix}-{label}.png"
            assert png_dimensions((root/name).read_bytes())==(width,844)
            seen_shots.add(name)
    def saved(i):
        return (root/"downloaded-files"/f"{i:02d}-{DESKTOP[i-1]}").read_bytes()
    assert len(saved(1))==438 and saved(1)==saved(9)
    assert all(pixel[3]==255 for row in smoke.read_bmp(saved(1)) for pixel in row)
    assert smoke.visible_error(smoke.read_bmp32(saved(2)),smoke.ROWS)<=2
    assert saved(2)==saved(3) # Own no-transform round-trip exact complete bytes.
    assert smoke.read_bmp32(saved(4))==smoke.ROWS # Filee complete raw RGBA.
    assert smoke.visible_error(smoke.read_png(saved(5)),smoke.ROWS)<=2
    assert smoke.read_bmp32(saved(6))==smoke.ROWS
    fit=smoke.read_bmp32(saved(7))
    assert len(fit)==8 and len(fit[0])==36 and all(p[3]==0 for p in fit[0])
    assert smoke.visible_error([r[2:34] for r in fit[2:6]],smoke.ROWS)<=2
    matte=smoke.read_bmp32(saved(8));assert all(p[3]==255 for row in matte for p in row) and matte[0][0]==(32,64,96,255)
    assert smoke.read_bmp32(saved(10))==smoke.ROWS
    assert smoke.read_bmp32(saved(11))==[[(10,20,30,128)]*32 for _ in range(4)]
    with zipfile.ZipFile(io.BytesIO(saved(12))) as z:
        assert z.testzip() is None and z.namelist()==["same.bmp","same (2).bmp"]
        assert z.read("same.bmp")==saved(10) and z.read("same (2).bmp")==saved(11)
    assert len(versions)==1 and all(versions)
    assert {p.name for p in root.glob("*.png")}==seen_shots and len(seen_shots)==19
    assert {p.name for p in (root/"downloaded-files").iterdir()}==seen_files
    assert len(records)==18
    indexed=[{"file":p.relative_to(root).as_posix(),"sha256":sha(p.read_bytes())} for p in sorted(root.rglob("*")) if p.is_file()]
    (root/"completion.json").write_text(json.dumps({"allAssertionsPassed":True,"browser":browser,"browserVersion":versions.pop(),"foreignFixtureSha":FOREIGN_SHA,"scope":"offline BMP24/32 and Filee-generated synthetic interoperability fixture","downloads":records,"screenshots":len(seen_shots),"files":indexed},indent=2)+"\n")
    print(f"{browser}: {len(records)} BMP downloads, {len(seen_shots)} original screenshots, pixel and byte checks passed")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("root",type=Path)
    p.add_argument("--browser",choices=("chromium","firefox","webkit"),required=True)
    args=p.parse_args();verify(args.root,args.browser)
