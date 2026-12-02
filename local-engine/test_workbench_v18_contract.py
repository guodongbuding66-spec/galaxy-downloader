import pathlib
import unittest
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parent

class IdParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=[]
    def handle_starttag(self, tag, attrs):
        self.ids.extend(value for key,value in attrs if key=="id")

class WorkbenchContract(unittest.TestCase):
    def test_preserves_required_ids(self):
        parser=IdParser()
        parser.feed((ROOT/"web-dashboard/index.html").read_text(encoding="utf-8"))
        self.assertEqual(len(parser.ids),len(set(parser.ids)))
        for required in ("quickDownloadForm","quickSourceUrl","quickInspectButton","previewResult","dashboardView","downloadsView","libraryView","transcriptView","recentJobs","metricActive","connectionDot"):
            self.assertIn(required,parser.ids)
    def test_hidden_views_and_responsive_layout(self):
        css=(ROOT/"web-dashboard/workbench-v18.css").read_text(encoding="utf-8")
        self.assertIn("#dashboardView.is-hidden",css)
        self.assertIn("max-width:780px",css)
        self.assertIn("prefers-reduced-motion",css)
    def test_assets_served_and_native_hooks_preserved(self):
        server=(ROOT/"headless_web_dashboard.py").read_text(encoding="utf-8")
        for name in ("workbench-v18.css","workbench-v18.js"):
            self.assertIn("/dashboard/"+name,server)
            self.assertTrue((ROOT/"web-dashboard"/name).is_file())
        native=(ROOT/"desktop_native_v17.py").read_text(encoding="utf-8")
        self.assertIn("run_after_build_ui_hooks(window)",native)
        self.assertIn("_arrange_buttons(header_actions",native)
        self.assertIn("_scroll_surface(body",native)

if __name__=="__main__":
    unittest.main()
