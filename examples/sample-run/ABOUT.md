# Sample run

"Juniper Lane" (`juniperlane.example`) does not exist. This folder is a hand-written run for a
made-up store, kept small so the report is easy to read: a 14-node graph in
`kb/requirements.json` and the verdicts in `results.json`. `report.html`, `report.csv` and
`report.png` were produced from them by the real renderers:

```bash
python3 scripts/render_html.py examples/sample-run --kb-dir examples/sample-run/kb
python3 scripts/render_csv.py  examples/sample-run --kb-dir examples/sample-run/kb
```

A real run walks the full graph (1,955 nodes in my build) and quotes Google's policy sentence
on every card; here that sentence is a placeholder.
