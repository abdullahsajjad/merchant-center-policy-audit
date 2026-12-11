import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402
from common import (  # noqa: E402
    credit_gate,
    normalize_url,
    read_page_md,
    same_page,
    write_json_atomic,
    write_page_md,
)


class NormalizeTests(unittest.TestCase):
    def test_normalize_strips_fragment_and_tracking(self):
        self.assertEqual(
            normalize_url("https://Example.com/a/?utm_source=x&b=1#top"),
            "https://example.com/a/?b=1",
        )

    def test_normalize_drops_default_port_and_keeps_path_case(self):
        self.assertEqual(normalize_url("HTTPS://x.com:443/Path?fbclid=1"), "https://x.com/Path")

    def test_same_page_ignores_scheme_and_trailing_slash(self):
        self.assertTrue(same_page("http://juniperlane.example/product/x", "https://juniperlane.example/product/x/"))
        self.assertFalse(same_page("https://juniperlane.example/product/x", "https://juniperlane.example/product/y"))


class AtomicWriteTests(unittest.TestCase):
    def test_atomic_write_leaves_no_partial_file(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "out.json"
            with mock.patch("common.os.replace", side_effect=OSError("boom")):
                with self.assertRaises(OSError):
                    write_json_atomic(target, {"a": 1})
            self.assertFalse(target.exists())
            write_json_atomic(target, {"a": 1})
            self.assertEqual(json.loads(target.read_text()), {"a": 1})
            self.assertEqual([p.name for p in Path(d).iterdir()], ["out.json"])


class PageMdTests(unittest.TestCase):
    def test_page_md_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.md"
            front = {
                "url": "https://x",
                "title": "T: with colon",
                "fetched_at": "2026-11-02T00:00:00Z",
                "sha256": "ab",
                "depth": 1,
                "links": ["https://a", "https://b"],
            }
            write_page_md(p, front, "# Body\n\ntext")
            got_front, got_body = read_page_md(p)
            self.assertEqual(got_front, front)
            self.assertEqual(got_body, "# Body\n\ntext")


class CreditGateTests(unittest.TestCase):
    def test_credit_gate_exits_over_threshold(self):
        with self.assertRaises(SystemExit) as cm:
            credit_gate(501, 500, yes=False)
        self.assertEqual(cm.exception.code, 2)
        credit_gate(501, 500, yes=True)
        credit_gate(499, 500, yes=False)

    def test_sha256_text(self):
        self.assertEqual(len(common.sha256_text("abc")), 64)


if __name__ == "__main__":
    unittest.main()


class FirecrawlRetryTests(unittest.TestCase):
    def setUp(self):
        self._interval = common.MIN_INTERVAL
        common.MIN_INTERVAL = 0

    def tearDown(self):
        common.MIN_INTERVAL = self._interval

    def test_run_firecrawl_retries_on_rate_limit_then_succeeds(self):
        calls = {"n": 0}

        def fake_run(cmd, cwd, capture_output, text, timeout):
            calls["n"] += 1
            out = cmd[cmd.index("-o") + 1]
            if calls["n"] < 3:
                return mock.Mock(returncode=0, stdout="Error: Rate limit exceeded. please retry after 5s", stderr="")
            Path(out).write_text('{"ok": true}')
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch("common.subprocess.run", side_effect=fake_run), mock.patch("common.time.sleep") as sl:
            self.assertEqual(common.run_firecrawl(["scrape", "https://x"], retries=4, backoff=0.01), {"ok": True})
        self.assertEqual(calls["n"], 3)
        self.assertGreaterEqual(sl.call_count, 2)

    def test_run_firecrawl_gives_up_after_retries(self):
        def fake_run(cmd, cwd, capture_output, text, timeout):
            return mock.Mock(returncode=0, stdout="Error: Rate limit exceeded", stderr="")

        with mock.patch("common.subprocess.run", side_effect=fake_run), mock.patch("common.time.sleep"):
            with self.assertRaises(common.FirecrawlError):
                common.run_firecrawl(["scrape", "https://x"], retries=2, backoff=0.01)
