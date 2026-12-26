"""Filesystem-level output publication gates, including the real Windows
no-replace rename primitive and the same-volume POSIX link primitive.
"""
from __future__ import annotations

import errno
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-engine"))

from aria2_output_guard import Aria2OutputGuard, Aria2TransferError, directory_identity, safe_output_basename
from aria2_transfer import Aria2TransferOptions, build_aria2_command


class OutputSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.ident = directory_identity(self.root)
        self.assertIsNotNone(self.ident)
        self.guards = []

    def tearDown(self):
        for guard in self.guards:
            guard.release()
        self.temp.cleanup()

    def guard(self, name="", direct=True):
        guard = Aria2OutputGuard(self.root, self.ident, name, direct=direct)
        self.guards.append(guard)
        return guard

    def finish(self, guard, name="owned.bin"):
        stage,_,continuing=guard.prepare()
        self.assertFalse(continuing)
        (stage/name).write_bytes(b"verified fixture output")
        guard.child_exited(0)
        return stage

    def test_actual_atomic_primitive_refuses_file_created_after_preflight(self):
        guard=self.guard("owned.bin")
        stage=self.finish(guard)
        final=self.root/"owned.bin"
        primitive="rename" if os.name=="nt" else "link"
        original=getattr(os,primitive)
        invoked=[]
        def race(source,destination,*args,**kwargs):
            final.write_bytes(b"EXTERNAL EXISTING FILE")
            invoked.append(True)
            return original(source,destination,*args,**kwargs)
        with patch(f"aria2_output_guard.os.{primitive}",side_effect=race):
            with self.assertRaises(Aria2TransferError):
                guard.publish()
        self.assertTrue(invoked)
        self.assertEqual(final.read_bytes(),b"EXTERNAL EXISTING FILE")
        self.assertEqual((stage/"owned.bin").read_bytes(),b"verified fixture output")
        self.assertIsNone(guard.confirmed_output_path())
        final.unlink()  # test-owned conflict; explicit simulated user resolution
        guard.release()
        self.assertTrue(guard.ready)
        guard.publish()
        self.assertEqual(final.read_bytes(),b"verified fixture output")
        self.assertFalse(stage.exists())

    def test_live_location_no_longer_confirms_equal_length_modified_file(self):
        guard=self.guard("owned.bin")
        self.finish(guard)
        guard.publish()
        final=self.root/"owned.bin"
        self.assertEqual(guard.confirmed_output_path(),final)
        stamp=final.stat()
        final.write_bytes(b"x"*stamp.st_size)
        # Ensure a distinct observable modification even on coarse filesystems.
        os.utime(final, ns=(stamp.st_atime_ns,stamp.st_mtime_ns+4_000_000_000))
        self.assertIsNone(guard.confirmed_output_path())
        self.assertEqual(final.read_bytes(),b"x"*stamp.st_size)

    def test_unsupported_atomic_operation_has_no_overwrite_or_copy_fallback(self):
        guard=self.guard("owned.bin")
        stage=self.finish(guard)
        primitive="rename" if os.name=="nt" else "link"
        with patch(f"aria2_output_guard.os.{primitive}",side_effect=OSError(errno.ENOTSUP,"fixture")):
            with self.assertRaisesRegex(Aria2TransferError,"无法安全无覆盖"):
                guard.publish()
        self.assertFalse((self.root/"owned.bin").exists())
        self.assertEqual((stage/"owned.bin").read_bytes(),b"verified fixture output")

    def test_progressive_checkpoint_must_be_unique_and_unchanged(self):
        guard=self.guard("owned.bin")
        stage,_,_=guard.prepare()
        (stage/"owned.bin").write_bytes(b"partial")
        (stage/"owned.bin.aria2").write_bytes(b"control")
        guard.child_exited(2)
        self.assertEqual(guard.prepare(),(stage,"owned.bin",True))
        (stage/"owned.bin").write_bytes(b"MODIFIED")
        with self.assertRaisesRegex(Aria2TransferError,"暂存文件已变化"):
            guard.prepare()
        self.assertEqual((stage/"owned.bin").read_bytes(),b"MODIFIED")

    def test_control_missing_cannot_be_assumed_from_partial_size(self):
        guard=self.guard("owned.bin")
        stage,_,_=guard.prepare()
        (stage/"owned.bin").write_bytes(b"partial without verified control")
        guard.child_exited(2)
        with self.assertRaisesRegex(Aria2TransferError,"缺少"):
            guard.prepare()
        self.assertTrue((stage/"owned.bin").is_file())
        self.assertFalse((self.root/"owned.bin").exists())

    def test_new_session_never_adopts_other_checkpoint(self):
        old=self.guard("owned.bin")
        stage,_,_=old.prepare()
        (stage/"owned.bin").write_bytes(b"previous session")
        (stage/"owned.bin.aria2").write_bytes(b"previous control")
        old.child_exited(2)
        old.release()
        new=self.guard("owned.bin")
        fresh,_,continuing=new.prepare()
        self.assertNotEqual(fresh,stage)
        self.assertFalse(continuing)
        self.assertEqual(list(fresh.iterdir()),[])
        self.assertEqual((stage/"owned.bin").read_bytes(),b"previous session")

    def test_torrent_uses_visible_separate_output_directories(self):
        incumbent=self.root/"multi"/"file.bin"
        incumbent.parent.mkdir();incumbent.write_bytes(b"unrelated")
        one=self.guard(direct=False);two=self.guard(direct=False)
        first,_,_=one.prepare();second,_,_=two.prepare()
        self.assertNotEqual(first,second)
        self.assertTrue(first.name.startswith("galaxy-torrent-"))
        (first/"multi").mkdir();(first/"multi"/"file.bin").write_bytes(b"fixture")
        one.child_exited(0);one.publish()
        self.assertEqual(one.recovery_directory(),first)
        self.assertEqual(incumbent.read_bytes(),b"unrelated")
        self.assertIsNone(one.confirmed_output_path())

    def test_torrent_control_leftover_prevents_unverified_completion(self):
        guard=self.guard(direct=False)
        stage,_,_=guard.prepare()
        (stage/"multi").mkdir()
        (stage/"multi"/"file.bin").write_bytes(b"partial fixture")
        (stage/"file.bin.aria2").write_bytes(b"checkpoint")
        guard.child_exited(0)
        with self.assertRaisesRegex(Aria2TransferError,"仍包含断点"):
            guard.publish()
        self.assertEqual((stage/"multi"/"file.bin").read_bytes(),b"partial fixture")

    def test_raw_diagnostic_builder_refuses_nonempty_destination(self):
        fixture = self.root/"old.bin.aria2"
        fixture.write_bytes(b"external checkpoint")
        for source, name in (("https://fixture.invalid/old.bin", "old.bin"),
                             ("https://fixture.invalid/opaque", ""),
                             ("magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567", "")):
            with self.subTest(source=source, name=name):
                with self.assertRaisesRegex(Aria2TransferError,"独立空目录"):
                    build_aria2_command(Path("aria2c"), Aria2TransferOptions(source,self.root,name))
                self.assertEqual(fixture.read_bytes(),b"external checkpoint")
        fixture.unlink()
        with self.assertRaisesRegex(Aria2TransferError,"单一完整 HTTP 响应"):
            build_aria2_command(Path("aria2c"), Aria2TransferOptions("https://fixture.invalid/opaque",self.root))
        command=build_aria2_command(Path("aria2c"), Aria2TransferOptions("https://fixture.invalid/opaque",self.root,sha256="a"*64))
        self.assertIn("--continue=false",command)
        self.assertIn("--allow-overwrite=false",command)

    def test_portable_basename_rejects_control_ads_and_device_names(self):
        for name in ("foo/bar",r"foo\\bar","data.aria2","COM1.txt","COM¹.txt","COM1 .txt","NUL","AUX.log","a:b","..","trailing.","trailing ","a?b","a\n",""):
            with self.subTest(name=name):
                with self.assertRaises(Aria2TransferError):
                    safe_output_basename(name)
        self.assertEqual(safe_output_basename("示例 1.mp4"),"示例 1.mp4")

    def test_staging_identity_not_followed_after_rename_and_replacement(self):
        guard=self.guard("owned.bin")
        stage,_,_=guard.prepare()
        (stage/"owned.bin").write_bytes(b"partial")
        (stage/"owned.bin.aria2").write_bytes(b"control")
        guard.child_exited(2)
        saved=stage.with_name(stage.name+"-saved")
        stage.rename(saved);stage.mkdir()
        with self.assertRaises(Aria2TransferError):
            guard.prepare()
        self.assertEqual(list(stage.iterdir()),[])
        stage.rmdir();saved.rename(stage)
        self.assertEqual(guard.prepare(),(stage,"owned.bin",True))


if __name__=="__main__":
    unittest.main(verbosity=2)
