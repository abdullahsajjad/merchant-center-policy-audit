"""Google Shopping feed input: parse XML (RSS 2.0, g: namespace) or CSV, join to pages, sample products."""
from __future__ import annotations

import csv
import io
import re
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from common import same_page

G = "{http://base.google.com/ns/1.0}"


class EmptyFeedError(ValueError):
    pass
FIELDS = ["id", "title", "description", "link", "image_link", "price", "sale_price", "availability", "brand", "gtin", "mpn",
          "identifier_exists", "condition", "google_product_category", "product_type", "color", "material", "shipping"]
_AVAIL = {"in stock": "in_stock", "out of stock": "out_of_stock", "preorder": "preorder", "backorder": "backorder",
          "in_stock": "in_stock", "out_of_stock": "out_of_stock"}
_CURRENCY_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}


@dataclass
class FeedItem:
    id: str = ""
    title: str = ""
    description: str = ""
    link: str = ""
    image_link: str = ""
    additional_image_links: list[str] = field(default_factory=list)
    price: str = ""
    sale_price: str = ""
    availability: str = ""
    brand: str = ""
    gtin: str = ""
    mpn: str = ""
    identifier_exists: str = ""
    condition: str = ""
    google_product_category: str = ""
    product_type: str = ""
    color: str = ""
    material: str = ""
    shipping: str = ""
    raw: dict = field(default_factory=dict)


def _norm_avail(v: str) -> str:
    v = (v or "").strip().lower()
    return _AVAIL.get(v, v.replace(" ", "_"))


def _read(path_or_url: str | Path) -> bytes:
    s = str(path_or_url)
    if re.match(r"^https?://", s):
        req = urllib.request.Request(s, headers={"User-Agent": "merchant-center-policy-audit/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read()
    return Path(s).read_bytes()


def _item_from_dict(d: dict, extra_images: list[str]) -> FeedItem:
    it = FeedItem(raw=d)
    for f in FIELDS:
        setattr(it, f, (d.get(f) or "").strip())
    it.availability = _norm_avail(it.availability)
    it.additional_image_links = [x for x in extra_images if x]
    return it


def parse_xml(data: bytes) -> list[FeedItem]:
    root = ET.fromstring(data)
    items: list[FeedItem] = []
    entries = list(root.iter("item")) or [e for e in root.iter() if e.tag.endswith("}entry") or e.tag == "entry"]
    for el in entries:
        d: dict = {}
        extra: list[str] = []
        for child in el:
            tag = child.tag.replace(G, "")
            if tag.startswith("{"):
                tag = tag.split("}", 1)[1]
            text = (child.text or "").strip()
            if tag == "additional_image_link":
                extra.append(text)
            elif tag == "shipping":
                d["shipping"] = " ".join((c.text or "").strip() for c in child) or text
            else:
                d[tag] = text
        items.append(_item_from_dict(d, extra))
    return items


def parse_csv(data: bytes) -> list[FeedItem]:
    text = data.decode("utf-8-sig", errors="replace")
    dialect = csv.excel_tab if text.count("\t") > text.count(",") else csv.excel
    rows = csv.DictReader(io.StringIO(text), dialect=dialect)
    items = []
    for row in rows:
        d = {(k or "").strip().lower().replace("g:", ""): (v or "") for k, v in row.items()}
        extra = [v for k, v in d.items() if k.startswith("additional_image_link") and v]
        items.append(_item_from_dict(d, extra))
    return items


def load_feed(path_or_url: str | Path) -> list[FeedItem]:
    data = _read(path_or_url)
    head = data[:2000].lstrip()
    items = parse_xml(data) if head.startswith(b"<") else parse_csv(data)
    if not items:
        raise EmptyFeedError(f"no items found in {path_or_url} (expected RSS <item> or Atom <entry> elements, or CSV rows)")
    return items


def attributes_present(items: list[FeedItem]) -> list[str]:
    """Attribute names that carry a non-empty value on at least one item."""
    names = {k for i in items for k, v in i.raw.items() if str(v).strip()}
    if any(i.additional_image_links for i in items):
        names.add("additional_image_link")
    return sorted(names)


def parse_price(s: str) -> tuple[float | None, str | None]:
    s = (s or "").strip()
    if not s:
        return None, None
    cur = None
    m = re.search(r"\b([A-Z]{3})\b", s)
    if m:
        cur = m.group(1)
    for sym, code in _CURRENCY_SYMBOLS.items():
        if sym in s:
            cur = cur or code
    num = re.sub(r"[^\d.,]", "", s)
    if not num:
        return None, cur
    if "," in num and "." in num:
        num = num.replace(",", "") if num.rfind(".") > num.rfind(",") else num.replace(".", "").replace(",", ".")
    elif "," in num:
        num = num.replace(",", ".") if re.search(r",\d{1,2}$", num) else num.replace(",", "")
    try:
        return round(float(num), 2), cur
    except ValueError:
        return None, cur


def join_feed_to_pages(items: list[FeedItem], page_urls: list[str]) -> dict:
    matched: dict[str, str] = {}
    unmatched: list[str] = []
    used: set[str] = set()
    for it in items:
        hit = next((u for u in page_urls if it.link and same_page(it.link, u)), None)
        if hit:
            matched[it.id] = hit
            used.add(hit)
        else:
            unmatched.append(it.id)
    return {"matched": matched, "unmatched_items": unmatched, "pages_without_item": [u for u in page_urls if u not in used]}


def claim_hits(text: str, families: dict[str, list[str]]) -> list[tuple[str, str]]:
    hits = []
    for fam, pats in families.items():
        for p in pats:
            m = re.search(p, text, re.I)
            if m:
                hits.append((fam, m.group(0)))
    return hits


def sample_products(items: list[FeedItem], n: int, families: dict[str, list[str]]) -> list[FeedItem]:
    """Highest price first, then every item with a claim-word hit, de-duplicated, up to n."""
    by_price = sorted(items, key=lambda i: (parse_price(i.price)[0] or 0.0), reverse=True)
    claimy = [i for i in items if claim_hits(i.title + " " + i.description, families)]
    out: list[FeedItem] = []
    seen: set[str] = set()
    half = max(1, n // 2)
    for pool in (by_price[:half], claimy, by_price):
        for i in pool:
            if i.id in seen:
                continue
            seen.add(i.id)
            out.append(i)
            if len(out) >= n:
                return out
    return out
