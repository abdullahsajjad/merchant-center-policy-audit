# Extraction guide (how Claude turns candidates into graph nodes)

Read this before reviewing any page in `kb/extract/`. The graph is only as good as this
step: a requirement that exists in Google's text but has no node is the first anti-goal in
the design.

## Files

- `kb/pages/<key>.md` — the page (front matter + markdown). Read the whole body.
- `kb/extract/<key>.candidates.json` — numbered candidate sentences grouped by section.
- `kb/extract/<key>.review.json` — what you write. Then run
  `scripts/kb_extract.py accept <key> kb/extract/<key>.review.json`.

## Review file

```json
{
  "page": "merchants-answer-6150127",
  "nodes": [ ...requirement nodes... ],
  "rejected": [ {"n": 7, "reason": "navigation list, not a rule"} ],
  "no_requirements_because": null
}
```

Every candidate number must appear either in some node's `from_candidates` or in
`rejected`. A node may cover several candidates; a candidate may feed several nodes. If the
page is a navigation or topic page with no requirement at all, leave `nodes` empty and set
`no_requirements_because`.

You are not limited to the candidates. If the page states a rule in a sentence the splitter
missed, add a node for it with `from_candidates: []` and quote it in `source_quote`.

## Node

```json
{
  "id": "req-6150127-012",
  "type": "requirement",
  "statement": "Returns policy must be clearly stated and easy to find on the website.",
  "paraphrase": "Add a Returns page, link it in the footer, state the return window in days.",
  "severity": "account-suspending",
  "check_type": "text_present",
  "check_params": {"page_role": "returns", "patterns": ["\\b\\d+\\s*(days?|business days)\\b"], "all_required": true},
  "applies_when": {"sells_physical_goods": true},
  "evidence_needed": "quote from the returns page stating the window",
  "fix_template": "Add the return window in days to the Returns page and link it from the footer menu",
  "source_page": "merchants-answer-6150127",
  "source_quote": "…exact sentence from the page…",
  "source_anchor": "#unreliable",
  "from_candidates": [12, 13],
  "parent": "req-6150127-010",
  "policy": "misrepresentation",
  "suspension_reason": "Misrepresentation",
  "same_as": [],
  "depends_on": []
}
```

- `id`: `req-<answer id>-<three digits>`, numbered in page order. Never reuse an id.
- `statement`: Google's words, lightly trimmed to one sentence. No paraphrase here.
- `paraphrase`: what a WordPress/WooCommerce builder must do or avoid. Name the surface:
  page, footer menu, checkout block, product attribute, feed field, image.
- `severity`: policy pages that cause account suspension (Misrepresentation, Checkout
  incomplete, Linked account, Business Profile, Untrustworthy promotions) →
  `account-suspending`; product data specification rows and image requirements →
  `item-disapproving`; recommendations, "best practice", "we suggest" → `warning`.
- `check_type` and `check_params`: pick the most mechanical type that can really decide it
  (see `check-methods.md`). Use `manual` only when nothing else fits, and then write the
  instruction so someone else can perform it.
- `applies_when`: only keys from the vocabulary in `check-methods.md`. Empty object means
  it always applies.
- `fix_template`: imperative, one or two sentences, specific to the surface. The audit
  prints it for every `not_met` node; Claude may refine it with the evidence.
- `requires_feed_attribute` (optional): the feed attribute name a rule only applies to when
  that attribute is submitted (`"warranty"`, `"sale_price"`). `audit.py` then settles the node
  from the feed without a judgment pass. Use it on every "Only when the attribute is
  submitted" rule of an attribute specification page.
- `parent`: the headline rule this condition belongs to, when there is one. Create the
  headline as its own node first (it may have `check_type: manual` with an instruction
  like "derived from children") and give the conditions `parent` pointing at it.

## Granularity

One node per independently checkable condition. A sentence like "Your contact page must
show a phone number, an email address and a physical address" becomes a parent plus three
children (`text_present` on `contact` with a phone regex, an email regex, an address
regex). A table produces one node per row that states a condition. A numbered "how to fix"
step that only says "request a review" is not a requirement; reject it with a reason.

Do not create nodes for:
- examples that illustrate a rule already captured (reject with "example of req-…");
- navigation lists, "On this page", "Learn more" lines, feedback prompts;
- instructions to click around Merchant Center (those become `account_setting` nodes only
  when they describe a setting that must hold, not a procedure).

## Policies and suspension reasons

`accept` merges `policies` and `suspension_reasons` from the review file when present:

```json
"policies": [{"id": "misrepresentation", "name": "Misrepresentation", "url": "https://support.google.com/merchants/answer/6150127?hl=en", "family": "shopping-ads"}],
"suspension_reasons": [{"id": "misrepresentation", "name": "Misrepresentation", "policies": ["misrepresentation"]}]
```

Families: `shopping-ads | free-listings | merchant-requirements | ads-policy | business-profile`.

## Duplicates across pages

When a later page states a rule already in the graph, still create the node (the page must
be covered) and set `same_as: ["req-…"]` pointing at the first one. The audit runs the
first and copies the verdict to the rest.

## Persistence

One review file per page. Run `accept` after each page. `kb_extract.py status` shows what
is left. Do not stop while `pending` is non-empty: the audit refuses to run on a
half-reviewed graph.
