"""Shared helpers for the merchant-center-policy-audit skill.

Standard library only. Everything that touches disk goes through here so
every mode (crawl, extract, audit, render) resumes from the same files.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SKILL_ROOT = Path(__file__).resolve().parents[1]
KB_DIR = SKILL_ROOT / "kb"
RUNS_DIR = SKILL_ROOT / "runs"
FIRECRAWL_BIN = os.environ.get("FIRECRAWL_BIN", "firecrawl")

TRACKING_PREFIXES = ("utm_",)
TRACKING_KEYS = {"fbclid", "gclid", "msclkid", "mc_cid", "mc_eid", "ref", "igshid"}


class FirecrawlError(RuntimeError):
    pass


# ---------------------------------------------------------------- time/hash

def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- json io

def read_json(path: Path | str, default: Any = None) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    with p.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json_atomic(path: Path | str, obj: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=False)
            fh.write("\n")
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


# ---------------------------------------------------------------- page md

def _fm_scalar(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if v is None:
        return "null"
    return json.dumps(str(v), ensure_ascii=False)


def write_page_md(path: Path | str, front: dict, body: str) -> None:
    lines = ["---"]
    for k, v in front.items():
        if isinstance(v, (list, tuple)):
            lines.append(f"{k}:")
            for item in v:
                lines.append(f"  - {_fm_scalar(item)}")
        else:
            lines.append(f"{k}: {_fm_scalar(v)}")
    lines.append("---")
    text = "\n".join(lines) + "\n\n" + body.rstrip("\n") + "\n"
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".md", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _fm_parse_scalar(s: str) -> Any:
    s = s.strip()
    if s == "true":
        return True
    if s == "false":
        return False
    if s == "null":
        return None
    if s.startswith('"'):
        return json.loads(s)
    try:
        if "." in s:
            return float(s)
        return int(s)
    except ValueError:
        return s


def read_page_md(path: Path | str) -> tuple[dict, str]:
    text = Path(path).read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text
    head = text[4:end].split("\n")
    body = text[end + 5:]
    if body.startswith("\n"):
        body = body[1:]
    front: dict = {}
    key = None
    for line in head:
        if line.startswith("  - ") and key is not None:
            front[key].append(_fm_parse_scalar(line[4:]))
        elif ":" in line:
            key, _, rest = line.partition(":")
            key = key.strip()
            if rest.strip() == "":
                front[key] = []
            else:
                front[key] = _fm_parse_scalar(rest)
    return front, body.rstrip("\n")


# ---------------------------------------------------------------- urls

def normalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = parts.hostname.lower() if parts.hostname else ""
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith(TRACKING_PREFIXES) and k.lower() not in TRACKING_KEYS
    ]
    path = parts.path or "/"
    return urlunsplit((scheme, host, path, urlencode(query, doseq=True), ""))


def same_page(a: str, b: str) -> bool:
    def key(u: str) -> str:
        n = normalize_url(u)
        p = urlsplit(n)
        path = p.path.rstrip("/") or "/"
        return urlunsplit(("https", p.netloc, path, p.query, ""))

    return key(a) == key(b)


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


# ---------------------------------------------------------------- firecrawl

_LAST_CALL = 0.0
MIN_INTERVAL = float(os.environ.get("FIRECRAWL_MIN_INTERVAL", "5.2"))  # plan allows ~12 requests/minute


def _throttle() -> None:
    global _LAST_CALL
    wait = MIN_INTERVAL - (time.monotonic() - _LAST_CALL)
    if wait > 0:
        time.sleep(wait)
    _LAST_CALL = time.monotonic()


def run_firecrawl(args: list[str], cwd: Path | str | None = None, timeout: int = 900, retries: int = 5, backoff: float = 6.0) -> Any:
    """Run the Firecrawl CLI with --json -o <tmp> and return the parsed JSON.

    The CLI exits 0 even when a scrape fails (rate limit, timeout) and then writes no file,
    so an empty output is treated as a retryable failure. Calls are paced to the plan's
    per-minute limit.
    """
    cwd = Path(cwd) if cwd else SKILL_ROOT
    cwd.mkdir(parents=True, exist_ok=True)
    tmpdir = cwd / ".firecrawl"
    tmpdir.mkdir(parents=True, exist_ok=True)
    last_err = ""
    for attempt in range(1, retries + 1):
        fd, tmp = tempfile.mkstemp(prefix="fc-", suffix=".json", dir=str(tmpdir))
        os.close(fd)
        cmd = [FIRECRAWL_BIN, *args, "--json", "-o", tmp]
        try:
            _throttle()
            proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
            combined = (proc.stdout or "") + (proc.stderr or "")
            raw = Path(tmp).read_text(encoding="utf-8").strip() if os.path.exists(tmp) else ""
            if proc.returncode == 0 and raw:
                return json.loads(raw)
            last_err = combined.strip()[:600] or f"exit {proc.returncode}, no output"
            retryable = proc.returncode == 0 or "rate limit" in combined.lower() or "timeout" in combined.lower() or "429" in combined
            if not retryable:
                raise FirecrawlError(f"{' '.join(cmd[:3])} failed ({proc.returncode}): {last_err}")
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        if attempt < retries:
            delay = backoff * attempt
            m = re.search(r"retry after (\d+)s", last_err, re.I)
            if m:
                delay = max(delay, float(m.group(1)) + 1)
            print(f"[firecrawl] attempt {attempt}/{retries} failed ({last_err[:120]}); retrying in {delay:.0f}s", file=sys.stderr)
            time.sleep(delay)
    raise FirecrawlError(f"{' '.join(args[:2])} failed after {retries} attempts: {last_err}")


def credit_gate(n_urls: int, threshold: int = 500, yes: bool = False, label: str = "") -> None:
    est = int(n_urls)
    print(f"[credits] {label + ': ' if label else ''}URLs: {n_urls}, estimated credits: {est}", file=sys.stderr)
    if est > threshold and not yes:
        print(
            f"[credits] estimate {est} exceeds threshold {threshold}; re-run with --yes to proceed",
            file=sys.stderr,
        )
        raise SystemExit(2)


def chunked(items: Iterable, size: int) -> Iterable[list]:
    buf: list = []
    for it in items:
        buf.append(it)
        if len(buf) >= size:
            yield buf
            buf = []
    if buf:
        yield buf


# ---------------------------------------------------------------- claim families (regex, case-insensitive)

CLAIM_FAMILIES: dict[str, list[str]] = {
    "health": [
        r"\bheal(s|ing|er|ed)?\b", r"\bcures?\b|\bcure-?all\b", r"\btherap(y|ies|eutic)\b", r"\banxiety\b", r"\bdepression\b",
        r"\bstress relief\b|\brelieves? stress\b", r"\bpain relief\b|\brelieves? pain\b", r"\bdetox\w*\b", r"\bimmun(e|ity)\b",
        r"\bchakra\b", r"\breiki\b", r"\binflammation\b", r"\bblood (pressure|circulation|sugar)\b", r"\bweight loss\b",
        r"\binsomnia\b|\bsleep (better|aid)\b", r"\bmigraine|headache\b", r"\barthritis\b", r"\bfertility\b",
        r"\bemotional (healing|balance|comfort)\b", r"\bwell-?being\b", r"\bcalming (energy|effect|properties)\b",
    ],
    "energy": [
        r"\b(positive|negative|healing|spiritual|calming|protective) energ(y|ies)\b", r"\benergy (balanc\w+|flow|field|work)\b",
        r"\bvibration(s|al)?\b", r"\baura\b", r"\bprotect(s|ion)? (from|against) (negative|evil|bad)\b", r"\bmanifest(s|ing|ation)?\b",
        r"\bmetaphysical\b", r"\bcrystal (healing|energy|power)\b", r"\bgrounding\b", r"\bbalances? (your|the) (mind|body|spirit|emotions)\b",
        r"\battracts? (love|wealth|abundance|luck|prosperity)\b", r"\bgood luck charm\b|\bbrings? (good )?luck\b",
    ],
    "guarantee": [
        r"\bguaranteed (results?|to work|satisfaction)\b", r"\b100%\s*guaranteed?\b", r"\blifetime (guarantee|warranty)\b",
        r"\brisk-?free\b", r"\bmoney-?back guarantee\b", r"\bresults? (are )?guaranteed\b",
    ],
    "superlative": [
        r"\bbest in the world\b", r"\b#\s?1\b|\bnumber one\b|\bno\.\s?1\b", r"\bcheapest\b", r"\blowest price(s)? (guaranteed|anywhere|online)\b",
        r"\bworld'?s (best|finest|leading)\b", r"\bthe (only|best) (store|shop|place)\b",
    ],
    "material": [
        r"\bsolid (gold|silver|platinum)\b", r"\b(9|10|14|18|22|24)\s?k(t)?\b", r"\bgold[- ]filled\b", r"\bsterling silver\b|\b925\b",
        r"\b(genuine|real|natural|authentic) (diamond|emerald|ruby|sapphire|pearl|gold|silver|gemstone|larimar|amber|turquoise)s?\b",
        r"\bhypoallergenic\b", r"\bwater-?proof\b|\bwater resistant\b", r"\btarnish[- ](free|resistant|proof)\b",
        r"\bnickel[- ]free\b|\blead[- ]free\b", r"\bplatinum\b", r"\bvermeil\b", r"\bstainless steel\b", r"\btitanium\b",
    ],
    "certification": [
        r"\bcertified\b", r"\bFDA\b", r"\bGIA\b", r"\bclinically (proven|tested)\b", r"\b(doctor|dermatologist|expert)[- ]recommended\b",
        r"\bas seen on\b", r"\bofficial (partner|supplier|retailer)\b", r"\bendorsed by\b", r"\bapproved by\b", r"\baward[- ]winning\b",
        r"\bgovernment\b", r"\bpatented\b",
    ],
    "impersonation": [
        r"\breplica\b", r"\bdupes?\b", r"\bknock-?offs?\b", r"\bdesigner[- ](style|inspired|dupe)\b", r"\blook-?alike\b",
        r"\b(tiffany|cartier|pandora|van cleef|bvlgari|bulgari|gucci|chanel|dior|hermes|hermès|swarovski|david yurman|kendra scott|mejuri)\b[- ]?(inspired|style|dupe|look)?",
        r"\binspired by (tiffany|cartier|pandora|van cleef|bvlgari|gucci|chanel|dior|hermes|swarovski|david yurman|kendra scott|mejuri|a (famous|luxury|designer) brand)\b",
    ],
}
