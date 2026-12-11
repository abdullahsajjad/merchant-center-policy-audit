# Check methods

One section per `check_type`. Each requirement node carries `check_type` and `check_params`
matching the schema here. `scripts/kb_extract.py` validates nodes against the same schemas
(`CHECK_SCHEMAS`), so this file and that dict must agree.

Owner column: **python** means `scripts/checks.py` decides the verdict from `facts.json`
(and the feed when given). **claude** means the verdict is decided by Claude during the
skill run, from the facts packet that `audit.py` writes to `pending-claude.json`.

Evidence rule for every type: at least one `{"url": ..., "quote": ...}` or
`{"url": ..., "observation": ...}`. A quote is copied from the page text (up to 160
characters around the match). An observation is a plain sentence about what was seen.

## Page roles

`home, header_nav, footer_nav, shipping, returns, privacy, terms, contact, about, faq,
checkout, cart, product, category, blog, other_policy`. `site_crawl.py` assigns them; `facts.py`
exposes `policy_texts[role]`.

## Applicability vocabulary (`applies_when`)

`sells_physical_goods, offers_local_pickup, sells_apparel, has_gtins, multiple_locales,
business_profile_linked, uses_buy_on_google, ships_internationally, sells_regulated_goods,
has_subscriptions, has_customer_reviews, uses_third_party_platform, runs_shopping_ads,
uses_free_listings, sells_digital_goods`.

A node runs unless every key in its `applies_when` is present in the confirmed conditions
and at least one value differs. Unknown conditions never skip a node.

---

## page_exists — python
`{"page_role": "<role>"}`
Met when a page with that role was selected and returned HTTP 200 with more than 40 words.
Evidence: the page URL and its title.

## link_in_footer_or_nav — python
`{"page_role": "<role>", "location": "footer|header|any"}`
Met when a link to a page of that role appears in the footer (or header, or either) of the
home page and of at least one product page. Evidence: link text and href.

## text_present — python
`{"page_role": "<role>" | "url_pattern": "<regex>", "patterns": ["<regex>", ...], "all_required": true|false}`
Regexes are case-insensitive and run against the page's text. `all_required` true means
every pattern must match; false means any. Evidence: the matched window per pattern.
Not met lists the patterns that failed.

## values_match — python
`{"left": "<source>", "right": "<source>", "tolerance": 0, "sample": "feed_items|policy_pages"}`
Sources: `feed.price, feed.sale_price, feed.availability, feed.title, feed.brand,
page.price, page.availability, page.title, page.brand, site.shipping_cost,
checkout.shipping_cost, site.return_window_days, mc.return_window_days, site.free_shipping_threshold`.
With `feed_items`, every joined item is compared; not met lists up to 10 mismatching
product URLs. Without a feed, `cannot_verify` with note `supply the feed`. `mc.*` sources are
account-side and always `cannot_verify` from the site; the note names the Merchant Center
setting to compare by hand.

## contact_consistency — python
`{"fields": ["phone", "email", "address"], "pages": ["contact", "about", "footer_nav", "terms", "privacy"]}`
Met when every listed field has at most one distinct value across the listed roles (phone
compared digits-only, email lower-cased, address compared on street number + postcode).
Evidence: each distinct value with the URLs it appears on.

## https_valid — python
`{}`
Met when every selected page was served over HTTPS with no HTTP (mixed) image or script
URLs in its HTML. Evidence: the list of offending URLs when not met.

## claims_absent — python first, then claude
`{"family": "health|energy|guarantee|superlative|material|certification|impersonation", "scope": "products|all"}`
`impersonation` covers brand-mimicry wording such as replica, dupe, inspired by, designer-style.
Python runs the regex family over the selected pages (products only, or all) and records
every hit with a context window. Any hit makes the preliminary verdict `not_met` with note
`needs_claude_review`; Claude reads each hit and either confirms (false or unverifiable
claim) or clears it (substantiated, for example a material claim backed by a product
attribute and the page states the plating). Claude's verdict replaces the preliminary one.

## image_origin — claude
`{"sample": 10}`
Claude looks at the product sample's main images (dimensions, file names, visual style,
watermarks, duplicate images across products) and decides whether they look like the
merchant's own photos or supplier/stock images. Not met when a majority of the sample is
supplier imagery. Evidence: the image URLs and the observation per image.

## checkout_flow — claude
`{"steps": ["add_to_cart", "cart_editable", "guest_checkout", "payment_methods_visible", "shipping_cost_before_payment", "order_confirmation"]}`
Claude checks the cart and checkout page markdown and, when a browser is available, walks
the flow with a test item and records what each step showed. Steps that cannot be exercised
without paying are `cannot_verify` with the manual step named.

## account_setting — claude (manual)
`{"setting": "<Merchant Center path, e.g. Business information > Address>"}`
Always `cannot_verify` from the site in v1. The report prints the setting to compare and the
site value found, so the operator can check it in Merchant Center.

## manual — claude
`{"instruction": "<what to do and what counts as met>"}`
For requirements that have no mechanical form. Claude decides when the facts allow it;
otherwise `cannot_verify` with the instruction in the report.
