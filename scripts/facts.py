#!/usr/bin/env python3
"""Site facts: everything the deterministic checks need, computed once per run from site/pages/*.json.

Usage: facts.py <run-dir>   -> writes <run-dir>/facts.json
"""
from __future__ import annotations

import argparse
import re
import sys
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

from common import CLAIM_FAMILIES, read_json, write_json_atomic
from site_crawl import parse_nav_links, role_of

PAYMENT_WORDS = ["visa", "mastercard", "amex", "american express", "discover", "paypal", "apple pay", "google pay", "klarna", "affirm",
                 "afterpay", "venmo", "shop pay", "stripe", "woopay", "amazon pay"]
_SITE_SUFFIX = re.compile(r"\s*[-–—|]\s*[^-–—|]{1,40}$")
_PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?(\d{3})\)?[\s.-]?(\d{3})[\s.-]?(\d{4})(?!\d)")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_ADDR = re.compile(r"\b\d{1,6}\s+(?:[A-Z][A-Za-z.]*\s){0,3}(?:Ave(?:nue)?|St(?:reet)?|Rd|Road|Blvd|Boulevard|Ln|Lane|Dr|Drive|Pl|Place|Ct|Court|Way|Hwy|Highway|Pkwy|Parkway)\b\.?"
                   r"(?:[^\n.]{0,60}?\b\d{5}(?:-\d{4})?)?")
_MONEY = re.compile(r"\$\s?(\d{1,5}(?:,\d{3})*(?:\.\d{2})?)")


# ---------------------------------------------------------------- html -> text

class _TextParser(HTMLParser):
    """Text of the main content: <main> if present, else body minus header/nav/footer/script/style."""
    SKIP = {"script", "style", "noscript", "svg", "template"}
    CHROME = {"header", "nav", "footer"}

    def __init__(self):
        super().__init__()
        self.has_main = False
        self.in_main = 0
        self.skip = 0
        self.chrome = 0
        self.out: list[str] = []
        self.block_tags = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "br", "tr", "section", "article", "ul", "ol", "td", "th", "dd", "dt"}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "") + " " + (a.get("id") or "")
        if tag == "main" or (tag != "main" and re.search(r"\b(site-main|wp-block-post-content|entry-content)\b", cls) and not self.has_main):
            self.has_main = True
            self.in_main += 1
        elif self.in_main:
            self.in_main += 1
        if tag in self.SKIP:
            self.skip += 1
        if tag in self.CHROME or re.search(r"\b(site-header|site-footer|wp-block-navigation|gl-footer|gl-header|widget-area|cookie|mini-cart|wc-block-mini-cart)\b", cls):
            self.chrome += 1
            a["__chrome"] = "1"
        if tag in self.block_tags:
            self.out.append("\n")
        self._stack_push(tag, a)

    def _stack_push(self, tag, a):
        if not hasattr(self, "_stack"):
            self._stack = []
        self._stack.append((tag, a))

    def handle_endtag(self, tag):
        st = getattr(self, "_stack", [])
        while st:
            t, a = st.pop()
            if a.get("__chrome"):
                self.chrome = max(0, self.chrome - 1)
            if t in self.SKIP:
                self.skip = max(0, self.skip - 1)
            if self.in_main:
                self.in_main -= 1
            if t == tag:
                break
        if tag in self.block_tags:
            self.out.append("\n")

    def handle_data(self, data):
        if self.skip:
            return
        if self.has_main and not self.in_main:
            return
        if self.chrome and not self.in_main:
            return
        if self.chrome and self.in_main and self._chrome_inside_main():
            return
        self.out.append(data)

    def _chrome_inside_main(self) -> bool:
        return any(a.get("__chrome") for _, a in getattr(self, "_stack", []))


def main_text(html: str, markdown: str) -> str:
    if html:
        p = _TextParser()
        try:
            p.feed(html)
        except Exception:  # noqa: BLE001
            pass
        text = re.sub(r"[ \t ]+", " ", unescape("".join(p.out)))
        text = re.sub(r"\n\s*\n+", "\n", text).strip()
        if len(text.split()) >= 10:
            return text
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", markdown or "")
    md = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", md)
    return re.sub(r"\n\s*\n+", "\n", md).strip()


# ---------------------------------------------------------------- extractors

def extract_contacts(text: str) -> dict:
    phones = []
    for m in _PHONE.finditer(text):
        d = "".join(m.groups())
        if d not in phones and not re.fullmatch(r"(\d)\1{9}", d):
            phones.append(d)
    emails = []
    for e in _EMAIL.findall(text):
        e = e.lower().rstrip(".")
        if e not in emails and not e.endswith((".png", ".jpg", ".svg", ".webp")):
            emails.append(e)
    addresses = []
    for m in _ADDR.finditer(text):
        a = re.sub(r"\s+", " ", m.group(0)).strip(" ,.")
        if a not in addresses:
            addresses.append(a)
    # prefer the longest variant per street number
    by_num: dict[str, str] = {}
    for a in addresses:
        num = a.split()[0]
        if num not in by_num or len(a) > len(by_num[num]):
            by_num[num] = a
    return {"phones": phones, "emails": emails, "addresses": list(by_num.values())}


def _ld_products(head: dict) -> list[dict]:
    out = []
    for block in (head or {}).get("jsonld", []) or []:
        for n in block.get("nodes", []):
            t = n.get("@type")
            if t == "Product" or (isinstance(t, list) and "Product" in t):
                out.append(n)
    return out


def _ld_offer(prod: dict) -> dict:
    offers = prod.get("offers")
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    return offers or {}


def extract_prices(html: str, head: dict) -> list[dict]:
    prices: list[dict] = []
    for prod in _ld_products(head):
        off = _ld_offer(prod)
        val = off.get("price") or off.get("lowPrice")
        cur = off.get("priceCurrency")
        if val in (None, ""):
            spec = off.get("priceSpecification")
            if isinstance(spec, list):
                spec = spec[0] if spec else {}
            if isinstance(spec, dict):
                val, cur = spec.get("price"), spec.get("priceCurrency") or cur
        if val not in (None, ""):
            try:
                prices.append({"value": round(float(str(val).replace(",", "")), 2), "currency": cur, "source": "jsonld"})
            except ValueError:
                pass
            break
    meta = (head or {}).get("meta", {})
    if meta.get("product:price:amount") or meta.get("og:price:amount"):
        try:
            prices.append({"value": round(float(meta.get("product:price:amount") or meta.get("og:price:amount")), 2),
                           "currency": meta.get("product:price:currency") or meta.get("og:price:currency"), "source": "og"})
        except ValueError:
            pass
    # html: the product summary price; ins (sale) wins over del
    summary = re.search(r'class="summary entry-summary".*?</h1>(.*?)(?:<form|<div class="product_meta"|</div>\s*</div>)', html, re.S)
    scope = summary.group(1) if summary else html
    ins = re.search(r"<ins[^>]*>.*?</ins>", scope, re.S)
    scope2 = ins.group(0) if ins else scope
    m = re.search(r'woocommerce-Price-amount amount">(?:<bdi>)?(?:<span[^>]*>[^<]*</span>)?\s*([\d,]+(?:\.\d{2})?)', scope2)
    if m:
        prices.append({"value": round(float(m.group(1).replace(",", "")), 2), "currency": None, "source": "html"})
    return prices


def extract_availability(html: str, head: dict) -> str | None:
    for prod in _ld_products(head):
        av = str(_ld_offer(prod).get("availability") or "")
        if av:
            av = av.rsplit("/", 1)[-1]
            return {"InStock": "in_stock", "OutOfStock": "out_of_stock", "PreOrder": "preorder", "BackOrder": "backorder",
                    "LimitedAvailability": "in_stock", "OnlineOnly": "in_stock", "SoldOut": "out_of_stock", "Discontinued": "out_of_stock"}.get(av, av.lower())
    meta = (head or {}).get("meta", {})
    if meta.get("product:availability"):
        v = meta["product:availability"].lower()
        return {"instock": "in_stock", "in stock": "in_stock", "outofstock": "out_of_stock", "out of stock": "out_of_stock", "preorder": "preorder"}.get(v, v)
    m = re.search(r'class="stock ([a-z-]+)"[^>]*>([^<]*)<', html)
    if m:
        return {"in-stock": "in_stock", "out-of-stock": "out_of_stock", "available-on-backorder": "backorder"}.get(m.group(1), m.group(1))
    return None


def extract_brand(html: str, head: dict) -> str | None:
    for prod in _ld_products(head):
        b = prod.get("brand")
        if isinstance(b, dict) and b.get("name"):
            return b["name"]
        if isinstance(b, str) and b:
            return b
    m = re.search(r'/brand/[^"]+"[^>]*>([^<]+)<', html)
    return unescape(m.group(1)).strip() if m else None


def extract_title(html: str, fallback: str) -> str:
    m = re.search(r'<h1[^>]*class="[^"]*(?:product_title|entry-title|wp-block-post-title)[^"]*"[^>]*>(.*?)</h1>', html, re.S) or re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)
    if m:
        t = re.sub(r"<[^>]+>", "", m.group(1))
        return unescape(re.sub(r"\s+", " ", t)).strip()
    return _SITE_SUFFIX.sub("", fallback or "").strip()


def extract_images(html: str, base_url: str) -> list[dict]:
    out = []
    for tag in re.findall(r"<img\b[^>]*>", html, re.I):
        a = dict((k.lower(), unescape(v)) for k, v in re.findall(r'([a-zA-Z-]+)="([^"]*)"', tag))
        src = a.get("data-src") or a.get("data-large_image") or a.get("src") or ""
        if not src or src.startswith("data:"):
            continue
        if src.startswith("//"):
            src = "https:" + src
        w = h = None
        m = re.search(r"[?&]fit=(\d+)(?:%2C|,)(\d+)", src)
        if m:
            w, h = int(m.group(1)), int(m.group(2))
        if a.get("data-large_image_width"):
            w, h = int(a["data-large_image_width"]), int(a.get("data-large_image_height") or 0) or h
        if (w is None) and a.get("srcset"):
            widths = [int(x) for x in re.findall(r"\s(\d+)w", a["srcset"])]
            if widths:
                w = max(widths)
        if w is None and a.get("width", "").isdigit():
            w = int(a["width"])
            h = int(a["height"]) if a.get("height", "").isdigit() else None
        out.append({"src": src, "width": w, "height": h, "alt": a.get("alt", ""), "class": a.get("class", "")})
    return out


def claim_hits(text: str, families: dict[str, list[str]]) -> list[dict]:
    hits: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for fam, pats in families.items():
        for pat in pats:
            for m in re.finditer(pat, text, re.I):
                key = (fam, m.group(0).lower())
                if key in seen:
                    continue
                seen.add(key)
                s, e = max(0, m.start() - 90), min(len(text), m.end() + 90)
                hits.append({"family": fam, "match": m.group(0), "context": re.sub(r"\s+", " ", text[s:e]).strip()[:220]})
    return hits


def payment_logos(html: str) -> list[str]:
    low = html.lower()
    return sorted({w for w in PAYMENT_WORDS if w in low})


def policy_values(texts: dict[str, str]) -> dict:
    out: dict = {}
    ship = texts.get("shipping", "") or ""
    m = re.search(r"(?:flat[- ]rate|shipping (?:cost|fee|rate|charge)s?|shipping)[^$\n]{0,60}\$\s?(\d+(?:\.\d{2})?)", ship, re.I) or re.search(r"\$\s?(\d+(?:\.\d{2})?)[^.\n]{0,40}(?:flat|shipping)", ship, re.I)
    if m:
        out["site.shipping_cost"] = float(m.group(1))
    m = re.search(r"free shipping[^$\n]{0,80}\$\s?(\d+(?:\.\d{2})?)|\$\s?(\d+(?:\.\d{2})?)\s*(?:and over|or more|\+|and above)[^.\n]{0,40}free shipping|orders? (?:over|above) \$\s?(\d+(?:\.\d{2})?)[^.\n]{0,40}free", ship, re.I)
    if m:
        out["site.free_shipping_threshold"] = float(next(g for g in m.groups() if g))
    ret = texts.get("returns", "") or ""
    m = re.search(r"within\s+(\d+)\s*(?:calendar |business |working )?days|(\d+)[- ]day (?:return|refund)", ret, re.I)
    if m:
        out["site.return_window_days"] = int(next(g for g in m.groups() if g))
    m = re.search(r"(?:handling|processing)[^\n]{0,40}?(\d+)\s*(?:–|-|to)\s*(\d+)\s*(?:business |working )?days", ship, re.I)
    if m:
        out["site.handling_days_max"] = int(m.group(2))
    return out


# ---------------------------------------------------------------- per page / whole run

def page_facts(page: dict) -> dict:
    html = page.get("html", "") or ""
    md = page.get("markdown", "") or ""
    head = page.get("head") or {"meta": {}, "jsonld": [], "hreflang": [], "canonical": None}
    url = page.get("url", "")
    text = main_text(html, md)
    nav = parse_nav_links(html, url)
    for l in nav:
        l["role"] = role_of(l["href"], l.get("text", ""))
    role = page.get("role") or role_of(url, page.get("title", ""))
    f = {
        "role": role,
        "title": extract_title(html, page.get("title", "")),
        "status": page.get("status", 0),
        "redirected_to": page.get("redirected_to"),
        "word_count": len(text.split()),
        "text": text,
        "footer_links": [l for l in nav if l["where"] == "footer"],
        "header_links": [l for l in nav if l["where"] == "header"],
        "contacts": extract_contacts(text),
        "prices": extract_prices(html, head) if role == "product" else [],
        "availability": extract_availability(html, head) if role == "product" else None,
        "brand": extract_brand(html, head) if role == "product" else None,
        "schema_types": sorted({t for b in head.get("jsonld", []) for t in b.get("@types", [])}),
        "hreflang": [h for h in (head.get("hreflang") or []) if h.lower() not in ("en", "x-default", "en-us")],
        "jsonld": head.get("jsonld", []),
        "meta": {k: v for k, v in head.get("meta", {}).items() if k.startswith(("og:", "product:", "description", "robots"))},
        "payment_logos": payment_logos(html),
        "reviews_present": bool(re.search(r"woocommerce-Reviews|aggregateRating|review-count|\breviews?\b\s*\(\d+\)", html, re.I)),
        "claim_hits": claim_hits(text, CLAIM_FAMILIES),
        "images": extract_images(html, url) if role in ("product", "home", "category") else [],
        "mixed_content": re.findall(r'(?:src|href)="(http://[^"]+\.(?:png|jpe?g|gif|webp|svg|js|css))"', html, re.I),
    }
    return f


def compute_facts(run_dir: Path) -> dict:
    run_dir = Path(run_dir)
    manifest = read_json(run_dir / "site" / "manifest.json", None)
    if not manifest:
        raise SystemExit(f"no site/manifest.json in {run_dir}; run site_crawl first")
    pages: dict[str, dict] = {}
    for entry in manifest.get("pages", []):
        page = read_json(run_dir / "site" / entry["file"], None)
        if page is None:
            continue
        pages[page["url"]] = page_facts(page)
    start = manifest.get("start_url") or f"https://{manifest.get('host', '')}/"
    home = pages.get(start) or next((p for p in pages.values() if p["role"] == "home"), None) or {}
    footer_text = ""
    if home:
        footer_text = _region_text(read_json(run_dir / "site" / next(e["file"] for e in manifest["pages"] if e["role"] == "home"), {}).get("html", ""), "footer")
    policy_texts = {}
    for role in ("shipping", "returns", "privacy", "terms", "contact", "about", "faq", "checkout", "cart", "other_policy"):
        cand = [(u, p) for u, p in pages.items() if p["role"] == role]
        if cand:
            u, p = max(cand, key=lambda x: x[1]["word_count"])
            policy_texts[role] = {"url": u, "text": p["text"]}
    nap: dict[str, dict[str, list[str]]] = {"phones": {}, "emails": {}, "addresses": {}}
    for u, p in pages.items():
        for k in nap:
            for v in p["contacts"].get(k, []):
                key = v if k != "addresses" else v
                nap[k].setdefault(key, []).append(u)
    mixed = sorted({m for p in pages.values() for m in p.get("mixed_content", [])} | {u for u in pages if u.startswith("http://")})
    facts = {
        "start_url": start,
        "host": manifest.get("host"),
        "computed_at": manifest.get("fetched_at"),
        "https": {"all_https": not mixed, "mixed_content_urls": mixed[:50]},
        "pages": pages,
        "policy_texts": policy_texts,
        "policy_values": policy_values({k: v["text"] for k, v in policy_texts.items()}),
        "footer": {"links": home.get("footer_links", []), "contacts": extract_contacts(footer_text), "text": footer_text[:3000]},
        "header": {"links": home.get("header_links", []), "contacts": {"phones": [], "emails": [], "addresses": []}},
        "nav": {"footer_roles": sorted({l["role"] for l in home.get("footer_links", [])}), "header_roles": sorted({l["role"] for l in home.get("header_links", [])})},
        "nap": nap,
        "nav_unparsed": bool(manifest.get("fallback_nav_from_map")) or not (home.get("footer_links") or home.get("header_links")),
        "locales": sorted({h for p in pages.values() for h in (p.get("hreflang") or [])}),
    }
    return facts


def _region_text(html: str, region: str) -> str:
    m = re.search(rf"<{region}\b.*?</{region}>", html, re.S | re.I)
    if not m:
        m = re.search(r'<div[^>]*class="[^"]*site-footer[^"]*".*', html, re.S) if region == "footer" else None
    chunk = m.group(0) if m else ""
    chunk = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", chunk, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", chunk)
    return re.sub(r"\s+", " ", unescape(text)).strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run_dir")
    a = ap.parse_args(argv)
    facts = compute_facts(Path(a.run_dir))
    out = Path(a.run_dir) / "facts.json"
    write_json_atomic(out, facts)
    print(f"[facts] {len(facts['pages'])} pages, policy pages: {sorted(facts['policy_texts'])}, mixed content: {len(facts['https']['mixed_content_urls'])}", file=sys.stderr)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
