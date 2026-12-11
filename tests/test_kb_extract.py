import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import kb_extract  # noqa: E402
from kb_extract import accept, build_candidates, split_candidates, validate_node, write_graph_md  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
KB_REAL = Path(__file__).resolve().parents[1] / "kb"

MD = """# How to fix: Something

Your website must provide a way for customers to purchase the products you advertise.

## Step 1: Review your website checkout process

1. Open your product pages and click **Add to cart**.
2. Ensure your checkout process doesn't break at any point.
   - The billing address can't be restricted to certain countries.
   - Websites that only allow a customer to request a quote are not supported.

Scamming people isn't allowed

- **Examples (non-exhaustive):**
  - Present a false identity, business name, or contact information
  - Charging customers for products typically available for free

## Requirements

- Shipping cost shown at checkout.
- Returns window stated.

| Attribute | Requirement |
| --- | --- |
| price | Required. Must match the landing page. |

Learn more about [Building trust](https://support.google.com/merchants/answer/13693865).

## Was this helpful?

Give feedback about this article
"""


def good_node(**over):
    n = {
        "id": "req-test-001",
        "type": "requirement",
        "statement": "Your website must provide a way for customers to purchase the products you advertise.",
        "paraphrase": "Customers must be able to buy on the site itself.",
        "severity": "account-suspending",
        "check_type": "page_exists",
        "check_params": {"page_role": "checkout"},
        "applies_when": {},
        "evidence_needed": "checkout page URL",
        "fix_template": "Add a working checkout page",
        "source_page": "merchants-answer-test",
        "source_quote": "Your website must provide a way",
        "source_anchor": "",
        "from_candidates": [1],
        "parent": None,
        "policy": "checkout-incomplete",
        "suspension_reason": "Checkout incomplete",
    }
    n.update(over)
    return n


class SplitTests(unittest.TestCase):
    def test_split_finds_modal_numbered_bullet_and_table_candidates(self):
        sections = split_candidates(MD)
        texts = [c["text"] for s in sections for c in s["candidates"]]
        self.assertIn("Your website must provide a way for customers to purchase the products you advertise.", texts)
        self.assertTrue(any(t.startswith("Ensure your checkout process") for t in texts))
        self.assertTrue(any("request a quote are not supported" in t for t in texts))
        self.assertTrue(any(t == "Shipping cost shown at checkout." for t in texts))
        self.assertIn("Present a false identity, business name, or contact information", texts)
        self.assertNotIn("Examples (non-exhaustive):", texts)
        self.assertTrue(any("price" in t and "Must match the landing page" in t for t in texts))
        self.assertFalse(any("Give feedback" in t or "Learn more about" in t for t in texts))
        numbers = [c["n"] for s in sections for c in s["candidates"]]
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))

    @unittest.skip("public copy: needs a crawled Google help page, which is not redistributed here")
    def test_split_on_real_misrepresentation_page(self):
        front_body = (KB_REAL / "pages" / "merchants-answer-6150127.md").read_text()
        body = front_body.split("\n---\n", 1)[1]
        sections = split_candidates(body)
        texts = [c["text"] for s in sections for c in s["candidates"]]
        self.assertGreaterEqual(len(texts), 20)
        self.assertTrue(any(t.startswith("Offers that prompt customers to initiate a purchase") for t in texts))
        self.assertFalse(any("Was this helpful" in t for t in texts))
        headings = [s["heading"] for s in sections]
        self.assertIn("Unreliable claims", headings)
        self.assertFalse(any(t.startswith("!") or "Not supported Scamming" in t for t in texts))


class ValidateTests(unittest.TestCase):
    def test_validate_accepts_good_node(self):
        self.assertEqual(validate_node(good_node(), known_ids=set()), [])

    def test_validate_rejects_bad_params(self):
        errs = validate_node(good_node(check_type="text_present", check_params={"page_role": "returns"}), set())
        self.assertTrue(any("patterns" in e for e in errs))

    def test_validate_rejects_bad_enums_and_unknown_condition(self):
        errs = validate_node(good_node(severity="high", applies_when={"sells_cars": True}), set())
        self.assertTrue(any("severity" in e for e in errs))
        self.assertTrue(any("sells_cars" in e for e in errs))

    def test_parent_must_exist(self):
        errs = validate_node(good_node(parent="req-missing"), known_ids={"req-test-001"})
        self.assertTrue(any("parent" in e for e in errs))
        self.assertEqual(validate_node(good_node(id="req-test-002", parent="req-test-001"), {"req-test-001"}), [])


class AcceptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kb = Path(self.tmp.name) / "kb"
        (self.kb / "pages").mkdir(parents=True)
        (self.kb / "pages" / "merchants-answer-test.md").write_text(
            '---\nkey: "merchants-answer-test"\nurl: "https://support.google.com/merchants/answer/test?hl=en"\ntitle: "T"\n'
            'fetched_at: "2026-11-02T00:00:00Z"\nsha256: "x"\nlinks:\n---\n\n' + MD)
        (self.kb / "index.json").write_text(json.dumps({"pages": {"merchants-answer-test": {
            "url": "https://support.google.com/merchants/answer/test?hl=en", "title": "T", "fetched_at": "2026-11-02T00:00:00Z",
            "sha256": "x"}}}))
        self.n_cands = build_candidates(self.kb, "merchants-answer-test")

    def tearDown(self):
        self.tmp.cleanup()

    def _review(self, nodes, rejected):
        return {"page": "merchants-answer-test", "nodes": nodes, "rejected": rejected, "no_requirements_because": None}

    def test_candidates_file_and_queue_written(self):
        c = json.loads((self.kb / "extract" / "merchants-answer-test.candidates.json").read_text())
        self.assertEqual(c["page"], "merchants-answer-test")
        self.assertGreater(self.n_cands, 3)
        q = json.loads((self.kb / "extract" / "queue.json").read_text())
        self.assertEqual(q["pending"], ["merchants-answer-test"])

    def test_accept_requires_full_coverage(self):
        rejected = [{"n": i, "reason": "x"} for i in range(2, self.n_cands)]  # misses the last one
        rc = accept(self.kb, "merchants-answer-test", self._review([good_node()], rejected))
        self.assertEqual(rc, 1)
        self.assertFalse((self.kb / "requirements.json").exists())

    def test_accept_merges_and_marks_done(self):
        rejected = [{"n": i, "reason": "x"} for i in range(2, self.n_cands + 1)]
        rc = accept(self.kb, "merchants-answer-test", self._review([good_node()], rejected))
        self.assertEqual(rc, 0)
        req = json.loads((self.kb / "requirements.json").read_text())
        self.assertEqual([n["id"] for n in req["requirements"]], ["req-test-001"])
        self.assertEqual(req["kb_version"]["pages"], 1)
        q = json.loads((self.kb / "extract" / "queue.json").read_text())
        self.assertEqual(q["pending"], [])
        self.assertEqual(q["done"]["merchants-answer-test"]["nodes"], 1)
        self.assertIn("req-test-001", (self.kb / "graph.md").read_text())

    def test_accept_rejects_invalid_node(self):
        rejected = [{"n": i, "reason": "x"} for i in range(2, self.n_cands + 1)]
        rc = accept(self.kb, "merchants-answer-test", self._review([good_node(severity="bogus")], rejected))
        self.assertEqual(rc, 1)

    def test_no_requirements_page_is_done_with_note(self):
        rc = accept(self.kb, "merchants-answer-test", {"page": "merchants-answer-test", "nodes": [], "rejected": [],
                                                      "no_requirements_because": "navigation page only"})
        self.assertEqual(rc, 0)
        q = json.loads((self.kb / "extract" / "queue.json").read_text())
        self.assertEqual(q["done"]["merchants-answer-test"]["no_requirements_because"], "navigation page only")


if __name__ == "__main__":
    unittest.main()


class DryRunTests(AcceptTests):
    def test_dry_run_validates_without_writing(self):
        rejected = [{"n": i, "reason": "x"} for i in range(2, self.n_cands + 1)]
        rc = accept(self.kb, "merchants-answer-test", self._review([good_node()], rejected), dry_run=True)
        self.assertEqual(rc, 0)
        self.assertFalse((self.kb / "requirements.json").exists())
        q = json.loads((self.kb / "extract" / "queue.json").read_text())
        self.assertEqual(q["pending"], ["merchants-answer-test"])
        rc = accept(self.kb, "merchants-answer-test", self._review([good_node(severity="bogus")], rejected), dry_run=True)
        self.assertEqual(rc, 1)
