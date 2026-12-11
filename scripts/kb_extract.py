#!/usr/bin/env python3
"""Extraction pipeline: pages -> candidate sentences -> (Claude review) -> requirements.json.

Usage:
  kb_extract.py candidates [--page KEY] [--force]
  kb_extract.py status
  kb_extract.py accept KEY REVIEW_JSON
  kb_extract.py graph            # regenerate kb/graph.md

The review step is done by Claude per references/extraction-guide.md. This script only
produces candidates, validates what Claude wrote, and keeps the queue so no page is ever
half-extracted.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from common import KB_DIR, now_iso, read_json, read_page_md, write_json_atomic

# ---------------------------------------------------------------- schemas (mirror references/check-methods.md)

PAGE_ROLES = {"home", "header_nav", "footer_nav", "shipping", "returns", "privacy", "terms", "contact", "about", "faq",
              "checkout", "cart", "product", "category", "blog", "other_policy"}
CONDITIONS = {"sells_physical_goods", "offers_local_pickup", "sells_apparel", "has_gtins", "multiple_locales",
              "business_profile_linked", "uses_buy_on_google", "ships_internationally", "sells_regulated_goods",
              "has_subscriptions", "has_customer_reviews", "uses_third_party_platform", "runs_shopping_ads",
              "uses_free_listings", "sells_digital_goods"}
SEVERITIES = {"account-suspending", "item-disapproving", "warning"}
CLAIM_FAMILIES = {"health", "energy", "guarantee", "superlative", "material", "certification", "impersonation"}
VALUE_SOURCES = {"feed.price", "feed.sale_price", "feed.availability", "feed.title", "feed.brand", "page.price",
                 "page.availability", "page.title", "page.brand", "site.shipping_cost", "checkout.shipping_cost",
                 "site.return_window_days", "mc.return_window_days", "site.free_shipping_threshold"}
POLICY_FAMILIES = {"shopping-ads", "free-listings", "merchant-requirements", "ads-policy", "business-profile"}

# field -> (type, required, allowed values or None)
CHECK_SCHEMAS: dict[str, dict] = {
    "page_exists": {"page_role": (str, True, PAGE_ROLES)},
    "link_in_footer_or_nav": {"page_role": (str, True, PAGE_ROLES), "location": (str, True, {"footer", "header", "any"})},
    "text_present": {"page_role": (str, False, PAGE_ROLES), "url_pattern": (str, False, None),
                     "patterns": (list, True, None), "all_required": (bool, True, None)},
    "values_match": {"left": (str, True, VALUE_SOURCES), "right": (str, True, VALUE_SOURCES),
                     "tolerance": ((int, float), False, None), "sample": (str, True, {"feed_items", "policy_pages"})},
    "contact_consistency": {"fields": (list, True, None), "pages": (list, True, None)},
    "https_valid": {},
    "claims_absent": {"family": (str, True, CLAIM_FAMILIES), "scope": (str, True, {"products", "all"})},
    "image_origin": {"sample": (int, True, None)},
    "checkout_flow": {"steps": (list, True, None)},
    "account_setting": {"setting": (str, True, None)},
    "manual": {"instruction": (str, True, None)},
}
PYTHON_TYPES = {"page_exists", "link_in_footer_or_nav", "text_present", "values_match", "contact_consistency",
                "https_valid", "claims_absent"}
CLAUDE_TYPES = {"image_origin", "checkout_flow", "account_setting", "manual"}

REQUIRED_FIELDS = ["id", "type", "statement", "paraphrase", "severity", "check_type", "check_params", "applies_when",
                   "evidence_needed", "fix_template", "source_page", "source_quote", "from_candidates", "policy",
                   "suspension_reason"]

# ---------------------------------------------------------------- candidate splitting

_TRIGGERS = re.compile(
    r"\b(must|must not|mustn't|required|require|not allowed|don't allow|do not allow|isn't allowed|is not allowed|"
    r"make sure|ensure|need to|needs to|should|shouldn't|should not|prohibited|can't|cannot|not supported|"
    r"not permitted|only if|at a minimum|has to|have to|clearly|accurately|aren't allowed|are not allowed)\b",
    re.I,
)
_REQ_HEADING = re.compile(r"(requirement|violation|not allowed|how to fix|step\b|issue|what to avoid|example|"
                          r"policy|checklist|make sure|guideline|best practice|fix)", re.I)
_STOP_HEADINGS = ("was this helpful", "need more help", "try these next steps", "what is the issue with this selection",
                  "share additional info", "give feedback")
_NOISE = re.compile(r"^(learn more|give feedback|choose a section|!\[|\* \* \*|---)", re.I)
_LINK_ONLY = re.compile(r"^\[[^\]]+\]\([^)]+\)\.?$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)([-*+]|\d+\.)\s+(.*)$")
_TABLE_ROW = re.compile(r"^\|(.+)\|\s*$")
_MD_INLINE = re.compile(r"\*\*|__|`")
_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def _clean(text: str) -> str:
    text = _MD_IMAGE.sub("", text)
    text = _MD_LINK.sub(r"\1", text)
    text = _MD_INLINE.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


def _anchor_for(heading: str, anchors: dict[str, str]) -> str:
    return anchors.get(heading.strip().lower(), "")


def split_candidates(markdown: str) -> list[dict]:
    """Return sections [{heading, level, anchor, candidates:[{n, text, trigger}]}] with global numbering."""
    anchors: dict[str, str] = {}
    for m in re.finditer(r"\[([^\]]+)\]\([^)#]+#([^)]+)\)", markdown):
        anchors[_clean(m.group(1)).lower()] = "#" + m.group(2)

    sections: list[dict] = []
    cur = {"heading": "(intro)", "level": 0, "anchor": "", "candidates": []}
    sections.append(cur)
    n = 0
    in_table = False
    table_header_seen = False
    nav_list = False
    lead_in = False  # previous paragraph ended with ":" (e.g. "we don't allow the following:")

    def add(text: str, trigger: str) -> None:
        nonlocal n
        text = _clean(text)
        if len(text) < 12 or _NOISE.match(text) or _LINK_ONLY.match(text):
            return
        if any(c["text"] == text for s in sections for c in s["candidates"]):
            return
        n += 1
        cur["candidates"].append({"n": n, "text": text, "trigger": trigger})

    for raw in markdown.splitlines():
        line = raw.rstrip()
        if not line.strip():
            in_table = False
            table_header_seen = False
            continue
        hm = _HEADING.match(line)
        if hm:
            title = _clean(hm.group(2))
            if any(title.lower().startswith(s) for s in _STOP_HEADINGS):
                break
            nav_list = title.lower() == "on this page"
            lead_in = False
            cur = {"heading": title, "level": len(hm.group(1)), "anchor": _anchor_for(title, anchors), "candidates": []}
            sections.append(cur)
            continue
        if nav_list:
            continue
        tm = _TABLE_ROW.match(line)
        if tm:
            cells = [_clean(c) for c in tm.group(1).split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c or "--") for c in cells):
                in_table = True
                table_header_seen = True
                continue
            if not table_header_seen and not in_table:
                in_table = True  # first row is the header
                continue
            if any(_TRIGGERS.search(c) for c in cells) or len(cells) >= 2:
                add(" — ".join(c for c in cells if c), "table-row")
            continue
        bm = _BULLET.match(line)
        if bm:
            text = bm.group(3)
            if _clean(text).endswith(":"):
                lead_in = True  # e.g. "**Examples (non-exhaustive):**" — the nested bullets are the content
                continue
            under_req = bool(_REQ_HEADING.search(cur["heading"]))
            if _TRIGGERS.search(text):
                add(text, "modal")
            elif lead_in:
                add(text, "bullet-under-lead-in")
            elif under_req or bm.group(2)[0].isdigit():
                add(text, "bullet-under-requirements" if under_req else "numbered-step")
            continue
        # paragraph: split into sentences, keep those with triggers
        lead_in = line.strip().endswith(":")
        for sent in _SENT_SPLIT.split(line.strip()):
            if _TRIGGERS.search(sent):
                add(sent, "modal")
    return [s for s in sections if s["candidates"]]


# ---------------------------------------------------------------- queue / candidates

def _queue_path(kb: Path) -> Path:
    return kb / "extract" / "queue.json"


def load_queue(kb: Path) -> dict:
    q = read_json(_queue_path(kb), None) or {}
    q.setdefault("pending", [])
    q.setdefault("done", {})
    return q


def save_queue(kb: Path, q: dict) -> None:
    write_json_atomic(_queue_path(kb), q)


def build_candidates(kb: Path, key: str, force: bool = False) -> int:
    kb = Path(kb)
    out = kb / "extract" / f"{key}.candidates.json"
    q = load_queue(kb)
    if key in q["done"] and not force:
        return -1
    front, body = read_page_md(kb / "pages" / f"{key}.md")
    sections = split_candidates(body)
    total = sum(len(s["candidates"]) for s in sections)
    write_json_atomic(out, {"page": key, "url": front.get("url"), "title": front.get("title"),
                            "fetched_at": front.get("fetched_at"), "sha256": front.get("sha256"),
                            "n_candidates": total, "sections": sections})
    if key not in q["pending"]:
        q["pending"].append(key)
    if force and key in q["done"]:
        del q["done"][key]
    save_queue(kb, q)
    return total


def build_all_candidates(kb: Path, force: bool = False) -> dict[str, int]:
    idx = read_json(Path(kb) / "index.json", {"pages": {}})
    out: dict[str, int] = {}
    q = load_queue(kb)
    for key, entry in idx["pages"].items():
        if entry.get("needs_review") and key in q["done"]:
            out[key] = build_candidates(kb, key, force=True)
        elif key not in q["done"] or force:
            out[key] = build_candidates(kb, key, force=force)
    return out


# ---------------------------------------------------------------- validation

def validate_node(node: dict, known_ids: set[str]) -> list[str]:
    errs: list[str] = []
    for f in REQUIRED_FIELDS:
        if f not in node:
            errs.append(f"missing field: {f}")
    if errs:
        return errs
    if node["type"] != "requirement":
        errs.append("type must be 'requirement'")
    if not re.fullmatch(r"req-[a-z0-9]+-\d{3,}", str(node["id"])):
        errs.append(f"id '{node['id']}' must look like req-<answer id>-<three digits>")
    if node["severity"] not in SEVERITIES:
        errs.append(f"severity '{node['severity']}' not in {sorted(SEVERITIES)}")
    ct = node["check_type"]
    if ct not in CHECK_SCHEMAS:
        errs.append(f"unknown check_type '{ct}'")
    else:
        params = node.get("check_params") or {}
        if not isinstance(params, dict):
            errs.append("check_params must be an object")
        else:
            schema = CHECK_SCHEMAS[ct]
            for name, (typ, required, allowed) in schema.items():
                if name not in params:
                    if required:
                        errs.append(f"check_params.{name} is required for {ct}")
                    continue
                val = params[name]
                if not isinstance(val, typ) or (typ is int and isinstance(val, bool)):
                    errs.append(f"check_params.{name} must be {getattr(typ, '__name__', typ)}")
                elif allowed is not None and val not in allowed:
                    errs.append(f"check_params.{name} '{val}' not in {sorted(allowed)}")
            if ct == "text_present" and not (params.get("page_role") or params.get("url_pattern")):
                errs.append("text_present needs page_role or url_pattern")
            if ct == "text_present":
                for p in params.get("patterns", []):
                    try:
                        re.compile(p)
                    except re.error as e:
                        errs.append(f"bad regex {p!r}: {e}")
            for name in params:
                if name not in schema:
                    errs.append(f"check_params.{name} is not a field of {ct}")
    aw = node.get("applies_when")
    if not isinstance(aw, dict):
        errs.append("applies_when must be an object")
    else:
        for k, v in aw.items():
            if k not in CONDITIONS:
                errs.append(f"applies_when key '{k}' not in vocabulary")
            if not isinstance(v, bool):
                errs.append(f"applies_when.{k} must be true/false")
    parent = node.get("parent")
    if parent is not None and parent not in known_ids:
        errs.append(f"parent '{parent}' is not a known node id")
    for rel in ("same_as", "depends_on"):
        for ref in node.get(rel, []) or []:
            if ref not in known_ids:
                errs.append(f"{rel} '{ref}' is not a known node id")
    if not isinstance(node["from_candidates"], list):
        errs.append("from_candidates must be a list")
    rfa = node.get("requires_feed_attribute")
    if rfa is not None and not re.fullmatch(r"[a-z0-9_]+", str(rfa)):
        errs.append("requires_feed_attribute must be a feed attribute name like 'warranty'")
    for f in ("statement", "paraphrase", "fix_template", "evidence_needed", "source_quote"):
        if not str(node.get(f, "")).strip():
            errs.append(f"{f} must not be empty")
    return errs


# ---------------------------------------------------------------- accept / merge

def _load_requirements(kb: Path) -> dict:
    return read_json(kb / "requirements.json", None) or {"kb_version": {}, "policies": [], "suspension_reasons": [],
                                                           "requirements": []}


def _kb_version(kb: Path) -> dict:
    idx = read_json(kb / "index.json", {"pages": {}})
    fetched = [p.get("fetched_at") for p in idx["pages"].values() if p.get("fetched_at")]
    return {"pages": len(idx["pages"]), "newest_fetch": max(fetched) if fetched else None, "built_at": now_iso()}


def accept(kb: Path, key: str, review: dict, dry_run: bool = False) -> int:
    kb = Path(kb)
    cands_path = kb / "extract" / f"{key}.candidates.json"
    cands = read_json(cands_path, None)
    if cands is None:
        print(f"[extract] no candidates file for {key}; run candidates first", file=sys.stderr)
        return 1
    if review.get("page") != key:
        print(f"[extract] review.page '{review.get('page')}' != {key}", file=sys.stderr)
        return 1
    all_n = {c["n"] for s in cands["sections"] for c in s["candidates"]}
    nodes = review.get("nodes", []) or []
    rejected = review.get("rejected", []) or []
    note = review.get("no_requirements_because")

    covered = {n for node in nodes for n in node.get("from_candidates", [])} | {r.get("n") for r in rejected}
    if note is None:
        missing = sorted(all_n - covered)
        if missing:
            print(f"[extract] {key}: candidates not covered by a node or a rejection: {missing}", file=sys.stderr)
            return 1
        unknown = sorted(covered - all_n - {None})
        if unknown:
            print(f"[extract] {key}: unknown candidate numbers referenced: {unknown}", file=sys.stderr)
            return 1
        for r in rejected:
            if not str(r.get("reason", "")).strip():
                print(f"[extract] {key}: rejection {r.get('n')} has no reason", file=sys.stderr)
                return 1
    elif nodes:
        print(f"[extract] {key}: no_requirements_because set but nodes given", file=sys.stderr)
        return 1

    req = _load_requirements(kb)
    existing = {n["id"]: n for n in req["requirements"]}
    known = set(existing) | {n.get("id") for n in nodes}
    errors: list[str] = []
    for node in nodes:
        for e in validate_node(node, known):
            errors.append(f"{node.get('id', '?')}: {e}")
        if node.get("source_page") != key:
            errors.append(f"{node.get('id', '?')}: source_page must be {key}")
    ids = [n["id"] for n in nodes if "id" in n]
    if len(ids) != len(set(ids)):
        errors.append("duplicate ids inside review")
    for nid in ids:
        if nid in existing and existing[nid].get("source_page") != key:
            errors.append(f"{nid}: id already used by page {existing[nid].get('source_page')}")
    if errors:
        for e in errors:
            print(f"[extract] {e}", file=sys.stderr)
        return 1

    if dry_run:
        print(f"[extract] {key}: dry run OK — {len(nodes)} nodes, {len(rejected)} rejected (nothing written)", file=sys.stderr)
        return 0

    # merge: replace this page's previous nodes
    req["requirements"] = [n for n in req["requirements"] if n.get("source_page") != key] + nodes
    for coll in ("policies", "suspension_reasons"):
        for item in review.get(coll, []) or []:
            if coll == "policies" and item.get("family") not in POLICY_FAMILIES:
                print(f"[extract] policy {item.get('id')} family not in {sorted(POLICY_FAMILIES)}", file=sys.stderr)
                return 1
            req[coll] = [x for x in req[coll] if x.get("id") != item.get("id")] + [item]
    req["kb_version"] = _kb_version(kb)
    write_json_atomic(kb / "requirements.json", req)

    q = load_queue(kb)
    q["pending"] = [k for k in q["pending"] if k != key]
    q["done"][key] = {"nodes": len(nodes), "rejected": len(rejected), "no_requirements_because": note,
                      "reviewed_at": now_iso(), "sha256": cands.get("sha256")}
    save_queue(kb, q)
    idx_path = kb / "index.json"
    idx = read_json(idx_path, None)
    if idx and key in idx.get("pages", {}):
        idx["pages"][key]["needs_review"] = False
        write_json_atomic(idx_path, idx)
    write_graph_md(kb)
    print(f"[extract] {key}: accepted {len(nodes)} nodes, {len(rejected)} rejected; graph now {len(req['requirements'])} nodes",
          file=sys.stderr)
    return 0


def write_graph_md(kb: Path) -> Path:
    kb = Path(kb)
    req = _load_requirements(kb)
    idx = read_json(kb / "index.json", {"pages": {}})
    by_page: dict[str, list[dict]] = {}
    for n in req["requirements"]:
        by_page.setdefault(n["source_page"], []).append(n)
    lines = ["# Requirement graph", "", f"Nodes: {len(req['requirements'])}. Pages: {len(idx['pages'])}. "
             f"Policies: {len(req['policies'])}. Suspension reasons: {len(req['suspension_reasons'])}.", ""]
    if req["suspension_reasons"]:
        lines += ["## Suspension reasons", ""]
        for s in req["suspension_reasons"]:
            lines.append(f"- **{s['name']}** ← policies: {', '.join(s.get('policies', []))}")
        lines.append("")
    for key in sorted(by_page):
        title = idx["pages"].get(key, {}).get("title", key)
        lines += [f"## {title} (`{key}`)", ""]
        nodes = by_page[key]
        children: dict[str | None, list[dict]] = {}
        for n in nodes:
            children.setdefault(n.get("parent"), []).append(n)

        def emit(parent: str | None, indent: int) -> None:
            for n in children.get(parent, []):
                flags = []
                if n.get("same_as"):
                    flags.append("same_as " + ",".join(n["same_as"]))
                if n.get("applies_when"):
                    flags.append("when " + ",".join(f"{k}={v}" for k, v in n["applies_when"].items()))
                extra = f" _({'; '.join(flags)})_" if flags else ""
                lines.append(f"{'  ' * indent}- `{n['id']}` [{n['severity']}] [{n['check_type']}] {n['paraphrase']}{extra}")
                if n["id"] in children:
                    emit(n["id"], indent + 1)

        emit(None, 0)
        for n in nodes:  # orphans whose parent lives on another page
            if n.get("parent") and n["parent"] not in {x["id"] for x in nodes} and n.get("parent") is not None:
                lines.append(f"- `{n['id']}` (parent on another page: {n['parent']}) {n['paraphrase']}")
        lines.append("")
    out = kb / "graph.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


# ---------------------------------------------------------------- cli

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kb-dir", default=str(KB_DIR))
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("candidates")
    c.add_argument("--page")
    c.add_argument("--force", action="store_true")
    sub.add_parser("status")
    a_ = sub.add_parser("accept")
    a_.add_argument("key")
    a_.add_argument("review")
    a_.add_argument("--dry-run", action="store_true", help="validate only; write nothing")
    sub.add_parser("graph")
    a = ap.parse_args(argv)
    kb = Path(a.kb_dir)
    if a.cmd == "candidates":
        if a.page:
            n = build_candidates(kb, a.page, force=a.force)
            print(f"{a.page}: {n} candidates" if n >= 0 else f"{a.page}: already reviewed (use --force)")
        else:
            res = build_all_candidates(kb, force=a.force)
            for k, n in res.items():
                print(f"{k}: {n} candidates")
            print(f"[extract] {len(res)} pages queued")
        return 0
    if a.cmd == "status":
        q = load_queue(kb)
        req = _load_requirements(kb)
        print(f"pending: {len(q['pending'])}  done: {len(q['done'])}  nodes: {len(req['requirements'])}")
        for k in q["pending"]:
            print(f"  pending  {k}")
        return 0
    if a.cmd == "accept":
        review = read_json(Path(a.review))
        if review is None:
            print(f"review file not found: {a.review}", file=sys.stderr)
            return 1
        return accept(kb, a.key, review, dry_run=a.dry_run)
    if a.cmd == "graph":
        print(write_graph_md(kb))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
