"""Scope rules for the Google help-centre corpus (spec section 7).

Pure functions: decide whether a URL found on a page belongs in the knowledge
base, give it a stable key, and canonicalise it to the English page.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

MAX_DEPTH_DEFAULT = 4

_ANSWER_RE = re.compile(r"^/(merchants|adspolicy|business)/(answer|topic|table)/(\d+)")
_COMMUNITY_PARTS = ("/community", "/thread/", "/gethelp", "/contact", "/threads")


@dataclass(frozen=True)
class ScopeDecision:
    in_scope: bool
    reason: str
    family: str  # merchants | adspolicy | business | other


def _parts(url: str):
    p = urlsplit(url.strip())
    return p, (p.hostname or "").lower(), p.path or "/"


def canonical_google_url(url: str) -> str:
    """Force hl=en, drop every other query parameter and the fragment."""
    p, host, path = _parts(url)
    return urlunsplit(("https", host, path, "hl=en", ""))


def page_key(url: str) -> str:
    _, _, path = _parts(url)
    m = _ANSWER_RE.match(path)
    if not m:
        slug = re.sub(r"[^a-z0-9]+", "-", path.lower()).strip("-") or "root"
        return f"other-{slug}"
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def family_of(url: str) -> str:
    _, host, path = _parts(url)
    if host != "support.google.com":
        return "other"
    m = _ANSWER_RE.match(path)
    if m:
        return m.group(1)
    seg = path.split("/")[1] if "/" in path else ""
    return seg if seg in ("merchants", "adspolicy", "business") else "other"


def classify(url: str, from_family: str | None, depth: int, max_depth: int = MAX_DEPTH_DEFAULT) -> ScopeDecision:
    p, host, path = _parts(url)
    fam = family_of(url)

    if depth == 0:
        return ScopeDecision(True, "seed", fam if fam != "other" else "merchants")

    if "youtube.com" in host or "youtu.be" in host:
        return ScopeDecision(False, "excluded-youtube", "other")
    if host.startswith("developers.google.com"):
        return ScopeDecision(False, "excluded-developers", "other")
    if host == "policies.google.com" or path.startswith("/merchants/terms") or "/terms" in path and host != "support.google.com":
        return ScopeDecision(False, "excluded-legal", "other")
    if host != "support.google.com":
        return ScopeDecision(False, "excluded-non-google", "other")
    if any(part in path for part in _COMMUNITY_PARTS):
        return ScopeDecision(False, "excluded-community", fam)
    if depth > max_depth:
        return ScopeDecision(False, "excluded-depth", fam)

    m = _ANSWER_RE.match(path)
    if not m:
        return ScopeDecision(False, "excluded-non-google", "other")
    section, kind = m.group(1), m.group(2)

    if section == "merchants":
        return ScopeDecision(True, f"merchants-{kind}", "merchants")
    if section in ("adspolicy", "business"):
        if from_family == "merchants":
            return ScopeDecision(True, f"one-hop-{section}", section)
        return ScopeDecision(False, "excluded-second-hop", section)
    return ScopeDecision(False, "excluded-non-google", "other")
