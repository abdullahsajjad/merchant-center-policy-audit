#!/usr/bin/env python3
"""Crawl a client site into runs/<host>/<date>/site/ and infer intake conditions.

Usage:
  site_crawl.py <url> [--products 25] [--blog 20] [--max-pages 150] [--run-dir DIR] [--credit-threshold 500] [--yes]

Order: scrape the home page (1 credit) -> read header/footer links -> firecrawl map ->
select pages by role -> credit gate -> scrape in batches -> write pages + manifest ->
infer conditions for the operator to confirm.
"""
from __future__ import annotations

import argparse
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlsplit

from common import CLAIM_FAMILIES, RUNS_DIR, chunked, credit_gate, host_of, normalize_url, now_iso, run_firecrawl, same_page, today, write_json_atomic

ROLE_PATH = [
    ("checkout", r"/checkout/?$"), ("cart", r"/cart/?$"), ("returns", r"refund|return"), ("shipping", r"shipping|delivery"),
    ("privacy", r"privacy"), ("terms", r"terms|conditions"), ("contact", r"contact"), ("about", r"/about"), ("faq", r"/faq"),
    ("product", r"/product/"), ("category", r"/product-category/|/collections?/|/category/|/shop/?$"),
    ("blog", r"/\d{4}/\d{2}/|/blog/|/news/|/post/"),
]
ROLE_TEXT = [
    ("returns", r"refund|return"), ("shipping", r"shipping|delivery"), ("privacy", r"privacy"), ("terms", r"terms|conditions"),
    ("contact", r"contact"), ("about", r"about"), ("faq", r"faq|help"), ("checkout", r"checkout"), ("cart", r"cart|bag|basket"),
]
EXCLUDE = re.compile(r"add-to-cart=|[?&]orderby|[?&]filter_|/feed/?$|/wp-json/|/tag/|/page/\d+/?|/author/|[?&]s=|\.xml$|\.pdf$|/wp-content/|"
                     r"/my-account|/wp-admin|/wp-login|#|/color/|/product-tag/|/brand/|/placeholder-image|/communication-preferences|"
                     r"/lost-password|/order-pay|/order-received|/wishlist|[?&]replytocom=", re.I)
POLICY_ROLES = ["shipping", "returns", "privacy", "terms", "contact", "about", "faq", "checkout", "cart"]
CLAIM_SLUG_WORDS = re.compile(r"heal|chakra|reiki|energy|anxiety|stress|protect|therap|detox|cure|luck|manifest|aura", re.I)


def role_of(url: str, link_text: str = "") -> str:
    path = urlsplit(url).path or "/"
    if path in ("", "/"):
        return "home"
    for role, pat in ROLE_PATH:
        if re.search(pat, path, re.I):
            return role
    for role, pat in ROLE_TEXT:
        if link_text and re.search(pat, link_text, re.I):
            return role
    return "other_policy" if re.search(r"policy|polic|legal|guarantee|warranty|size-guide|payment", path, re.I) else "page"


class _NavParser(HTMLParser):
    """Collect links inside header/nav/footer regions (incl. WordPress block template parts)."""

    def __init__(self, base: str):
        super().__init__()
        self.base = base
        self.stack: list[str] = []
        self.links: list[dict] = []
        self._href: str | None = None
        self._text: list[str] = []

    def _region(self, tag: str, attrs: dict) -> str | None:
        cls = (attrs.get("class") or "") + " " + (attrs.get("id") or "")
        if tag == "footer" or re.search(r"site-footer|wp-block-template-part.*footer|footer", cls):
            return "footer"
        if tag in ("header", "nav") or re.search(r"site-header|wp-block-template-part.*header|header|main-navigation|wp-block-navigation", cls):
            return "header"
        return None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self._href = urljoin(self.base, a["href"])
            self._text = []
        self.stack.append(self._region(tag, a) or ("+" if tag in ("div", "section", "ul", "li", "header", "footer", "nav", "p") else ""))

    def handle_endtag(self, tag):
        if tag == "a" and self._href:
            where = next((r for r in reversed(self.stack) if r in ("header", "footer")), None)
            if where:
                self.links.append({"text": " ".join(self._text).strip(), "href": self._href, "where": where})
            self._href = None
        if self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data.strip())


def parse_nav_links(html: str, base: str) -> list[dict]:
    p = _NavParser(base)
    try:
        p.feed(html)
    except Exception:  # noqa: BLE001 - tolerate broken markup
        pass
    seen = set()
    out = []
    for l in p.links:
        key = (normalize_url(l["href"]), l["where"])
        if key in seen:
            continue
        seen.add(key)
        out.append(l)
    return out


def select_urls(home_links: list[dict], mapped: list[str], host: str, products_n: int = 25, blog_n: int = 20,
                max_pages: int = 150, categories_n: int = 15) -> list[tuple[str, str, str]]:
    """Return [(url, role, why)] with every policy role at most once, products and blog capped."""
    def internal(u: str) -> bool:
        return host_of(u) in (host, "www." + host) or host.startswith("www.") and host_of(u) == host[4:]

    selected: list[tuple[str, str, str]] = []
    have_roles: set[str] = set()
    chosen: list[str] = []

    def add(u: str, role: str, why: str) -> None:
        if EXCLUDE.search(u) or not internal(u) or any(same_page(u, c) for c in chosen):
            return
        if role in POLICY_ROLES or role == "home":
            if role in have_roles:
                return
            have_roles.add(role)
        chosen.append(u)
        selected.append((u, role, why))

    home = f"https://{host}/"
    add(home, "home", "start")
    # 1. header/footer links from the home page carry roles by link text
    for l in home_links:
        role = role_of(l["href"], l.get("text", ""))
        if role in POLICY_ROLES:
            add(l["href"], role, f"{l.get('where', 'nav')} link")
    nav_fallback = not home_links
    # 2. policy roles still missing: find them in the map
    for role in POLICY_ROLES:
        if role in have_roles:
            continue
        for u in mapped:
            if EXCLUDE.search(u):
                continue
            if role_of(u, "") == role:
                add(u, role, "map-fallback" if nav_fallback else "map")
                break
    # 3. categories (shop and product categories first, blog taxonomies last), products, blog
    cats = [u for u in mapped if role_of(u) == "category" and not EXCLUDE.search(u)]
    cats.sort(key=lambda u: (0 if re.search(r"/shop/?$", u) else 1 if "/product-category/" in u or "/collections" in u else 2, len(u)))
    for u in cats[:categories_n]:
        add(u, "category", "map")
    prods = [u for u in mapped if role_of(u) == "product" and not EXCLUDE.search(u)]
    claimy = [u for u in prods if CLAIM_SLUG_WORDS.search(urlsplit(u).path)]
    ordered = claimy + [u for u in prods if u not in claimy]
    for u in ordered[:products_n]:
        add(u, "product", "claim-word slug" if u in claimy else "sample")
    blogs = [u for u in mapped if role_of(u) == "blog" and not EXCLUDE.search(u)]
    for u in blogs[:blog_n]:
        add(u, "blog", "blog sample")
    for u in mapped:
        if EXCLUDE.search(u):
            continue
        if role_of(u) == "other_policy":
            add(u, "other_policy", "policy keyword")
    return selected[:max_pages]


def slug_for(url: str) -> str:
    p = urlsplit(url)
    s = re.sub(r"[^a-z0-9]+", "-", (p.path + ("?" + p.query if p.query else "")).lower()).strip("-")
    return (s or "home")[:120]


_META_RE = re.compile(r'<meta\s+(?:property|name)="([^"]+)"\s+content="([^"]*)"', re.I)
_META_RE2 = re.compile(r'<meta\s+content="([^"]*)"\s+(?:property|name)="([^"]+)"', re.I)
_LD_RE = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S | re.I)
_LINK_REL_RE = re.compile(r'<link\s+[^>]*rel="(canonical|alternate)"[^>]*>', re.I)


def extract_head_facts(raw_html: str) -> dict:
    """Keep only what the cleaned HTML loses: meta tags, canonical/hreflang links, JSON-LD blocks (parsed)."""
    import json as _json
    head_end = raw_html.find("</head>")
    head = raw_html[: head_end + 7] if head_end != -1 else raw_html[:300000]
    meta: dict[str, str] = {}
    for k, v in _META_RE.findall(head):
        meta.setdefault(k.lower(), v)
    for v, k in _META_RE2.findall(head):
        meta.setdefault(k.lower(), v)
    links = _LINK_REL_RE.findall(head)
    hreflang = re.findall(r'hreflang="([^"]+)"', head, re.I)
    canonical = re.search(r'<link[^>]*rel="canonical"[^>]*href="([^"]+)"', head, re.I)
    jsonld = []
    for block in _LD_RE.findall(raw_html):
        try:
            data = _json.loads(block.strip())
        except ValueError:
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        nodes = [n for n in nodes if isinstance(n, dict)]
        types = []
        for n in nodes:
            t = n.get("@type")
            types += t if isinstance(t, list) else [t]
        jsonld.append({"@types": [t for t in types if t], "nodes": nodes})
    return {"meta": meta, "canonical": canonical.group(1) if canonical else None, "hreflang": hreflang, "jsonld": jsonld}


def scrape_pages(urls: list[str]) -> list[dict]:
    """One CLI call per URL: the CLI writes no -o file for multi-URL scrapes."""
    out = []
    for i, u in enumerate(urls):
        try:
            raw = run_firecrawl(["scrape", u, "-f", "markdown,html,rawHtml,links"])
        except Exception as e:  # noqa: BLE001 - keep going; the page is recorded as failed
            print(f"[site] failed {u}: {e}", file=sys.stderr)
            out.append({"url": u, "final_url": u, "status": 0, "title": "", "markdown": "", "html": "", "links": [],
                        "fetched_at": now_iso(), "error": str(e)[:300]})
            continue
        item = raw
        data = item.get("data", item) if isinstance(item, dict) else {}
        meta = data.get("metadata", {}) or {}
        src = meta.get("sourceURL") or meta.get("url") or (urls[i] if i < len(urls) else "")
        status = meta.get("statusCode", 200)
        try:
            status = int(status)
        except (TypeError, ValueError):
            status = 200
        head = extract_head_facts(data.get("rawHtml", "") or "")
        out.append({"url": src, "final_url": meta.get("url") or src, "status": status, "title": meta.get("title", ""),
                    "markdown": data.get("markdown", "") or "", "html": data.get("html", "") or "",
                    "links": list(data.get("links", []) or []), "fetched_at": now_iso(), "head": head})
    return out


def infer_conditions(pages: list[dict]) -> dict:
    text_by_role: dict[str, str] = {}
    all_text = []
    all_html = []
    urls = []
    for p in pages:
        text_by_role[p.get("role", "")] = text_by_role.get(p.get("role", ""), "") + "\n" + p.get("markdown", "")
        all_text.append(p.get("markdown", ""))
        all_html.append(p.get("html", ""))
        urls.append(p.get("url", ""))
    text = "\n".join(all_text)
    html = "\n".join(all_html)

    def find(pat: str, hay: str) -> str | None:
        m = re.search(pat, hay, re.I)
        if not m:
            return None
        s = max(0, m.start() - 60)
        return re.sub(r"\s+", " ", hay[s:m.end() + 60]).strip()

    inferred: dict[str, bool | None] = {}
    evidence: dict[str, str] = {}

    def setc(name: str, value: bool | None, ev: str | None) -> None:
        inferred[name] = value
        if ev:
            evidence[name] = ev

    ev = find(r"local pickup|pick ?up (in|at) (store|our)|curbside|collect in store", text)
    setc("offers_local_pickup", bool(ev), ev)
    ev = find(r"\b(apparel|clothing|t-?shirts?|hoodies?|dress|dresses|shoes|sneakers|leggings|jeans)\b", " ".join(urls) + " " + text)
    setc("sells_apparel", bool(ev), ev)
    ev = find(r'hreflang="(?!en|x-default)', html) or next((u for u in urls if re.search(r"/(es|fr|de|it|pt)/", u)), None)
    setc("multiple_locales", bool(ev), ev)
    ev_dom = find(r"(united states|u\.s\.|us) only|(do not|don't|cannot|can't) (currently )?ship (international|outside|abroad)|48 (contiguous )?states|"
                  r"(only )?within the (us|united states)|domestic (shipping|orders) only", text)
    ev_int = None if ev_dom else find(r"international shipping|ship(s|ping)? (worldwide|internationally|globally)|we ship to .*(countries|worldwide)", text)
    setc("ships_internationally", False if ev_dom else (True if ev_int else None), ev_dom or ev_int)
    ev = find(r"subscription|subscribe and save|per month|billed monthly|recurring", text_by_role.get("product", "") + text_by_role.get("shipping", ""))
    setc("has_subscriptions", True if ev else None, ev)
    ev = find(r"shipping|delivery|\bship(s|ped|ping)? (to|within|from)\b|add to cart", text)
    setc("sells_physical_goods", True if ev else None, ev)
    ev = find(r"\bdigital (product|file|download|item)s?\b|\be-?books?\b|\binstant download\b|\bprintable (art|wall|planner)s?\b", text_by_role.get("product", ""))
    setc("sells_digital_goods", True if ev else None, ev)
    ev = find(r"google business profile|find us on google maps|maps\.google|g\.page/", html)
    setc("business_profile_linked", True if ev else None, ev)
    ev = find(r"customer reviews?|\d+ reviews?|rated \d|woocommerce-review|review-count|aggregateRating", html)
    setc("has_customer_reviews", True if ev else None, ev)
    ev = find(r"\b(gtin|upc|ean|isbn)\b", html)
    setc("has_gtins", True if ev else None, ev)
    for name in ("uses_buy_on_google", "sells_regulated_goods", "uses_third_party_platform", "runs_shopping_ads", "uses_free_listings"):
        inferred[name] = None
    return {"inferred": inferred, "evidence": evidence, "confirmed": False, "inferred_at": now_iso()}


def crawl_site(url: str, run_dir: Path, products_n: int = 25, blog_n: int = 20, max_pages: int = 150, threshold: int = 500,
               yes: bool = False, scrape: Callable[[list[str]], list[dict]] = scrape_pages,
               mapper: Callable[[str], list[str]] | None = None, categories_n: int = 15) -> dict:
    run_dir = Path(run_dir)
    site = run_dir / "site"
    (site / "pages").mkdir(parents=True, exist_ok=True)
    host = host_of(url)
    start = normalize_url(url)
    credit_gate(1, threshold, yes, label="home page")
    home_pages = scrape(["https://" + host + "/"])
    home = home_pages[0] if home_pages else {"url": start, "html": "", "markdown": "", "status": 0, "links": []}
    home_links = parse_nav_links(home.get("html", ""), "https://" + host + "/")
    if mapper is None:
        def mapper(u: str) -> list[str]:
            raw = run_firecrawl(["map", u, "--ignore-query-parameters", "--limit", "5000"])
            data = raw.get("data", raw) if isinstance(raw, dict) else raw
            links = data.get("links", data) if isinstance(data, dict) else data
            return [l["url"] if isinstance(l, dict) else l for l in links]
    mapped = mapper("https://" + host)
    selected = select_urls(home_links, mapped, host, products_n=products_n, blog_n=blog_n, max_pages=max_pages, categories_n=categories_n)
    to_fetch = [u for u, _, _ in selected if not same_page(u, home.get("url", start))]
    credit_gate(len(to_fetch), threshold, yes, label="site pages")
    role_by_url = {u: (r, w) for u, r, w in selected}
    pages: list[dict] = []
    home["role"], home["why"] = "home", "start"
    pages.append(home)
    for batch in chunked(to_fetch, 10):
        fetched = scrape(batch)
        for i, p in enumerate(fetched):
            requested = batch[i] if i < len(batch) else p.get("url", "")
            role, why = role_by_url.get(requested, ("page", "unknown"))
            p["requested_url"] = requested
            if p.get("url") and not same_page(requested, p["url"]):
                p["redirected_to"] = p["url"]
            p["url"] = requested  # keep the role keyed to what was asked for (WooCommerce redirects empty checkout to cart)
            p["role"], p["why"] = role, why
            pages.append(p)
    for p in pages:
        write_json_atomic(site / "pages" / f"{slug_for(p['url'])}.json", p)
    manifest = {"start_url": start, "host": host, "mapped": len(mapped), "selected": [{"url": u, "role": r, "why": w} for u, r, w in selected],
                "fetched": len(pages), "fallback_nav_from_map": not home_links, "home_links": home_links, "fetched_at": now_iso(),
                "pages": [{"url": p["url"], "role": p["role"], "status": p.get("status"), "file": f"pages/{slug_for(p['url'])}.json"} for p in pages]}
    write_json_atomic(site / "manifest.json", manifest)
    write_json_atomic(site / "map.json", mapped)
    cond_path = run_dir / "conditions.json"
    if not cond_path.exists():
        write_json_atomic(cond_path, infer_conditions(pages))
    print(f"[site] {host}: mapped {len(mapped)}, selected {len(selected)}, fetched {len(pages)}, nav fallback: {not home_links}", file=sys.stderr)
    return manifest


def default_run_dir(url: str) -> Path:
    return RUNS_DIR / host_of(url) / today()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url")
    ap.add_argument("--products", type=int, default=25)
    ap.add_argument("--blog", type=int, default=20)
    ap.add_argument("--categories", type=int, default=15)
    ap.add_argument("--max-pages", type=int, default=150)
    ap.add_argument("--run-dir")
    ap.add_argument("--credit-threshold", type=int, default=500)
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    run_dir = Path(a.run_dir) if a.run_dir else default_run_dir(a.url)
    crawl_site(a.url, run_dir, a.products, a.blog, a.max_pages, a.credit_threshold, a.yes, categories_n=a.categories)
    print(run_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
