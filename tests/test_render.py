import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from render_csv import CSV_COLUMNS, render_csv  # noqa: E402
from render_html import render_html  # noqa: E402


def n(nid, sev, ct="text_present", parent=None):
    return {"id": nid, "type": "requirement", "statement": f"Google says {nid}", "paraphrase": f"Builder words {nid}", "severity": sev,
            "check_type": ct, "check_params": {}, "applies_when": {}, "evidence_needed": "e", "fix_template": "fix", "source_page": "merchants-answer-6150127",
            "source_quote": "q", "source_anchor": "#x", "from_candidates": [], "parent": parent, "policy": "misrepresentation",
            "suspension_reason": "Misrepresentation", "same_as": [], "depends_on": []}


GRAPH = {"kb_version": {"pages": 6, "newest_fetch": "2026-11-02T10:47:26Z"}, "policies": [], "suspension_reasons": [], "requirements": [
    n("req-a-001", "account-suspending", "manual"), n("req-a-002", "warning", parent="req-a-001"), n("req-a-003", "account-suspending", parent="req-a-001"),
    n("req-a-004", "item-disapproving"), n("req-a-005", "warning", "manual"), n("req-a-006", "account-suspending"), n("req-a-007", "item-disapproving"),
]}
RESULTS = {"site": "https://juniperlane.example/", "started_at": "2026-11-02T12:00:00Z", "kb_version": GRAPH["kb_version"], "graph_incomplete_pages": 0,
           "conditions": {"offers_local_pickup": False, "multiple_locales": False}, "feed": {"source": "x.xml", "items": 218}, "results": {
    "req-a-002": {"verdict": "not_met", "severity": "warning", "check_type": "text_present", "evidence": [{"url": "https://juniperlane.example/faq/", "quote": "bad words"}], "fix": "Fix warning thing", "owner": "client", "effort": "L", "decided_by": "python"},
    "req-a-003": {"verdict": "not_met", "severity": "account-suspending", "check_type": "text_present", "evidence": [{"url": "https://juniperlane.example/refund_returns/", "observation": "missing"}], "fix": "Fix critical thing", "owner": "developer", "effort": "M", "decided_by": "claude"},
    "req-a-001": {"verdict": "not_met", "severity": "account-suspending", "check_type": "manual", "evidence": [{"url": "", "observation": "derived"}], "fix": "Fix children", "owner": "developer", "effort": "M", "decided_by": "derived", "children": ["req-a-002", "req-a-003"]},
    "req-a-004": {"verdict": "not_met", "severity": "item-disapproving", "check_type": "text_present", "evidence": [{"url": "https://juniperlane.example/product/x/", "quote": "q"}], "fix": "Fix item thing", "owner": "developer", "effort": "S", "decided_by": "python"},
    "req-a-005": {"verdict": "cannot_verify", "severity": "warning", "check_type": "manual", "evidence": [{"url": "", "observation": "do X by hand"}], "note": "manual: do X", "decided_by": "python"},
    "req-a-006": {"verdict": "met", "severity": "account-suspending", "check_type": "text_present", "evidence": [{"url": "https://juniperlane.example/", "quote": "ok"}], "decided_by": "python"},
    "req-a-007": {"verdict": "not_applicable", "severity": "item-disapproving", "check_type": "text_present", "evidence": [{"url": "", "observation": "not applicable: offers_local_pickup=False"}], "decided_by": "python"},
}}


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = Path(self.tmp.name)
        (self.run / "results.json").write_text(json.dumps(RESULTS))
        self.kb = self.run / "kb"
        self.kb.mkdir()
        (self.kb / "requirements.json").write_text(json.dumps(GRAPH))

    def tearDown(self):
        self.tmp.cleanup()

    def test_html_header_counts_and_order(self):
        out = render_html(self.run, self.kb)
        html = out.read_text()
        self.assertIn("juniperlane.example", html)
        self.assertIn("6 pages", html)
        self.assertNotIn("Graph incomplete", html)
        self.assertIn("<title>", html)
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn('<meta charset="utf-8">', html)
        self.assertIn('name="viewport"', html)
        # fix list: account-suspending leaf (003) before item (004) before warning (002); parent 001 not listed as its own card
        i3, i4, i2 = html.index("Fix critical thing"), html.index("Fix item thing"), html.index("Fix warning thing")
        self.assertTrue(i3 < i4 < i2)
        self.assertIn("Builder words req-a-003", html)
        self.assertIn("https://support.google.com/merchants/answer/6150127?hl=en#x", html)
        self.assertIn("<details", html)
        self.assertIn("Passed", html)
        self.assertIn("Not applicable", html)
        self.assertIn("do X by hand", html)
        self.assertIn("prefers-color-scheme: dark", html)

    def test_html_banner_when_incomplete(self):
        r = dict(RESULTS, graph_incomplete_pages=3)
        (self.run / "results.json").write_text(json.dumps(r))
        html = render_html(self.run, self.kb).read_text()
        self.assertIn("Graph incomplete: 3 pages unreviewed", html)

    def test_html_lists_untested_locales(self):
        r = dict(RESULTS, conditions={"multiple_locales": True})
        (self.run / "results.json").write_text(json.dumps(r))
        html = render_html(self.run, self.kb).read_text()
        self.assertIn("Untested locales", html)

    def test_csv_rows_and_header(self):
        out = render_csv(self.run, self.kb)
        rows = list(csv.reader(io.StringIO(out.read_text())))
        self.assertEqual(rows[0], CSV_COLUMNS)
        leaves = [n for n in GRAPH["requirements"] if n["id"] not in {"req-a-001"}]
        self.assertEqual(len(rows) - 1, len(leaves))
        self.assertEqual(rows[1][0], "req-a-003")  # severity then effort order
        self.assertEqual(rows[0][:4], ["node_id", "severity", "verdict", "paraphrase"])


if __name__ == "__main__":
    unittest.main()
