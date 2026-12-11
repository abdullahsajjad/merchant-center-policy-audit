import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from kb_scope import canonical_google_url, classify, page_key  # noqa: E402

CASES = [
    ("https://support.google.com/merchants/answer/6150127?hl=en", "merchants", 1, True, "merchants-answer"),
    ("https://support.google.com/merchants/topic/7259405?hl=fr", "merchants", 2, True, "merchants-topic"),
    ("https://support.google.com/merchants/table/15620279?hl=en", "merchants", 1, True, "merchants-table"),
    ("https://support.google.com/adspolicy/answer/6020955", "merchants", 2, True, "one-hop-adspolicy"),
    ("https://support.google.com/adspolicy/answer/1", "adspolicy", 3, False, "excluded-second-hop"),
    ("https://support.google.com/business/answer/9334169", "merchants", 1, True, "one-hop-business"),
    ("https://support.google.com/business/answer/2", "business", 2, False, "excluded-second-hop"),
    ("https://support.google.com/merchants/community?hl=en", "merchants", 1, False, "excluded-community"),
    ("https://support.google.com/merchants/thread/12345", "merchants", 1, False, "excluded-community"),
    ("https://support.google.com/merchants/gethelp", "merchants", 1, False, "excluded-community"),
    ("https://www.youtube.com/watch?v=1", "merchants", 1, False, "excluded-youtube"),
    ("https://developers.google.com/shopping-content", "merchants", 1, False, "excluded-developers"),
    ("https://policies.google.com/terms", "merchants", 1, False, "excluded-legal"),
    ("https://support.google.com/merchants/answer/6150127", "merchants", 5, False, "excluded-depth"),
    ("https://example.com/x", "merchants", 1, False, "excluded-non-google"),
    ("https://support.google.com/", "merchants", 1, False, "excluded-non-google"),
]


class ClassifyTests(unittest.TestCase):
    def test_classify_table(self):
        for url, from_family, depth, want_in, want_reason in CASES:
            with self.subTest(url=url):
                d = classify(url, from_family, depth)
                self.assertEqual((d.in_scope, d.reason), (want_in, want_reason))

    def test_family_assigned(self):
        self.assertEqual(classify("https://support.google.com/adspolicy/answer/1", "merchants", 1).family, "adspolicy")
        self.assertEqual(classify("https://support.google.com/business/answer/1", "merchants", 1).family, "business")
        self.assertEqual(classify("https://support.google.com/merchants/answer/1", "merchants", 1).family, "merchants")

    def test_seed_reason_at_depth_zero(self):
        self.assertEqual(classify("https://support.google.com/merchants/answer/6150127", None, 0).reason, "seed")


class CanonicalTests(unittest.TestCase):
    def test_canonical_forces_hl_en_and_drops_fragment(self):
        self.assertEqual(
            canonical_google_url("https://support.google.com/merchants/answer/6150127?hl=en-GB&visit_id=1#unreliable"),
            "https://support.google.com/merchants/answer/6150127?hl=en",
        )
        self.assertEqual(
            canonical_google_url("https://support.google.com/merchants/answer/6150127"),
            "https://support.google.com/merchants/answer/6150127?hl=en",
        )

    def test_page_key(self):
        self.assertEqual(page_key("https://support.google.com/merchants/answer/6150127?hl=en"), "merchants-answer-6150127")
        self.assertEqual(page_key("https://support.google.com/merchants/topic/7259405"), "merchants-topic-7259405")
        self.assertEqual(page_key("https://support.google.com/adspolicy/answer/6020955"), "adspolicy-answer-6020955")


if __name__ == "__main__":
    unittest.main()
