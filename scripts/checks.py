"""Deterministic check functions (spec 15.1). Each returns a Verdict or None for Claude-owned types.

facts: the dict written by facts.compute_facts (see tests/test_checks.py for the shape).
feed_ctx: {"items": {id: item dict}, "join": {"matched": {id: page_url}}} or None.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from common import CLAIM_FAMILIES
from feed import parse_price

PYTHON_TYPES = {"page_exists", "link_in_footer_or_nav", "text_present", "values_match", "contact_consistency", "https_valid", "claims_absent"}
_SITE_SUFFIX = re.compile(r"\s*[-–—|«»]\s*[^-–—|]{1,40}$")


@dataclass
class Verdict:
    verdict: str
    evidence: list[dict] = field(default_factory=list)
    note: str = ""


def _pages_with_role(facts: dict, role: str) -> list[tuple[str, dict]]:
    return [(u, p) for u, p in facts.get("pages", {}).items() if p.get("role") == role]


def _window(text: str, m: re.Match, width: int = 80) -> str:
    s, e = max(0, m.start() - width), min(len(text), m.end() + width)
    return re.sub(r"\s+", " ", text[s:e]).strip()


# ---------------------------------------------------------------- page_exists

def check_page_exists(params: dict, facts: dict, feed_ctx) -> Verdict:
    role = params["page_role"]
    for url, p in _pages_with_role(facts, role):
        if p.get("status") == 200 and p.get("word_count", 0) > 40:
            return Verdict("met", [{"url": url, "observation": f"{role} page found: {p.get('title') or url}"}])
    found = _pages_with_role(facts, role)
    if found:
        url, p = found[0]
        return Verdict("not_met", [{"url": url, "observation": f"{role} page returned status {p.get('status')} with {p.get('word_count', 0)} words"}],
                       note="page exists but is empty or not 200")
    return Verdict("not_met", [{"url": facts.get("start_url", ""), "observation": f"no page with role '{role}' was found in the header, footer or site map"}],
                   note=f"no {role} page")


# ---------------------------------------------------------------- link_in_footer_or_nav

def check_link_in_footer_or_nav(params: dict, facts: dict, feed_ctx) -> Verdict:
    role, loc = params["page_role"], params.get("location", "any")
    if facts.get("nav_unparsed"):
        return Verdict("cannot_verify", [{"url": facts.get("start_url", ""), "observation": "the home page's header and footer could not be parsed (JavaScript shell); check the footer links by hand"}],
                       note="manual: open the home page and confirm the footer links to the " + role + " page")
    regions = {"footer": [("footer", facts.get("footer", {}).get("links", []))],
               "header": [("header", facts.get("header", {}).get("links", []))]}
    regions["any"] = regions["footer"] + regions["header"]
    for where, links in regions.get(loc, regions["any"]):
        for l in links:
            if l.get("role") == role:
                return Verdict("met", [{"url": l.get("href", ""), "observation": f"{where} link '{l.get('text', '')}' → {l.get('href', '')}"}])
    return Verdict("not_met", [{"url": facts.get("start_url", ""), "observation": f"no {loc if loc != 'any' else 'footer or header'} link to a {role} page"}],
                   note=f"{role} not linked in {loc}")


# ---------------------------------------------------------------- text_present

def check_text_present(params: dict, facts: dict, feed_ctx) -> Verdict:
    patterns = params.get("patterns", [])
    all_required = bool(params.get("all_required", True))
    targets: list[tuple[str, str]] = []
    if params.get("page_role"):
        role = params["page_role"]
        pt = facts.get("policy_texts", {}).get(role)
        if pt and pt.get("text"):
            targets.append((pt["url"], pt["text"]))
        else:
            for url, p in _pages_with_role(facts, role):
                text = p.get("text", "")
                if role == "home":
                    text += "\n" + (facts.get("footer", {}).get("text", "") or "")
                targets.append((url, text))
        if not targets:
            return Verdict("not_met", [{"url": facts.get("start_url", ""), "observation": f"no {role} page to search"}], note=f"no {role} page")
    else:
        rx = re.compile(params.get("url_pattern", "."), re.I)
        for url, p in facts.get("pages", {}).items():
            if rx.search(url):
                targets.append((url, p.get("text", "")))
        if not targets:
            return Verdict("cannot_verify", [{"url": facts.get("start_url", ""), "observation": f"no crawled page matches {params.get('url_pattern')}"}],
                           note="no matching pages crawled")
        # per-page evaluation: every matching page must satisfy the patterns
        evidence, failing = [], []
        for url, text in targets:
            found = {pat: re.search(pat, text or "", re.I) for pat in patterns}
            hits = {k: m for k, m in found.items() if m}
            ok = (len(hits) == len(patterns)) if all_required else bool(hits)
            if ok:
                k, m = next(iter(hits.items()))
                evidence.append({"url": url, "quote": _window(text, m), "pattern": k})
            else:
                failing.append(url)
                evidence.append({"url": url, "observation": "wording not found: " + "; ".join(p for p in patterns if p not in hits)})
        if failing:
            return Verdict("not_met", evidence[:20], note=f"{len(failing)} of {len(targets)} pages lack the wording")
        return Verdict("met", evidence)
    evidence: list[dict] = []
    matched: set[str] = set()
    for pat in patterns:
        rx = re.compile(pat, re.I)
        for url, text in targets:
            m = rx.search(text or "")
            if m:
                matched.add(pat)
                evidence.append({"url": url, "quote": _window(text, m), "pattern": pat})
                break
    missing = [p for p in patterns if p not in matched]
    ok = (not missing) if all_required else bool(matched)
    if ok:
        return Verdict("met", evidence or [{"url": targets[0][0], "observation": "pattern found"}])
    return Verdict("not_met", evidence or [{"url": targets[0][0], "observation": "none of the required wording was found on the page"}],
                   note="missing: " + "; ".join(missing))


# ---------------------------------------------------------------- values_match

def _feed_value(src: str, item: dict):
    key = src.split(".", 1)[1]
    val = item.get(key, "")
    if key in ("price", "sale_price"):
        return parse_price(val)[0]
    if key == "availability":
        return (val or "").lower().replace(" ", "_") or None
    return (val or "").strip() or None


def _page_value(src: str, page: dict):
    key = src.split(".", 1)[1]
    if key == "price":
        prices = page.get("prices") or []
        pref = next((p for p in prices if p.get("source") == "jsonld"), prices[0] if prices else None)
        return pref.get("value") if pref else None
    if key == "availability":
        return page.get("availability")
    if key == "title":
        return page.get("title")
    if key == "brand":
        return page.get("brand")
    return None


def _same(key: str, a, b, tol: float) -> bool:
    if a is None or b is None:
        return False
    if key in ("price", "sale_price"):
        return abs(float(a) - float(b)) <= tol
    if key == "title":
        na = re.sub(r"\s+", " ", str(a)).strip().lower()
        nb = re.sub(r"\s+", " ", str(b)).strip().lower()
        return na == nb or _SITE_SUFFIX.sub("", nb) == na or _SITE_SUFFIX.sub("", na) == nb or na in nb or nb in na
    return str(a).strip().lower() == str(b).strip().lower()


def check_values_match(params: dict, facts: dict, feed_ctx) -> Verdict:
    left, right, tol = params["left"], params["right"], float(params.get("tolerance", 0) or 0)
    if left.startswith("mc.") or right.startswith("mc."):
        setting = "Merchant Center > Shipping and returns"
        return Verdict("cannot_verify", [{"url": facts.get("start_url", ""), "observation": f"{left} vs {right}: account-side value; compare by hand in {setting}"}],
                       note=f"manual: compare {left} with {right} in {setting}")
    if params.get("sample") == "feed_items" or left.startswith("feed.") or right.startswith("feed."):
        if not feed_ctx:
            return Verdict("cannot_verify", [{"url": facts.get("start_url", ""), "observation": "no product feed supplied"}], note="supply the feed")
        feed_src, page_src = (left, right) if left.startswith("feed.") else (right, left)
        key = feed_src.split(".", 1)[1]
        mismatches: list[dict] = []
        compared = 0
        for iid, url in feed_ctx.get("join", {}).get("matched", {}).items():
            item = feed_ctx["items"].get(iid)
            page = facts.get("pages", {}).get(url)
            if not item or not page:
                continue
            fv = _feed_value(feed_src, item)
            if key == "sale_price" and fv is None:
                continue
            pv = _page_value(page_src, page)
            compared += 1
            if not _same(key, fv, pv, tol):
                mismatches.append({"url": url, "observation": f"feed {key}={fv!r} but page shows {pv!r} (item {iid})"})
        if not feed_ctx.get("join", {}).get("matched"):
            return Verdict("cannot_verify", [{"url": facts.get("start_url", ""), "observation": f"0 feed items joined to crawled pages ({len(feed_ctx.get('items', {}))} items in the feed); check the feed URL and that its link values are this store's product URLs"}],
                           note="0 feed items joined; supply the right feed")
        if compared == 0:
            return Verdict("not_applicable", [{"url": facts.get("start_url", ""), "observation": f"no joined feed items carry {key}"}], note=f"no items with {key}")
        if mismatches:
            return Verdict("not_met", mismatches[:10], note=f"{len(mismatches)} of {compared} compared items differ")
        return Verdict("met", [{"url": facts.get("start_url", ""), "observation": f"{compared} feed items compared on {key}; all equal the page"}])
    pv = facts.get("policy_values", {})
    a, b = pv.get(left), pv.get(right)
    if a is None or b is None:
        return Verdict("cannot_verify", [{"url": facts.get("start_url", ""), "observation": f"{left}={a!r}, {right}={b!r}: not both extracted from the site"}],
                       note=f"manual: compare {left} with {right}")
    if _same("num", a, b, tol) or (isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= tol):
        return Verdict("met", [{"url": facts.get("start_url", ""), "observation": f"{left}={a!r} equals {right}={b!r}"}])
    return Verdict("not_met", [{"url": facts.get("start_url", ""), "observation": f"{left}={a!r} but {right}={b!r}"}])


# ---------------------------------------------------------------- contact_consistency

def _contacts_for_role(facts: dict, role: str) -> list[tuple[str, dict]]:
    if role == "footer_nav":
        return [(facts.get("start_url", ""), facts.get("footer", {}).get("contacts", {}))]
    if role == "header_nav":
        return [(facts.get("start_url", ""), facts.get("header", {}).get("contacts", {}))]
    return [(u, p.get("contacts", {})) for u, p in _pages_with_role(facts, role)]


def check_contact_consistency(params: dict, facts: dict, feed_ctx) -> Verdict:
    fields = params.get("fields", ["phone", "email", "address"])
    roles = params.get("pages", ["contact", "about", "footer_nav"])
    key_of = {"phone": "phones", "email": "emails", "address": "addresses"}
    evidence: list[dict] = []
    bad: list[str] = []
    for f in fields:
        values: dict[str, list[str]] = {}
        for role in roles:
            for url, contacts in _contacts_for_role(facts, role):
                for v in contacts.get(key_of[f], []) or []:
                    norm = re.sub(r"\D", "", v) if f == "phone" else (v.lower() if f == "email" else _addr_key(v))
                    values.setdefault(norm, []).append(url)
        if not values:
            evidence.append({"url": facts.get("start_url", ""), "observation": f"no {f} found on {', '.join(roles)}"})
            bad.append(f"{f}: none found")
            continue
        for norm, urls in values.items():
            evidence.append({"url": urls[0], "observation": f"{f} {norm} on {len(set(urls))} page(s): {', '.join(sorted(set(urls)))}"})
        if len(values) > 1:
            bad.append(f"{f}: {len(values)} different values")
    if bad:
        return Verdict("not_met", evidence, note="; ".join(bad))
    return Verdict("met", evidence)


def _addr_key(addr: str) -> str:
    nums = re.findall(r"\b\d{3,6}\b", addr)
    return "-".join(nums[:1] + nums[-1:]) if nums else addr.lower()[:40]


# ---------------------------------------------------------------- https_valid

def check_https_valid(params: dict, facts: dict, feed_ctx) -> Verdict:
    h = facts.get("https", {})
    if h.get("all_https") and not h.get("mixed_content_urls"):
        return Verdict("met", [{"url": facts.get("start_url", ""), "observation": "every crawled page was served over HTTPS with no HTTP assets"}])
    ev = [{"url": u, "observation": "HTTP resource or page"} for u in (h.get("mixed_content_urls") or [])[:10]]
    return Verdict("not_met", ev or [{"url": facts.get("start_url", ""), "observation": "not all pages served over HTTPS"}], note="mixed content or HTTP pages")


# ---------------------------------------------------------------- claims_absent

def check_claims_absent(params: dict, facts: dict, feed_ctx) -> Verdict:
    fam, scope = params["family"], params.get("scope", "all")
    hits: list[dict] = []
    for url, p in facts.get("pages", {}).items():
        if scope == "products" and p.get("role") != "product":
            continue
        for h in p.get("claim_hits", []) or []:
            if h.get("family") == fam:
                hits.append({"url": url, "quote": h.get("context", h.get("match", "")), "match": h.get("match", "")})
    if hits:
        return Verdict("not_met", hits, note="needs_claude_review")
    scanned = sum(1 for p in facts.get("pages", {}).values() if scope == "all" or p.get("role") == "product")
    return Verdict("met", [{"url": facts.get("start_url", ""), "observation": f"no {fam} wording in {scanned} scanned pages ({len(CLAIM_FAMILIES.get(fam, []))} patterns)"}])


# ---------------------------------------------------------------- dispatch

_DISPATCH = {
    "page_exists": check_page_exists,
    "link_in_footer_or_nav": check_link_in_footer_or_nav,
    "text_present": check_text_present,
    "values_match": check_values_match,
    "contact_consistency": check_contact_consistency,
    "https_valid": check_https_valid,
    "claims_absent": check_claims_absent,
}


def run_check(node: dict, facts: dict, feed_ctx) -> Verdict | None:
    fn = _DISPATCH.get(node.get("check_type"))
    if fn is None:
        return None
    return fn(node.get("check_params") or {}, facts, feed_ctx)
