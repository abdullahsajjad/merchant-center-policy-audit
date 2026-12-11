# Commit history: Merchant Center policy audit skill

Exported from the private working repository, oldest first. The order shows the method: design and plan first, then one commit per plan task, then the review-findings fix, then the merge.

36 commits: 0 authored by an agent account, 35 human commits with an agent co-author trailer, 1 human only.
Emails and session links are removed; hashes, dates and subjects are as in the repository.

| # | Commit | Date | Who | Subject |
|---|---|---|---|---|
| 1 | `f391dee` | 2026-11-02 | human | docs: design and plan for merchant-center-policy-audit skill |
| 2 | `d1a14ec` | 2026-11-02 | human + agent (Claude Fable 5.1) | chore: scaffold merchant-center-policy-audit skill |
| 3 | `cf9f9d3` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): scope classifier for Google help URLs |
| 4 | `e8642b0` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): resumable crawler over seed pages |
| 5 | `97b3b5a` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): extraction candidates, review queue, node validation |
| 6 | `a7eafb1` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): requirement graph for the six seed pages |
| 7 | `bc9303a` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(audit): Google Shopping feed parsing and page join |
| 8 | `e2aefb8` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(audit): deterministic check functions |
| 9 | `b24f797` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(audit): resumable audit walk with Claude hand-off |
| 10 | `1e3b2b6` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(report): HTML and CSV renderers |
| 11 | `ab877f8` | 2026-11-02 | human + agent (Claude Fable 5.1) | docs(skill): SKILL.md, eval case, install link |
| 12 | `9980cd8` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(site): client site crawler with role selection and intake |
| 13 | `a80dbc6` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(audit): site facts extraction; head facts (JSON-LD, meta) kept from raw HTML |
| 14 | `4a6a589` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat: feed-sample page fetch, accept --dry-run, tighter impersonation family |
| 15 | `580159e` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat: first juniper-lane audit run (depth-1 KB, topic pages reviewed), report charset, cap-bounded credit estimate |
| 16 | `d094230` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): graph at depth 1 — Business Profile, Shopping ads policies, Building trust pages (233 nodes) |
| 17 | `2f68990` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat: juniper-lane audit against the 233-node graph (10 failing leaves) |
| 18 | `a4d5167` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): product data specification and customized products nodes (317 nodes) |
| 19 | `9bf943c` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat: juniper-lane audit against the 317-node graph |
| 20 | `a9424dc` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): identifier and classification attribute nodes (batch 2) |
| 21 | `1ca4237` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): core and pricing attribute nodes (batch 1) |
| 22 | `127af7e` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): account setup, business info, return policy settings, free listings nodes |
| 23 | `7d8c4bd` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): shipping, returns and secondary attribute nodes (batch 3) |
| 24 | `521483f` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): landing page, checkout, data quality, image and legal nodes |
| 25 | `cc2475f` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): delivery annotation and business identity nodes |
| 26 | `a3f7f30` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): corpus at the 400-page cap (depth 2 reached) |
| 27 | `211dd59` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): shipping and returns settings and how-to-fix nodes |
| 28 | `de11136` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): shipping/returns settings, how-to-fix, CSS, data-source and promotions nodes |
| 29 | `f3869ff` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): data source, file format and account-conflict nodes |
| 30 | `ffee829` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): local inventory policy and automated discount nodes |
| 31 | `83c9f13` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat(kb): product-data guidance, crawl, annotation and target-country nodes — graph at full corpus |
| 32 | `e0f3800` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat: juniper-lane audit against the full 1,955-node graph; policy map at full scope |
| 33 | `4c74eda` | 2026-11-02 | human + agent (Claude Fable 5.1) | fix: review findings — content hash ignores page noise, crawl keeps needs_review, feed attribute rules decided in Python, shared hand-off context, empty feed/join and unparsed nav handling, ignore rules |
| 34 | `b08667c` | 2026-11-02 | human + agent (Claude Fable 5.1) | feat: juniper-lane run re-walked with feed-attribute rules owned by Python |
| 35 | `de17269` | 2026-11-02 | human + agent (Claude Fable 5.1) | Merge feat/skill-build: merchant-center-policy-audit skill |
| 36 | `f96cb1e` | 2026-11-02 | human + agent (Claude Fable 5.1) | fix(run): privacy data-sale verdict corrected (page states no sale) |
