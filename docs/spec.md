# Merchant Center Policy Audit skill — design

Date: 31 Oct 2026. Author: Claude with Abdullah Sajjad. Status: draft for builder check.

## 1. Intent and why

Google Merchant Center suspends small stores for Misrepresentation and related policies, and the suspension notices never say which requirement failed. Abdullah audits client stores before appeals (first case: juniperlane.example, account at the appeal limit). Today that audit is done from memory and scattered reading of Google help pages, so requirements get missed. This skill removes the memory problem: it keeps a complete, local, dated copy of every Google page that governs Merchant Center suspensions, turns the requirements in those pages into a graph, and walks a client website through every node until each one has a verdict with evidence. The deliverable is an internal fix list.

## 2. Goals

- A local knowledge base of Google policy and help pages relevant to Merchant Center suspensions, crawled with Firecrawl, saved as Markdown with provenance, refreshable.
- A requirement graph derived from those pages: every concrete, checkable requirement as a node, linked to its source page, its policy, the suspension or disapproval it causes, and the way to check it on a site.
- A skill (SKILL.md package under Local Sites/claude-skills/) that takes a website URL, crawls the site with Firecrawl, and produces a verdict for every requirement node: met / not met / cannot verify, each with evidence (URL + quote or observation).
- Output: structured results first (JSON), rendered to an internal HTML report and/or CSV. Format choice deferred; both renderers are thin.
- Persistence: the audit does not stop until every node has a verdict; partial runs resume.

## 3. Non-goals

- No automatic fixes on the client site.
- No submission of appeals or contact with Google.
- No crawling of Google Ads policy or Business Profile policy sites beyond pages linked directly from a Merchant Center page.
- No client-facing report in v1 (a later renderer with internal notes removed).
- No Merchant Center account access in v1 (the audit is of the website; account-side checks are listed as "cannot verify from site" with instructions for a manual check).

## 4. Anti-goals (what makes it a failure even if it runs)

- A requirement that exists in Google's text but has no node in the graph.
- A node with a verdict and no evidence.
- A report that lists passes prominently and buries the fixes.
- A knowledge base that cannot say when each page was fetched or that silently keeps a stale page after Google changes it.
- Crawling the client site so aggressively that it triggers rate limits or costs hundreds of Firecrawl credits for a 50-page store.

## 5. Constraints

- Firecrawl CLI 1.10.0 is installed and authenticated on this machine (scrape, map, crawl, download). No Firecrawl MCP tools are available in-session; the skill shells out to the CLI. Credit use must be reported before large runs.
- support.google.com pages are mostly server-rendered, but at least one seed (answer/13585221) needs JS rendering. Firecrawl renders JS.
- Everything lives under `~/sites/claude-skills/`. No git repo exists there yet.
- Python 3 is available; keep dependencies to the standard library plus what the CLI provides.
- The user is a WordPress/WooCommerce developer; terminology in reports should be site-builder language, not policy-lawyer language.

## 6. Seed URLs (given by the user)

1. https://support.google.com/merchants/answer/10249082 — How to fix: Checkout incomplete warning/suspension
2. https://support.google.com/merchants/answer/13030286 — How to fix: Linked account suspension
3. https://support.google.com/merchants/answer/9671854 — How to fix: Suspended Business Profile
4. https://support.google.com/merchants/answer/9671576 — How to fix: Suspended or Disabled Business Profile
5. https://support.google.com/merchants/answer/13585221 — (JS-rendered; title to be captured by crawler)
6. https://support.google.com/merchants/answer/6150127 — Misrepresentation

## 7. Crawl scope rules (decided)

- Start from the six seeds. Follow links to `support.google.com/merchants/answer/*` and `/merchants/topic/*` pages, recursively, when the linked page is in one of these families: policies (Shopping ads policies, Free listings policies, Buy on Google, Merchant Center requirements), "How to fix" pages, account-level issue pages, review/appeal/cool-down pages, product data specification and attribute pages, shipping/returns/tax settings requirements, business information and website requirements, landing page and checkout requirements, image requirements, pricing and availability accuracy, local inventory pages only when a seed links to them.
- One hop into `support.google.com/adspolicy/*` and `support.google.com/business/*` (Business Profile) when linked directly from a Merchant Center page in scope. Do not follow links out of those pages.
- Exclude: pages in other languages (force `hl=en`), community threads, YouTube, legal terms of service, API/developer docs, pages about Performance Max or campaign management unless they state a policy requirement.
- Depth cap 4 from seeds; page cap 400 for the first build, with the list of skipped in-scope links written out so the cap can be raised deliberately.
- Each page is saved once per `answer` id regardless of locale/query parameters.

## 8. Knowledge base layout

```
claude-skills/
  merchant-center-policy-audit/
    SKILL.md
    scripts/
      kb_crawl.py          # seeds -> Firecrawl -> kb/pages/*.md + kb/index.json
      kb_extract.py        # pages -> kb/requirements.json (graph nodes/edges), with a review queue
      site_crawl.py        # client URL -> Firecrawl map+scrape -> runs/<host>/site/*.md
      audit.py             # graph x site -> runs/<host>/results.json (resumable)
      render_html.py       # results.json -> report.html
      render_csv.py        # results.json -> report.csv
    kb/
      pages/<answer-id>.md             # front matter: url, title, fetched_at, sha256, in_scope_reason, links
      index.json                       # page list, crawl frontier, skipped links with reasons
      requirements.json                # the graph
      graph.md                         # human-readable dump of the graph for review
    references/
      policy-map.md        # how policies, suspension types and requirement families relate
      check-methods.md     # how each check type is performed and what counts as evidence
    runs/<host>/<date>/    # per-audit artifacts
```

## 9. The graph

Node types:
- `page` (url, title, fetched_at, hash)
- `policy` (name, url, family: shopping-ads | free-listings | merchant-requirements | ads-policy | business-profile)
- `suspension_reason` (e.g. Misrepresentation, Checkout incomplete, Linked account, Business Profile suspended, Product data violations)
- `requirement` (id, statement in Google's words, paraphrase in builder's words, severity: account-suspending | item-disapproving | warning, check_type, check_instructions, evidence_needed, source_page, source_quote)

Edge types: `page -> page` (links), `requirement -> page` (source), `requirement -> policy` (belongs_to), `policy -> suspension_reason` (triggers), `requirement -> requirement` (depends_on, same_as across pages so duplicates merge).

Check types (each has a method in check-methods.md): `page_exists`, `link_in_footer_or_nav`, `text_present`, `values_match` (feed vs page, policy vs checkout), `contact_consistency` (NAP identical across pages), `https_valid`, `checkout_flow` (manual with screenshots), `account_setting` (manual in Merchant Center), `image_origin` (reverse-image or metadata heuristics), `claims_absent` (regex families for health/energy/guarantee claims), `manual`.

Extraction method: `kb_extract.py` splits each page into sections and candidate requirement sentences (modal verbs, bullet lists under "requirements", "must", "not allowed", "make sure"). Claude then reviews the candidates per page in batches inside the skill run, writes final nodes, and marks any sentence it rejected with a reason. The review queue is persisted so a page is never half-extracted. Coverage rule: every page in `kb/pages` must appear in `requirements.json` either with at least one node or with an explicit `no_requirements_because` note.

## 10. The audit walk

1. Crawl the site: Firecrawl `map` for URL discovery, then scrape home, every page linked from header/footer, policy pages, checkout and cart, contact, about, a sample of N product pages (default 25, configurable), category pages, and any URL matching policy keywords. Store Markdown + HTML + links per page.
2. Pre-compute site facts once: footer links, header links, contact details per page, policy texts, prices on product pages, schema JSON-LD, HTTPS, payment logos, review presence, claim-word hits, image dimensions/metadata.
3. For every requirement node, in severity order, run its check method, write `{node_id, verdict, evidence:[{url, quote|observation}], fix: text, owner: developer|client|google, effort: S|M|L}` to results.json immediately. Resume by skipping nodes already present.
4. Manual nodes get `cannot_verify` with the exact manual step to perform.
5. Finish only when `len(results) == len(requirements)`; print a coverage line.

## 11. The report (internal fix list)

Top: site, date, KB version (number of pages, newest fetch date), counts by verdict and severity.
Then the fix list: not-met nodes sorted by severity then effort, each with Google's statement, the evidence found, the page to change, the fix, owner. Then cannot-verify nodes with the manual step. Passes collapsed at the end. CSV mirrors the same rows.

## 12. Refresh and change detection

`kb_crawl.py --refresh` re-fetches every page, compares hashes, writes `kb/changes-<date>.md` listing changed pages and flags their requirement nodes for re-review. The report always prints the KB fetch date so a stale corpus is visible.

## 13. Left to the builder

- Exact regex families for claim detection (seed with the set used on juniperlane.example).
- Firecrawl CLI invocation details and output parsing (the CLI writes to `.firecrawl/`; the scripts move files into the KB layout).
- HTML report design (utilitarian, printable, dark/light).
- How product sampling picks pages (prefer highest-priced, most-linked, and any with claim hits).

## 14. Calls I made (not decided by the user)

- One-hop inclusion of Ads policy and Business Profile pages.
- JSON-first results with thin renderers.
- Page cap 400 and depth 4 for the first build.
- Claude-reviewed extraction rather than purely regex extraction, because policy sentences are too varied for rules alone.

## 15. Decisions after the builder check (31 Oct 2026)

**15.1 Who runs a check.** Hybrid. Every `check_type` has a parameter schema; extraction must fill it (for example `text_present: {page_role: "returns", patterns: [...], all_required: true}`, `values_match: {left: "feed.price", right: "product_page.price", tolerance: 0}`, `claims_absent: {family: "health"}`). `audit.py` computes site facts once and executes the deterministic types in Python (`page_exists`, `link_in_footer_or_nav`, `text_present`, `values_match`, `contact_consistency`, `https_valid`, `claims_absent` regex pass). Claude, inside the skill run, performs the judgment types against those facts (`image_origin`, the review of `claims_absent` hits, `checkout_flow` from screenshots, anything typed `manual`) and writes `fix`, `owner`, `effort` for every non-met node using a fix template stored on the node at extraction time. `audit.py` owns persistence and resume for both kinds. Runtime target for a 1,000-node graph on a 300-page site: under 30 minutes of Python plus one Claude pass over the non-deterministic nodes.

**15.2 Applicability.** Verdict set becomes met / not_met / cannot_verify / not_applicable. An intake step runs before the walk: `site_crawl.py` infers conditions from the site (platform, local pickup offered, apparel categories, GTIN presence in feed, multiple locales, Business Profile link present) and the skill confirms them with the operator in one question block. Each requirement node carries `applies_when` conditions; nodes whose conditions are false get `not_applicable` with the condition named. Not-applicable rows go to a collapsed section of the report. Coverage line counts all four verdicts.

**15.3 Feed input.** Optional input in v1: a feed URL or local XML/CSV (Google Shopping format, as produced by CTX Feed or Google for WooCommerce). When present, `audit.py` parses it, joins items to product URLs by `link`, and the product sample is drawn from fed items (highest price, most linked, any claim-word hits). `values_match` checks run on the joined pairs. When absent, attribute-level and price/availability nodes get `cannot_verify` with the instruction "supply the feed". The first run uses the juniperlane.example CTX feed URL.

**15.4 Lifecycle.** One skill, five modes: `build-kb` (crawl), `extract` (candidate generation plus Claude review, batched and persisted), `audit <url> [--feed]`, `render <run> --html|--csv`, `refresh-kb`. `audit` refuses to run while the extraction review queue is non-empty unless `--allow-partial` is passed, in which case the report header states "graph incomplete: N pages unreviewed" in red. Build order: seeds plus depth 1 end to end (crawl, extract, audit juniperlane.example, render), then raise depth and cap to the full scope and re-run extraction only for new pages.

**15.5 Granularity.** One `requirement` node per independently checkable condition. Headline rules become parent nodes with `part_of` edges from their conditions; a parent's verdict derives from its children (not_met if any child not_met, cannot_verify if any child cannot_verify and none not_met, else met). Tables produce one node per row-condition. Expect roughly 600 to 1,200 leaf nodes at the 400-page cap.

**15.6 Locales.** v1 audits the URL given. Multi-locale sites are noted in the intake and the report lists untested locales as a gap.

**15.7 Credits.** The skill prints the map count and credit estimate before any crawl. It proceeds without asking under 500 credits and asks above. Threshold configurable.
