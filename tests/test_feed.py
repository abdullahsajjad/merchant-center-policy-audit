import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from common import CLAIM_FAMILIES  # noqa: E402
from feed import FeedItem, join_feed_to_pages, load_feed, parse_price, sample_products  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
PAGES = [
    "https://juniperlane.example/product/silver-lotus-necklace/",
    "https://juniperlane.example/product/flat-cable-chain-necklace/",
    "https://juniperlane.example/product/red-diamond-pendant-necklace/",
    "https://juniperlane.example/product/not-in-feed/",
]


class LoadTests(unittest.TestCase):
    def test_xml_items_and_cdata(self):
        items = load_feed(FIX / "feed_sample.xml")
        self.assertEqual(len(items), 5)
        self.assertIsInstance(items[0], FeedItem)
        self.assertEqual(items[0].title, "Silver Lotus Necklace")
        self.assertEqual(items[0].price, "34.99 USD")
        self.assertEqual(items[0].sale_price, "")
        self.assertEqual(items[1].sale_price, "39.99 USD")
        self.assertEqual(items[0].availability, "in_stock")
        self.assertEqual(items[0].identifier_exists, "no")
        self.assertEqual(items[2].gtin, "0123456789012")
        self.assertEqual(items[0].additional_image_links, ["https://i0.wp.com/juniperlane.example/wp-content/uploads/2026/02/sku-266-1.jpeg"])
        self.assertEqual(items[0].raw["material"], "Sterling Silver")

    def test_csv_items_same_fields(self):
        items = load_feed(FIX / "feed_sample.csv")
        self.assertEqual(len(items), 5)
        self.assertEqual(items[0].id, "1363")
        self.assertEqual(items[0].availability, "in_stock")
        self.assertEqual(items[2].price, "$24.99")


class JoinTests(unittest.TestCase):
    def test_join_matches_tracking_and_scheme_variants(self):
        items = load_feed(FIX / "feed_sample.xml")
        j = join_feed_to_pages(items, PAGES)
        self.assertEqual(j["matched"]["1363"], PAGES[0])
        self.assertEqual(j["matched"]["1379"], PAGES[1])
        self.assertEqual(j["matched"]["5775"], PAGES[2])
        self.assertEqual(sorted(j["unmatched_items"]), ["4000", "936"])
        self.assertEqual(j["pages_without_item"], ["https://juniperlane.example/product/not-in-feed/"])


class PriceTests(unittest.TestCase):
    def test_parse_price(self):
        self.assertEqual(parse_price("12.99 USD"), (12.99, "USD"))
        self.assertEqual(parse_price("$12.99"), (12.99, "USD"))
        self.assertEqual(parse_price("1,299.00 USD"), (1299.0, "USD"))
        self.assertEqual(parse_price(""), (None, None))
        self.assertEqual(parse_price("€19,90"), (19.9, "EUR"))


class SampleTests(unittest.TestCase):
    def test_sample_orders_by_price_then_claims(self):
        items = load_feed(FIX / "feed_sample.xml")
        s = sample_products(items, 3, CLAIM_FAMILIES)
        ids = [i.id for i in s]
        self.assertEqual(len(ids), 3)
        self.assertEqual(ids[0], "936")  # highest price
        self.assertIn("5775", ids)       # "healing" claim hit must be included
        self.assertNotIn("4000", ids)


if __name__ == "__main__":
    unittest.main()


class EmptyFeedTests(unittest.TestCase):
    def test_atom_entries_are_parsed_and_empty_feed_raises(self):
        from feed import EmptyFeedError
        import tempfile, os
        atom = b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom" xmlns:g="http://base.google.com/ns/1.0"><entry><g:id>1</g:id><g:title>T</g:title><link>https://x/p/</link><g:price>1.00 USD</g:price></entry></feed>'
        with tempfile.NamedTemporaryFile("wb", suffix=".xml", delete=False) as fh:
            fh.write(atom); p = fh.name
        try:
            items = load_feed(p); self.assertEqual(items[0].id, "1")
        finally:
            os.unlink(p)
        with tempfile.NamedTemporaryFile("wb", suffix=".xml", delete=False) as fh:
            fh.write(b'<?xml version="1.0"?><rss xmlns:g="http://base.google.com/ns/1.0"><channel></channel></rss>'); p = fh.name
        try:
            with self.assertRaises(EmptyFeedError):
                load_feed(p)
        finally:
            os.unlink(p)
