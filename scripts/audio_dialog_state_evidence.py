"""Verify the real browser's independent audio dialog lifecycle artifacts."""
from __future__ import annotations

import argparse
from importlib import import_module
import json
from pathlib import Path
import subprocess

from audio_completeness_evidence import digest, read, require, MANIFEST, LOCALES

OUTPUTS = {"local-first": "mp3", "local-repeat": "mp3", "local-after-error": "mp3", "local-merge": "mp4", "result-fresh-reopen": "mp3"}
EXTRA_SHOTS = {"local-invalid", "toolbar-fresh-reopen"}


def probe_media(path, expected_duration):
    result = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                            capture_output=True, text=True, check=True, timeout=30)
    info = json.loads(result.stdout)
    streams = [(s.get("codec_type"), s.get("codec_name")) for s in info.get("streams", [])]
    expected = [("audio", "mp3")] if path.suffix == ".mp3" else [("audio", "aac"), ("video", "h264")]
    require(sorted(streams) == expected, f"Wrong saved media streams: {path.name}")
    duration = float(info["format"]["duration"])
    require(1.8 <= duration <= 2.4 and abs(duration - expected_duration) < .01, f"Incorrect actual duration: {path.name}")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
                   capture_output=True, check=True, timeout=30)


def inspect(root: Path, *, decode: bool) -> dict:
    records = {}
    report = json.loads(read(root, "report.json", records))
    require(report.get("browser") == "chromium", "Unexpected audio dialog browser")
    for filename,key in (("owned-silence.mp4", "synthetic_video_sha"), ("owned-silence.wav", "synthetic_audio_sha")):
        require(digest(read(root, filename, records)) == report.get(key), "The owned input fixture does not match its receipt")
    cases = report.get("cases")
    require(isinstance(cases, list) and len(cases) == len(LOCALES) and {r.get("locale") for r in cases} == set(LOCALES),
            "Missing or duplicate audio dialog locale")
    png_dimensions = import_module("verify-qa-evidence").png_dimensions
    dictionaries = Path(__file__).resolve().parents[1] / "src/lib/i18n/dictionaries"
    for row in cases:
        locale = row["locale"]
        strings = json.loads((dictionaries / f"{locale}.json").read_text())
        require(row.get("close") == strings["audioTool"]["closeButton"] and row.get("generic_error") == strings["errors"]["downloadError"] and row.get("page_errors") == [], f"Wrong localized close/error label or page error: {locale}")
        shot = read(root, locale + "-localized-close.png", records)
        require(png_dimensions(shot) == (1366 if locale == "en" else 390, 844), f"Wrong dialog screenshot size: {locale}")
        if locale != "en":
            require(png_dimensions(read(root, locale + "-localized-error.png", records)) == (390, 844), f"Wrong localized error screenshot: {locale}")
            require(type(row.get("downloads")) is int and row["downloads"] == 0, "Unexpected download while checking localized close")
            continue
        require(row.get("remote_requests") == 2 and row.get("unexpected_posts") == [], "Unexpected remote replay or page POST")
        outputs = row.get("downloads")
        require(isinstance(outputs, list) and [r.get("tag") for r in outputs] == list(OUTPUTS), "Missing, duplicate or wrong lifecycle output")
        require(len({r.get("sha256") for r in outputs if OUTPUTS[r["tag"]]=="mp3"})==1, "Repeat, recovery or fresh reopen changed the same source audio bytes")
        for entry in outputs:
            tag = entry["tag"]
            filename = tag + "." + OUTPUTS[tag]
            data = read(root, filename, records)
            duration = entry.get("duration_seconds")
            require(isinstance(entry.get("name"), str) and entry["name"].lower().endswith("." + OUTPUTS[tag]) and
                    type(entry.get("bytes")) is int and entry["bytes"] == len(data) and entry.get("sha256") == digest(data) and
                    type(duration) in (int, float) and 1.8 <= duration <= 2.4, f"Wrong lifecycle artifact: {tag}")
            if decode:
                probe_media(root / filename, duration)
        for tag in (*OUTPUTS, *sorted(EXTRA_SHOTS)):
            data = read(root, tag + ".png", records)
            require(png_dimensions(data) == (1366, 844), f"Wrong lifecycle screenshot size: {tag}")
    for suffix in (".png", ".mp3", ".mp4", ".wav"):
        require({p.name for p in root.glob("*"+suffix)} == {name for name in records if name.endswith(suffix)}, f"Unexpected or missing {suffix} artifact")
    return {"scope": "controlled-browser-audio-dialog-lifecycle", "locales": len(LOCALES), "downloads": len(OUTPUTS), "files": records}


def verify(root: Path, *, create: bool = False) -> str:
    path = root / MANIFEST
    manifest = inspect(root, decode=create)
    if create:
        require(not path.exists() and not path.is_symlink(), "Refusing to replace an existing audio dialog manifest")
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    require(path.is_file() and not path.is_symlink() and json.loads(path.read_text()) == manifest,
            "Audio dialog evidence manifest missing or inconsistent")
    return digest(path.read_bytes())


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--check-manifest",action="store_true")
    args=parser.parse_args()
    print(f"{len(LOCALES)} locale dialogs, {len(OUTPUTS)} actual outputs, {len(LOCALES)*2-1+len(OUTPUTS)+len(EXTRA_SHOTS)} PNGs verified: {verify(args.root,create=not args.check_manifest)}")
