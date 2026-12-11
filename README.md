# merchant-center-policy-audit

A [Claude Code](https://claude.com/claude-code) skill that audits an online store against
Google Merchant Center's suspension policies and produces a fix list: which requirement fails,
on which page, with the evidence, the fix, who owns it and how much work it is.

Google suspends stores for "Misrepresentation" and similar policies without saying which
requirement failed. Auditing from memory misses things. This skill replaces memory with a
graph: every rule on Google's Merchant Center policy pages becomes a node with a check
method, and an audit walks a site through every node until each one has a verdict with
evidence.

![Sample report for a fictional store](examples/sample-run/report.png)

*The store in every example here, "Juniper Lane" at `juniperlane.example`, is made up. No
client or real store data is in this repository.*

## How it works

```
Google's policy pages ──crawl──▶ kb/pages ──extract──▶ kb/requirements.json   (the graph)
                                                              │
store URL + product feed ──crawl──▶ site facts ──────────────▶ audit walk
                                                              │
                              Python decides what is mechanical
                              Claude decides what needs reading
                                                              ▼
                                               report.html · report.csv
```

- **Python decides everything that is comparison or lookup:** does the page exist, is the
  text present, does the feed price match the page price, is every page on HTTPS.
- **Claude decides only what needs judgment:** is this a health claim, are these the store's
  own photos, can a customer reach the payment step.
- **Nothing is skipped quietly.** Every sentence that looks like a rule must end up in a
  node or in a rejected list with a reason, and the audit is finished only when every node
  has a verdict. A partial report carries a red banner.
- **Everything is on disk as JSON,** so a crawl, an extraction or an audit can stop and resume.

## Install

```bash
git clone https://github.com/abdullahsajjad/merchant-center-policy-audit.git ~/.claude/skills/merchant-center-policy-audit
```

Requirements:

- **Python 3.10 or newer**, standard library only.
- **[Firecrawl CLI](https://www.firecrawl.dev/)**, signed in. It does the crawling and costs
  credits. Every command that spends credits prints `URLs: N, estimated credits: N` first and
  stops above 500 until you pass `--yes`.
- **Claude Code**, for the judgment steps.

## Use

Run commands from the skill folder. In Claude Code you can just ask ("audit
https://juniperlane.example against Merchant Center policy, the feed is at …") and the skill
runs these steps and stops where it needs you.

### 1. Build the knowledge base (once)

The graph is built from Google's help pages, and those pages are Google's, so the knowledge
base is not shipped here. You build your own copy:

```bash
python3 scripts/kb_crawl.py --depth 1            # first corpus: seed pages plus one link hop
python3 scripts/kb_extract.py candidates         # candidate rule sentences, one file per page
python3 scripts/kb_extract.py status             # how many pages are waiting for review
```

Then Claude reviews one page at a time: it reads the page and its candidates, writes the
nodes, and runs `kb_extract.py accept`, which refuses any page where a candidate sentence
is neither in a node nor rejected with a reason. Repeat until `status` shows `pending: 0`.
Later, `--depth 4 --cap 400` widens the corpus. My own build reached 400 pages and 1,955
requirement nodes across 39 policies; expect this step to take hours, not minutes.

### 2. Audit a store

```bash
python3 scripts/audit.py https://juniperlane.example --feed https://juniperlane.example/feed/google.xml
```

The feed is optional, but without it every price, availability, title and brand check comes
back "cannot verify". The command stops with an exit code that says what it needs:

| Exit | Meaning | What happens next |
|---|---|---|
| 3 | The knowledge base still has pages waiting for review | Finish step 1, or pass `--allow-partial` and accept the red banner |
| 4 | Store conditions need confirming (ships internationally? local pickup?) | Answer the printed questions in `conditions.json`, re-run |
| 5 | Python is done; Claude's nodes are waiting | Claude decides them from `pending-claude.json` and imports its verdicts |
| 0 | Every node has a verdict | Render the report |

### 3. Render the report

```bash
python3 scripts/render_html.py runs/juniperlane.example/2026-11-02
python3 scripts/render_csv.py  runs/juniperlane.example/2026-11-02
```

### Try the renderer now

No crawl, no credits. This renders the sample run in this repository:

```bash
python3 scripts/render_html.py examples/sample-run --kb-dir examples/sample-run/kb
open examples/sample-run/report.html
```

## How to read the report

The report is an **internal fix list**, written for the person doing the work, not for the
store owner. Open [`examples/sample-run/report.html`](examples/sample-run/report.html) to follow along.

**Header.** The site, the run date, how big and how fresh the knowledge base is, and how many
feed items were read. A red banner means the graph was incomplete; an amber one means the
site has locales that were not tested.

**Counts table.** Rows are severity, columns are verdicts.

| Severity | Meaning |
|---|---|
| Account-suspending | A policy violation that can suspend the whole account. Fix these first |
| Item-disapproving | A product-data problem that gets individual products disapproved |
| Warning | A recommendation; it will not suspend anything on its own |

| Verdict | Meaning |
|---|---|
| met | Checked, with evidence that it passes |
| not met | Checked, with evidence that it fails. These make up the fix list |
| cannot verify | Cannot be seen from the site (an account setting, a payment step). The manual step is named |
| not applicable | The rule does not apply to this store; the condition is named |

**1. Fix list.** One card per failing requirement, sorted by severity and then by effort, so
the top of the list is the most damaging and cheapest to fix. Each card reads top to bottom:

```
ACCOUNT-SUSPENDING   req-sample-004 · claims_absent · claude
Product descriptions make no health or healing claims that cannot be backed up.
Google: "…the sentence from Google's policy page…"  source
Evidence        juniperlane.example/product/moonstone-calm-bracelet/  Relieves anxiety and promotes deep, restful sleep.
Note            2 of 25 sampled products; the same wording may appear on others in the Crystals category.
Page to change  https://juniperlane.example/product/moonstone-calm-bracelet/
Fix             Rewrite both descriptions to describe the stone, the metal and the size.
Owner / effort  client · M
```

- The grey line under the badge is the node id, the **check type** and **who decided**:
  `python` (mechanical), `claude` (judgment) or `derived` (a parent rule summarised from its
  children).
- The bold sentence is the requirement in plain words. Under it is Google's own sentence with
  a link to the source. (In the sample that sentence is replaced with a placeholder.)
- **Evidence** in monospace is a quote copied from the page. Evidence in normal text is an
  observation, a sentence about what was seen.
- **Owner** is `developer`, `client` or `google`. **Effort** is `S`, `M` or `L`.

**2. Cannot verify from the site.** The same cards, with a **Manual step** in place of a fix,
for example "open Merchant Center > Business info and compare the address".

**3. Not applicable** and **4. Passed** are collapsed. Open "Passed" when you need to show
why something was cleared: every pass carries its evidence too.

**The CSV** ([sample](examples/sample-run/report.csv)) has one row per requirement with the
same fields: `node_id, severity, verdict, paraphrase, statement, check_type, evidence_urls,
evidence_quotes, fix, owner, effort, source_url, decided_by`. Use it to sort, filter, or
paste rows into a ticket system.

## What a run leaves on disk

```
kb/pages/<key>.md            crawled policy pages with provenance (url, fetched_at, sha256)
kb/requirements.json         the graph
runs/<host>/<date>/
  facts.json                 what the crawl found on the store
  conditions.json            the store conditions you confirmed
  pending-claude.json        the nodes waiting for a judgment call, with their facts
  claude-verdicts.json       those verdicts, each with evidence
  results.json               every node's verdict
  report.html, report.csv    the deliverable
```

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

83 tests run here (81 pass; 2 are skipped because they read a crawled Google page, which is
not redistributed). Two further test files that read a real store's pages are not included.

## How it was built

This skill was built spec-first with AI coding agents, and the trail is in [`docs/`](docs/):

| Step | File |
|---|---|
| Design: intent, goals, non-goals, anti-goals | [`docs/spec.md`](docs/spec.md) |
| Plan: 14 tasks, with edge cases pinned to tests | [`docs/plan.md`](docs/plan.md) |
| Execution and review: 36 commits, 35 with an agent co-author | [`docs/commit-history.md`](docs/commit-history.md) |

In those files the store that was first audited is renamed "Juniper Lane", local paths are
shortened and emails are removed. Nothing else is changed.

## Limits

- It reads the public site and the feed. It cannot see inside a Merchant Center account, so
  account settings come back as "cannot verify" with the step to do by hand.
- Checkout steps that need a real payment are "cannot verify".
- Google changes its policies. `kb_crawl.py --refresh` re-fetches every page and flags the
  ones that changed; the report header always shows the newest fetch date.
- It is a working checklist, not legal advice, and a clean report does not guarantee
  reinstatement.

## License

MIT, see [`LICENSE`](LICENSE). Not affiliated with or endorsed by Google.

Built by [Abdullah Sajjad](https://www.abdullahsajjad.dev) at [Scope Nine](https://scopenine.com).
