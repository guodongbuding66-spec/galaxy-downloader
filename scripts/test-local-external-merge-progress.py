"""Exercise the real yt-dlp CLI subprocess progress protocol on owned tracks."""
from __future__ import annotations

import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-engine"))
from external_ytdlp import download_with_external_ytdlp


def main():
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    assert ffmpeg and ffprobe
    with tempfile.TemporaryDirectory(prefix="galaxy-owned-external-") as directory:
        root = Path(directory)
        for filename, args in (
            ("video.mp4", ["-f", "lavfi", "-i", "testsrc2=size=160x90:rate=15", "-t", "2", "-c:v", "libx264", "-threads", "1", "-an"]),
            ("audio.m4a", ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "2", "-c:a", "aac", "-vn"]),
        ):
            subprocess.run([ffmpeg, "-v", "error", *args, "-y", str(root / filename)], check=True, timeout=20)

        class Source(SimpleHTTPRequestHandler):
            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Source, directory=str(root)))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        source = origin + "/owned"
        # Test-only executable wrapper injects a local extractor into the *real*
        # CLI. yt-dlp argument parsing, HTTP, progress templates, subprocess,
        # FFmpeg and after_move path are untouched.
        executable = root / "owned-ytdlp"
        executable.write_text(
            f"""#!{sys.executable}
import yt_dlp
from yt_dlp.extractor.common import InfoExtractor
class OwnedFixtureIE(InfoExtractor):
    _VALID_URL = r'http://127\\.0\\.0\\.1:\\d+/owned'
    def _real_extract(self, source):
        assert source == {source!r}
        return {{
            'id':'owned-cli', 'title':'Owned silent CLI fixture', 'duration':2,
            'formats': [
                {{'format_id':'v','url':{origin + '/video.mp4'!r},'ext':'mp4','vcodec':'avc1.64001e','acodec':'none','width':160,'height':90,'filesize':{(root / 'video.mp4').stat().st_size},'protocol':'http'}},
                {{'format_id':'a','url':{origin + '/audio.m4a'!r},'ext':'m4a','vcodec':'none','acodec':'mp4a.40.2','abr':96,'filesize':{(root / 'audio.m4a').stat().st_size},'protocol':'http'}},
            ],
        }}
class OwnedYDL(yt_dlp.YoutubeDL):
    def __init__(self, options):
        super().__init__(options)
        self.add_info_extractor(OwnedFixtureIE())
    def extract_info(self, source, *args, **kwargs):
        if source == {source!r}: kwargs['ie_key'] = 'OwnedFixture'
        return super().extract_info(source, *args, **kwargs)
yt_dlp.YoutubeDL = OwnedYDL
yt_dlp.main()
""",
            encoding="utf-8",
        )
        executable.chmod(0o700)
        output = root / "output"
        output.mkdir()
        events = []
        try:
            final = download_with_external_ytdlp(
                executable, source,
                format_selector="bv+ba/b", output_template=str(output / "%(title)s.%(ext)s"),
                ffmpeg_location=Path(ffmpeg).parent, browser="none", playlist=False,
                include_subtitle=False, subtitle_language=None, include_cover=False,
                collection_mode="single", selected_items=None,
                cancelled=lambda: False,
                on_progress=lambda *values: events.append(("download", values[0])),
                on_status=lambda line: events.append(("status", line)),
            )
            assert final and final.is_file() and final.parent == output, final
            merger_start = events.index(("status", "[GalaxyPostprocess] Merger started"))
            merger_finish = events.index(("status", "[GalaxyPostprocess] Merger finished"))
            assert merger_start < merger_finish
            assert any(event[0] == "download" for event in events[:merger_start])
            assert any(event == ("status", "[GalaxyPostprocess] MoveFiles finished") for event in events[merger_finish:])
            probe = subprocess.run(
                [ffprobe, "-v", "error", "-show_entries", "stream=codec_name,codec_type:format=duration", "-of", "json", str(final)],
                capture_output=True, text=True, check=True, timeout=15,
            )
            info = json.loads(probe.stdout)
            assert {row["codec_type"]: row["codec_name"] for row in info["streams"]} == {"video": "h264", "audio": "aac"}
            assert abs(float(info["format"]["duration"]) - 2) < 0.05
            subprocess.run([ffmpeg, "-v", "error", "-i", str(final), "-f", "null", "-"], check=True, timeout=15)
            print(json.dumps({"actualCliEvents": events, "completeProbe": info}), flush=True)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    main()
