"""Shared row model for the HTML and CSV renderers."""
from __future__ import annotations

from pathlib import Path

from common import KB_DIR, read_json

SEV_ORDER = {"account-suspending": 0, "item-disapproving": 1, "warning": 2}
EFFORT_ORDER = {"S": 0, "M": 1, "L": 2}
SEV_LABEL = {"account-suspending": "Account-suspending", "item-disapproving": "Item-disapproving", "warning": "Warning"}


def load(run_dir: Path, kb_dir: Path | None = None) -> tuple[dict, dict]:
    run_dir = Path(run_dir)
    results = read_json(run_dir / "results.json", None)
    if results is None:
        raise SystemExit(f"no results.json in {run_dir}")
    kb_dir = Path(kb_dir) if kb_dir else KB_DIR
    graph = read_json(kb_dir / "requirements.json", None) or {"requirements": [], "kb_version": {}}
    return results, graph


def source_url(node: dict, graph_pages: dict | None = None) -> str:
    key = node.get("source_page", "")
    parts = key.split("-")
    url = ""
    if len(parts) >= 3 and parts[2].isdigit():
        url = f"https://support.google.com/{parts[0]}/{parts[1]}/{parts[2]}?hl=en"
    anchor = node.get("source_anchor") or ""
    return url + anchor


def rows(results: dict, graph: dict) -> list[dict]:
    """One row per leaf node (parents are summarised through their children)."""
    parents = {n["parent"] for n in graph["requirements"] if n.get("parent")}
    out = []
    for node in graph["requirements"]:
        if node["id"] in parents:
            continue
        r = results["results"].get(node["id"])
        if r is None:
            r = {"verdict": "pending", "evidence": [], "decided_by": "", "severity": node["severity"], "check_type": node["check_type"]}
        out.append({"node": node, "result": r, "id": node["id"], "severity": node["severity"], "verdict": r["verdict"],
                    "effort": r.get("effort", ""), "source_url": source_url(node)})
    out.sort(key=lambda x: (SEV_ORDER.get(x["severity"], 9), EFFORT_ORDER.get(x["effort"], 9), x["id"]))
    return out


def counts(results: dict) -> dict:
    c: dict[str, dict[str, int]] = {}
    for r in results["results"].values():
        c.setdefault(r.get("severity", "warning"), {}).setdefault(r["verdict"], 0)
        c[r.get("severity", "warning")][r["verdict"]] += 1
    return c
