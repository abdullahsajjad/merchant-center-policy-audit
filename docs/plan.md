# Merchant Center Policy Audit Skill Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Claude skill under `Local Sites/claude-skills/merchant-center-policy-audit/` that keeps a local, dated corpus of Google's Merchant Center suspension policy pages, turns them into a requirement graph, and walks any website URL through every node to produce an internal fix list (HTML and CSV).

**Architecture:** Python scripts (standard library only) do everything deterministic: crawling through the Firecrawl CLI, page storage with provenance, candidate-sentence extraction, site fact computation, mechanical checks, persistence/resume, rendering. Claude, running the skill, does the two judgment jobs: reviewing extraction candidates into final graph nodes, and deciding judgment-type checks plus writing fix/owner/effort. All state is JSON on disk so every mode resumes.

**Tech Stack:** Python 3.13 (`/opt/homebrew/bin/python3.13`, no third-party packages, tests with `unittest`), Firecrawl CLI 1.10.0 (`/opt/homebrew/bin/firecrawl`, authenticated; `scrape --json` returns `{markdown, html, links, metadata}`; `map --json` returns URL list), git (repo to be created in `claude-skills/`).

**Spec:** `~/sites/claude-skills/docs/specs/2026-10-31-merchant-center-policy-audit-design.md`

## Global Constraints

- Root: `~/sites/claude-skills/`; skill dir `merchant-center-policy-audit/` (abbreviated `$SKILL` below). Run all commands from `$SKILL`.
- Python: `/opt/homebrew/bin/python3.13` (abbreviated `$PY`). Standard library only. Tests: `$PY -m unittest discover -s tests -v`.
- Firecrawl: shell out to `firecrawl` CLI only; never embed the API key; the CLI reads stored credentials. Every command that spends credits prints `URLs: N, estimated credits: N` first and proceeds without asking when the estimate is under **500**; above it, exits 2 with the estimate unless `--yes` is passed. Threshold flag `--credit-threshold` (default 500).
- Google corpus scope (spec §7): seeds are the six URLs in spec §6; follow `support.google.com/merchants/answer/*` and `/merchants/topic/*`; one hop into `support.google.com/adspolicy/*` and `support.google.com/business/*`; force `hl=en`; exclude community, YouTube, legal terms, developer docs; depth cap **4**, page cap **400**, both flags; one page per answer id.
- Verdicts: `met | not_met | cannot_verify | not_applicable`. Severity: `account-suspending | item-disapproving | warning`. Owner: `developer | client | google`. Effort: `S | M | L`.
- Check types: `page_exists, link_in_footer_or_nav, text_present, values_match, contact_consistency, https_valid, claims_absent` (Python) and `image_origin, checkout_flow, account_setting, manual` (Claude). `claims_absent` is Python regex first, Claude reviews the hits.
- Every verdict row carries at least one evidence item `{url, quote|observation}`; the audit never finishes with `len(results) < len(requirements)`.
- `audit` refuses to run while the extraction queue is non-empty unless `--allow-partial`; then the report header shows "Graph incomplete: N pages unreviewed" in red.
- Report language is site-builder language, not policy language.
- Commit after every task. Commit `kb/pages/`, `kb/index.json`, `kb/requirements.json`; ignore `.firecrawl/` and `runs/*/site/`.

## Review Focus

1. **A Google page that redirects to another answer id** (two seeds resolve to the same page). Expected: stored once under the final id, with both URLs recorded as aliases, no duplicate nodes. Test pinned in Task 2.
2. **A site whose home page is a JS shell** (markdown nearly empty, links list empty). Expected: `site_crawl` falls back to `map` results for navigation discovery and reports the fallback in `site/manifest.json`, rather than selecting zero pages. Test pinned in Task 5.
3. **A feed whose `link` values differ from page URLs only by trailing slash, `http`, or `utm` parameters.** Expected: joined after URL normalisation, not reported as unmatched. Test pinned in Task 7.
4. **A requirement whose `applies_when` references a condition the intake did not set.** Expected: treated as unknown and the node runs (never silently skipped as not applicable). Test pinned in Task 9.
5. **Interrupted run mid-write of `results.json`.** Expected: the file is written atomically (tmp + rename) so a resume never loads a truncated file. Test pinned in Task 0.

---

## File structure

```
claude-skills/
  .gitignore
  docs/specs/… docs/plans/…
  merchant-center-policy-audit/
    SKILL.md
    scripts/
      common.py        paths, atomic JSON, sha256, frontmatter, URL normalisation, firecrawl runner, credit gate
      kb_scope.py      scope classifier for Google URLs (pure functions)
      kb_crawl.py      BFS frontier over the Google corpus; --refresh
      kb_extract.py    candidate sentences, review queue, node validation, graph.md
      site_crawl.py    map + select + scrape a client site; intake conditions
      facts.py         site facts from stored pages
      feed.py          Google Shopping XML/CSV parsing and join
      checks.py        deterministic check functions
      audit.py         walk, applicability, persistence, Claude hand-off, parent derivation
      render_html.py   results.json -> report.html
      render_csv.py    results.json -> report.csv
    references/
      check-methods.md      parameter schema and evidence rule per check type
      extraction-guide.md   how Claude turns candidates into nodes (granularity, applies_when vocabulary, fix templates)
      policy-map.md         policies -> suspension reasons -> requirement families (written after first crawl)
    tests/               unittest modules + fixtures/
    kb/                  pages/, index.json, extract/, requirements.json, graph.md, changes-<date>.md
    runs/<host>/<date>/  site/, facts.json, conditions.json, results.json, pending-claude.json, report.html, report.csv
    evals/audit-juniper_lane/  skill-creator case folder
```

Graph node schema (used by Tasks 3, 8, 9, 10):

```json
{"id":"req-6150127-012","type":"requirement","statement":"…Google's words…","paraphrase":"…builder words…",
 "severity":"account-suspending","check_type":"text_present",
 "check_params":{"page_role":"returns","patterns":["\\b\\d+\\s*days?\\b"],"all_required":true},
 "applies_when":{"sells_physical_goods":true},"evidence_needed":"quote from the returns page",
 "fix_template":"Add … to {page_role} page","source_page":"6150127","source_quote":"…","source_anchor":"#unreliable",
 "parent":"req-6150127-010","policy":"misrepresentation","suspension_reason":"Misrepresentation"}
```

Edges live implicitly: `source_page`, `policy`, `suspension_reason`, `parent` (part_of), plus `same_as: [ids]` and `depends_on: [ids]` arrays. `policy` and `suspension_reason` entries live in `requirements.json` under `policies` and `suspension_reasons` lists.

---

### Task 0: Repository, layout, common helpers

**Files:**
- Create: `claude-skills/.gitignore`, `$SKILL/scripts/common.py`, `$SKILL/tests/test_common.py`, `$SKILL/tests/__init__.py`, empty dirs `kb/pages`, `kb/extract`, `runs`, `references`

**Interfaces:**
- Produces: `SKILL_ROOT: Path`, `KB_DIR`, `RUNS_DIR`; `write_json_atomic(path, obj)`, `read_json(path, default=None)`; `sha256_text(s) -> str`; `write_page_md(path, front: dict, body: str)`, `read_page_md(path) -> (front, body)` (YAML-like front matter, flat keys plus `links:` list, written by hand, no yaml module); `normalize_url(url) -> str` (lower-case scheme/host, strip fragment, strip `utm_*`/`fbclid`/`gclid`, drop default ports, keep path and remaining query, no trailing-slash change); `same_page(a, b) -> bool` (equal after normalisation plus trailing-slash and `http/https` equivalence); `run_firecrawl(args: list[str], cwd: Path) -> dict|list` (runs `firecrawl … --json -o <tmp>` inside `cwd`, loads JSON, raises `FirecrawlError(stderr)` on non-zero); `credit_gate(n_urls, threshold, yes) -> None` (prints the estimate line; `SystemExit(2)` when over threshold and not yes).

- [ ] **Step 1: `cd "~/sites/claude-skills" && git init`; write `.gitignore` with `.firecrawl/`, `runs/*/*/site/`, `__pycache__/`, `*.pyc`, `.DS_Store`.**
- [ ] **Step 2: Write failing tests in `tests/test_common.py`:**

```python
def test_normalize_strips_fragment_and_tracking(self):
    self.assertEqual(normalize_url("https://Example.com/a/?utm_source=x&b=1#top"), "https://example.com/a/?b=1")
def test_same_page_ignores_scheme_and_trailing_slash(self):
    self.assertTrue(same_page("http://juniperlane.example/product/x", "https://juniperlane.example/product/x/"))
def test_atomic_write_leaves_no_partial_file(self):
    # patch os.replace to raise; assert target absent and no exception swallowed
def test_page_md_roundtrip(self):
    front = {"url": "https://x", "title": "T", "fetched_at": "2026-11-02T00:00:00Z", "sha256": "ab", "links": ["https://a", "https://b"]}
    write_page_md(p, front, "# Body"); self.assertEqual(read_page_md(p), (front, "# Body"))
def test_credit_gate_exits_over_threshold(self):
    with self.assertRaises(SystemExit): credit_gate(501, 500, yes=False)
    credit_gate(501, 500, yes=True)  # no raise
```

- [ ] **Step 3: Run `$PY -m unittest discover -s tests -v`; expect ImportError.**
- [ ] **Step 4: Implement `common.py` with the signatures above.**
- [ ] **Step 5: Run tests; expect 5 passed.**
- [ ] **Step 6: Commit `chore: scaffold merchant-center-policy-audit skill`.**

---

### Task 1: Google URL scope classifier

**Files:**
- Create: `$SKILL/scripts/kb_scope.py`, `$SKILL/tests/test_kb_scope.py`

**Interfaces:**
- Consumes: `normalize_url` from common.
- Produces: `canonical_google_url(url) -> str` (forces `hl=en`, drops all other query params and fragments, so `…/answer/6150127?hl=en-GB#x` → `…/answer/6150127?hl=en`); `page_key(url) -> str` (`merchants-answer-6150127`, `merchants-topic-7259405`, `adspolicy-answer-6020955`, `business-answer-…`); `classify(url, from_family, depth) -> ScopeDecision(in_scope: bool, reason: str, family: str)` where `family ∈ {merchants, adspolicy, business, other}` and reasons are the fixed strings `seed`, `merchants-answer`, `merchants-topic`, `one-hop-adspolicy`, `one-hop-business`, `excluded-community`, `excluded-youtube`, `excluded-legal`, `excluded-developers`, `excluded-non-google`, `excluded-second-hop`, `excluded-depth`.

- [ ] **Step 1: Failing tests:**

```python
cases = [
 ("https://support.google.com/merchants/answer/6150127?hl=en", "merchants", 1, True, "merchants-answer"),
 ("https://support.google.com/merchants/topic/7259405?hl=fr", "merchants", 2, True, "merchants-topic"),
 ("https://support.google.com/adspolicy/answer/6020955", "merchants", 2, True, "one-hop-adspolicy"),
 ("https://support.google.com/adspolicy/answer/1", "adspolicy", 3, False, "excluded-second-hop"),
 ("https://support.google.com/business/answer/9334169", "merchants", 1, True, "one-hop-business"),
 ("https://support.google.com/merchants/community?hl=en", "merchants", 1, False, "excluded-community"),
 ("https://www.youtube.com/watch?v=1", "merchants", 1, False, "excluded-youtube"),
 ("https://developers.google.com/shopping-content", "merchants", 1, False, "excluded-developers"),
 ("https://policies.google.com/terms", "merchants", 1, False, "excluded-legal"),
 ("https://support.google.com/merchants/answer/6150127", "merchants", 5, False, "excluded-depth"),
]
# plus: canonical_google_url collapses hl=en-GB and fragments; page_key("…/merchants/answer/6150127?hl=en") == "merchants-answer-6150127"
```

- [ ] **Step 2: Run; expect failures.**
- [ ] **Step 3: Implement `kb_scope.py`. Depth cap is a parameter `max_depth=4`; `/merchants/gethelp`, `/merchants/contact`, `/merchants/thread/` count as `excluded-community`.**
- [ ] **Step 4: Run; expect pass. Commit `feat(kb): scope classifier for Google help URLs`.**

---

### Task 2: Knowledge-base crawler with resume and refresh

**Files:**
- Create: `$SKILL/scripts/kb_crawl.py`, `$SKILL/tests/test_kb_crawl.py`, `$SKILL/tests/fixtures/fc_scrape_6150127.json` (the probe output from `/private/tmp/claude-501/-Users-abdullahsajjad-Local-Sites-juniper_lane-com/4d21f331-0eb7-404d-bd0c-94d356656e66/scratchpad/fcprobe/probe.json`, copied)

**Interfaces:**
- Consumes: `classify`, `canonical_google_url`, `page_key`; `run_firecrawl`, `write_page_md`, `credit_gate`.
- Produces: CLI `kb_crawl.py [--depth 4] [--cap 400] [--seeds-file] [--refresh] [--credit-threshold 500] [--yes]`; `kb/index.json` = `{"pages": {key: {url, aliases:[…], title, fetched_at, sha256, depth, family, reason, out_links:[keys]}}, "frontier": [{url, from_family, depth}], "skipped": [{url, reason, found_on}], "capped": [url…]}`; `kb/pages/<key>.md` with front matter `url, aliases, title, fetched_at, sha256, depth, family, in_scope_reason, links` (links = in-scope canonical URLs found on the page); `fetch_page(url) -> FetchedPage(final_url, title, markdown, html, links, fetched_at)` wraps `firecrawl scrape <url> -f markdown,html,links --only-main-content --json`; `extract_candidate_links(links, from_family, depth) -> (in_scope: list[(url, reason, family)], skipped: list[(url, reason)])`.

- [ ] **Step 1: Failing tests (mock `fetch_page`):**

```python
def test_bfs_respects_cap_and_records_capped(self):  # 3 fake pages linking to 10 more, cap=4 → 4 pages stored, 9 in "capped"
def test_redirected_seed_stored_once_with_alias(self):  # fetch_page returns final_url of 13585221 for a seed 99999 → one page, aliases contains both
def test_resume_skips_fetched_pages(self):  # run twice with a counter in the mock; second run performs 0 fetches
def test_refresh_writes_changes_file_on_hash_change(self):  # change mock markdown → kb/changes-<date>.md lists the key and index marks needs_review=true
def test_links_filtered_through_classify(self):  # community link appears in index["skipped"] with excluded-community
```

- [ ] **Step 2: Run; expect failures.**
- [ ] **Step 3: Implement. BFS by depth, seeds at depth 0 with reason `seed`; persist `index.json` after every page; the credit gate runs once per depth level on the size of that level's frontier; on `--refresh` re-fetch every page in the index, compare sha256 of markdown, write `kb/changes-YYYY-MM-DD.md` and set `needs_review`.**
- [ ] **Step 4: Run; expect pass.**
- [ ] **Step 5: Live smoke: `$PY scripts/kb_crawl.py --depth 0` (six seeds, ≤6 credits). Expected: 5 or 6 pages in `kb/pages/` (two seeds may merge), `index.json` has a non-empty frontier, the 13585221 page has a real title.**
- [ ] **Step 6: Commit `feat(kb): resumable crawler over seed pages`** (includes the six pages).

---

### Task 3: Extraction pipeline (candidates, review queue, node validation, graph dump)

**Files:**
- Create: `$SKILL/scripts/kb_extract.py`, `$SKILL/tests/test_kb_extract.py`, `$SKILL/references/extraction-guide.md`, `$SKILL/references/check-methods.md`

**Interfaces:**
- Consumes: `read_page_md`, `kb/index.json`.
- Produces: CLI modes: `kb_extract.py candidates [--page key]` writes `kb/extract/<key>.candidates.json` = `{"page": key, "url", "title", "sections": [{"heading", "anchor", "candidates": [{"n", "text", "trigger": "must|not allowed|make sure|required|bullet-under-requirements|table-row"}]}]}` and appends the key to `kb/extract/queue.json` (`{"pending": [keys], "done": {key: {"nodes": n, "rejected": n, "no_requirements_because": str|null, "reviewed_at"}}}`); `kb_extract.py status` prints pending/done counts; `kb_extract.py accept <key> <review.json>` validates and merges into `kb/requirements.json` (`{"kb_version": {"pages": n, "newest_fetch": iso}, "policies": [], "suspension_reasons": [], "requirements": [node…]}`), marks the key done, regenerates `kb/graph.md`; `validate_node(node, known_ids) -> list[str]` (errors: missing field, unknown check_type, params failing that type's schema, severity/owner enum, parent not known, applies_when keys outside the vocabulary in extraction-guide.md); `split_candidates(markdown) -> sections` (headings `#`..`###` with anchors from `[text](url#anchor)` lines; a sentence is a candidate when it contains `must`, `must not`, `required`, `not allowed`, `don't allow`, `make sure`, `ensure`, `need to`, `should`, `prohibited`, or is a bullet under a heading containing `requirement`, `violation`, `not allowed`, `how to fix`, or is a table row).
- The review file Claude writes (`review.json`): `{"page": key, "nodes": [node…], "rejected": [{"n": 3, "reason": "example sentence, not a rule"}], "no_requirements_because": null}`. The coverage rule: every candidate `n` must appear in a node's `from_candidates` list or in `rejected`, else `accept` exits 1 listing the missing numbers.

- [ ] **Step 1: Failing tests:**

```python
def test_split_finds_modal_and_bullet_candidates(self):  # fixture markdown from 6150127; assert ≥ 20 candidates and that "Offers that prompt customers…" is one
def test_validate_rejects_bad_params(self):  # text_present without patterns → error mentions "patterns"
def test_accept_requires_full_coverage(self):  # review omits candidate 5 → exit 1, requirements.json unchanged
def test_accept_merges_and_marks_done(self):  # valid review → node count grows, queue.done has key, graph.md contains the node id
def test_parent_must_exist(self):
```

- [ ] **Step 2: Run; expect failures.**
- [ ] **Step 3: Write `references/check-methods.md`: one section per check type with its `check_params` schema (field names, types, which are required), the Python/Claude owner, how it is performed, and what evidence it stores. Schemas: `page_exists {page_role}`; `link_in_footer_or_nav {page_role, location: footer|header|any}`; `text_present {page_role|url_pattern, patterns:[regex], all_required: bool}`; `values_match {left, right, tolerance: number, sample: "feed_items"|"policy_pages"}` with left/right from the fixed vocabulary `feed.price, feed.sale_price, feed.availability, feed.title, page.price, page.availability, page.title, site.shipping_cost, checkout.shipping_cost, site.return_window_days, mc.return_window_days`; `contact_consistency {fields:[phone,email,address], pages:[roles]}`; `https_valid {}`; `claims_absent {family: health|energy|guarantee|superlative|material|certification, scope: products|all}`; `image_origin {sample: int}`; `checkout_flow {steps:[…]}`; `account_setting {setting: str}`; `manual {instruction: str}`. Applicability vocabulary: `sells_physical_goods, offers_local_pickup, sells_apparel, has_gtins, multiple_locales, business_profile_linked, uses_buy_on_google, ships_internationally, sells_regulated_goods, has_subscriptions, has_customer_reviews`.**
- [ ] **Step 4: Write `references/extraction-guide.md`: the node schema above with one worked example from the Misrepresentation page; granularity rule (one node per checkable condition, headline sentence becomes the parent with `check_type: manual` only when it has no checkable children); how to choose severity (policy violation pages → account-suspending; product data spec rows → item-disapproving; recommendations → warning); fix template style (imperative, names the WordPress/WooCommerce surface: page, footer menu, checkout block, product attribute, feed plugin field); how to write `rejected` reasons; the batch size (one page per review file); and the coverage rule.**
- [ ] **Step 5: Implement `kb_extract.py`.**
- [ ] **Step 6: Run; expect pass. Commit `feat(kb): extraction candidates, review queue, node validation`.**

---

### Task 4: Review the seed pages into the graph (first extraction pass)

This task is performed by Claude in the skill session, using the scripts from Task 3. It is a task because its output (`requirements.json` for the six seeds) is what Tasks 8 to 10 test against.

**Files:**
- Create: `$SKILL/kb/extract/*.review.json` (one per page), update `kb/requirements.json`, `kb/graph.md`

- [ ] **Step 1: `$PY scripts/kb_extract.py candidates`; expect one candidates file per page and `status` showing them pending.**
- [ ] **Step 2: For each page: read `kb/pages/<key>.md` and the candidates file; write `kb/extract/<key>.review.json` per `extraction-guide.md`; run `accept`; fix validation errors until exit 0.**
- [ ] **Step 3: `status` shows 0 pending. Record the node count. Expected order of magnitude for six seed pages: 60 to 150 leaf nodes.**
- [ ] **Step 4: Write `references/policy-map.md`: the policies and suspension reasons found, which seed pages feed which, and which requirement families (business info, policy pages, checkout, product data, images, claims, account links, Business Profile) each covers.**
- [ ] **Step 5: Commit `feat(kb): requirement graph for the six seed pages`.**

---

### Task 5: Client site crawler and intake

**Files:**
- Create: `$SKILL/scripts/site_crawl.py`, `$SKILL/tests/test_site_crawl.py`, `$SKILL/tests/fixtures/map_juniper_lane.json` (a trimmed list of ~60 URLs covering products, categories, policy pages, cart noise)

**Interfaces:**
- Consumes: `run_firecrawl`, `normalize_url`, `same_page`, `credit_gate`.
- Produces: CLI `site_crawl.py <url> [--products 25] [--max-pages 150] [--run-dir] [--credit-threshold] [--yes]`; run dir `runs/<host>/<YYYY-MM-DD>/`; `site/manifest.json` = `{"start_url", "host", "mapped": n, "selected": [{url, role, why}], "fallback_nav_from_map": bool, "fetched_at"}`; `site/pages/<slug>.json` per page = `{url, final_url, status, title, markdown, html, links, fetched_at}`; `conditions.json` = `{"inferred": {condition: bool|null}, "evidence": {condition: str}, "confirmed": false}`; functions `select_urls(home_links: list[str], mapped: list[str], host, products_n) -> list[(url, role, why)]` and `infer_conditions(pages) -> dict`.
- Roles: `home, header_nav, footer_nav, shipping, returns, privacy, terms, contact, about, faq, checkout, cart, product, category, other_policy`. Role detection by path and link-text keywords (`shipping|delivery`, `return|refund`, `privacy`, `terms|conditions`, `contact`, `about`, `faq`, `checkout`, `cart`, `/product/`, `/product-category/|/collections/|/category/`).
- Exclusions (never selected): URLs with `add-to-cart=`, `?orderby`, `?filter_`, `/feed/`, `/wp-json/`, `/tag/`, `/page/\d+/`, `/author/`, `?s=`, `.xml`, `.pdf`, `/wp-content/`, `/my-account/`, `#`.
- Product sample: all products from the feed when a feed is given later (Task 7 re-selects), otherwise the first `products_n` product URLs in map order plus any whose slug contains a claim word from `facts.CLAIM_FAMILIES`.

- [ ] **Step 1: Failing tests:**

```python
def test_select_picks_every_policy_role_once(self):  # fixture map → shipping, returns, privacy, terms, contact, about, checkout, cart each present once
def test_select_excludes_wc_noise(self):  # no selected url contains add-to-cart or ?orderby
def test_select_caps_products(self):  # products_n=5 → exactly 5 role=product
def test_js_shell_home_falls_back_to_map(self):  # home_links=[] → selection still non-empty, manifest flag true
def test_infer_conditions_from_pages(self):  # a page containing "local pickup" → offers_local_pickup True; apparel category url → sells_apparel True; no evidence → None
```

- [ ] **Step 2: Run; expect failures.**
- [ ] **Step 3: Implement. Order of operations: scrape home (1 credit) → parse header/footer links from home HTML (`<header>`, `<nav>`, `<footer>` and WordPress classes `site-header|site-footer|wp-block-template-part`) → `firecrawl map <url> --ignore-query-parameters --limit 5000 --json` → `select_urls` → credit gate on the selection size → `firecrawl scrape <urls…> -f markdown,html,links --json` in batches of 10 → write pages → `infer_conditions`.**
- [ ] **Step 4: Run; expect pass.**
- [ ] **Step 5: Live smoke on `https://juniperlane.example` with `--products 10`. Expected: manifest with ≥ 20 selected pages, all policy roles found, credits used printed.**
- [ ] **Step 6: Commit `feat(site): client site crawler with role selection and intake`.**

---

### Task 6: Site facts

**Files:**
- Create: `$SKILL/scripts/facts.py`, `$SKILL/tests/test_facts.py`, `$SKILL/tests/fixtures/juniper_lane_home.html`, `juniper_lane_product.html`, `juniper_lane_returns.html` (saved from the Task 5 smoke run, trimmed)

**Interfaces:**
- Consumes: `site/manifest.json`, `site/pages/*.json`.
- Produces: `compute_facts(run_dir) -> dict` written to `runs/<host>/<date>/facts.json`: `{"https": {"all_https": bool, "mixed_content_urls": []}, "pages": {url: {"role", "title", "status", "word_count", "footer_links": [{text, href}], "header_links": [...], "contacts": {"phones": [], "emails": [], "addresses": []}, "prices": [{"value", "currency", "source": "jsonld|og|html"}], "availability": str|null, "jsonld": [objects], "payment_logos": [names], "reviews_present": bool, "claim_hits": [{"family", "match", "context"}], "images": [{"src", "width", "height", "alt"}]}}, "policy_texts": {role: {"url", "text"}}, "nap": {"phones": {value: [urls]}, "emails": {...}, "addresses": {...}}, "nav": {"footer_roles": [roles], "header_roles": [roles]}}`; `CLAIM_FAMILIES: dict[str, list[str]]` with the regex families `health` (heal|healing|cure|therap|anxiety|stress relief|pain relief|detox|immune|chakra|reiki|energy balanc|emotional), `energy` (energy|vibration|aura|protection from negative|manifest), `guarantee` (guaranteed results|100% guaranteed|lifetime guarantee|risk-free), `superlative` (best in the world|#1|number one|cheapest), `material` (solid gold|18k gold filled|sterling silver|925|genuine (diamond|emerald|ruby|sapphire)|real (gold|silver)|hypoallergenic|waterproof|tarnish[- ]free), `certification` (certified|FDA|GIA|clinically|doctor recommended); `page_role_of(url, title) -> str` reusing Task 5's keyword table.
- HTML parsing with `html.parser.HTMLParser` subclasses only (no bs4).

- [ ] **Step 1: Failing tests against fixtures:**

```python
def test_footer_links_and_roles(self):  # home fixture → footer_roles contains shipping, returns, privacy, terms, contact
def test_contacts_extracted(self):  # "(347) 632-8507" normalised to "3476328507"; "info@juniperlane.example"; address line containing "Bronx"
def test_price_from_jsonld_and_html_agree(self):  # product fixture → two price entries with same value
def test_claim_hits_material_family(self):  # text "18K Gold Filled" → one hit family=material
def test_images_dimensions_from_attrs_or_srcset(self):
def test_nap_cross_page_index(self):
```

- [ ] **Step 2: Run; expect failures. Step 3: Implement. Step 4: Run; expect pass.**
- [ ] **Step 5: Commit `feat(audit): site facts extraction`.**

---

### Task 7: Feed parsing and join

**Files:**
- Create: `$SKILL/scripts/feed.py`, `$SKILL/tests/test_feed.py`, `$SKILL/tests/fixtures/feed_sample.xml` (5 items in Google RSS 2.0 `g:` namespace with CDATA, one with `utm_` on link, one `http://`), `feed_sample.csv`

**Interfaces:**
- Produces: `load_feed(path_or_url) -> list[FeedItem]` (dataclass: `id, title, description, link, image_link, additional_image_links, price, sale_price, availability, brand, gtin, mpn, identifier_exists, condition, google_product_category, product_type, color, material, shipping, raw: dict`); URL input is fetched with `urllib.request` (not Firecrawl); XML via `xml.etree.ElementTree`, CSV via `csv.DictReader`; `join_feed_to_pages(items, page_urls) -> {"matched": {item.id: page_url}, "unmatched_items": [ids], "pages_without_item": [urls]}` using `same_page` after stripping tracking params; `parse_price(s) -> (float, currency)` for `"12.99 USD"` and `"$12.99"`; `sample_products(items, n, claim_families) -> list[FeedItem]` (highest price first, then any whose title/description has a claim hit, deduplicated, length n).

- [ ] **Step 1: Failing tests:** XML gives 5 items with CDATA titles decoded; CSV gives same fields; join matches the `utm_` and `http://` links (Review Focus 3); `parse_price("12.99 USD") == (12.99, "USD")`; sample ordering.
- [ ] **Step 2: Run, fail. Step 3: Implement. Step 4: Run, pass.**
- [ ] **Step 5: Commit `feat(audit): Google Shopping feed parsing and page join`.**

---

### Task 8: Deterministic checks

**Files:**
- Create: `$SKILL/scripts/checks.py`, `$SKILL/tests/test_checks.py`

**Interfaces:**
- Consumes: `facts.json` dict, feed join dict, `check_params` schemas from Task 3.
- Produces: `Verdict` dataclass `{verdict: str, evidence: list[dict], note: str}`; `run_check(node, facts, feed_ctx) -> Verdict|None` dispatching on `check_type` (returns `None` for Claude-owned types); `check_page_exists`, `check_link_in_footer_or_nav`, `check_text_present`, `check_values_match`, `check_contact_consistency`, `check_https_valid`, `check_claims_absent` each `(params, facts, feed_ctx) -> Verdict`. Rules: `text_present` with `all_required` false passes on any pattern; evidence quote is the 160-character window around the match; `values_match` with `sample: feed_items` compares each matched item and returns `not_met` listing up to 10 mismatching URLs, `cannot_verify` with note `supply the feed` when `feed_ctx is None`; `contact_consistency` is `not_met` when a field has more than one distinct value across the listed roles, evidence lists each value with its URLs; `claims_absent` returns `not_met` with all hits as evidence and `note: "needs_claude_review"` so audit.py queues it for review rather than finalising; `https_valid` uses `facts["https"]`.

- [ ] **Step 1: Failing tests, one per function plus:** `test_values_match_without_feed_is_cannot_verify`, `test_claims_absent_hits_marked_for_review`, `test_run_check_returns_none_for_claude_types`.
- [ ] **Step 2: Run, fail. Step 3: Implement. Step 4: Run, pass.**
- [ ] **Step 5: Commit `feat(audit): deterministic check functions`.**

---

### Task 9: Audit walk, applicability, persistence, Claude hand-off

**Files:**
- Create: `$SKILL/scripts/audit.py`, `$SKILL/tests/test_audit.py`

**Interfaces:**
- Consumes: `kb/requirements.json`, `kb/extract/queue.json`, `facts.compute_facts`, `feed.load_feed/join_feed_to_pages/sample_products`, `checks.run_check`.
- Produces: CLI `audit.py <url> [--feed url|path] [--run-dir] [--conditions conditions.json] [--allow-partial] [--import claude-verdicts.json] [--status]`. Behaviour: (1) refuse with exit 3 and message `Extraction queue has N pending pages; pass --allow-partial` unless the flag is given; (2) locate or create today's run dir, run `site_crawl` if `site/manifest.json` is missing; (3) if `conditions.json` has `"confirmed": false`, print the question block (each condition, inferred value, evidence) and exit 4 with `Confirm conditions in <path> (set confirmed: true) and re-run`; (4) compute facts if `facts.json` missing; (5) load feed if given, write `feed-join.json`, re-select the product sample from fed items; (6) walk nodes sorted by severity (account-suspending first) then id; skip ids already in `results.json`; applicability: a node is `not_applicable` only when every `applies_when` key is present in confirmed conditions and at least one value differs (unknown key → node runs; Review Focus 4); deterministic verdicts written immediately via `write_json_atomic`; Claude-owned nodes and `needs_claude_review` hits are written to `pending-claude.json` as `[{node, facts_packet}]` where `facts_packet` holds only the facts slice the check needs (product sample images for `image_origin`, checkout page markdown for `checkout_flow`, hits for `claims_absent`); (7) `--import` merges Claude's verdict file `[{node_id, verdict, evidence, fix, owner, effort}]`, validating enums and non-empty evidence; (8) after all leaves have verdicts, derive parents (not_met if any child not_met; else cannot_verify if any child cannot_verify; else not_applicable if all children not_applicable; else met) and write `fix/owner/effort` for every deterministic `not_met` from `fix_template` with `owner: developer, effort: S` defaults; (9) print the coverage line `Coverage: X/Y nodes (met a, not_met b, cannot_verify c, not_applicable d), pending Claude: p`, exit 0 only when X == Y and p == 0, else exit 5. `results.json` = `{"site", "started_at", "kb_version", "graph_incomplete_pages": n, "conditions": {...}, "results": {node_id: {verdict, evidence, fix, owner, effort, check_type, severity, decided_by: "python|claude|derived"}}}`.

- [ ] **Step 1: Failing tests (tiny requirements fixture of 6 nodes, fake facts):**

```python
def test_refuses_when_queue_pending(self)
def test_unknown_condition_key_runs_node(self)         # Review Focus 4
def test_false_condition_marks_not_applicable_with_name(self)
def test_resume_skips_existing_results(self)
def test_claude_nodes_go_to_pending_file(self)
def test_import_rejects_missing_evidence(self)
def test_parent_derivation(self)
def test_exit_5_until_full_coverage(self)
```

- [ ] **Step 2: Run, fail. Step 3: Implement. Step 4: Run, pass.**
- [ ] **Step 5: Commit `feat(audit): resumable audit walk with Claude hand-off`.**

---

### Task 10: Renderers

**Files:**
- Create: `$SKILL/scripts/render_html.py`, `$SKILL/scripts/render_csv.py`, `$SKILL/tests/test_render.py`

**Interfaces:**
- Consumes: `results.json`, `kb/requirements.json`.
- Produces: `render_html.py <run-dir> [-o report.html]`, `render_csv.py <run-dir> [-o report.csv]`. HTML: single file, inline CSS, light/dark via `prefers-color-scheme`, printable. Header: site, run date, KB version (pages, newest fetch), red banner when `graph_incomplete_pages > 0`, counts table verdict × severity. Section 1 "Fix list": `not_met` leaves sorted by severity then effort (S, M, L), each card: paraphrase (builder words), Google's statement with link to the source page anchor, evidence list (URL + quote), page to change, fix, owner, effort. Section 2 "Cannot verify": nodes with the manual step. Section 3 collapsed `<details>` "Not applicable" with the condition named. Section 4 collapsed "Passed". CSV columns: `node_id, severity, verdict, paraphrase, statement, check_type, evidence_urls, evidence_quotes, fix, owner, effort, source_url, decided_by`, one row per leaf, same sort.

- [ ] **Step 1: Failing tests:** html contains the counts, the first fix card is account-suspending before any item-disapproving, a `<details>` wraps passes, banner text present only when incomplete; csv has `len(leaves)` rows and the header order above.
- [ ] **Step 2: Run, fail. Step 3: Implement. Step 4: Run, pass.**
- [ ] **Step 5: Commit `feat(report): HTML and CSV renderers`.**

---

### Task 11: SKILL.md, references, install link, eval case

**Files:**
- Create: `$SKILL/SKILL.md`, `$SKILL/evals/audit-juniper_lane/{prompt.md,case.yaml,graders/placeholder.md}`, symlink `~/.claude/skills/merchant-center-policy-audit -> $SKILL`

- [ ] **Step 1: Write `SKILL.md` (under 300 lines). Front matter `name: merchant-center-policy-audit`, description pushy enough to trigger on "Merchant Center", "GMC", "misrepresentation", "shopping ads suspended", "audit this store against Google policy", "appeal". Body: the five modes with the exact command per mode; the Claude procedures: (a) extraction review loop (read page + candidates, write review.json per `references/extraction-guide.md`, `accept`, repeat until `status` is 0 pending), (b) audit loop (run `audit.py`, confirm conditions with the operator using the printed question block, re-run, open `pending-claude.json`, decide each node per `references/check-methods.md` with evidence, write `claude-verdicts.json`, `--import`, repeat until exit 0, then render); the credit rule; the persistence rule ("do not stop until the coverage line shows X/Y with X == Y"); and pointers to the three references.**
- [ ] **Step 2: Create the eval case folder per skill-creator `references/schemas.md` with prompt: "Audit https://juniperlane.example against Google Merchant Center policies using the feed at https://juniperlane.example/wp-content/uploads/woo-feed/google/xml/merchants.xml and give me the internal fix list as HTML."**
- [ ] **Step 3: `ln -s "$SKILL" ~/.claude/skills/merchant-center-policy-audit`; confirm the skill appears in a fresh session's skill list.**
- [ ] **Step 4: Commit `docs(skill): SKILL.md, eval case, install link`.**

---

### Task 12: First end-to-end run on juniperlane.example (seeds + depth 1)

- [ ] **Step 1: `$PY scripts/kb_crawl.py --depth 1 --cap 400`. Expected: credit estimate printed (frontier from six seeds, likely 40 to 80 URLs), pages stored, `index.json` frontier holds depth-2 links.**
- [ ] **Step 2: `kb_extract.py candidates`, then the Claude review loop until `status` shows 0 pending. Commit `feat(kb): graph at depth 1`.**
- [ ] **Step 3: `audit.py https://juniperlane.example --feed https://juniperlane.example/wp-content/uploads/woo-feed/google/xml/merchants.xml --products 25`; confirm conditions with Abdullah using the printed block; re-run; work `pending-claude.json`; `--import`; repeat until exit 0.**
- [ ] **Step 4: `render_html.py` and `render_csv.py`; open `report.html`; check against the known findings from `juniperlane.example/audit-src/review/site-review-2026-10-31.md` (material wording on 5766/5775/1215…, FAQ contradictions, schema telephone empty, feed identifier_exists) — every one of those must appear as a `not_met` or the graph is missing a node; add the node via a review.json amendment if so.**
- [ ] **Step 5: Commit `feat: first juniper_lane audit run` (results.json, report.html, report.csv; site/ is ignored).**

---

### Task 13: Widen to full scope

- [ ] **Step 1: `kb_crawl.py --depth 4 --cap 400` (resumes; credit gate per level; `--yes` only after Abdullah sees the estimate when over 500).**
- [ ] **Step 2: `candidates` for new pages only (script skips pages already in `queue.done`), Claude review loop to 0 pending. Commit `feat(kb): graph at full scope`.**
- [ ] **Step 3: `kb_crawl.py --refresh` dry check: run it once, expect `changes-<date>.md` empty or near-empty, confirming hash stability.**
- [ ] **Step 4: Re-run the juniper_lane audit (new run dir, same feed) and render; compare node counts between runs in the report header. Commit.**
- [ ] **Step 5: Update `references/policy-map.md` with the full policy list; commit `docs: policy map at full scope`.**

---

## Self-review notes

- Spec coverage: §2 goals → Tasks 2, 3/4, 5–9, 10, 9 (persistence). §4 anti-goals → coverage rule (Task 3 accept, Task 9 exit 5), evidence required (Task 9 import validation), fixes-first report (Task 10), fetched_at + refresh (Task 2), credit gate (Task 0/2/5). §7 scope → Task 1. §8 layout → file structure. §9 graph and check types → schema block, Tasks 3, 8. §10 walk → Tasks 5, 6, 9. §11 report → Task 10. §12 refresh → Task 2. §15.1–15.7 → Tasks 8/9 (hybrid), 9 (applicability), 7 (feed), 11 (modes), 3 (granularity), 5 (locales noted in conditions as `multiple_locales`), 0 (credits).
- Names used consistently: `normalize_url`, `same_page`, `run_firecrawl`, `credit_gate`, `classify`, `page_key`, `compute_facts`, `CLAIM_FAMILIES`, `load_feed`, `join_feed_to_pages`, `sample_products`, `run_check`, `Verdict`, `validate_node`.
- Locales gap (§15.6): `infer_conditions` sets `multiple_locales` from hreflang/`/es/` paths; `render_html` prints "Untested locales" when true. Added to Task 5 and Task 10 scope by this note.
