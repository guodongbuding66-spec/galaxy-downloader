"""Deterministic bounds for the native display-only status projection."""
from pathlib import Path
import sys
import unittest
import unicodedata

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"local-engine"))
from desktop_native_v17 import _project_transfer_detail, _status_clusters


class StatusProjectionTests(unittest.TestCase):
    def test_short_exact_including_newlines(self):
        for text in ("等待下载任务","OWNED short","第一行\nSecond line"):
            self.assertEqual(_project_transfer_detail(text,30,len),(text,False))

    def test_long_name_preserves_head_tail_and_two_lines(self):
        original="OWNED filename "+"abc_"*75+".mp4"
        projected,clipped=_project_transfer_detail(original,32,len)
        self.assertTrue(clipped)
        self.assertEqual(len(projected.splitlines()),2)
        self.assertTrue(projected.startswith("OWNED filename"))
        self.assertTrue(projected.endswith(".mp4"))
        self.assertIn("任务详情",projected)
        self.assertTrue(all(len(line)<=32 for line in projected.splitlines()))

    def test_multiline_error_preserves_first_last_cues(self):
        original="E-OWNED\n"+("合成原因 multilingual\n"*200)+"END-OWNED"
        projected,clipped=_project_transfer_detail(original,36,len)
        self.assertTrue(clipped)
        self.assertTrue(projected.startswith("E-OWNED"))
        self.assertTrue(projected.endswith("END-OWNED"))
        self.assertEqual(projected.count("\n"),1)
        self.assertTrue(all(len(line)<=36 for line in projected.splitlines()))

    def test_common_joined_unicode_is_not_split(self):
        text="A cafe\u0301 👩\u200d💻 🇨🇳 "+"👩\u200d💻 cafe\u0301 🇨🇳 "*32+".mp4"
        clusters=_status_clusters(text)
        self.assertIn("e\u0301",clusters)
        self.assertIn("👩\u200d💻",clusters)
        self.assertIn("🇨🇳",clusters)
        for width in (22,31,40):
            projected,clipped=_project_transfer_detail(text,width,len)
            self.assertTrue(clipped)
            self.assertFalse(projected.splitlines()[0].endswith("\u200d"))
            self.assertTrue(projected.endswith(".mp4"))
            self.assertTrue(all(len(line)<=width for line in projected.splitlines()))

    def test_unstable_glyph_is_an_exact_omission_not_corrupted_text(self):
        emoji="👩\u200d💻"
        for original,expected_head,expected_tail in (
            ("OWNED "+emoji+" .mp4","OWNED",".mp4"),
            (emoji+" tail.mp4","","tail.mp4"),
            ("OWNED head "+emoji,"OWNED head",""),
            (emoji,"",""),
            ("OWNED "+emoji+" middle "+emoji+" END","OWNED","END"),
        ):
            def measure(value):
                # The broken glyph must not enter layout fitting at all.
                self.assertNotIn(emoji,value)
                return len(value)
            visual,clipped=_project_transfer_detail(original,28,measure,
                                                     unreliable=lambda cluster: cluster==emoji)
            self.assertTrue(clipped)
            self.assertNotIn(emoji,visual)
            self.assertIn("任务详情",visual)
            self.assertTrue(visual.startswith(expected_head))
            self.assertTrue(visual.endswith(expected_tail))
            self.assertLessEqual(len(visual.splitlines()),2)
        healthy="OWNED ☺ 👩\u200d💻 .mp4"
        self.assertEqual(_project_transfer_detail(healthy,40,len,unreliable=lambda _:False),
                         (healthy,False))

    def test_extreme_text_keeps_bounded_measure_calls(self):
        calls=[]
        def measure(value):
            calls.append(len(value))
            return len(value)
        original="OWNED "+("x"*20000)+".bin"
        projected,clipped=_project_transfer_detail(original,40,measure)
        self.assertTrue(clipped)
        self.assertTrue(projected.endswith(".bin"))
        self.assertLess(len(calls),100)
        self.assertLessEqual(len(projected),81)


if __name__=="__main__":
    unittest.main(verbosity=2)
