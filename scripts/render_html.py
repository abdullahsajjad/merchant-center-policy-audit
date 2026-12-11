#!/usr/bin/env python3
"""results.json -> report.html: internal fix list, single file, light/dark, printable."""
from __future__ import annotations

import argparse
import html
from pathlib import Path

from render_common import SEV_LABEL, SEV_ORDER, counts, load, rows

CSS = """
:root{--bg:#faf9f6;--fg:#1d1c1a;--muted:#6b6660;--line:#e3dfd7;--card:#ffffff;--crit:#b3261e;--item:#b26a00;--warn:#5b5f97;--ok:#2e7d32;--na:#8a8580;--accent:#2a4d69;--code:#f1efe9}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#17191c;--fg:#e8e6e1;--muted:#a19b93;--line:#2c3036;--card:#1f2226;--crit:#ff6b60;--item:#ffb14d;--warn:#aeb2ff;--ok:#7fd08a;--na:#8f8a84;--accent:#8fb3d9;--code:#24282d;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#17191c;--fg:#e8e6e1;--muted:#a19b93;--line:#2c3036;--card:#1f2226;--crit:#ff6b60;--item:#ffb14d;--warn:#aeb2ff;--ok:#7fd08a;--na:#8f8a84;--accent:#8fb3d9;--code:#24282d;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;padding-block:24px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
main{max-width:980px;margin:0 auto}h1{font-size:26px;margin:0 0 4px;text-wrap:balance}h2{font-size:19px;margin:36px 0 12px;border-bottom:1px solid var(--line);padding-bottom:6px}
.meta{color:var(--muted);font-size:13.5px;display:flex;flex-wrap:wrap;gap:6px 18px;margin-bottom:16px}.banner{background:var(--crit);color:#fff;padding:10px 14px;border-radius:8px;font-weight:600;margin:12px 0}
table.counts{border-collapse:collapse;font-size:13.5px;margin:8px 0 4px}table.counts th,table.counts td{border:1px solid var(--line);padding:5px 10px;text-align:right}table.counts th:first-child,table.counts td:first-child{text-align:left}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:10px 0;break-inside:avoid}.card header{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:baseline;margin-bottom:6px}
.sev{font-size:11.5px;letter-spacing:.04em;text-transform:uppercase;font-weight:700;padding:2px 8px;border-radius:999px;color:#fff;background:var(--na)}.sev.account-suspending{background:var(--crit)}.sev.item-disapproving{background:var(--item)}.sev.warning{background:var(--warn)}
.id{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;color:var(--muted)}.para{font-weight:600;font-size:16px;min-width:0}.google{color:var(--muted);font-size:13.5px;margin:4px 0 8px}.google a{color:var(--accent)}
dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 14px;margin:8px 0 0;font-size:14px}dt{color:var(--muted)}dd{margin:0;min-width:0;overflow-wrap:anywhere}ul.ev{margin:0;padding-left:18px}ul.ev li{margin:2px 0}
code,.q{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;background:var(--code);padding:1px 5px;border-radius:4px}.q{display:inline-block;max-width:100%;white-space:normal}
details{margin:10px 0}summary{cursor:pointer;font-weight:600}.small{font-size:13px;color:var(--muted)}.owner{font-size:12.5px;color:var(--muted)}
@media print{body{padding:0;background:#fff;color:#000}.card{border-color:#999}details{display:block}details>*{display:block}}
@media (max-width:520px){dl{grid-template-columns:1fr}dt{margin-top:6px}}
"""


def _e(s) -> str:
    return html.escape(str(s if s is not None else ""))


def _evidence(ev: list[dict]) -> str:
    items = []
    for e in ev or []:
        url = e.get("url") or ""
        txt = e.get("quote") or e.get("observation") or ""
        link = f'<a href="{_e(url)}" target="_blank" rel="noopener">{_e(url.replace("https://", "")[:70])}</a> ' if url else ""
        body = f'<span class="q">{_e(txt[:400])}</span>' if e.get("quote") else _e(txt[:400])
        items.append(f"<li>{link}{body}</li>")
    return f'<ul class="ev">{"".join(items)}</ul>' if items else '<span class="small">no evidence recorded</span>'


def _card(row: dict, show_fix: bool = True) -> str:
    n, r = row["node"], row["result"]
    parts = [f'<article class="card"><header><span class="sev {n["severity"]}">{_e(SEV_LABEL.get(n["severity"], n["severity"]))}</span>'
             f'<span class="id">{_e(n["id"])} · {_e(n["check_type"])} · {_e(r.get("decided_by", ""))}</span></header>'
             f'<div class="para">{_e(n.get("paraphrase", ""))}</div>'
             f'<div class="google">Google: “{_e(n.get("statement", ""))}” <a href="{_e(row["source_url"])}" target="_blank" rel="noopener">source</a></div><dl>']
    parts.append(f"<dt>Evidence</dt><dd>{_evidence(r.get('evidence', []))}</dd>")
    if r.get("note") and r["verdict"] in ("not_met", "cannot_verify"):
        parts.append(f"<dt>Note</dt><dd>{_e(r['note'])}</dd>")
    if show_fix and r["verdict"] == "not_met":
        page = next((e.get("url") for e in r.get("evidence", []) if e.get("url")), "")
        if page:
            parts.append(f'<dt>Page to change</dt><dd><a href="{_e(page)}" target="_blank" rel="noopener">{_e(page)}</a></dd>')
        parts.append(f"<dt>Fix</dt><dd>{_e(r.get('fix', ''))}</dd>")
        parts.append(f'<dt>Owner / effort</dt><dd><span class="owner">{_e(r.get("owner", ""))} · {_e(r.get("effort", ""))}</span></dd>')
    if r["verdict"] == "cannot_verify":
        parts.append(f"<dt>Manual step</dt><dd>{_e(r.get('note') or (n.get('check_params') or {}).get('instruction') or n.get('evidence_needed', ''))}</dd>")
    parts.append("</dl></article>")
    return "".join(parts)


def render_html(run_dir: Path, kb_dir: Path | None = None, out: Path | None = None) -> Path:
    results, graph = load(run_dir, kb_dir)
    out = Path(out) if out else Path(run_dir) / "report.html"
    all_rows = rows(results, graph)
    by_v = {v: [r for r in all_rows if r["verdict"] == v] for v in ("not_met", "cannot_verify", "not_applicable", "met", "pending")}
    kb = results.get("kb_version", {}) or {}
    site = results.get("site", "")
    host = site.replace("https://", "").replace("http://", "").strip("/")
    cnt = counts(results)
    verdicts = ["met", "not_met", "cannot_verify", "not_applicable"]
    sevs = sorted(cnt, key=lambda s: SEV_ORDER.get(s, 9))
    table = ['<table class="counts"><tr><th>Severity</th>' + "".join(f"<th>{v.replace('_', ' ')}</th>" for v in verdicts) + "</tr>"]
    for s in sevs:
        table.append(f"<tr><td>{_e(SEV_LABEL.get(s, s))}</td>" + "".join(f"<td>{cnt[s].get(v, 0)}</td>" for v in verdicts) + "</tr>")
    table.append("</table>")
    conditions = results.get("conditions", {}) or {}
    feed = results.get("feed")
    parts = ['<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">',
             f"<title>{_e(host)} Merchant Center audit</title><style>{CSS}</style></head><body><main>",
             f"<h1>Merchant Center policy audit: {_e(host)}</h1>",
             f'<div class="meta"><span>Run {_e(results.get("started_at", "")[:10])}</span><span>Knowledge base: {kb.get("pages", 0)} pages, newest fetch {_e((kb.get("newest_fetch") or "")[:10])}</span>'
             f'<span>Feed: {_e(feed["items"]) + " items" if feed else "not supplied"}</span><span>Internal fix list, not for the client</span></div>']
    if results.get("graph_incomplete_pages"):
        parts.append(f'<div class="banner">Graph incomplete: {results["graph_incomplete_pages"]} pages unreviewed. Verdicts below do not cover the whole policy corpus.</div>')
    if conditions.get("multiple_locales"):
        parts.append('<div class="banner" style="background:var(--item)">Untested locales: the site serves more than one language or region; only the given URL was audited.</div>')
    parts.append("".join(table))
    parts.append(f'<p class="small">Conditions used: {_e(", ".join(f"{k}={v}" for k, v in conditions.items()))}</p>')
    parts.append(f"<h2>1. Fix list ({len(by_v['not_met'])})</h2><p class=\"small\">Sorted by severity, then effort. Each card names the page, the fix, the owner.</p>")
    parts += [_card(r) for r in by_v["not_met"]] or ["<p>Nothing failed.</p>"]
    parts.append(f"<h2>2. Cannot verify from the site ({len(by_v['cannot_verify'])})</h2>")
    parts += [_card(r, show_fix=False) for r in by_v["cannot_verify"]] or ["<p>None.</p>"]
    if by_v["pending"]:
        parts.append(f'<h2>Pending ({len(by_v["pending"])})</h2><p class="small">Nodes with no verdict yet: {_e(", ".join(r["id"] for r in by_v["pending"]))}</p>')
    parts.append(f'<details><summary>3. Not applicable ({len(by_v["not_applicable"])})</summary>')
    parts += [f'<p class="small"><code>{_e(r["id"])}</code> {_e(r["node"].get("paraphrase", ""))} — {_e((r["result"].get("evidence") or [{}])[0].get("observation", ""))}</p>' for r in by_v["not_applicable"]]
    parts.append("</details>")
    parts.append(f'<details><summary>4. Passed ({len(by_v["met"])})</summary>')
    parts += [_card(r, show_fix=False) for r in by_v["met"]]
    parts.append("</details></main></body></html>")
    out.write_text("".join(parts), encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run_dir")
    ap.add_argument("--kb-dir")
    ap.add_argument("-o", "--out")
    a = ap.parse_args(argv)
    print(render_html(Path(a.run_dir), Path(a.kb_dir) if a.kb_dir else None, Path(a.out) if a.out else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
