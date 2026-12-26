"""Verify original browser TIFF files and screenshots, not just success labels."""
import argparse, hashlib, io, json, zipfile
from importlib import import_module
from pathlib import Path

tiff=import_module("local-image-tiff-smoke")
png_dimensions=import_module("verify-qa-evidence").png_dimensions
DESKTOP=("alpha.tiff","alpha.tiff","alpha.tiff","foreign-alpha.tiff","reimport.tiff","foreign-alpha.bmp",
         "foreign-bmp.tiff","foreign-rgb.tiff","foreign-rgb.tiff","foreign-random.tiff","foreign-alpha.png",
         "foreign-alpha.tiff","same.tiff","same (2).tiff","galaxy-images.zip")
SHOTS=("channel-choice","rgba-result","rgb-result","rgb-matte","filee-lzw","filee-dictionary-reset","fit","batch-rejection","output-cap")

def verify(root,browser):
    expected={("en",1366)}|{(locale,320) for locale in tiff.LABELS}
    assert {p.stem for p in root.glob("*.json")}=={f"{locale}-{width}" for locale,width in expected}
    files=set();shots=set();versions=set();records=[]
    for lang,width in sorted(expected):
        prefix=f"{lang}-{width}";report=json.loads((root/f"{prefix}.json").read_text())
        assert (report["browser"],report["locale"],report["width"])==(browser,lang,width)
        assert report["pageErrors"]==report["uploads"]==0 and report["fileeSha"]==tiff.FILEE_SHA
        versions.add(report["version"])
        names=DESKTOP if width==1366 else DESKTOP[:2]
        downloads=report["downloads"];assert [d["download"] for d in downloads]==list(names)
        saved=[]
        for i,d in enumerate(downloads,1):
            path=f"downloaded-files/{prefix}/{i:02d}-{d['download']}"
            assert d["file"]==path and path not in files
            raw=(root/path).read_bytes()
            assert len(raw)==d["bytes"] and hashlib.sha256(raw).hexdigest()==d["sha256"]
            files.add(path);saved.append(raw);records.append({"locale":lang,"width":width,**d})
        assert tiff.read_tiff(saved[0])[0]==4 and tiff.bmp.visible_error(tiff.read_tiff(saved[0])[1],tiff.ROWS)<=2
        tiff.assert_matte(saved[1],(255,255,255))
        if width==1366:
            tiff.assert_matte(saved[2],(32,64,96))
            assert tiff.read_tiff(saved[3])[1]==tiff.ROWS and saved[3]==saved[4]
            assert tiff.bmp.read_bmp32(saved[5])==tiff.ROWS and tiff.read_tiff(saved[6])[1]==tiff.ROWS
            assert tiff.read_tiff(saved[7])[:2]==(4,tiff.RGB_ROWS)
            assert tiff.read_tiff(saved[8])[:2]==(3,tiff.RGB_ROWS)
            assert hashlib.sha256(tiff.read_tiff(saved[9])[2]).hexdigest()==tiff.RAW_RANDOM_SHA
            assert tiff.bmp.visible_error(tiff.bmp.read_png(saved[10]),tiff.ROWS)<=2
            fit=tiff.read_tiff(saved[11])[1]
            assert len(fit)==8 and len(fit[0])==36 and all(p[3]==0 for p in fit[0])
            assert tiff.bmp.visible_error([r[2:34] for r in fit[2:6]],tiff.ROWS)<=2
            assert tiff.read_tiff(saved[12])[1]==tiff.ROWS and tiff.read_tiff(saved[13])[1]==tiff.RGB_ROWS
            with zipfile.ZipFile(io.BytesIO(saved[14])) as archive:
                assert archive.testzip() is None and archive.namelist()==["same.tiff","same (2).tiff"]
                assert archive.read("same.tiff")==saved[12] and archive.read("same (2).tiff")==saved[13]
        for label in SHOTS if width==1366 else SHOTS[:3]:
            name=f"{prefix}-{label}.png";assert png_dimensions((root/name).read_bytes())==(width,844)
            shots.add(name)
    assert len(versions)==1 and all(versions)
    assert len(records)==27 and len(shots)==27
    assert {p.name for p in root.glob("*.png")}==shots
    assert {p.relative_to(root).as_posix() for p in (root/"downloaded-files").rglob("*") if p.is_file()}==files
    index=[{"file":p.relative_to(root).as_posix(),"sha256":hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(root.rglob("*")) if p.is_file()]
    (root/"completion.json").write_text(json.dumps({"allAssertionsPassed":True,"browser":browser,"version":versions.pop(),"scope":"bounded local RGB/RGBA TIFF interoperability","downloads":records,"screenshots":len(shots),"files":index},indent=2)+"\n")
    print(f"{browser}: {len(records)} real downloads, {len(shots)} screenshots, pixel/ZIP/hash checks passed")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("root",type=Path);p.add_argument("--browser",choices=("chromium","firefox","webkit"),required=True)
    a=p.parse_args();verify(a.root,a.browser)
