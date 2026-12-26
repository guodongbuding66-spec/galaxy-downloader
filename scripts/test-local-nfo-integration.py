from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-engine"))

import external_ytdlp  # noqa: E402
import nfo_integration_policy as policy  # noqa: E402


class NfoIntegrationUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        policy._NFO_CONTEXT.job = None
        policy._NFO_CONTEXT.temp_dir = None
        policy._NFO_CONTEXT.info_template = None

    def tearDown(self) -> None:
        policy._NFO_CONTEXT.job = None
        policy._NFO_CONTEXT.temp_dir = None
        policy._NFO_CONTEXT.info_template = None

    def test_external_command_keeps_login_collection_and_media_output_contract(self) -> None:
        command = [
            "yt-dlp",
            "--no-write-info-json",
            "--cookies-from-browser",
            "edge",
            "--yes-playlist",
            "--playlist-items",
            "3,1",
            "-o",
            "downloads/%(title)s.%(ext)s",
            "--",
            "https://www.bilibili.com/video/BV1demo",
        ]
        policy._NFO_CONTEXT.info_template = "downloads/.galaxy-nfo/%(title)s.%(ext)s"
        updated = policy._apply_external_nfo_command(
            SimpleNamespace(include_nfo=True),
            list(command),
        )
        self.assertIn("--write-info-json", updated)
        self.assertNotIn("--no-write-info-json", updated)
        self.assertEqual(updated[updated.index("--cookies-from-browser") + 1], "edge")
        self.assertEqual(updated[updated.index("--playlist-items") + 1], "3,1")
        self.assertEqual(updated[updated.index("-o") + 1], "downloads/%(title)s.%(ext)s")
        info_outputs = [
            updated[index + 1]
            for index, value in enumerate(updated[:-1])
            if value == "-o" and updated[index + 1].startswith("infojson:")
        ]
        self.assertEqual(
            info_outputs,
            ["infojson:downloads/.galaxy-nfo/%(title)s.%(ext)s"],
        )
        self.assertEqual(updated[-2:], ["--", "https://www.bilibili.com/video/BV1demo"])

    def test_disabled_external_command_is_exactly_unchanged(self) -> None:
        command = ["yt-dlp", "--no-write-info-json", "--", "https://example.com/video"]
        policy._NFO_CONTEXT.info_template = "/tmp/info/%(title)s.%(ext)s"
        self.assertEqual(
            policy._apply_external_nfo_command(SimpleNamespace(include_nfo=False), list(command)),
            command,
        )

    def test_embedded_options_use_type_specific_infojson_template(self) -> None:
        policy._NFO_CONTEXT.info_template = "/tmp/.galaxy-nfo/%(title)s.%(ext)s"
        options = policy._apply_embedded_nfo_options(
            SimpleNamespace(include_nfo=True),
            {"outtmpl": "/downloads/%(title)s.%(ext)s", "writeinfojson": False},
        )
        self.assertTrue(options["writeinfojson"])
        self.assertEqual(options["outtmpl"]["default"], "/downloads/%(title)s.%(ext)s")
        self.assertEqual(
            options["outtmpl"]["infojson"],
            "/tmp/.galaxy-nfo/%(title)s.%(ext)s",
        )

    def test_promotion_is_bounded_and_refuses_symlink_target(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            staging = root / "stage"
            output = root / "output"
            staging.mkdir()
            output.mkdir()
            sample = {
                "id": "BV1demo",
                "extractor_key": "BiliBili",
                "title": "Demo",
                "description": "Description",
            }
            good = staging / "Demo [BV1demo].info.json"
            good.write_text(json.dumps(sample), encoding="utf-8")
            protected = root / "protected.txt"
            protected.write_text("keep", encoding="utf-8")
            target = output / "Demo [BV1demo].nfo"
            try:
                target.symlink_to(protected)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable on this platform")

            result = policy._promote_nfo_sidecars(staging, output)
            self.assertEqual(result.saved, ())
            self.assertEqual(len(result.failures), 1)
            self.assertEqual(protected.read_text(encoding="utf-8"), "keep")

    def test_same_name_regular_nfo_and_dangling_link_are_not_replaced(self) -> None:
        for dangling in (False, True):
            with self.subTest(dangling=dangling), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary) / "downloads"
                root.mkdir()
                workspace = policy._create_workspace(root, policy._directory_identity(root))
                info = workspace.temp_dir / "Demo.info.json"
                info.write_text(json.dumps({"title": "Generated", "id": "owned"}), encoding="utf-8")
                target = root / "Demo.nfo"
                if dangling:
                    try:
                        target.symlink_to(root / "never-create.nfo")
                    except (OSError, NotImplementedError):
                        self.skipTest("symlinks unavailable")
                else:
                    target.write_bytes(b"original user-authored NFO")
                result = policy._promote_nfo_sidecars(workspace.temp_dir, root, workspace=workspace)
                self.assertFalse(result.saved)
                self.assertEqual(len(result.failures), 1)
                if dangling:
                    self.assertTrue(target.is_symlink())
                    self.assertFalse((root / "never-create.nfo").exists())
                else:
                    self.assertEqual(target.read_bytes(), b"original user-authored NFO")
                workspace.discard(remove_directory=True)

    def test_replaced_root_and_temp_are_never_published_or_removed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "downloads"
            root.mkdir()
            workspace = policy._create_workspace(root, policy._directory_identity(root))
            info = workspace.temp_dir / "Demo.info.json"
            info.write_text(json.dumps({"title": "Generated", "id": "owned"}), encoding="utf-8")
            policy._record_metadata(workspace)
            moved = base / "original"
            root.rename(moved)
            root.mkdir()
            moved_temp = base / "moved-temp"
            workspace.temp_dir.rename(moved_temp)
            replacement = workspace.temp_dir
            replacement.mkdir()
            guard = replacement / "Demo.info.json"
            guard.write_text("unrelated user JSON", encoding="utf-8")
            result = policy._promote_nfo_sidecars(workspace.temp_dir, root, workspace=workspace)
            self.assertFalse(result.saved)
            self.assertTrue(result.failures)
            workspace.discard(remove_directory=True)
            self.assertEqual(guard.read_text(encoding="utf-8"), "unrelated user JSON")
            self.assertTrue((moved_temp / info.name).exists())
            self.assertEqual(list(root.iterdir()), [])
            self.assertFalse((root / "Demo.nfo").exists())

    def test_attempt_template_identity_and_unknown_entries_are_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "downloads"
            root.mkdir()
            workspace = policy._create_workspace(root, policy._directory_identity(root))
            try:
                policy._NFO_CONTEXT.workspace = workspace
                policy._NFO_CONTEXT.workspaces = [workspace]
                policy._NFO_CONTEXT.attempt_started = False
                policy._NFO_CONTEXT.info_template = policy._job_info_template(workspace.temp_dir)
                first = policy._context_template()
                self.assertEqual(first, policy.current_owned_info_template())
                info = workspace.temp_dir / "stale.info.json"
                info.write_text(json.dumps({"title": "stale metadata"}), encoding="utf-8")
                guard = workspace.temp_dir / "unknown-user-note.txt"
                guard.write_text("preserve", encoding="utf-8")
                second = policy._context_template()
                self.assertNotEqual(first, second)
                self.assertEqual(second, policy.current_owned_info_template())
                self.assertFalse(info.exists())
                self.assertEqual(guard.read_text(encoding="utf-8"), "preserve")
                current = policy._NFO_CONTEXT.workspace
                current.temp_dir.rename(root.parent / "moved-temp")
                current.temp_dir.mkdir()
                with self.assertRaises(policy.NfoSidecarError):
                    policy.current_owned_info_template()
            finally:
                policy._NFO_CONTEXT.workspace = None
                policy._NFO_CONTEXT.workspaces = []
                policy._NFO_CONTEXT.attempt_started = False
                policy._NFO_CONTEXT.info_template = None

    def test_cancelled_publication_does_not_write_nfo(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "downloads"
            root.mkdir()
            workspace = policy._create_workspace(root, policy._directory_identity(root))
            info = workspace.temp_dir / "Demo.info.json"
            info.write_text(json.dumps({"title": "Generated", "id": "owned"}), encoding="utf-8")
            result = policy._promote_nfo_sidecars(workspace.temp_dir, root, workspace=workspace, cancelled=lambda: True)
            self.assertFalse(result.saved)
            self.assertTrue(result.failures)
            self.assertFalse((root / "Demo.nfo").exists())
            workspace.discard(remove_directory=True)

    def test_discovery_is_deterministic_bounded_and_ignores_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "b.info.json").write_text("{}", encoding="utf-8")
            (root / "A.info.json").write_text("{}", encoding="utf-8")
            with patch.object(policy, "MAX_NFO_SIDECARS_PER_JOB", 1):
                files, truncated = policy._discover_info_json_files(root)
            self.assertEqual([path.name for path in files], ["A.info.json"])
            self.assertTrue(truncated)

    def test_policy_embedded_success_promotes_nfo_and_cleans_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            engine = self._fake_engine(root, mode="valid")
            original_builder = external_ytdlp.build_external_command
            try:
                Job = policy.install_nfo_sidecar_policy(engine)
                parsed = engine.parse_job(
                    "galaxy-downloader://download?url=https%3A%2F%2Fexample.com%2Fv&nfo=1"
                )
                self.assertIsInstance(parsed, Job)
                self.assertTrue(parsed.include_nfo)
                self.assertTrue(
                    engine.job_from_payload({
                        "sourceUrl": "https://example.com/v",
                        "includeNfo": True,
                    }).include_nfo
                )
                self.assertTrue(engine.job_to_payload(parsed)["includeNfo"])

                window = engine.EngineWindow(parsed)
                window._run_job()
                target = root / "Demo [BV1demo].nfo"
                self.assertTrue(target.is_file(), window._bridge.get("nfoSidecarWarning"))
                self.assertEqual(window._bridge["state"], "completed")
                self.assertEqual(window._bridge["nfoSidecarStatus"], "saved")
                self.assertEqual(window._bridge["nfoSidecarSavedCount"], 1)
                self.assertEqual(list(root.glob(".galaxy-nfo-*")), [])
                self.assertTrue(window.bridge_status()["nfoSidecar"])
                self.assertFalse(window.bridge_status()["nfoSidecarDefault"])
            finally:
                external_ytdlp.build_external_command = original_builder

    def test_windows_nfo_metadata_views_and_close_delayed_write(self) -> None:
        # Real owned filesystem fixture. Model Windows's own documented
        # path/fd ctime discrepancy and deferred write timestamp, while the
        # actual file identity, bytes and publication checks remain real.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "downloads"
            root.mkdir()
            workspace = policy._create_workspace(root, policy._directory_identity(root))
            info = workspace.temp_dir / "Demo.info.json"
            info.write_text(json.dumps({"title": "Owned NFO", "id": "owned"}), encoding="utf-8")
            workspace.record(info)
            actual_fstat = os.fstat
            actual_stamp = policy._stamp
            regular_calls = 0

            def windows_like(fd):
                nonlocal regular_calls
                item = actual_fstat(fd)
                if not stat.S_ISREG(item.st_mode):
                    return item
                regular_calls += 1
                birth = getattr(item, "st_birthtime_ns", item.st_ctime_ns)
                return SimpleNamespace(
                    st_dev=item.st_dev, st_ino=item.st_ino, st_mode=item.st_mode,
                    st_size=item.st_size,
                    # Fourth ordinary descriptor sample is the writer
                    # before close; its mtime may be stale until close.
                    st_mtime_ns=item.st_mtime_ns - (100 if regular_calls == 4 else 0),
                    st_birthtime_ns=birth, st_ctime_ns=item.st_ctime_ns + 100,
                    st_nlink=item.st_nlink, st_file_attributes=getattr(item, "st_file_attributes", 0),
                )

            with patch.object(policy, "_stamp", side_effect=lambda item: actual_stamp(item, windows=True)), patch(
                "nfo_integration_policy.os.fstat", side_effect=windows_like
            ):
                result = policy._convert_owned_metadata(workspace, info)
            self.assertIn(result, workspace.recorded)
            self.assertEqual(result.read_bytes(), policy.render_nfo(policy.parse_info_json(info.read_bytes())).encode("utf-8"))
            self.assertGreaterEqual(regular_calls, 6)

    def test_closed_nfo_bytes_are_verified_before_recording(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "downloads"
            root.mkdir()
            workspace = policy._create_workspace(root, policy._directory_identity(root))
            info = workspace.temp_dir / "Demo.info.json"
            info.write_text(json.dumps({"title": "Owned NFO", "id": "owned"}), encoding="utf-8")
            workspace.record(info)
            original = policy._read_owned_file

            def change_owned_output(owner, path, expected, limit):
                if path.suffix == ".nfo":
                    body = path.read_bytes()
                    stamp = path.stat()
                    path.write_bytes(bytes([body[0] ^ 1]) + body[1:])
                    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                return original(owner, path, expected, limit)

            with patch.object(policy, "_read_owned_file", side_effect=change_owned_output):
                with self.assertRaises(policy.NfoSidecarError):
                    policy._convert_owned_metadata(workspace, info)
            generated = workspace.temp_dir / "Demo.nfo"
            self.assertTrue(generated.is_file())
            self.assertNotIn(generated, workspace.recorded)
            self.assertFalse((root / generated.name).exists())

    def test_nfo_failure_never_changes_completed_media_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            engine = self._fake_engine(root, mode="malformed")
            original_builder = external_ytdlp.build_external_command
            try:
                policy.install_nfo_sidecar_policy(engine)
                job = engine.job_from_payload({
                    "sourceUrl": "https://example.com/v",
                    "includeNfo": True,
                })
                window = engine.EngineWindow(job)
                window._run_job()
                self.assertEqual(window._bridge["state"], "completed")
                self.assertEqual(window._bridge["nfoSidecarStatus"], "failed")
                self.assertEqual(window._bridge["nfoSidecarSavedCount"], 0)
                self.assertTrue(window._bridge["nfoSidecarWarning"])
                self.assertEqual(list(root.glob(".galaxy-nfo-*")), [])
            finally:
                external_ytdlp.build_external_command = original_builder

    def test_completed_media_without_metadata_is_fail_visible_not_stuck_preparing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            engine = self._fake_engine(root, mode="missing")
            original_builder = external_ytdlp.build_external_command
            try:
                policy.install_nfo_sidecar_policy(engine)
                job = engine.job_from_payload({
                    "sourceUrl": "https://example.com/v",
                    "includeNfo": True,
                })
                window = engine.EngineWindow(job)
                window._run_job()
                self.assertEqual(window._bridge["state"], "completed")
                self.assertEqual(window._bridge["nfoSidecarStatus"], "failed")
                self.assertIn("no NFO metadata", window._bridge["nfoSidecarWarning"])
                self.assertEqual(list(root.glob(".galaxy-nfo-*")), [])
            finally:
                external_ytdlp.build_external_command = original_builder

    def test_cancelled_media_discards_metadata_and_preserves_media_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            engine = self._fake_engine(root, mode="cancelled")
            original_builder = external_ytdlp.build_external_command
            try:
                policy.install_nfo_sidecar_policy(engine)
                job = engine.job_from_payload({
                    "sourceUrl": "https://example.com/v",
                    "includeNfo": True,
                })
                window = engine.EngineWindow(job)
                window._run_job()
                self.assertEqual(window._bridge["state"], "cancelled")
                self.assertEqual(window._bridge["nfoSidecarStatus"], "cancelled")
                self.assertFalse((root / "Demo [BV1demo].nfo").exists())
                self.assertEqual(list(root.glob(".galaxy-nfo-*")), [])
            finally:
                external_ytdlp.build_external_command = original_builder

    @staticmethod
    def _fake_engine(root: Path, *, mode: str):
        @dataclass(frozen=True)
        class BaseJob:
            source_url: str

        def parse_job(raw: str):
            query = parse_qs(urlparse(raw).query)
            return engine.Job(query.get("url", ["https://example.com/v"])[0])

        def job_from_payload(payload):
            return engine.Job(str(payload.get("sourceUrl") or "https://example.com/v"))

        def job_to_payload(job):
            return {"sourceUrl": job.source_url}

        class Window:
            def __init__(self, job):
                self.job = job
                self._bridge = {"state": "ready"}

            def _update_bridge(self, **changes):
                self._bridge.update(changes)

            def bridge_status(self):
                return dict(self._bridge)

            def build_options(self):
                return {
                    "outtmpl": str(root / "%(title)s.%(ext)s"),
                    "writeinfojson": False,
                }

            def _run_external_job(self, _executable):
                return False

            def _run_job(self):
                options = self.build_options()
                info_template = options["outtmpl"]["infojson"]
                staging = Path(info_template).parent
                staging.mkdir(parents=True, exist_ok=True)
                info = staging / "Demo [BV1demo].info.json"
                if mode == "malformed":
                    info.write_text("{", encoding="utf-8")
                elif mode in {"valid", "cancelled"}:
                    info.write_text(
                        json.dumps({
                            "id": "BV1demo",
                            "extractor_key": "BiliBili",
                            "title": "Demo",
                            "description": "Description",
                        }),
                        encoding="utf-8",
                    )
                self._bridge["state"] = "cancelled" if mode == "cancelled" else "completed"

        engine = SimpleNamespace(
            Job=BaseJob,
            EngineWindow=Window,
            parse_job=parse_job,
            job_from_payload=job_from_payload,
            job_to_payload=job_to_payload,
            _bool=lambda value, default=False: (
                default
                if value is None
                else str(value).lower() in {"1", "true", "yes", "on"}
            ),
            default_download_dir=lambda: root,
        )
        return engine


if __name__ == "__main__":
    unittest.main()
