import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import audit  # noqa: E402
from audit import applicable, coverage, derive_parents, import_claude, walk  # noqa: E402

RET = "https://juniperlane.example/refund_returns/"
P2 = "https://juniperlane.example/product/red/"


def n(nid, ct, params, parent=None, applies=None, sev="account-suspending", same_as=None):
    return {"id": nid, "type": "requirement", "statement": "s", "paraphrase": "p", "severity": sev, "check_type": ct,
            "check_params": params, "applies_when": applies or {}, "evidence_needed": "e", "fix_template": "Fix {page_role}",
            "source_page": "merchants-answer-1", "source_quote": "q", "from_candidates": [], "parent": parent,
            "policy": "misrepresentation", "suspension_reason": "Misrepresentation", "same_as": same_as or [], "depends_on": []}


GRAPH = {"kb_version": {"pages": 1, "newest_fetch": "2026-11-02T00:00:00Z"}, "policies": [], "suspension_reasons": [], "requirements": [
    n("req-1-001", "manual", {"instruction": "derived"}),
    n("req-1-002", "page_exists", {"page_role": "returns"}, parent="req-1-001"),
    n("req-1-003", "claims_absent", {"family": "health", "scope": "all"}, parent="req-1-001"),
    n("req-1-004", "image_origin", {"sample": 5}, applies={"offers_local_pickup": True}),
    n("req-1-005", "text_present", {"page_role": "returns", "patterns": [r"days"], "all_required": True}, applies={"has_gtins": True}),
    n("req-1-006", "page_exists", {"page_role": "terms"}, sev="warning"),
    n("req-1-007", "page_exists", {"page_role": "returns"}, same_as=["req-1-002"]),
]}
FACTS = {"start_url": "https://juniperlane.example/", "https": {"all_https": True, "mixed_content_urls": []},
         "pages": {RET: {"role": "returns", "title": "Returns", "status": 200, "word_count": 100, "text": "14 days", "contacts": {}, "claim_hits": []},
                   P2: {"role": "product", "title": "Red", "status": 200, "word_count": 50, "text": "healing", "contacts": {},
                        "claim_hits": [{"family": "health", "match": "healing", "context": "healing"}]}},
         "policy_texts": {"returns": {"url": RET, "text": "14 days"}}, "footer": {"links": [], "contacts": {}}, "header": {"links": []}}
COND = {"inferred": {"offers_local_pickup": False}, "evidence": {}, "confirmed": True, "confirmed_values": {"offers_local_pickup": False}}


class ApplicabilityTests(unittest.TestCase):
    def test_unknown_condition_key_runs_node(self):
        ok, why = applicable(GRAPH["requirements"][4], COND)
        self.assertTrue(ok)
        self.assertIn("has_gtins", why)

    def test_false_condition_marks_not_applicable_with_name(self):
        ok, why = applicable(GRAPH["requirements"][3], COND)
        self.assertFalse(ok)
        self.assertIn("offers_local_pickup", why)


class WalkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_walk_writes_results_pending_and_not_applicable(self):
        res = walk(GRAPH, FACTS, None, COND, self.run)
        r = res["results"]
        self.assertEqual(r["req-1-002"]["verdict"], "met")
        self.assertEqual(r["req-1-002"]["decided_by"], "python")
        self.assertEqual(r["req-1-004"]["verdict"], "not_applicable")
        self.assertIn("offers_local_pickup", r["req-1-004"]["evidence"][0]["observation"])
        self.assertEqual(r["req-1-005"]["verdict"], "met")
        self.assertEqual(r["req-1-006"]["verdict"], "not_met")
        self.assertEqual(r["req-1-006"]["fix"], "Fix terms")
        self.assertEqual(r["req-1-006"]["owner"], "developer")
        self.assertEqual(r["req-1-007"]["verdict"], "met")
        self.assertEqual(r["req-1-007"]["decided_by"], "same_as")
        pending = json.loads((self.run / "pending-claude.json").read_text())["nodes"]
        ids = sorted(p["node"]["id"] for p in pending)
        self.assertEqual(ids, ["req-1-003"])  # claims hit needs review; 001 is a parent; 004 not applicable
        self.assertEqual(pending[0]["facts_packet"]["hits"][0]["url"], P2)
        self.assertNotIn("req-1-003", r)
        self.assertNotIn("req-1-001", r)

    def test_resume_skips_existing_results(self):
        pre = {"site": "x", "results": {"req-1-002": {"verdict": "not_met", "evidence": [{"url": "u", "observation": "o"}], "decided_by": "python",
                                                        "check_type": "page_exists", "severity": "account-suspending"}}}
        (self.run / "results.json").write_text(json.dumps(pre))
        res = walk(GRAPH, FACTS, None, COND, self.run)
        self.assertEqual(res["results"]["req-1-002"]["verdict"], "not_met")

    def test_import_rejects_missing_evidence_and_bad_enums(self):
        walk(GRAPH, FACTS, None, COND, self.run)
        errs = import_claude(self.run, GRAPH, [{"node_id": "req-1-003", "verdict": "not_met", "evidence": [], "fix": "x", "owner": "developer", "effort": "S"}])
        self.assertTrue(any("evidence" in e for e in errs))
        errs = import_claude(self.run, GRAPH, [{"node_id": "req-1-003", "verdict": "maybe", "evidence": [{"url": "u", "observation": "o"}], "fix": "x", "owner": "developer", "effort": "S"}])
        self.assertTrue(any("verdict" in e for e in errs))
        errs = import_claude(self.run, GRAPH, [{"node_id": "req-1-003", "verdict": "not_met", "evidence": [{"url": "u", "observation": "o"}], "fix": "x", "owner": "client", "effort": "M"}])
        self.assertEqual(errs, [])
        res = json.loads((self.run / "results.json").read_text())
        self.assertEqual(res["results"]["req-1-003"]["decided_by"], "claude")
        pending = json.loads((self.run / "pending-claude.json").read_text())["nodes"]
        self.assertEqual(pending, [])

    def test_parent_derivation_and_coverage(self):
        walk(GRAPH, FACTS, None, COND, self.run)
        import_claude(self.run, GRAPH, [{"node_id": "req-1-003", "verdict": "not_met", "evidence": [{"url": "u", "observation": "o"}], "fix": "x", "owner": "client", "effort": "M"}])
        res = json.loads((self.run / "results.json").read_text())
        derive_parents(GRAPH, res)
        self.assertEqual(res["results"]["req-1-001"]["verdict"], "not_met")
        self.assertEqual(res["results"]["req-1-001"]["decided_by"], "derived")
        cov = coverage(GRAPH, res, self.run)
        self.assertEqual(cov["done"], 7)
        self.assertEqual(cov["total"], 7)
        self.assertEqual(cov["pending_claude"], 0)
        self.assertEqual(cov["by_verdict"]["not_applicable"], 1)

    def test_coverage_incomplete_until_claude_done(self):
        walk(GRAPH, FACTS, None, COND, self.run)
        res = json.loads((self.run / "results.json").read_text())
        derive_parents(GRAPH, res)
        self.assertNotIn("req-1-001", res["results"])  # child 003 undecided → parent waits
        cov = coverage(GRAPH, res, self.run)
        self.assertLess(cov["done"], cov["total"])
        self.assertEqual(cov["pending_claude"], 1)


class CliTests(unittest.TestCase):
    def test_refuses_when_queue_pending(self):
        with tempfile.TemporaryDirectory() as d:
            kb = Path(d) / "kb"
            (kb / "extract").mkdir(parents=True)
            (kb / "requirements.json").write_text(json.dumps(GRAPH))
            (kb / "extract" / "queue.json").write_text(json.dumps({"pending": ["merchants-answer-9"], "done": {}}))
            rc = audit.main(["https://juniperlane.example", "--kb-dir", str(kb), "--run-dir", str(Path(d) / "run")])
            self.assertEqual(rc, 3)

    def test_exit_4_until_conditions_confirmed(self):
        with tempfile.TemporaryDirectory() as d:
            kb = Path(d) / "kb"
            (kb / "extract").mkdir(parents=True)
            (kb / "requirements.json").write_text(json.dumps(GRAPH))
            (kb / "extract" / "queue.json").write_text(json.dumps({"pending": [], "done": {"merchants-answer-1": {}}}))
            run = Path(d) / "run"
            (run / "site").mkdir(parents=True)
            (run / "site" / "manifest.json").write_text(json.dumps({"host": "juniperlane.example", "pages": []}))
            (run / "conditions.json").write_text(json.dumps({"inferred": {"offers_local_pickup": False}, "evidence": {}, "confirmed": False}))
            (run / "facts.json").write_text(json.dumps(FACTS))
            rc = audit.main(["https://juniperlane.example", "--kb-dir", str(kb), "--run-dir", str(run)])
            self.assertEqual(rc, 4)
            c = json.loads((run / "conditions.json").read_text())
            c["confirmed"] = True
            (run / "conditions.json").write_text(json.dumps(c))
            rc = audit.main(["https://juniperlane.example", "--kb-dir", str(kb), "--run-dir", str(run)])
            self.assertEqual(rc, 5)  # claude node pending → not complete yet
            self.assertTrue((run / "results.json").exists())


if __name__ == "__main__":
    unittest.main()


class FeedSampleTests(unittest.TestCase):
    def test_ensure_sample_pages_fetches_missing_products(self):
        from audit import ensure_sample_pages
        with tempfile.TemporaryDirectory() as d:
            run = Path(d)
            (run / "site" / "pages").mkdir(parents=True)
            manifest = {"start_url": "https://juniperlane.example/", "host": "juniperlane.example", "pages": [], "selected": []}
            (run / "site" / "manifest.json").write_text(json.dumps(manifest))
            sample = [{"id": "1", "link": "https://juniperlane.example/product/a/"}, {"id": "2", "link": "https://juniperlane.example/product/b/?utm_source=x"}]
            fetched = []

            def fake_scrape(urls):
                fetched.extend(urls)
                return [{"url": u, "final_url": u, "status": 200, "title": "T", "markdown": "Add to cart " * 20, "html": "<main><p>Add to cart</p></main>", "links": [],
                         "fetched_at": "x", "head": {"meta": {}, "jsonld": [], "hreflang": [], "canonical": None}} for u in urls]

            added = ensure_sample_pages(run, sample, ["https://juniperlane.example/product/a/"], scrape=fake_scrape)
            self.assertEqual(fetched, ["https://juniperlane.example/product/b/"])
            self.assertEqual(added, 1)
            m = json.loads((run / "site" / "manifest.json").read_text())
            self.assertEqual(m["pages"][-1]["role"], "product")
            self.assertEqual(m["pages"][-1]["why"], "feed sample")
            self.assertTrue((run / "site" / m["pages"][-1]["file"]).exists())


class HandoffAndFeedAttributeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.run = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_pending_file_has_shared_context_once(self):
        g = dict(GRAPH, requirements=GRAPH["requirements"] + [n("req-1-008", "manual", {"instruction": "do X"}), n("req-1-009", "manual", {"instruction": "do Y"})])
        walk(g, FACTS, None, COND, self.run)
        p = json.loads((self.run / "pending-claude.json").read_text())
        self.assertIn("shared", p); self.assertIn("nodes", p)
        self.assertIn("policy_texts", p["shared"])
        for e in p["nodes"]:
            self.assertNotIn("policy_texts", e["facts_packet"]); self.assertNotIn("page_index", e["facts_packet"])
        self.assertEqual(sorted(e["node"]["id"] for e in p["nodes"]), ["req-1-003", "req-1-008", "req-1-009"])

    def test_requires_feed_attribute_decided_by_python(self):
        node_abs = n("req-1-010", "manual", {"instruction": "Only when the attribute is submitted: check warranty"})
        node_abs["requires_feed_attribute"] = "warranty"
        node_pres = n("req-1-011", "manual", {"instruction": "Only when the attribute is submitted: check brand"})
        node_pres["requires_feed_attribute"] = "brand"
        g = dict(GRAPH, requirements=GRAPH["requirements"] + [node_abs, node_pres])
        feed = {"items": {"1": {"id": "1", "brand": "G", "price": "1 USD", "link": P2}}, "join": {"matched": {"1": P2}}, "attributes_present": ["id", "brand", "price", "link"]}
        res = walk(g, FACTS, feed, COND, self.run)
        self.assertEqual(res["results"]["req-1-010"]["verdict"], "not_applicable")
        self.assertIn("warranty", res["results"]["req-1-010"]["evidence"][0]["observation"])
        self.assertNotIn("req-1-011", res["results"])  # present attribute: still Claude's call
        res2 = walk(g, FACTS, None, COND, self.run / "nofeed")
        self.assertEqual(res2["results"]["req-1-010"]["verdict"], "cannot_verify")
