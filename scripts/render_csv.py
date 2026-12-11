#!/usr/bin/env python3
"""results.json -> report.csv (one row per leaf requirement, fixes first)."""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

from render_common import load, rows

CSV_COLUMNS = ["node_id", "severity", "verdict", "paraphrase", "statement", "check_type", "evidence_urls", "evidence_quotes", "fix", "owner",
               "effort", "source_url", "decided_by"]


def render_csv(run_dir: Path, kb_dir: Path | None = None, out: Path | None = None) -> Path:
    results, graph = load(run_dir, kb_dir)
    out = Path(out) if out else Path(run_dir) / "report.csv"
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(CSV_COLUMNS)
        for row in rows(results, graph):
            n, r = row["node"], row["result"]
            ev = r.get("evidence", []) or []
            w.writerow([n["id"], n["severity"], r["verdict"], n.get("paraphrase", ""), n.get("statement", ""), n.get("check_type", ""),
                        " | ".join(e.get("url", "") for e in ev), " | ".join((e.get("quote") or e.get("observation") or "") for e in ev),
                        r.get("fix", ""), r.get("owner", ""), r.get("effort", ""), row["source_url"], r.get("decided_by", "")])
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run_dir")
    ap.add_argument("--kb-dir")
    ap.add_argument("-o", "--out")
    a = ap.parse_args(argv)
    print(render_csv(Path(a.run_dir), Path(a.kb_dir) if a.kb_dir else None, Path(a.out) if a.out else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
