#!/usr/bin/env python3
"""Crawl the Google Merchant Center help corpus into kb/ (spec sections 7, 8, 12).

Usage:
  kb_crawl.py [--depth 4] [--cap 400] [--seeds-file FILE] [--credit-threshold 500] [--yes]
  kb_crawl.py --refresh [--credit-threshold 500] [--yes]

Breadth-first from the seeds. Every page is stored once per answer id under
kb/pages/<key>.md with provenance front matter; kb/index.json holds the page
list, the frontier, skipped links (with reasons) and links left out by --cap.
The index is written after every page so an interrupted run resumes.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from common import (
    KB_DIR,
    credit_gate,
    now_iso,
    read_json,
    run_firecrawl,
    sha256_text,
    today,
    write_json_atomic,
    write_page_md,
)
from kb_scope import MAX_DEPTH_DEFAULT as MAX_SCOPE_DEPTH, canonical_google_url, classify, page_key

SEEDS = [
    "https://support.google.com/merchants/answer/10249082",
    "https://support.google.com/merchants/answer/13030286",
    "https://support.google.com/merchants/answer/9671854",
    "https://support.google.com/merchants/answer/9671576",
    "https://support.google.com/merchants/answer/13585221",
    "https://support.google.com/merchants/answer/6150127",
]

_STOP_HEADINGS = ("was this helpful", "need more help", "try these next steps", "what is the issue with this selection", "share additional info", "give feedback")
_VISIT_RE = re.compile(r"[?&](visit_id|rd|sjid|hl)=[^&)#\s]*")
_NOISE_LINE = re.compile(r"^\s*(\d{6,}|true|false|null)\s*$", re.I)


def content_hash(markdown: str) -> str:
    """Hash of the policy content only: boilerplate after the feedback headings, per-request
    visit ids on links and bare numeric nonces are removed first, so a reload does not look
    like a policy change."""
    lines = []
    for line in (markdown or "").splitlines():
        low = line.strip().lower()
        if low.startswith("#") and any(s in low for s in _STOP_HEADINGS):
            break
        if _NOISE_LINE.match(line):
            continue
        line = _VISIT_RE.sub("", line)
        line = re.sub(r"\?(?=[#)])", "", line)  # dangling '?' left after stripping the only parameter
        lines.append(re.sub(r"\s+", " ", line).strip())
    return sha256_text("\n".join(l for l in lines if l))


_TITLE_SUFFIX = re.compile(r"\s*-\s*(Google )?(Merchant Center|Google Ads Policies|Business Profile|Advertising Policies) Help\s*$")


@dataclass
class FetchedPage:
    final_url: str
    title: str
    markdown: str
    html: str
    links: list[str] = field(default_factory=list)
    fetched_at: str = ""
    status: int = 200


def parse_scrape_result(url: str, raw: dict) -> FetchedPage:
    data = raw.get("data", raw) if isinstance(raw, dict) else raw
    if isinstance(data, list):
        data = data[0] if data else {}
    meta = data.get("metadata", {}) or {}
    final = meta.get("url") or meta.get("sourceURL") or url
    title = meta.get("title") or meta.get("ogTitle") or ""
    status = meta.get("statusCode", 200)
    try:
        status = int(status)
    except (TypeError, ValueError):
        status = 200
    return FetchedPage(
        final_url=final,
        title=title,
        markdown=data.get("markdown", "") or "",
        html=data.get("html", "") or "",
        links=list(data.get("links", []) or []),
        fetched_at=now_iso(),
        status=status,
    )


def fetch_page(url: str, max_age_ms: int | None = None) -> FetchedPage:
    args = ["scrape", url, "-f", "markdown,html,links", "--only-main-content"]
    if max_age_ms is not None:
        args += ["--max-age", str(max_age_ms)]
    raw = run_firecrawl(args)
    return parse_scrape_result(url, raw)


def fetch_page_fresh(url: str) -> FetchedPage:
    return fetch_page(url, max_age_ms=0)


def extract_candidate_links(links: list[str], from_family: str, depth: int, max_depth: int = 4):
    """Return (in_scope [(canonical_url, reason, family)], skipped [(url, reason)])."""
    in_scope: list[tuple[str, str, str]] = []
    skipped: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in links:
        if not raw or raw.startswith(("mailto:", "tel:", "javascript:")):
            continue
        d = classify(raw, from_family, depth, max_depth)
        if d.in_scope:
            cu = canonical_google_url(raw)
            if cu in seen:
                continue
            seen.add(cu)
            in_scope.append((cu, d.reason, d.family))
        else:
            cu = canonical_google_url(raw) if "support.google.com" in raw else raw
            if cu in seen:
                continue
            seen.add(cu)
            skipped.append((cu, d.reason))
    return in_scope, skipped


def _empty_index() -> dict:
    return {"pages": {}, "frontier": [], "skipped": [], "capped": [], "aliases": {}, "updated_at": None}


def load_index(kb_dir: Path) -> dict:
    idx = read_json(kb_dir / "index.json", None)
    if not idx:
        idx = _empty_index()
    for k, v in _empty_index().items():
        idx.setdefault(k, v)
    return idx


def save_index(kb_dir: Path, idx: dict) -> None:
    idx["updated_at"] = now_iso()
    write_json_atomic(kb_dir / "index.json", idx)


def _store_page(kb_dir: Path, idx: dict, key: str, url: str, fp: FetchedPage, depth: int, family: str, reason: str,
                out_links: list[str]) -> None:
    title = _TITLE_SUFFIX.sub("", fp.title).strip() or fp.title
    digest = content_hash(fp.markdown)
    entry = idx["pages"].get(key, {})
    aliases = sorted(set(entry.get("aliases", [])) | {url, canonical_google_url(fp.final_url)})
    front = {
        "key": key,
        "url": canonical_google_url(fp.final_url),
        "aliases": aliases,
        "title": title,
        "fetched_at": fp.fetched_at,
        "sha256": digest,
        "raw_sha256": sha256_text(fp.markdown),
        "depth": depth,
        "family": family,
        "in_scope_reason": reason,
        "status": fp.status,
        "links": out_links,
    }
    write_page_md(kb_dir / "pages" / f"{key}.md", front, fp.markdown)
    (kb_dir / "html").mkdir(parents=True, exist_ok=True)
    (kb_dir / "html" / f"{key}.html").write_text(fp.html, encoding="utf-8")
    idx["pages"][key] = {
        "url": front["url"],
        "aliases": aliases,
        "title": title,
        "fetched_at": fp.fetched_at,
        "sha256": digest,
        "depth": depth,
        "family": family,
        "reason": reason,
        "status": fp.status,
        "out_links": [page_key(u) for u in out_links],
        "out_urls": out_links,
        "needs_review": entry.get("needs_review", False),
    }
    for a in aliases:
        idx["aliases"][a] = key


def crawl(seeds: list[str], kb_dir: Path, depth: int = 4, cap: int = 400, fetch: Callable[[str], FetchedPage] = fetch_page,
          threshold: int = 500, yes: bool = False) -> dict:
    kb_dir = Path(kb_dir)
    (kb_dir / "pages").mkdir(parents=True, exist_ok=True)
    idx = load_index(kb_dir)
    skipped_seen = {(s["url"], s["reason"]) for s in idx["skipped"]}

    # frontier: list of {url, from_family, depth}
    queue: deque[dict] = deque()
    queued: set[str] = set()
    for s in seeds:
        cu = canonical_google_url(s)
        queue.append({"url": cu, "from_family": None, "depth": 0, "reason": "seed", "family": "merchants"})
        queued.add(cu)
    for f in idx["frontier"]:
        if f["url"] not in queued:
            queue.append(f)
            queued.add(f["url"])
    idx["capped"] = []

    level_counts: dict[int, int] = {}
    gated_levels: set[int] = set()
    deferred: list[dict] = []  # beyond this run's --depth; kept in the frontier for a deeper run

    while queue:
        item = queue.popleft()
        url, d = item["url"], item["depth"]
        if d > depth:
            deferred.append(item)
            continue
        key = idx["aliases"].get(url) or page_key(url)
        if key in idx["pages"]:
            # Already stored (needs_review is cleared only by kb_extract accept): expand its recorded links.
            stored = idx["pages"][key]
            for cu in stored.get("out_urls", []):
                if cu in queued:
                    continue
                dd = classify(cu, stored.get("family", "merchants"), d + 1, MAX_SCOPE_DEPTH)
                if not dd.in_scope:
                    continue
                queued.add(cu)
                queue.append({"url": cu, "from_family": stored.get("family", "merchants"), "depth": d + 1,
                              "reason": dd.reason, "family": dd.family})
            continue
        if len(idx["pages"]) >= cap:
            idx["capped"].append(url)
            continue
        if d not in gated_levels:
            pending_at_level = sum(1 for q in queue if q["depth"] == d) + 1
            remaining_cap = max(0, cap - len(idx["pages"]))
            credit_gate(min(pending_at_level, remaining_cap), threshold, yes, label=f"depth {d} (frontier {pending_at_level}, cap leaves {remaining_cap})")
            gated_levels.add(d)

        fp = fetch(url)
        final_key = page_key(fp.final_url) if "support.google.com" in fp.final_url else key
        if final_key in idx["pages"] and final_key != key:
            # redirect onto a page we already hold: record alias only
            idx["pages"][final_key]["aliases"] = sorted(set(idx["pages"][final_key]["aliases"]) | {url})
            idx["aliases"][url] = final_key
            save_index(kb_dir, idx)
            continue
        # Record every in-scope link (scope depth cap), fetch only within this run's --depth.
        in_scope, skipped = extract_candidate_links(fp.links, item.get("family", "merchants"), d + 1, MAX_SCOPE_DEPTH)
        out_links = [u for u, _, _ in in_scope]
        _store_page(kb_dir, idx, final_key, url, fp, d, item.get("family", "merchants"), item.get("reason", "seed"), out_links)
        for su, reason in skipped:
            if (su, reason) not in skipped_seen:
                skipped_seen.add((su, reason))
                idx["skipped"].append({"url": su, "reason": reason, "found_on": final_key})
        for cu, reason, fam in in_scope:
            if cu in queued:
                continue
            queued.add(cu)
            queue.append({"url": cu, "from_family": item.get("family", "merchants"), "depth": d + 1, "reason": reason, "family": fam})
        level_counts[d] = level_counts.get(d, 0) + 1
        idx["frontier"] = list(queue) + deferred
        save_index(kb_dir, idx)

    idx["frontier"] = list(queue) + deferred
    save_index(kb_dir, idx)
    print(f"[kb] pages: {len(idx['pages'])}, frontier: {len(idx['frontier'])}, capped: {len(idx['capped'])}, "
          f"skipped links: {len(idx['skipped'])}", file=sys.stderr)
    return idx


def refresh(kb_dir: Path, fetch: Callable[[str], FetchedPage] = fetch_page_fresh, threshold: int = 500, yes: bool = False,
            date: str | None = None) -> Path:
    kb_dir = Path(kb_dir)
    idx = load_index(kb_dir)
    keys = list(idx["pages"])
    credit_gate(len(keys), threshold, yes, label="refresh")
    changed: list[tuple[str, str, str]] = []
    for key in keys:
        entry = idx["pages"][key]
        fp = fetch(entry["url"])
        new_digest = content_hash(fp.markdown)
        if new_digest != entry["sha256"]:
            in_scope, _ = extract_candidate_links(fp.links, entry.get("family", "merchants"), entry.get("depth", 0) + 1)
            _store_page(kb_dir, idx, key, entry["url"], fp, entry.get("depth", 0), entry.get("family", "merchants"),
                        entry.get("reason", "seed"), [u for u, _, _ in in_scope])
            idx["pages"][key]["needs_review"] = True
            changed.append((key, entry["sha256"][:12], new_digest[:12]))
        else:
            idx["pages"][key]["fetched_at"] = fp.fetched_at
        save_index(kb_dir, idx)
    date = date or today()
    out = kb_dir / f"changes-{date}.md"
    lines = [f"# Knowledge base changes — {date}", "", f"Pages checked: {len(keys)}. Changed: {len(changed)}.", ""]
    for key, old, new in changed:
        lines.append(f"- `{key}` — {idx['pages'][key]['title']} — hash {old}… → {new}… — requirement nodes flagged for re-review")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[kb] refresh: {len(changed)} changed of {len(keys)}; wrote {out}", file=sys.stderr)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--depth", type=int, default=4)
    ap.add_argument("--cap", type=int, default=400)
    ap.add_argument("--seeds-file")
    ap.add_argument("--kb-dir", default=str(KB_DIR))
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--credit-threshold", type=int, default=500)
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    seeds = SEEDS
    if a.seeds_file:
        seeds = [l.strip() for l in Path(a.seeds_file).read_text().splitlines() if l.strip() and not l.startswith("#")]
    if a.refresh:
        refresh(Path(a.kb_dir), threshold=a.credit_threshold, yes=a.yes)
    else:
        crawl(seeds, Path(a.kb_dir), depth=a.depth, cap=a.cap, threshold=a.credit_threshold, yes=a.yes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
