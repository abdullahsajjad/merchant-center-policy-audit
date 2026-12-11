# Policy map (full corpus, 2 Nov 2026)

Corpus: 400 pages (6 seeds, 46 at depth 1, 348 at depth 2; the 400-page cap stopped the crawl before depth 3; 375 in-scope links are recorded in `kb/index.json` under `capped`).
Graph: 1955 requirement nodes from 279 pages; 121 pages carry `no_requirements_because`.
Severity: {'account-suspending': 319, 'warning': 684, 'item-disapproving': 952}. Check types: {'manual': 1503, 'page_exists': 25, 'checkout_flow': 27, 'text_present': 48, 'account_setting': 279, 'claims_absent': 14, 'link_in_footer_or_nav': 16, 'https_valid': 4, 'values_match': 36, 'contact_consistency': 2, 'image_origin': 1}.

## Suspension reasons → policies

- **Linked account suspension** (`linked-account`) ← `linked-account` — nodes tagged: 5
- **Business Profile suspended** (`business-profile-suspended`) ← `business-profile` — nodes tagged: 72
- **Shopping ads and listings policies** (`shopping-ads-policies`) ← `shopping-ads-policies` — nodes tagged: 35
- **Building trust with your customers** (`building-trust`) ← `building-trust` — nodes tagged: 7
- **Free listings** (`free-listings`) ← `free-listings` — nodes tagged: 33
- **Checkout incomplete** (`checkout-incomplete`) ← `checkout-incomplete`, `checkout-requirements` — nodes tagged: 35
- **Sexual content** (`sexual-content`) ← `sexual-content` — nodes tagged: 8
- **Legal requirements** (`ads-legal-requirements`) ← `ads-legal-requirements` — nodes tagged: 7
- **Free and fast shipping annotations** (`shipping-annotations`) ← `shipping-annotations` — nodes tagged: 44
- **Business identity attributes** (`business-identity`) ← `business-identity` — nodes tagged: 2
- **Account setup** (`account-setup`) ← `shipping-settings`, `return-policy-settings` — nodes tagged: 126
- **Abuse of network** (`abuse-of-network`) ← `abuse-of-network` — nodes tagged: 3
- **Core Web Vitals** (`core-web-vitals`) ← `core-web-vitals` — nodes tagged: 5
- **AI content labels** (`ai-content-labels`) ← `ai-content-labels` — nodes tagged: 2
- **Fast badges** (`fast-badges`) ← `fast-badges` — nodes tagged: 5
- **Data sources** (`data-sources`) ← `data-sources` — nodes tagged: 7
- **Comparison Shopping Services** (`comparison-shopping-services`) ← `comparison-shopping-services` — nodes tagged: 4
- **Promotions** (`promotions`) ← `promotions` — nodes tagged: 18
- **Product data violations** (`product-data-violations`) ← `landing-page-requirements`, `data-quality`, `image-requirements`, `structured-data`, `data-sources` — nodes tagged: 1250
- **Local inventory policy violation** (`local-inventory-policy-violation`) ← `local-inventory-policies`, `local-inventory` — nodes tagged: 82
- **Annotations** (`annotations`) ← `annotations` — nodes tagged: 10
- **Target countries** (`target-countries`) ← `target-countries` — nodes tagged: 3
- **Misrepresentation** (`misrepresentation`) ← `misrepresentation` — nodes tagged: 190

## Policies → nodes and source pages

- `product-data-specification` (merchant-requirements): 805 nodes from 101 page(s) — https://support.google.com/merchants/answer/7052112?hl=en
- `shipping-settings` (merchant-requirements): 103 nodes from 39 page(s) — https://support.google.com/merchants/answer/12577710?hl=en
- `data-quality` (merchant-requirements): 101 nodes from 11 page(s) — https://support.google.com/merchants/answer/188489?hl=en
- `misrepresentation` (shopping-ads): 88 nodes from 6 page(s) — https://support.google.com/merchants/answer/6150127?hl=en
- `data-sources` (merchant-requirements): 85 nodes from 22 page(s) — https://support.google.com/merchants/answer/14991445?hl=en
- `business-profile` (business-profile): 72 nodes from 4 page(s) — https://support.google.com/business/answer/3038177?hl=en
- `local-inventory` (merchant-requirements): 64 nodes from 12 page(s) — https://support.google.com/merchants/answer/14615117?hl=en
- `account-setup` (merchant-requirements): 63 nodes from 20 page(s) — https://support.google.com/merchants/answer/14286818?hl=en
- `landing-page-requirements` (merchant-requirements): 55 nodes from 5 page(s) — https://support.google.com/merchants/answer/4752265?hl=en
- `structured-data` (merchant-requirements): 51 nodes from 5 page(s) — https://support.google.com/merchants/answer/6069143?hl=en
- `shipping-annotations` (merchant-requirements): 51 nodes from 9 page(s) — https://support.google.com/merchants/answer/14264257?hl=en
- `shopping-ads-policies` (shopping-ads): 48 nodes from 4 page(s) — https://support.google.com/merchants/answer/6149970?hl=en
- `checkout-requirements` (merchant-requirements): 41 nodes from 1 page(s) — https://support.google.com/merchants/answer/9158778?hl=en
- `building-trust` (merchant-requirements): 38 nodes from 1 page(s) — https://support.google.com/merchants/answer/13693865?hl=en
- `free-listings` (free-listings): 33 nodes from 1 page(s) — https://support.google.com/merchants/answer/13889434?hl=en
- `return-policy-settings` (merchant-requirements): 33 nodes from 12 page(s) — https://support.google.com/merchants/answer/10220642?hl=en
- `automated-discounts` (merchant-requirements): 24 nodes from 7 page(s) — https://support.google.com/merchants/answer/15010391?hl=en
- `target-countries` (merchant-requirements): 24 nodes from 4 page(s) — https://support.google.com/merchants/answer/14991840?hl=en
- `image-requirements` (merchant-requirements): 18 nodes from 1 page(s) — https://support.google.com/adspolicy/answer/10347108?hl=en
- `unique-product-identifiers` (merchant-requirements): 18 nodes from 1 page(s) — https://support.google.com/merchants/answer/160161?hl=en
- `promotions` (merchant-requirements): 18 nodes from 1 page(s) — https://support.google.com/merchants/answer/13422697?hl=en
- `local-inventory-policies` (merchant-requirements): 18 nodes from 1 page(s) — https://support.google.com/merchants/answer/3271956?hl=en
- `checkout-incomplete` (shopping-ads): 16 nodes from 3 page(s) — https://support.google.com/merchants/answer/10249082?hl=en
- `customized-products` (merchant-requirements): 13 nodes from 1 page(s) — https://support.google.com/merchants/answer/7162856?hl=en
- `annotations` (merchant-requirements): 10 nodes from 2 page(s) — https://support.google.com/merchants/answer/9017019?hl=en
- `top-quality-store` (merchant-requirements): 9 nodes from 1 page(s) — https://support.google.com/merchants/answer/15345175?hl=en
- `sexual-content` (shopping-ads): 8 nodes from 1 page(s) — https://support.google.com/merchants/answer/6150138?hl=en
- `comparison-shopping-services` (shopping-ads): 7 nodes from 6 page(s) — https://support.google.com/merchants/topic/12652782?hl=en
- `ads-legal-requirements` (ads-policy): 7 nodes from 1 page(s) — https://support.google.com/adspolicy/answer/6023676?hl=en
- `supported-languages-currencies` (merchant-requirements): 6 nodes from 1 page(s) — https://support.google.com/merchants/answer/160637?hl=en
- `linked-account` (merchant-requirements): 5 nodes from 4 page(s) — https://support.google.com/merchants/answer/13030286?hl=en
- `core-web-vitals` (merchant-requirements): 5 nodes from 1 page(s) — https://support.google.com/merchants/answer/14295874?hl=en
- `fast-badges` (merchant-requirements): 5 nodes from 1 page(s) — https://support.google.com/merchants/answer/15305985?hl=en
- `business-identity` (merchant-requirements): 3 nodes from 1 page(s) — https://support.google.com/merchants/answer/12564247?hl=en
- `inaccurate-shipping-costs` (shopping-ads): 3 nodes from 1 page(s) — https://support.google.com/merchants/answer/10248678?hl=en
- `abuse-of-network` (shopping-ads): 3 nodes from 1 page(s) — https://support.google.com/merchants/answer/13640286?hl=en
- `loyalty-program` (merchant-requirements): 2 nodes from 1 page(s) — https://support.google.com/merchants/answer/17303094?hl=en
- `ai-content-labels` (merchant-requirements): 2 nodes from 1 page(s) — https://support.google.com/merchants/answer/17231950?hl=en

## Requirement families (where to look in the graph)

- Business identity and transparency: req-6150127-003..014, req-13585221-*, req-13693865-001..007, req-14286818-*, req-13661344-*, req-12159159-*, req-12564247-*.
- Policy pages (Shipping, Returns, Privacy, Terms, Contact, About): req-6150127-026..037, req-6149970-014..017, req-13693865-008..030, req-14011730-*, req-4752265-*.
- Checkout: req-10249082-*, req-9158778-*, req-12756116-024, req-9978319-*.
- Product data accuracy (feed vs page): req-6150127-022..024/040, req-13585221-011..014, req-7052112-*, every `merchants-answer-63244xx` attribute page.
- Claims and content: req-6150127-045..051, req-6149970-002..006/021..031, req-6150138-*, adspolicy req-6023676-*.
- Images: req-6150127-043/044, req-7052112-012..017, req-6324350-*, req-6324370-*, adspolicy req-10347108-*.
- Shipping and returns settings: req-7052112-066..070, req-12577710-*, req-6324484-*, req-15449142-*, req-17081382-*, How-to-fix pages req-124xxxxx/req-171xxxxx.
- Account side: req-13585221-002/015, req-13030286-*, req-12499498-*, req-11586344-*, req-12159158-*, req-10488563-*, req-17154671-*, req-17158056-*.
- Business Profile and local inventory: req-3038177-*, req-4569145-*, req-9671854-*, req-9671576-*, req-3271956-*, req-146xxxxx in-store pages (all `applies_when offers_local_pickup` or `business_profile_linked`).
- Optional programmes (promotions, automated discounts, annotations, try-on, 3D, loyalty, CSS): warning nodes whose instruction starts with 'Only when …'.

## Known gaps

- Depth 3+ pages (375 in-scope links) are not crawled: raise `--cap` to extend.
- The Merchant Center Terms of Service page in the KB is a country index; the legal text itself is not in the corpus.
- 113 of the nodes carry a `source_quote` stitched from several sentences or a table row rather than one verbatim sentence (list: run the quote audit in the ledger notes).
- Most feed-attribute rules are `manual` because no `feed_field_matches` check type exists yet; a future check type would make ~40 of them mechanical.
