import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from checks import Verdict, run_check  # noqa: E402

H = "https://juniperlane.example/"
RET = "https://juniperlane.example/refund_returns/"
SHIP = "https://juniperlane.example/shipping-information/"
CON = "https://juniperlane.example/contact-us/"
ABOUT = "https://juniperlane.example/about/"
P1 = "https://juniperlane.example/product/silver-lotus-necklace/"
P2 = "https://juniperlane.example/product/red-diamond-pendant-necklace/"


def page(role, title, text, **kw):
    d = {"role": role, "title": title, "status": 200, "word_count": len(text.split()), "text": text,
         "footer_links": [], "header_links": [], "contacts": {"phones": [], "emails": [], "addresses": []},
         "prices": [], "availability": None, "brand": None, "jsonld": [], "payment_logos": [], "reviews_present": False,
         "claim_hits": [], "images": []}
    d.update(kw)
    return d


FACTS = {
    "https": {"all_https": True, "mixed_content_urls": []},
    "pages": {
        H: page("home", "Juniper Lane", "Welcome. " * 30, footer_links=[{"text": "Refund and Returns Policy", "href": RET, "role": "returns"},
                                                              {"text": "Shipping Information", "href": SHIP, "role": "shipping"},
                                                              {"text": "Contact Us", "href": CON, "role": "contact"}],
             contacts={"phones": ["3476328507"], "emails": ["info@juniperlane.example"], "addresses": ["1806 Lacombe Ave, Bronx, NY 10473"]}),
        RET: page("returns", "Refund and Returns Policy", "You may return items within 14 days of delivery. Refunds are issued to the original payment method within 5 business days. " * 3),
        SHIP: page("shipping", "Shipping Information", "Flat rate $6.99 under $50, free shipping over $50. Orders ship within 1-3 business days from the Bronx, NY. " * 3),
        CON: page("contact", "Contact Us", "1806 Lacombe Ave, Bronx, NY 10473. Call (347) 632-8507 or email info@juniperlane.example. " * 3,
                  contacts={"phones": ["3476328507"], "emails": ["info@juniperlane.example"], "addresses": ["1806 Lacombe Ave, Bronx, NY 10473"]}),
        ABOUT: page("about", "About", "Founded in the Bronx. Call (347) 632-8508. " * 5,
                    contacts={"phones": ["3476328508"], "emails": [], "addresses": []}),
        P1: page("product", "Silver Lotus Necklace - Juniper Lane", "Add to cart. Sterling silver necklace. " * 5,
                 prices=[{"value": 34.99, "currency": "USD", "source": "jsonld"}], availability="in_stock", brand="Juniper Lane",
                 claim_hits=[{"family": "material", "match": "Sterling silver", "context": "Sterling silver necklace"}]),
        P2: page("product", "Red Diamond Pendant Necklace - Juniper Lane", "Add to cart. Symbolizes healing. " * 5,
                 prices=[{"value": 29.99, "currency": "USD", "source": "jsonld"}], availability="in_stock", brand="Juniper Lane",
                 claim_hits=[{"family": "health", "match": "healing", "context": "Symbolizes healing"}]),
    },
    "policy_texts": {"returns": {"url": RET, "text": "You may return items within 14 days of delivery. Refunds are issued to the original payment method."},
                     "shipping": {"url": SHIP, "text": "Flat rate $6.99 under $50, free shipping over $50. Orders ship within 1-3 business days from the Bronx, NY."},
                     "contact": {"url": CON, "text": "1806 Lacombe Ave, Bronx, NY 10473. Call (347) 632-8507."}},
    "footer": {"links": [{"text": "Refund and Returns Policy", "href": RET, "role": "returns"}, {"text": "Shipping Information", "href": SHIP, "role": "shipping"}],
               "contacts": {"phones": ["3476328507"], "emails": ["info@juniperlane.example"], "addresses": ["1806 Lacombe Ave, Bronx, NY 10473"]}},
    "header": {"links": [{"text": "Shop", "href": "https://juniperlane.example/shop/", "role": "category"}]},
    "nav": {"footer_roles": ["returns", "shipping", "contact"], "header_roles": ["category"]},
}
FEED = {
    "items": {
        "1363": {"id": "1363", "price": "34.99 USD", "sale_price": "", "availability": "in_stock", "title": "Silver Lotus Necklace", "brand": "Juniper Lane", "link": P1},
        "5775": {"id": "5775", "price": "24.99 USD", "sale_price": "", "availability": "out_of_stock", "title": "Red Diamond Pendant Necklace", "brand": "Juniper Lane", "link": P2},
    },
    "join": {"matched": {"1363": P1, "5775": P2}, "unmatched_items": [], "pages_without_item": []},
}


def node(ct, params, nid="req-x-001"):
    return {"id": nid, "check_type": ct, "check_params": params}


class CheckTests(unittest.TestCase):
    def test_page_exists(self):
        v = run_check(node("page_exists", {"page_role": "returns"}), FACTS, None)
        self.assertEqual(v.verdict, "met")
        self.assertEqual(v.evidence[0]["url"], RET)
        self.assertEqual(run_check(node("page_exists", {"page_role": "terms"}), FACTS, None).verdict, "not_met")

    def test_link_in_footer_or_nav(self):
        self.assertEqual(run_check(node("link_in_footer_or_nav", {"page_role": "returns", "location": "footer"}), FACTS, None).verdict, "met")
        self.assertEqual(run_check(node("link_in_footer_or_nav", {"page_role": "returns", "location": "header"}), FACTS, None).verdict, "not_met")
        self.assertEqual(run_check(node("link_in_footer_or_nav", {"page_role": "privacy", "location": "any"}), FACTS, None).verdict, "not_met")

    def test_text_present_all_required_and_any(self):
        v = run_check(node("text_present", {"page_role": "returns", "patterns": [r"\b\d+\s*days\b", r"original payment"], "all_required": True}), FACTS, None)
        self.assertEqual(v.verdict, "met")
        self.assertIn("14 days", v.evidence[0]["quote"])
        v = run_check(node("text_present", {"page_role": "returns", "patterns": [r"restocking", r"original payment"], "all_required": True}), FACTS, None)
        self.assertEqual(v.verdict, "not_met")
        self.assertIn("restocking", v.note)
        v = run_check(node("text_present", {"page_role": "returns", "patterns": [r"restocking", r"original payment"], "all_required": False}), FACTS, None)
        self.assertEqual(v.verdict, "met")
        v = run_check(node("text_present", {"page_role": "terms", "patterns": [r"x"], "all_required": True}), FACTS, None)
        self.assertEqual(v.verdict, "not_met")
        self.assertIn("no terms page", v.note)

    def test_text_present_home_includes_footer_text(self):
        facts = dict(FACTS, footer=dict(FACTS["footer"], text="Follow us on Instagram and Facebook"))
        v = run_check(node("text_present", {"page_role": "home", "patterns": [r"instagram|facebook"], "all_required": False}), facts, None)
        self.assertEqual(v.verdict, "met")

    def test_text_present_url_pattern_runs_over_matching_pages(self):
        v = run_check(node("text_present", {"url_pattern": "/product/", "patterns": [r"add to cart"], "all_required": False}), FACTS, None)
        self.assertEqual(v.verdict, "met")
        self.assertEqual(len(v.evidence), 2)

    def test_values_match_price(self):
        v = run_check(node("values_match", {"left": "feed.price", "right": "page.price", "tolerance": 0, "sample": "feed_items"}), FACTS, FEED)
        self.assertEqual(v.verdict, "not_met")
        self.assertEqual(len(v.evidence), 1)
        self.assertEqual(v.evidence[0]["url"], P2)
        self.assertIn("24.99", v.evidence[0]["observation"])

    def test_values_match_availability_and_title(self):
        v = run_check(node("values_match", {"left": "feed.availability", "right": "page.availability", "tolerance": 0, "sample": "feed_items"}), FACTS, FEED)
        self.assertEqual(v.verdict, "not_met")
        v = run_check(node("values_match", {"left": "feed.title", "right": "page.title", "tolerance": 0, "sample": "feed_items"}), FACTS, FEED)
        self.assertEqual(v.verdict, "met")  # site suffix " - Juniper Lane" ignored

    def test_values_match_sale_price_skips_items_without_sale(self):
        v = run_check(node("values_match", {"left": "feed.sale_price", "right": "page.price", "tolerance": 0, "sample": "feed_items"}), FACTS, FEED)
        self.assertEqual(v.verdict, "not_applicable")

    def test_values_match_without_feed_is_cannot_verify(self):
        v = run_check(node("values_match", {"left": "feed.price", "right": "page.price", "tolerance": 0, "sample": "feed_items"}), FACTS, None)
        self.assertEqual(v.verdict, "cannot_verify")
        self.assertIn("supply the feed", v.note)

    def test_values_match_mc_source_is_cannot_verify(self):
        v = run_check(node("values_match", {"left": "site.return_window_days", "right": "mc.return_window_days", "tolerance": 0, "sample": "policy_pages"}), FACTS, FEED)
        self.assertEqual(v.verdict, "cannot_verify")

    def test_contact_consistency(self):
        v = run_check(node("contact_consistency", {"fields": ["phone", "email", "address"], "pages": ["contact", "footer_nav"]}), FACTS, None)
        self.assertEqual(v.verdict, "met")
        v = run_check(node("contact_consistency", {"fields": ["phone"], "pages": ["contact", "about", "footer_nav"]}), FACTS, None)
        self.assertEqual(v.verdict, "not_met")
        self.assertTrue(any("3476328508" in e["observation"] for e in v.evidence))

    def test_https_valid(self):
        self.assertEqual(run_check(node("https_valid", {}), FACTS, None).verdict, "met")
        bad = dict(FACTS, https={"all_https": False, "mixed_content_urls": ["http://x/img.png"]})
        v = run_check(node("https_valid", {}), bad, None)
        self.assertEqual(v.verdict, "not_met")

    def test_claims_absent_hits_marked_for_review(self):
        v = run_check(node("claims_absent", {"family": "health", "scope": "all"}), FACTS, None)
        self.assertEqual(v.verdict, "not_met")
        self.assertEqual(v.note, "needs_claude_review")
        self.assertEqual(v.evidence[0]["url"], P2)
        v = run_check(node("claims_absent", {"family": "guarantee", "scope": "all"}), FACTS, None)
        self.assertEqual(v.verdict, "met")
        v = run_check(node("claims_absent", {"family": "material", "scope": "products"}), FACTS, None)
        self.assertEqual(v.note, "needs_claude_review")

    def test_run_check_returns_none_for_claude_types(self):
        self.assertIsNone(run_check(node("image_origin", {"sample": 10}), FACTS, None))
        self.assertIsNone(run_check(node("manual", {"instruction": "x"}), FACTS, None))

    def test_verdict_always_has_evidence(self):
        for ct, params in [("page_exists", {"page_role": "terms"}), ("https_valid", {}), ("claims_absent", {"family": "guarantee", "scope": "all"})]:
            v = run_check(node(ct, params), FACTS, None)
            self.assertIsInstance(v, Verdict)
            self.assertTrue(v.evidence, ct)


if __name__ == "__main__":
    unittest.main()


class EmptyJoinAndNavTests(unittest.TestCase):
    def test_values_match_with_no_joined_items_is_cannot_verify(self):
        feed = {"items": FEED["items"], "join": {"matched": {}, "unmatched_items": ["1363", "5775"], "pages_without_item": []}}
        v = run_check(node("values_match", {"left": "feed.price", "right": "page.price", "tolerance": 0, "sample": "feed_items"}), FACTS, feed)
        self.assertEqual(v.verdict, "cannot_verify")
        self.assertIn("0 feed items", v.note)

    def test_link_check_is_cannot_verify_when_nav_unparsed(self):
        facts = dict(FACTS, footer={"links": [], "contacts": {}}, header={"links": []}, nav_unparsed=True)
        v = run_check(node("link_in_footer_or_nav", {"page_role": "returns", "location": "footer"}), facts, None)
        self.assertEqual(v.verdict, "cannot_verify")
