---
name: merchant-center-policy-audit
description: Audit any e-commerce website against Google Merchant Center suspension policies (Misrepresentation, Checkout incomplete, Linked account, Business Profile, product data accuracy) using a local, dated knowledge base of Google's own policy pages and a requirement graph, producing an internal fix list as HTML or CSV. Use this whenever someone mentions Merchant Center, GMC, Google Shopping suspension, misrepresentation, "products disapproved", an appeal or review request, "audit this store against Google policy", or wants to know why a store was suspended, even if they only paste a store URL or a suspension email. Also use it to build or refresh the policy knowledge base.
compatibility: Firecrawl CLI, authenticated (used for crawling); Python 3.10 or newer, standard library only (developed on 3.13).
---

# Merchant Center policy audit

Google never names the requirement that failed. This skill replaces memory with a graph:
every rule from Google's Merchant Center suspension pages is a node with a check method, and
an audit walks a site through every node until each one has a verdict with evidence. The
deliverable is an internal fix list, sorted by severity and effort, that names the page, the
fix and the owner.

All state lives on disk under this skill folder, so every mode resumes:

```
kb/pages/<key>.md        crawled Google pages with provenance (url, fetched_at, sha256)
kb/index.json            page list, frontier, skipped links
kb/extract/              candidates, review files, queue.json
kb/requirements.json     the graph; kb/graph.md is its readable dump
runs/<host>/<date>/      site crawl, facts, conditions, results, pending-claude, report
references/              check-methods.md, extraction-guide.md, policy-map.md
```

Run every command from this folder with `PY=python3` (3.10 or newer).

## Modes

| Mode | Command | Output |
| --- | --- | --- |
| build-kb | `$PY scripts/kb_crawl.py [--depth 4] [--cap 400]` | kb/pages, kb/index.json |
| extract | `$PY scripts/kb_extract.py candidates` then the review loop below | kb/requirements.json |
| audit | `$PY scripts/audit.py <url> [--feed URL\|file] [--products 25] [--blog 20]` | runs/<host>/<date>/results.json |
| render | `$PY scripts/render_html.py runs/<host>/<date>` and `render_csv.py` | report.html, report.csv |
| refresh-kb | `$PY scripts/kb_crawl.py --refresh` then `kb_extract.py candidates` for flagged pages | kb/changes-<date>.md |

Credits: every command that spends Firecrawl credits prints `URLs: N, estimated credits: N`
first. Under 500 it proceeds; above, it exits 2 until `--yes` is passed. Tell the operator the
estimate before passing `--yes`. The plan allows about 11 requests a minute; the scripts pace
themselves, so a 70-page site takes 10 to 15 minutes.

## Procedure A: build or extend the knowledge base

1. `$PY scripts/kb_crawl.py --depth 1` for a first corpus (seeds plus one link hop), later
   `--depth 4 --cap 400`. Crawls resume; raising the depth re-expands stored pages.
2. `$PY scripts/kb_extract.py candidates` writes one candidates file per new page and queues it.
3. Review loop, one page at a time, until `kb_extract.py status` shows `pending: 0`:
   - Read `kb/pages/<key>.md` in full and `kb/extract/<key>.candidates.json`.
   - Write `kb/extract/<key>.review.json` exactly as `references/extraction-guide.md`
     describes: one node per checkable condition, parents for headline rules, `check_type`
     and `check_params` from `references/check-methods.md`, `applies_when` from the
     vocabulary, a fix template in site-builder words, and a reason for every rejected candidate.
   - `$PY scripts/kb_extract.py accept <key> kb/extract/<key>.review.json`. It refuses on
     any uncovered candidate or invalid node and prints why; fix and re-run until exit 0.
4. Update `references/policy-map.md` with the new policies and families.
5. Commit `kb/` so the corpus is versioned.

Do not stop the loop early. The audit refuses to run on a half-reviewed graph.

## Procedure B: audit a website

1. `$PY scripts/audit.py <url> --feed <feed url or file>`. The feed is optional but without
   it every price, availability, title and brand check is `cannot_verify`. For WooCommerce
   stores the CTX Feed or Google for WooCommerce XML is the right input.
   - Exit 3: extraction queue pending. Finish Procedure A, or pass `--allow-partial` and the
     report will carry a red "Graph incomplete" banner.
   - Exit 4: `conditions.json` needs confirming. Show the operator the printed question
     block (each condition, the inferred value, the evidence), ask in one message, write the
     answers under `confirmed_values` (true/false/null), set `confirmed: true`, re-run.
   - Exit 5: Python finished; Claude's nodes are waiting.
2. Open `runs/<host>/<date>/pending-claude.json`: `shared` holds the policy texts, page index,
   policy values, contact index and the feed's attribute list once; `nodes` holds one entry per
   pending node with its `facts_packet`. Decide each node from those and the stored pages under
   `site/pages/`, following the method for its `check_type` in `references/check-methods.md`:
   - `claims_absent` hits: read each quote in context; confirm (unverifiable claim) or clear
     (substantiated). A material word backed by the product attribute and the page's own
     plating/metal statement is cleared; a "healing" or "energy" effect is confirmed.
   - `image_origin`: open the sampled image URLs; supplier catalogue shots (white 800×800 or
     1000×1000 squares, swatch dots, badge overlays, the same image on several products) are
     not the merchant's own photos.
   - `checkout_flow`: use the cart and checkout markdown; when a browser is available, add a
     product and walk to the payment step with screenshots. Steps that need a payment are
     `cannot_verify` with the manual step named.
   - `account_setting` and `manual`: `cannot_verify` unless the facts already decide it;
     write the exact manual step.
   Write `runs/<host>/<date>/claude-verdicts.json`:
   ```json
   [{"node_id": "req-6150127-046", "verdict": "not_met",
     "evidence": [{"url": "https://…/product/x/", "quote": "Encourage emotional healing"}],
     "fix": "Rewrite the description to describe the stone, not an effect", "owner": "client", "effort": "M"}]
   ```
   Every row needs evidence; `not_met` rows need fix, owner (developer | client | google) and
   effort (S | M | L).
   Rules tied to a feed attribute carry `requires_feed_attribute`; `audit.py` already marks them
   `not_applicable` when the feed lacks the attribute (or `cannot_verify` without a feed). What
   remains are programme and country conditions ("Only when automated discounts are enabled",
   AT/DE/CH impressum …): decide those from the confirmed conditions and the feed's
   `attributes_present` list in `shared`, naming the programme or attribute in the evidence.
   Leave anything you did not actually check as `cannot_verify` with the manual step; never
   mark `met` without evidence from the site, the feed or a setting you read.
3. `$PY scripts/audit.py <url> --import runs/<host>/<date>/claude-verdicts.json`. Repeat
   step 2 until the coverage line reads `X/X … pending Claude: 0` and the exit code is 0.
4. `$PY scripts/render_html.py runs/<host>/<date>` and `$PY scripts/render_csv.py …`.
   Open the HTML, read the fix list top to bottom, and report the account-suspending items
   first in the reply.

Persistence rule: the audit is finished only when the coverage line shows every node decided.
A partial report is never presented as complete.

## Procedure C: refresh the knowledge base

`$PY scripts/kb_crawl.py --refresh` re-fetches every page bypassing Firecrawl's cache, compares
the normalised content hash (boilerplate, feedback nonces and `visit_id` link parameters are
ignored), writes `kb/changes-<date>.md`, and flags changed pages `needs_review`. Then `kb_extract.py candidates` regenerates candidates
for those pages only; review them with Procedure A step 3. The report header always prints the
newest fetch date so a stale corpus is visible.

## What the report contains

Header: site, run date, knowledge-base size and newest fetch, feed item count, counts by
verdict and severity, red banner when the graph is incomplete, amber banner for untested
locales. Section 1 fix list (not_met leaves, severity then effort, each with Google's
statement linked to the source anchor, evidence, page to change, fix, owner, effort).
Section 2 cannot-verify with the manual step. Collapsed: not applicable (with the condition
named) and passed. The CSV mirrors the rows.

## References

- `references/check-methods.md`: parameter schema, owner and evidence rule for each check type; page roles; applicability vocabulary.
- `references/extraction-guide.md`: how to turn a page into nodes (format, granularity, severity, fix templates, duplicates).
- `references/policy-map.md`: which pages feed which suspension reasons and requirement families.
