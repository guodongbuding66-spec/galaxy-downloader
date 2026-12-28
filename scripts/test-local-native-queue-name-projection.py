"""Deterministic display-only queue name projection contracts."""
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'local-engine'))
from _desktop_ui_impl import _queue_display_projection

class QueueNameProjection(unittest.TestCase):
    def test_short_and_healthy_joined_glyph_unchanged(self):
        raw='Owned cafe\u0301 👩\u200d💻.mp4'
        self.assertEqual(_queue_display_projection(raw,30,len,2,lambda _:False),(raw,False))
    def test_same_prefix_suffix_distinct_and_bounded(self):
        common='Owned common multilingual 日本語 한국어 '*3
        for ending in ('A-01.mp4','B-02.mkv'):
            out,clipped=_queue_display_projection(common+ending,22,len,2,lambda _:False)
            self.assertTrue(clipped);self.assertTrue(out.endswith(ending));self.assertIn('…',out)
            self.assertTrue(all(len(line)<=22 for line in out.splitlines()))
    def test_native_unreliable_cluster_not_measured(self):
        emoji='👩\u200d💻'
        for raw in (f'OWNED {emoji} END.webm',f'{emoji} END.webm',f'OWNED {emoji}',emoji):
            def measure(text):
                self.assertNotIn(emoji,text);return len(text)
            out,clipped=_queue_display_projection(raw,22,measure,2,lambda c:c==emoji)
            self.assertTrue(clipped);self.assertIn('…',out);self.assertNotIn(emoji,out)
            if raw.endswith('.webm'):self.assertTrue(out.endswith('END.webm'))
    def test_secondary_one_line_and_domain_end(self):
        raw='owned-fixture-name-with-common-prefix-segment.qa-tail.invalid'
        out,clipped=_queue_display_projection(raw,31,len,1,lambda _:False)
        self.assertTrue(clipped);self.assertNotIn('\n',out);self.assertIn('…',out)
        self.assertTrue(out.endswith('qa-tail.invalid'));self.assertLessEqual(len(out),31)

if __name__=='__main__':unittest.main(verbosity=2)
