"""Verify raw evidence for the controlled audio extraction regression.

This supplements, never replaces, the real browser assertions. The shard
fully decodes each saved MP3; the aggregate rechecks the immutable manifest,
actual bytes, case inventory and screenshot PNG bounds/CRCs without FFmpeg.
"""
from __future__ import annotations

import argparse
import hashlib
from importlib import import_module
import json
from pathlib import Path
import subprocess
from urllib.parse import parse_qs, urlsplit

LOCALES = ("en", "zh", "zh-tw", "ja", "es", "ru")
SUCCESS = {("en", c) for c in ("full", "complete-206", "retry-complete")}
EXPECTED = SUCCESS | {("en", c) for c in ("denied", "multipart-200", "multipart-206")} | {(l, "partial") for l in LOCALES}
SOURCE = "https://fixture.example.invalid/share/owned-silence"
MEDIA = "https://fixture.example.invalid/silence.ts"
MANIFEST = "evidence-manifest.json"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read(root: Path, name: str, records: dict) -> bytes:
    path = root / name
    require(path.is_file() and not path.is_symlink(), f"Missing or unsafe audio evidence file: {name}")
    require(0 < path.stat().st_size <= 16 * 1024 * 1024, f"Invalid evidence file size: {name}")
    data = path.read_bytes()
    require(0 < len(data) <= 16 * 1024 * 1024, f"Invalid evidence file size: {name}")
    records[name] = {"bytes": len(data), "sha256": digest(data)}
    return data


def check_call(call):
    require(isinstance(call, dict) and call.get("method") == "GET" and "range" in call and call["range"] is None,
            "Audio tool performed a ranged or unexpected request")
    value = call.get("url", "")
    u = urlsplit(value)
    valid = value == MEDIA or (u.scheme in ("http", "https") and u.hostname and not u.username and not u.password
                              and u.path == "/api/download" and parse_qs(u.query).get("url") in ([MEDIA], [SOURCE]))
    require(valid, "Audio tool selected a source outside the controlled fixture")


def probe_media(path, expected_duration):
    result = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                            capture_output=True, text=True, check=True, timeout=30)
    info = json.loads(result.stdout)
    streams = info.get("streams", [])
    require(len(streams) == 1 and streams[0].get("codec_type") == "audio" and streams[0].get("codec_name") == "mp3",
            f"Saved output is not an MP3 audio track: {path.name}")
    duration = float(info["format"]["duration"])
    require(3.8 <= duration <= 4.5 and abs(duration - expected_duration) < .01, f"Incorrect actual MP3 duration: {path.name}")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
                   check=True, timeout=30, capture_output=True)


def inspect(root: Path, *, decode: bool) -> dict:
    records = {}
    report = json.loads(read(root, "report.json", records))
    part0, part1 = (read(root, f"part{i:02}.ts", records) for i in (0, 1))
    require(report.get("source_partial_bytes") == len(part0) and report.get("source_full_bytes") == len(part0) + len(part1),
            "The actual owned fixture bytes disagree with the report")
    cases = report.get("cases")
    require(isinstance(cases, list) and len(cases) == len(EXPECTED) and
            {(row.get("locale"), row.get("case")) for row in cases} == EXPECTED, "Missing or duplicate audio regression cases")
    png_dimensions = import_module("verify-qa-evidence").png_dimensions
    dictionary_dir = Path(__file__).resolve().parents[1] / "src/lib/i18n/dictionaries"
    output_digests = set()
    for row in cases:
        locale, case = row["locale"], row["case"]
        name = f"{locale}-{case}"
        success = (locale, case) in SUCCESS
        dictionary = json.loads((dictionary_dir / f"{locale}.json").read_text())
        labels = dictionary["extractAudio"]
        status = dictionary["audioTool"]["statusCompleted"] if success else labels["errorRestricted" if case == "denied" else "errorIncomplete"]
        text = row.get("dialog")
        require(isinstance(text, str) and status in text and (success or labels["retry"] in text), f"Wrong terminal UI text: {name}")
        require(row.get("page_errors") == [], f"Page errors: {name}")
        calls = row.get("calls")
        require(isinstance(calls, list) and len(calls) == (2 if case == "retry-complete" else 1), f"Wrong request count: {name}")
        for call in calls:
            check_call(call)
        cores = row.get("core_requests")
        require(type(cores) is int and (cores > 0 if success else cores == 0), f"Unexpected engine activity: {name}")
        downloads = row.get("downloads")
        require(isinstance(downloads, list) and len(downloads) == int(success), f"Wrong download count: {name}")
        screenshot = read(root, name + ".png", records)
        require(png_dimensions(screenshot) == (1366, 844), f"Wrong screenshot size: {name}")
        if success:
            data = read(root, name + ".mp3", records)
            entry = downloads[0]
            duration = entry.get("duration_seconds")
            require(isinstance(entry.get("name"), str) and entry["name"].lower().endswith(".mp3") and
                    type(entry.get("bytes")) is int and entry["bytes"] == len(data) and entry.get("sha256") == digest(data) and
                    type(duration) in (int, float) and 3.8 <= duration <= 4.5, f"Invalid actual MP3 receipt: {name}")
            output_digests.add(digest(data))
            if decode:
                probe_media(root / (name + ".mp3"), duration)
    require(len(output_digests) == 1, "Full, full-range and retry outputs are not byte-identical")
    require({p.name for p in root.glob("*.png")} == {n for n in records if n.endswith(".png")} and
            {p.name for p in root.glob("*.mp3")} == {n for n in records if n.endswith(".mp3")}, "Unexpected or missing audio screenshot/output file")
    return {"scope": "controlled-browser-owned-silent-media", "cases": len(EXPECTED), "downloads": len(SUCCESS), "files": records}


def verify(root: Path, *, create: bool = False) -> str:
    path = root / MANIFEST
    manifest = inspect(root, decode=create)
    if create:
        require(not path.exists() and not path.is_symlink(), "Refusing to replace an existing audio evidence manifest")
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    require(path.is_file() and not path.is_symlink() and json.loads(path.read_text()) == manifest,
            "Audio evidence manifest missing or does not match actual artifacts")
    return digest(path.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--check-manifest", action="store_true", help="Recheck the existing manifest, without running decoders")
    args = parser.parse_args()
    print(f"{len(EXPECTED)} audio cases, {len(SUCCESS)} saved MP3s, {len(EXPECTED)} PNGs verified: {verify(args.root, create=not args.check_manifest)}")
