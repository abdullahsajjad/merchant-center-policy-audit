import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import kb_crawl  # noqa: E402
from kb_crawl import FetchedPage, crawl, extract_candidate_links, refresh  # noqa: E402

M = "https://support.google.com/merchants/answer/"


def fake_fetcher(pages: dict, counter: dict):
    """pages: canonical url -> (final_url, title, markdown, links)."""

    def fetch(url: str) -> FetchedPage:
        counter["n"] = counter.get("n", 0) + 1
        final, title, md, links = pages[url]
        return FetchedPage(final_url=final, title=title, markdown=md, html=f"<p>{md}</p>", links=links,
                           fetched_at="2026-11-02T00:00:00Z", status=200)

    return fetch


class CrawlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kb = Path(self.tmp.name) / "kb"

    def tearDown(self):
        self.tmp.cleanup()

    def test_bfs_respects_cap_and_records_capped(self):
        extra = [f"{M}{100 + i}?hl=en" for i in range(10)]
        pages = {f"{M}1?hl=en": (f"{M}1?hl=en", "One", "# One", extra)}
        for u in extra:
            pages[u] = (u, "X", "# X", [])
        counter = {}
        idx = crawl([f"{M}1"], self.kb, depth=1, cap=4, fetch=fake_fetcher(pages, counter), threshold=500, yes=True)
        self.assertEqual(len(idx["pages"]), 4)
        self.assertEqual(len(idx["capped"]), 7)
        self.assertEqual(counter["n"], 4)
        self.assertEqual(len(list((self.kb / "pages").glob("*.md"))), 4)

    def test_redirected_seed_stored_once_with_alias(self):
        pages = {
            f"{M}99999?hl=en": (f"{M}13585221?hl=en", "Real", "# Real", []),
            f"{M}13585221?hl=en": (f"{M}13585221?hl=en", "Real", "# Real", []),
        }
        idx = crawl([f"{M}99999", f"{M}13585221"], self.kb, depth=0, cap=10, fetch=fake_fetcher(pages, {}), threshold=500, yes=True)
        self.assertEqual(list(idx["pages"]), ["merchants-answer-13585221"])
        self.assertIn(f"{M}99999?hl=en", idx["pages"]["merchants-answer-13585221"]["aliases"])

    def test_resume_skips_fetched_pages(self):
        pages = {f"{M}1?hl=en": (f"{M}1?hl=en", "One", "# One", [f"{M}2?hl=en"]), f"{M}2?hl=en": (f"{M}2?hl=en", "Two", "# Two", [])}
        c = {}
        crawl([f"{M}1"], self.kb, depth=1, cap=10, fetch=fake_fetcher(pages, c), threshold=500, yes=True)
        self.assertEqual(c["n"], 2)
        c2 = {}
        crawl([f"{M}1"], self.kb, depth=1, cap=10, fetch=fake_fetcher(pages, c2), threshold=500, yes=True)
        self.assertEqual(c2.get("n", 0), 0)

    def test_links_filtered_through_classify(self):
        links = [f"{M}2", "https://support.google.com/merchants/community?hl=en", "https://support.google.com/adspolicy/answer/5"]
        ok, skipped = extract_candidate_links(links, "merchants", depth=1)
        self.assertEqual([u for u, _, _ in ok], [f"{M}2?hl=en", "https://support.google.com/adspolicy/answer/5?hl=en"])
        self.assertEqual(skipped, [("https://support.google.com/merchants/community?hl=en", "excluded-community")])

    def test_page_front_matter_written(self):
        pages = {f"{M}1?hl=en": (f"{M}1?hl=en", "One", "# One body", [f"{M}2"])}
        pages[f"{M}2?hl=en"] = (f"{M}2?hl=en", "Two", "# Two", [])
        crawl([f"{M}1"], self.kb, depth=0, cap=10, fetch=fake_fetcher(pages, {}), threshold=500, yes=True)
        text = (self.kb / "pages" / "merchants-answer-1.md").read_text()
        self.assertIn('title: "One"', text)
        self.assertIn("in_scope_reason: \"seed\"", text)
        self.assertIn(f"  - \"{M}2?hl=en\"", text)
        self.assertTrue(text.rstrip().endswith("# One body"))

    def test_raising_depth_expands_stored_pages(self):
        pages = {f"{M}1?hl=en": (f"{M}1?hl=en", "One", "# One", [f"{M}2"]), f"{M}2?hl=en": (f"{M}2?hl=en", "Two", "# Two", [])}
        crawl([f"{M}1"], self.kb, depth=0, cap=10, fetch=fake_fetcher(pages, {}), threshold=500, yes=True)
        # simulate an index written before the frontier existed (or wiped): expansion must come from stored out_urls
        ip = self.kb / "index.json"
        data = json.loads(ip.read_text()); data["frontier"] = []; ip.write_text(json.dumps(data))
        c = {}
        idx = crawl([f"{M}1"], self.kb, depth=1, cap=10, fetch=fake_fetcher(pages, c), threshold=500, yes=True)
        self.assertEqual(c["n"], 1)
        self.assertIn("merchants-answer-2", idx["pages"])

    def test_credit_estimate_bounded_by_remaining_cap(self):
        # 1 seed linking to 600 pages, cap 50: the gate must see at most 49 (not 600) and not exit
        extra = [f"{M}{1000 + i}?hl=en" for i in range(600)]
        pages = {f"{M}1?hl=en": (f"{M}1?hl=en", "One", "# One", extra)}
        for u in extra:
            pages[u] = (u, "X", "# X", [])
        seen = []
        import kb_crawl as kc
        orig = kc.credit_gate
        kc.credit_gate = lambda n, threshold, yes, label="": seen.append(n) or orig(n, threshold, yes, label)
        try:
            idx = crawl([f"{M}1"], self.kb, depth=1, cap=50, fetch=fake_fetcher(pages, {}), threshold=500, yes=False)
        finally:
            kc.credit_gate = orig
        self.assertEqual(len(idx["pages"]), 50)
        self.assertLessEqual(max(seen), 49)

    def test_links_beyond_run_depth_kept_in_frontier(self):
        pages = {f"{M}1?hl=en": (f"{M}1?hl=en", "One", "# One", [f"{M}2", f"{M}3"])}
        idx = crawl([f"{M}1"], self.kb, depth=0, cap=10, fetch=fake_fetcher(pages, {}), threshold=500, yes=True)
        self.assertEqual(sorted(f["url"] for f in idx["frontier"]), [f"{M}2?hl=en", f"{M}3?hl=en"])
        self.assertTrue(all(f["depth"] == 1 for f in idx["frontier"]))

    def test_refresh_writes_changes_file_on_hash_change(self):
        pages = {f"{M}1?hl=en": (f"{M}1?hl=en", "One", "# One", [])}
        crawl([f"{M}1"], self.kb, depth=0, cap=10, fetch=fake_fetcher(pages, {}), threshold=500, yes=True)
        pages[f"{M}1?hl=en"] = (f"{M}1?hl=en", "One", "# One changed", [])
        changes_path = refresh(self.kb, fetch=fake_fetcher(pages, {}), threshold=500, yes=True, date="2026-11-03")
        self.assertEqual(changes_path.name, "changes-2026-11-03.md")
        self.assertIn("merchants-answer-1", changes_path.read_text())
        idx = json.loads((self.kb / "index.json").read_text())
        self.assertTrue(idx["pages"]["merchants-answer-1"]["needs_review"])

    @unittest.skip("public copy: needs a crawled Google help page, which is not redistributed here")
    def test_parse_scrape_json_fixture(self):
        raw = json.loads((Path(__file__).parent / "fixtures" / "fc_scrape_6150127.json").read_text())
        fp = kb_crawl.parse_scrape_result(f"{M}6150127?hl=en", raw)
        self.assertEqual(fp.title, "Misrepresentation - Google Merchant Center Help")
        self.assertIn("# Misrepresentation", fp.markdown)
        self.assertIn(f"{M}13585221", fp.links)


if __name__ == "__main__":
    unittest.main()


class ContentHashTests(unittest.TestCase):
    def test_content_hash_ignores_visit_id_nonce_and_boilerplate(self):
        from kb_crawl import content_hash
        a = ("[Skip](https://support.google.com/merchants/answer/1?hl=en&visit_id=639292192455042509-482207924&rd=1#x)\n\n# T\n\nRule text.\n\n"
             "1132914051519269529\n\n## Was this helpful?\n\nfeedback form A\n")
        b = ("[Skip](https://support.google.com/merchants/answer/1?hl=en#x)\n\n# T\n\nRule text.\n\n"
             "7053092306263624853\n\n## Was this helpful?\n\nfeedback form B\n")
        self.assertEqual(content_hash(a), content_hash(b))
        self.assertNotEqual(content_hash(a), content_hash(a.replace("Rule text.", "Rule text changed.")))

    def test_refresh_does_not_flag_noise_only_change(self):
        pages = {f"{M}1?hl=en": (f"{M}1?hl=en", "One", "# One\n\n[Go](https://support.google.com/merchants/answer/1?hl=en&visit_id=639292192455042509-482207924&rd=1#a)\n\nRule.\n\n1132914051519269529\n", [])}
        crawl([f"{M}1"], self.kb, depth=0, cap=10, fetch=fake_fetcher(pages, {}), threshold=500, yes=True)
        pages[f"{M}1?hl=en"] = (f"{M}1?hl=en", "One", "# One\n\n[Go](https://support.google.com/merchants/answer/1?hl=en#a)\n\nRule.\n\n7053092306263624853\n", [])
        out = refresh(self.kb, fetch=fake_fetcher(pages, {}), threshold=500, yes=True, date="2026-11-03")
        idx = json.loads((self.kb / "index.json").read_text())
        self.assertFalse(idx["pages"]["merchants-answer-1"]["needs_review"])
        self.assertIn("Changed: 0", out.read_text())

    def test_crawl_keeps_needs_review_flag_and_does_not_refetch(self):
        pages = {f"{M}1?hl=en": (f"{M}1?hl=en", "One", "# One", [])}
        crawl([f"{M}1"], self.kb, depth=0, cap=10, fetch=fake_fetcher(pages, {}), threshold=500, yes=True)
        ip = self.kb / "index.json"; d = json.loads(ip.read_text()); d["pages"]["merchants-answer-1"]["needs_review"] = True; ip.write_text(json.dumps(d))
        c = {}
        idx = crawl([f"{M}1"], self.kb, depth=0, cap=10, fetch=fake_fetcher(pages, c), threshold=500, yes=True)
        self.assertEqual(c.get("n", 0), 0)
        self.assertTrue(idx["pages"]["merchants-answer-1"]["needs_review"])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.kb = Path(self.tmp.name) / "kb"

    def tearDown(self):
        self.tmp.cleanup()
