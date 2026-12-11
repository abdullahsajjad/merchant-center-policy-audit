#!/usr/bin/env python3
"""Walk the requirement graph against a crawled site (spec sections 10, 15).

Usage:
  audit.py <url> [--feed URL|PATH] [--run-dir DIR] [--kb-dir DIR] [--products 25] [--blog 20]
           [--allow-partial] [--import claude-verdicts.json] [--status] [--credit-threshold 500] [--yes]

Exit codes: 0 complete; 2 credit gate; 3 extraction queue pending (use --allow-partial);
4 conditions not confirmed (edit conditions.json, set confirmed: true); 5 coverage incomplete
(work pending-claude.json, then --import).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from checks import run_check
from common import CLAIM_FAMILIES, KB_DIR, RUNS_DIR, host_of, now_iso, read_json, same_page, today, write_json_atomic
from feed import EmptyFeedError, attributes_present, join_feed_to_pages, load_feed, sample_products

VERDICTS = {"met", "not_met", "cannot_verify", "not_applicable"}
OWNERS = {"developer", "client", "google"}
EFFORTS = {"S", "M", "L"}
SEV_ORDER = {"account-suspending": 0, "item-disapproving": 1, "warning": 2}
CLAUDE_TYPES = {"image_origin", "checkout_flow", "account_setting", "manual"}


# ---------------------------------------------------------------- graph helpers

def load_graph(kb_dir: Path) -> dict:
    g = read_json(Path(kb_dir) / "requirements.json", None)
    if not g:
        raise SystemExit(f"no requirements.json in {kb_dir}; run build-kb and extract first")
    return g


def queue_pending(kb_dir: Path) -> list[str]:
    q = read_json(Path(kb_dir) / "extract" / "queue.json", None) or {}
    return list(q.get("pending", []))


def children_of(graph: dict) -> dict[str, list[str]]:
    kids: dict[str, list[str]] = {}
    for n in graph["requirements"]:
        if n.get("parent"):
            kids.setdefault(n["parent"], []).append(n["id"])
    return kids


def applicable(node: dict, conditions: dict) -> tuple[bool, str]:
    """A node is skipped only when every applies_when key is confirmed and at least one differs."""
    aw = node.get("applies_when") or {}
    if not aw:
        return True, "always applies"
    confirmed = conditions.get("confirmed_values") or conditions.get("inferred") or {}
    unknown = [k for k in aw if confirmed.get(k) is None]
    if unknown:
        return True, "condition unknown, node runs: " + ", ".join(unknown)
    differing = [k for k, v in aw.items() if confirmed.get(k) != v]
    if differing:
        return False, "not applicable: " + ", ".join(f"{k}={confirmed.get(k)}" for k in differing)
    return True, "conditions met: " + ", ".join(aw)


def _fill_fix(node: dict, entry: dict) -> None:
    if entry.get("verdict") == "not_met":
        tmpl = node.get("fix_template") or node.get("paraphrase") or ""
        try:
            tmpl = tmpl.format(**(node.get("check_params") or {}))
        except (KeyError, IndexError, ValueError):
            pass
        entry.setdefault("fix", tmpl)
        entry.setdefault("owner", "developer")
        entry.setdefault("effort", "S")


def _packet(node: dict, facts: dict, feed_ctx, prelim) -> dict:
    ct = node["check_type"]
    pages = facts.get("pages", {})
    if ct == "claims_absent" and prelim is not None:
        return {"hits": prelim.evidence, "note": prelim.note}
    if ct == "image_origin":
        n = int((node.get("check_params") or {}).get("sample", 10))
        prods = [(u, p) for u, p in pages.items() if p.get("role") == "product"][:n]
        return {"products": [{"url": u, "title": p.get("title"), "images": (p.get("images") or [])[:6]} for u, p in prods],
                "feed_images": [{"id": i["id"], "image_link": i.get("image_link"), "link": i.get("link")} for i in list((feed_ctx or {}).get("items", {}).values())[:n]]}
    if ct == "checkout_flow":
        return {"steps": (node.get("check_params") or {}).get("steps", []),
                "cart": next(({"url": u, "markdown": p.get("text", "")[:4000]} for u, p in pages.items() if p.get("role") == "cart"), None),
                "checkout": next(({"url": u, "markdown": p.get("text", "")[:4000]} for u, p in pages.items() if p.get("role") == "checkout"), None),
                "payment_logos": sorted({l for p in pages.values() for l in (p.get("payment_logos") or [])}),
                "product_example": next((u for u, p in pages.items() if p.get("role") == "product"), None)}
    if ct == "account_setting":
        return {"setting": (node.get("check_params") or {}).get("setting"), "site_contacts": facts.get("nap", {})}
    return {"instruction": (node.get("check_params") or {}).get("instruction")}


def _shared_context(facts: dict, feed_ctx) -> dict:
    pages = facts.get("pages", {})
    return {"policy_texts": {k: v.get("text", "")[:3000] for k, v in facts.get("policy_texts", {}).items()},
            "page_index": [{"url": u, "role": p.get("role"), "title": p.get("title")} for u, p in pages.items()],
            "policy_values": facts.get("policy_values", {}), "nap": facts.get("nap", {}),
            "feed": {"count": len((feed_ctx or {}).get("items", {})), "attributes_present": (feed_ctx or {}).get("attributes_present", [])} if feed_ctx else None}


def feed_attribute_verdict(node: dict, feed_ctx, start_url: str):
    """Nodes that declare requires_feed_attribute are decided mechanically when the attribute is absent."""
    attr = node.get("requires_feed_attribute")
    if not attr:
        return None
    if not feed_ctx:
        return {"verdict": "cannot_verify", "evidence": [{"url": start_url, "observation": f"rule applies only when the feed carries '{attr}'; no feed supplied"}], "note": "supply the feed"}
    present = feed_ctx.get("attributes_present") or []
    if attr not in present:
        return {"verdict": "not_applicable", "evidence": [{"url": feed_ctx.get("source", start_url), "observation": f"feed attribute '{attr}' is not submitted ({len(feed_ctx.get('items', {}))} items scanned); the rule applies only when it is"}],
                "note": f"not applicable: attribute {attr} absent from the feed"}
    return None


def walk(graph: dict, facts: dict, feed_ctx, conditions: dict, run_dir: Path) -> dict:
    run_dir = Path(run_dir)
    results_path = run_dir / "results.json"
    res = read_json(results_path, None) or {"site": facts.get("start_url", ""), "started_at": now_iso(), "kb_version": graph.get("kb_version", {}),
                                            "graph_incomplete_pages": 0, "conditions": {}, "results": {}}
    res["conditions"] = conditions.get("confirmed_values") or conditions.get("inferred") or {}
    res["kb_version"] = graph.get("kb_version", {})
    out = res["results"]
    kids = children_of(graph)
    by_id = {n["id"]: n for n in graph["requirements"]}
    nodes = sorted(graph["requirements"], key=lambda n: (SEV_ORDER.get(n.get("severity"), 9), n["id"]))
    pending: list[dict] = []
    for node in nodes:
        nid = node["id"]
        if nid in out or nid in kids:  # parents are derived later
            continue
        base = {"check_type": node["check_type"], "severity": node["severity"], "decided_at": now_iso()}
        ok, why = applicable(node, conditions)
        if not ok:
            out[nid] = {**base, "verdict": "not_applicable", "evidence": [{"url": facts.get("start_url", ""), "observation": why}], "decided_by": "python"}
            write_json_atomic(results_path, res)
            continue
        if node.get("same_as"):
            src = next((s for s in node["same_as"] if s in out), None)
            if src:
                out[nid] = {**out[src], "decided_by": "same_as", "same_as": src}
                write_json_atomic(results_path, res)
                continue
        fa = feed_attribute_verdict(node, feed_ctx, facts.get("start_url", ""))
        if fa:
            out[nid] = {**base, **fa, "decided_by": "python"}
            write_json_atomic(results_path, res)
            continue
        v = run_check(node, facts, feed_ctx)
        if v is None or v.note == "needs_claude_review":
            pending.append({"node": node, "facts_packet": _packet(node, facts, feed_ctx, v), "applicability": why})
            continue
        entry = {**base, "verdict": v.verdict, "evidence": v.evidence, "note": v.note, "decided_by": "python"}
        _fill_fix(node, entry)
        out[nid] = entry
        write_json_atomic(results_path, res)
    # second pass for same_as nodes whose source was decided later in the order
    for node in nodes:
        nid = node["id"]
        if nid in out or nid in kids or not node.get("same_as"):
            continue
        src = next((s for s in node["same_as"] if s in out), None)
        if src:
            out[nid] = {**out[src], "decided_by": "same_as", "same_as": src}
            pending = [p for p in pending if p["node"]["id"] != nid]
    write_json_atomic(results_path, res)
    write_json_atomic(run_dir / "pending-claude.json", {"shared": _shared_context(facts, feed_ctx), "nodes": pending})
    return res


def import_claude(run_dir: Path, graph: dict, verdicts: list[dict]) -> list[str]:
    run_dir = Path(run_dir)
    results_path = run_dir / "results.json"
    res = read_json(results_path, None)
    if res is None:
        return ["no results.json; run the walk first"]
    by_id = {n["id"]: n for n in graph["requirements"]}
    errors: list[str] = []
    accepted: dict[str, dict] = {}
    for v in verdicts:
        nid = v.get("node_id")
        if nid not in by_id:
            errors.append(f"{nid}: unknown node")
            continue
        if v.get("verdict") not in VERDICTS:
            errors.append(f"{nid}: verdict '{v.get('verdict')}' not in {sorted(VERDICTS)}")
        ev = v.get("evidence") or []
        if not ev or not all(isinstance(e, dict) and e.get("url") is not None and (e.get("quote") or e.get("observation")) for e in ev):
            errors.append(f"{nid}: evidence must be a non-empty list of {{url, quote|observation}}")
        if v.get("verdict") == "not_met":
            if not str(v.get("fix", "")).strip():
                errors.append(f"{nid}: fix required for not_met")
            if v.get("owner") not in OWNERS:
                errors.append(f"{nid}: owner '{v.get('owner')}' not in {sorted(OWNERS)}")
            if v.get("effort") not in EFFORTS:
                errors.append(f"{nid}: effort '{v.get('effort')}' not in {sorted(EFFORTS)}")
        accepted[nid] = v
    if errors:
        return errors
    for nid, v in accepted.items():
        node = by_id[nid]
        entry = {"check_type": node["check_type"], "severity": node["severity"], "verdict": v["verdict"], "evidence": v["evidence"],
                 "note": v.get("note", ""), "decided_by": "claude", "decided_at": now_iso()}
        for k in ("fix", "owner", "effort"):
            if v.get(k):
                entry[k] = v[k]
        _fill_fix(node, entry)
        res["results"][nid] = entry
    # same_as copies
    for node in graph["requirements"]:
        if node["id"] not in res["results"] and node.get("same_as"):
            src = next((s for s in node["same_as"] if s in res["results"]), None)
            if src:
                res["results"][node["id"]] = {**res["results"][src], "decided_by": "same_as", "same_as": src}
    write_json_atomic(results_path, res)
    pend = read_json(run_dir / "pending-claude.json", None) or {"shared": {}, "nodes": []}
    if isinstance(pend, list):  # older format
        pend = {"shared": {}, "nodes": pend}
    pend["nodes"] = [p for p in pend["nodes"] if p["node"]["id"] not in res["results"]]
    write_json_atomic(run_dir / "pending-claude.json", pend)
    return []


def derive_parents(graph: dict, res: dict) -> None:
    kids = children_of(graph)
    by_id = {n["id"]: n for n in graph["requirements"]}
    out = res["results"]
    # process deepest parents first: repeat until no change
    changed = True
    while changed:
        changed = False
        for pid, cids in kids.items():
            if pid in out:
                continue
            if not all(c in out for c in cids):
                continue
            vs = [out[c]["verdict"] for c in cids]
            if "not_met" in vs:
                verdict = "not_met"
            elif "cannot_verify" in vs:
                verdict = "cannot_verify"
            elif all(v == "not_applicable" for v in vs):
                verdict = "not_applicable"
            else:
                verdict = "met"
            node = by_id.get(pid, {})
            out[pid] = {"check_type": node.get("check_type", "manual"), "severity": node.get("severity", "warning"), "verdict": verdict,
                        "evidence": [{"url": "", "observation": f"derived from {len(cids)} child conditions: " + ", ".join(f"{c}={out[c]['verdict']}" for c in cids)}],
                        "decided_by": "derived", "decided_at": now_iso(), "children": cids}
            if verdict == "not_met":
                out[pid]["fix"] = "Fix the failing child conditions: " + ", ".join(c for c in cids if out[c]["verdict"] == "not_met")
                out[pid]["owner"] = "developer"
                out[pid]["effort"] = "M"
            changed = True


def coverage(graph: dict, res: dict, run_dir: Path) -> dict:
    total = len(graph["requirements"])
    out = res["results"]
    by_v = {v: 0 for v in VERDICTS}
    for e in out.values():
        by_v[e["verdict"]] = by_v.get(e["verdict"], 0) + 1
    pend = read_json(Path(run_dir) / "pending-claude.json", None) or {"nodes": []}
    pending = pend if isinstance(pend, list) else pend.get("nodes", [])
    return {"total": total, "done": len(out), "by_verdict": by_v, "pending_claude": len(pending)}


def ensure_sample_pages(run_dir: Path, sample: list[dict], crawled_urls: list[str], scrape=None, threshold: int = 500, yes: bool = False) -> int:
    """Scrape feed-sample product pages that the site crawl did not pick, so the sample is drawn from fed items (spec 15.3)."""
    from site_crawl import scrape_pages, slug_for
    from common import normalize_url, credit_gate as gate
    scrape = scrape or scrape_pages
    missing = []
    for it in sample:
        link = it.get("link") if isinstance(it, dict) else getattr(it, "link", "")
        if not link:
            continue
        if any(same_page(link, u) for u in crawled_urls) or any(same_page(link, m) for m in missing):
            continue
        missing.append(normalize_url(link))
    if not missing:
        return 0
    gate(len(missing), threshold, yes, label="feed sample pages")
    run_dir = Path(run_dir)
    manifest = read_json(run_dir / "site" / "manifest.json")
    added = 0
    for p in scrape(missing):
        p["role"], p["why"] = "product", "feed sample"
        p["requested_url"] = p["url"]
        f = f"pages/{slug_for(p['url'])}.json"
        write_json_atomic(run_dir / "site" / f, p)
        manifest["pages"].append({"url": p["url"], "role": "product", "status": p.get("status"), "file": f, "why": "feed sample"})
        manifest.setdefault("selected", []).append({"url": p["url"], "role": "product", "why": "feed sample"})
        added += 1
    write_json_atomic(run_dir / "site" / "manifest.json", manifest)
    return added


def print_conditions_block(conditions: dict, path: Path) -> None:
    print("\nConfirm the site conditions before the walk (edit the file, set \"confirmed\": true):", file=sys.stderr)
    print(f"  file: {path}", file=sys.stderr)
    for k, v in conditions.get("inferred", {}).items():
        ev = conditions.get("evidence", {}).get(k, "")
        print(f"  - {k:26} inferred={v!s:5}  {('evidence: ' + ev[:100]) if ev else ''}", file=sys.stderr)
    print("  Put the final answers under \"confirmed_values\" (true/false, or null when unknown).", file=sys.stderr)


# ---------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url")
    ap.add_argument("--feed")
    ap.add_argument("--run-dir")
    ap.add_argument("--kb-dir", default=str(KB_DIR))
    ap.add_argument("--products", type=int, default=25)
    ap.add_argument("--blog", type=int, default=20)
    ap.add_argument("--allow-partial", action="store_true")
    ap.add_argument("--import", dest="import_file")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--credit-threshold", type=int, default=500)
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)

    kb_dir = Path(a.kb_dir)
    run_dir = Path(a.run_dir) if a.run_dir else RUNS_DIR / host_of(a.url) / today()
    run_dir.mkdir(parents=True, exist_ok=True)
    graph = load_graph(kb_dir)

    pending_pages = queue_pending(kb_dir)
    if pending_pages and not a.allow_partial:
        print(f"Extraction queue has {len(pending_pages)} pending pages; pass --allow-partial to audit anyway", file=sys.stderr)
        return 3

    if a.status:
        res = read_json(run_dir / "results.json", None)
        if not res:
            print("no results yet")
            return 5
        cov = coverage(graph, res, run_dir)
        print(_cov_line(cov))
        return 0 if cov["done"] == cov["total"] and cov["pending_claude"] == 0 else 5

    if a.import_file:
        verdicts = read_json(Path(a.import_file), None)
        if verdicts is None:
            print(f"cannot read {a.import_file}", file=sys.stderr)
            return 1
        errs = import_claude(run_dir, graph, verdicts)
        if errs:
            for e in errs:
                print(f"[import] {e}", file=sys.stderr)
            return 1
        res = read_json(run_dir / "results.json")
        derive_parents(graph, res)
        res["graph_incomplete_pages"] = len(pending_pages)
        write_json_atomic(run_dir / "results.json", res)
        cov = coverage(graph, res, run_dir)
        print(_cov_line(cov))
        return 0 if cov["done"] == cov["total"] and cov["pending_claude"] == 0 else 5

    # 1. site crawl (lazy import keeps unit tests free of Firecrawl)
    if not (run_dir / "site" / "manifest.json").exists():
        from site_crawl import crawl_site
        crawl_site(a.url, run_dir, products_n=a.products, blog_n=a.blog, threshold=a.credit_threshold, yes=a.yes)

    # 2. conditions
    cond_path = run_dir / "conditions.json"
    conditions = read_json(cond_path, None)
    if not conditions:
        from site_crawl import infer_conditions
        manifest = read_json(run_dir / "site" / "manifest.json")
        pages = [read_json(run_dir / "site" / p["file"]) for p in manifest.get("pages", [])]
        conditions = infer_conditions(pages)
        write_json_atomic(cond_path, conditions)
    if not conditions.get("confirmed"):
        print_conditions_block(conditions, cond_path)
        print(f"Confirm conditions in {cond_path} (set confirmed: true) and re-run", file=sys.stderr)
        return 4
    if not conditions.get("confirmed_values"):
        conditions["confirmed_values"] = dict(conditions.get("inferred", {}))

    # 3. facts
    facts_path = run_dir / "facts.json"
    facts = read_json(facts_path, None)
    if not facts:
        from facts import compute_facts
        facts = compute_facts(run_dir)
        write_json_atomic(facts_path, facts)

    # 4. feed
    feed_ctx = None
    if a.feed:
        try:
            items = load_feed(a.feed)
        except EmptyFeedError as e:
            print(f"[audit] {e}", file=sys.stderr)
            return 1
        page_urls = list(facts.get("pages", {}).keys())
        join = join_feed_to_pages(items, page_urls)
        print(f"[audit] feed: {len(items)} items, {len(join['matched'])} joined to crawled pages, {len(join['unmatched_items'])} not crawled", file=sys.stderr)
        sample = sample_products(items, a.products, CLAIM_FAMILIES)
        feed_ctx = {"source": a.feed, "count": len(items), "items": {i.id: i.__dict__ for i in items}, "join": join,
                    "sample_ids": [i.id for i in sample], "attributes_present": attributes_present(items)}
        write_json_atomic(run_dir / "feed-join.json", {k: v for k, v in feed_ctx.items() if k != "items"} | {"items": len(items)})
        added = ensure_sample_pages(run_dir, [i.__dict__ for i in sample], page_urls, threshold=a.credit_threshold, yes=a.yes)
        if added:
            print(f"[audit] fetched {added} feed-sample product pages; recomputing facts", file=sys.stderr)
            from facts import compute_facts
            facts = compute_facts(run_dir)
            write_json_atomic(facts_path, facts)
            page_urls = list(facts.get("pages", {}).keys())
            join = join_feed_to_pages(items, page_urls)
            feed_ctx["join"] = join
            print(f"[audit] after sample fetch: {len(join['matched'])} feed items joined", file=sys.stderr)
            write_json_atomic(run_dir / "feed-join.json", {k: v for k, v in feed_ctx.items() if k != "items"} | {"items": len(items)})
            # python verdicts depend on the page set: drop them so the walk re-decides (claude verdicts are kept)
            res_path = run_dir / "results.json"
            res = read_json(res_path, None)
            if res:
                res["results"] = {k: v for k, v in res["results"].items() if v.get("decided_by") == "claude"}
                write_json_atomic(res_path, res)

    # 5. walk
    res = walk(graph, facts, feed_ctx, conditions, run_dir)
    derive_parents(graph, res)
    res["graph_incomplete_pages"] = len(pending_pages)
    res["feed"] = {"source": a.feed, "items": feed_ctx["count"]} if feed_ctx else None
    write_json_atomic(run_dir / "results.json", res)
    cov = coverage(graph, res, run_dir)
    print(_cov_line(cov))
    if cov["pending_claude"]:
        print(f"Next: decide the {cov['pending_claude']} nodes in {run_dir / 'pending-claude.json'}, write claude-verdicts.json, "
              f"then re-run with --import {run_dir / 'claude-verdicts.json'}", file=sys.stderr)
    return 0 if cov["done"] == cov["total"] and cov["pending_claude"] == 0 else 5


def _cov_line(cov: dict) -> str:
    bv = cov["by_verdict"]
    return (f"Coverage: {cov['done']}/{cov['total']} nodes (met {bv.get('met', 0)}, not_met {bv.get('not_met', 0)}, "
            f"cannot_verify {bv.get('cannot_verify', 0)}, not_applicable {bv.get('not_applicable', 0)}), pending Claude: {cov['pending_claude']}")


if __name__ == "__main__":
    raise SystemExit(main())
