# Frenchy Fab — AEO master doc

_Generated 2026-12-24 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/frenchyfab.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 86/100 over 133 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 140 sitemap URLs · AI tokens blocked in robots.txt: Applebot-Extended · llms.txt 200
- Open actions: 14
- Google index: 33/140 sitemap URLs indexed (24%) · 34 crawled-not-indexed · 42 discovered · 29 unknown (inspected 2026-12-21)
- Search Console 2026-11-21..2026-12-18: 0 clicks · 40 impressions · position 31.4 · 0 findings (period-over-period (api))
- 90-day plan: +3492 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 157 | Stop bulk date changes: 31 of 125 posts (25%) on frenchyfab.com changed their sitemap date on 2026-12-22 without an engine save. Change a page's date only with  | quality | grouped | open | 2026-12-01 |  |
| 284 | put the URLs back in the sitemap on 14 page(s), e.g. https://frenchyfab.com/addressing-french-bulldog-stubbornness | crawler monitor | owner | open | 2026-12-08 |  |
| 231 | robots.txt on frenchyfab.com opts Applebot-Extended (140 of 140 sitemap paths) out: these tokens govern AI model training (Google-Extended also Gemini grounding | crawler monitor:robots | owner | open | 2026-12-04 |  |
| 314 | canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml) | entity audit | grouped | open | 2026-12-10 |  |
| 217 | set an og:image from the page, not the site logo on 50 new/updated page(s), e.g. /training-against-french-bulldog-guarding/ | publish-to-index | owner | open | 2026-12-03 |  |
| 149 | shorten the title on 3 new/updated page(s), e.g. /best-harness-for-french-bulldog-that-pulls/ | publish-to-index | owner | open | 2026-12-01 |  |
| 290 | shorten the meta description on 2 new/updated page(s), e.g. /what-do-french-bulldogs-usually-die-from/ | publish-to-index | owner | open | 2026-12-09 |  |
| 398 | add Article/BlogPosting schema on 2 new/updated page(s), e.g. /french-bulldog-training-hub/ | publish-to-index | owner | open | 2026-12-23 |  |
| 19 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /review-methodology/ | monetization | grouped | open | 2026-11-28 |  |
| 20 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /cost-of-owning-a-french-bulldog/ | monetization | grouped | open | 2026-11-28 |  |
| 352 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /best-pet-insurance-for-french-bulldogs/ | monetization | grouped | open | 2026-12-14 |  |
| 277 | check eligibility for Amazon Content Partners (contentpartners.amazon.com): Amazon's Amazonbot page says sites that allow Amazonbot in robots.txt may be eligibl | monetization | grouped | open | 2026-12-07 |  |
| 84 | concentrate: Google indexes 33 of 140 URLs (24%). Merge or noindex the weakest 2 (thin or low-scoring) and point internal links at the best 20 not-indexed pages | index:concentrate | owner | open | 2026-11-30 |  |
| 85 | 71 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to indexable URLs only | index:discovery | owner | open | 2026-11-30 |  |
| 108 | add internal links to 23 pages that need them (plan: data/links/frenchyfab.com.json) | links | owner | open | 2026-11-30 |  |
| 303 | Monetization: 4 page ideas to decide (an affiliate pick, ads or an opt-in) on frenchyfab.com | group:monetization | owner | open | 2026-12-10 |  |
| 330 | GA4 records no revenue: link AdSense or Ad Manager in GA4 (Admin > Product links) or send purchase / ad_impression events with value and currency; affiliate com | revenue | grouped | open | 2026-12-12 |  |
| 365 | Google is crawling the sitemap again: 44% of its URLs crawled within 30 days of inspection on 2026-12-24, against 19% on 2026-12-07: watch Search Console > Page | index:crawl_resumed | owner | open | 2026-12-21 |  |
| 376 | 2 pages Google last crawled with noindex or an error (2026-12-13 to 2026-12-13) are indexable now: get them recrawled (fresh sitemap lastmod, links from indexed | index:stale_verdicts | owner | open | 2026-12-21 |  |
| 377 | 15 of 140 published posts (11%) are live outside the sitemap; 4 of 15 sampled answer noindex (est. 4 noindexed, medium confidence): decide per group in the tria | index:noindex_live | grouped | open | 2026-12-21 |  |
| 380 | lift noindex (and list in the sitemap) on the 2 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them | triage:noindex | grouped | open | 2026-12-21 |  |
| 381 | decide on 13 live posts outside the sitemap with no search history, links or twin (scaled or legacy): 410 them, or keep them noindexed | triage:noindex | watch | open | 2026-12-21 |  |
| 393 | lift noindex (and list in the sitemap) on the 2 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them (one ask f | group:noindex | owner | open | 2026-12-22 |  |
| 222 | set an og:image on 1 new/updated page(s), e.g. /french-bulldog-product-hub/ | publish-to-index | owner | done | 2026-12-03 | 2026-12-22 |
| 83 | drop 3 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | watch | done | 2026-11-30 | 2026-12-14 |
| 223 | add a meta description on 1 new/updated page(s), e.g. /contact-us/ | publish-to-index | owner | done | 2026-12-03 | 2026-12-10 |
| 46 | add to llms.txt on 1 new/updated page(s), e.g. /french-bulldog-heat-cycle-guide/ | publish-to-index | owner | done | 2026-11-28 | 2026-12-09 |
| 188 | replace the intro on https://frenchyfab.com/french-bulldog-care-guide/ with the drafted answer to "French Bulldog Care Guide: Daily Health, Feeding, Grooming, T | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 189 | replace the intro on https://frenchyfab.com/blog/ with the drafted answer to "site:frenchyfab.com" | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 190 | replace the intro on https://frenchyfab.com/understanding-common-health-issues-in-french-bulldogs/ with the drafted answer to "French Bulldog Health Issues: Sym | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 221 | add Article/BlogPosting schema on 2 new/updated page(s), e.g. /french-bulldog-product-hub/ | publish-to-index | Eng | done | 2026-12-03 | 2026-12-03 |
| 148 | shorten the meta description on 3 new/updated page(s), e.g. /are-french-bulldogs-hypoallergenic/ | publish-to-index | Eng | done | 2026-12-01 | 2026-12-01 |
| 191 | replace the intro on https://frenchyfab.com/the-origins-of-the-french-bulldog-breed/ with the drafted answer to "French Bulldog History: Where the Breed Came Fr | docs pass | unassigned | done | 2026-12-01 | 2026-12-01 |
| 192 | replace the intro on https://frenchyfab.com/french-bulldog-vs-pug/ with the drafted answer to "French Bulldog vs Pug: Health, Temperament, Size, and Owner Fit" | docs pass | unassigned | done | 2026-12-01 | 2026-12-01 |
| 44 | add FAQPage schema on 21 new/updated page(s), e.g. /noise-fear-in-french-bulldogs/ | publish-to-index | Eng | done | 2026-11-28 | 2026-11-30 |
| 45 | shorten the meta description on 1 new/updated page(s), e.g. /french-bulldog-winter-care-bible/ | publish-to-index | Eng | done | 2026-11-28 | 2026-11-28 |

## Alert log

_Newest first. LOST NAME / LOST CITE / TAKEOVER / WIN / NEW SOURCE from the daily lost-citation alert._


## 90-day plan

Non-overlapping estimate: **+3492 organic clicks a month** across 23 pages after confidence haircuts. Arithmetic against a CTR curve, not a forecast.

**Days 1-30: stop the leaks** · Fixes that need no new content and pay back fastest.
- Add contextual links from strong pages to pages that need crawl and ranking help (driver: link /frenchie-homemade-dog-food-recipes/ from /french-bulldog-diet-for-seniors/)
  - link /frenchie-homemade-dog-food-recipes/ from /french-bulldog-diet-for-seniors/ · +787/mo adj. · 35% conf. · 1w
  - link /french-bulldog-sleeping-habits/ from /french-bulldog-exercise-requirements-and-tips/ · +636/mo adj. · 35% conf. · 1w
  - link /french-bulldog-genetic-testing-complete-guide/ from /french-bulldog-puppy-care/ · +557/mo adj. · 35% conf. · 1w
  - link /how-to-cut-french-bulldog-nails/ from /french-bulldog-tantrum-management/ · +521/mo adj. · 35% conf. · 1w

**Days 31-60: convert what already ranks** · Refreshes, consolidation and pages Google knows but skips.
- Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones (driver: Google is crawling the sitemap again: 31% of its URLs crawled within 30 days of inspection on 2026-12-21, agai)
  - Google is crawling the sitemap again: 31% of its URLs crawled within 30 days of inspection on 2026-12-21, against 19% on 2026-12-07: watch S · +0/mo adj. · 30% conf. · 2w
  - 2 pages Google last crawled with noindex or an error (2026-12-13 to 2026-12-13) are indexable now: get them recrawled (fresh sitemap lastmod · +0/mo adj. · 30% conf. · 2w
  - 71 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to  · +0/mo adj. · 30% conf. · 2w
  - 15 of 140 published posts (11%) are live outside the sitemap; 4 of 15 sampled answer noindex (est. 4 noindexed, medium confidence): decide p · +0/mo adj. · 30% conf. · 2w

**Days 61-90: compound** · Slower work started now so it lands in months 4 to 6.
  - concentrate: Google indexes 33 of 140 URLs (24%). Merge or noindex the weakest 2 (thin or low-scoring) and point internal links at the best  · +0/mo adj. · 30% conf. · 4w

**AI visibility** (not valued in clicks)
- #284 owner: put the URLs back in the sitemap on 14 page(s), e.g. https://frenchyfab.com/addressing-french-bulldog-stubbornness · P3 · est. +0 clicks/28d, None conf.
- #231 owner: robots.txt on frenchyfab.com opts Applebot-Extended (140 of 140 sitemap paths) out: these tokens govern AI model training (Google-Extended a · P3 · unvalued
- #303 owner: Monetization: 4 page ideas to decide (an affiliate pick, ads or an opt-in) on frenchyfab.com · P3 · unvalued

**Search hygiene** (not valued in clicks)
- #217 owner: set an og:image from the page, not the site logo on 7 new/updated page(s), e.g. /training-against-french-bulldog-guarding/ · P4 · est. 7 pages, None conf.
- #149 owner: shorten the title on 4 new/updated page(s), e.g. /best-harness-for-french-bulldog-that-pulls/ · P4 · est. 4 pages, None conf.
- #290 owner: shorten the meta description on 3 new/updated page(s), e.g. /what-do-french-bulldogs-usually-die-from/ · P4 · est. 3 pages, None conf.

## Crawler change history

- 2026-12-21 · 0 regressions · 1 fixes
  - FIX https://frenchyfab.com/robots.txt ·  · robots.txt allows Google-Extended again
- 2026-12-19 · 14 regressions · 0 fixes
  - REGRESSION https://frenchyfab.com/addressing-french-bulldog-stubbornness ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/baby-proofing-your-home-for-a-french-bulldog-puppy ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-dietary-supplements-guide ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-exercise-needs-and-activities ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-feeding-guide ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-health-101-guide ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-health-and-wellness ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-off-leash-training ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-social-interaction-training ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-stress-signs-fixes ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-training-essentials ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/stopping-french-bulldog-destruction ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/understanding-common-health-issues-in-french-bulldogs ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/why-do-french-bulldogs-sleep-so-much ·  · dropped from the sitemap
- 2026-12-08 · 11 regressions · 0 fixes
  - REGRESSION https://frenchyfab.com/cookie-policy ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-names-2025-guide ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-skin-fold-yeast-infection ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-therapy-dogs ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/french-bulldog-vs-other-breeds-a-comparison ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/frenchie-asmr ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/privacy-policy ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/safe-human-foods-to-feed-your-french-bulldog ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/terms-and-conditions ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/travel-essentials-for-french-bulldog-owners ·  · dropped from the sitemap
  - REGRESSION https://frenchyfab.com/what-can-french-bulldogs-not-eat ·  · dropped from the sitemap

## Changelog

- 2026-12-23 published https://frenchyfab.com/french-bulldog-sleeping-habits/; indexing: GSC inspection queued for 2026-12-25; fixes: set an og:image from the page, not the site logo
- 2026-12-23 published https://frenchyfab.com/french-bulldog-reverse-sneezing-vs-choking/; indexing: GSC inspection queued for 2026-12-25; fixes: set an og:image from the page, not the site logo
- 2026-12-23 published https://frenchyfab.com/best-cooling-mat-for-french-bulldogs/; indexing: GSC inspection queued for 2026-12-25; fixes: set an og:image from the page, not the site logo
- 2026-12-23 published https://frenchyfab.com/french-bulldog-exercise-requirements-and-tips/; indexing: GSC inspection queued for 2026-12-25; fixes: set an og:image from the page, not the site logo
- 2026-12-23 published https://frenchyfab.com/creating-safe-environment-french-bulldog/; indexing: GSC inspection queued for 2026-12-25; fixes: set an og:image from the page, not the site logo
- 2026-12-23 published https://frenchyfab.com/best-harness-for-french-bulldog-that-pulls/; indexing: GSC inspection queued for 2026-12-25; fixes: shorten the title (79 chars); set an og:image from the page, not the site logo
- 2026-12-23 published https://frenchyfab.com/care-plan-quiz/; indexing: GSC inspection queued for 2026-12-25
- 2026-12-23 published https://frenchyfab.com/french-bulldog-training-hub/; indexing: GSC inspection queued for 2026-12-25; fixes: add Article/BlogPosting schema; set an og:image from the page, not the site logo
- 2026-12-23 GSC inspection of https://frenchyfab.com/: indexed
- 2026-12-23 rechecked https://frenchyfab.com/best-brushes-for-french-bulldogs/; re-check of an open row; fixes: set an og:image from the page, not the site logo
- 2026-12-23 rechecked https://frenchyfab.com/essential-vitamins-and-minerals-for-french-bulldogs/; re-check of an open row; fixes: set an og:image from the page, not the site logo
- 2026-12-23 rechecked https://frenchyfab.com/french-bulldog-vs-other-breeds-a-comparison/; re-check of an open row; fixes: set an og:image from the page, not the site logo
- 2026-12-23 rechecked https://frenchyfab.com/training-against-french-bulldog-guarding/; re-check of an open row; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/training-games-and-activities-for-french-bulldog-puppies/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-puppy-bond-guide/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/recall-training-teaching-your-french-bulldog-to-come-when-called/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/teaching-calmness-and-relaxation-to-your-energetic-french-bulldog/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-boundary-training/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/positive-reinforcement-techniques-for-training-french-bulldogs/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-exercise-requirements-and-tips/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/high-protein-diet-french-bulldogs-muscle-fat-energy/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-food-sensitivities-definitive-guide/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/grain-free-diet-french-bulldogs-safe-deadly/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/stop-french-bulldog-jumping-guide/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/calm-whiny-french-bulldog/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/managing-french-bulldog-hyperactivity/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-family-integration-protocol/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/digging-deterrents-for-french-bulldogs/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/territorial-french-bulldog-fix/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-hiking/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-rescue-and-adoption/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/nutritious-dog-food-toppers-french-bulldogs/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/recognizing-and-managing-arthritis-in-french-bulldogs/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/creating-safe-environment-french-bulldog/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/puppy-proofing-your-home-a-french-bulldog-owners-checklist/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-vet-check-ups-guide/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/promoting-mental-stimulation-for-french-bulldogs/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/agility-training-for-active-french-bulldogs/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-size-and-appearance-characteristics/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/how-long-can-french-bulldogs-be-left-alone/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-training-tips/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-diet-for-seniors/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/food-aggression-in-french-bulldogs/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/begging-deterrence-in-french-bulldogs/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-instagram-stars/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/french-bulldog-body-language-and-communication-style/; indexing: GSC inspection queued for 2026-12-24; fixes: set an og:image from the page, not the site logo
- 2026-12-22 published https://frenchyfab.com/; indexing: GSC inspection queued for 2026-12-23
- 2026-12-22 GSC inspection of https://frenchyfab.com/best-brushes-for-french-bulldogs/: Discovered - currently not indexed
- 2026-12-22 GSC inspection of https://frenchyfab.com/essential-vitamins-and-minerals-for-french-bulldogs/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://frenchyfab.com/french-bulldog-vs-other-breeds-a-comparison/: indexed
- 2026-12-22 GSC inspection of https://frenchyfab.com/training-against-french-bulldog-guarding/: Crawled - currently not indexed
- 2026-12-22 rechecked https://frenchyfab.com/are-french-bulldogs-hypoallergenic/; re-check of an open row; fixes: set an og:image from the page, not the site logo
- 2026-12-22 rechecked https://frenchyfab.com/best-cooling-mat-for-french-bulldogs/; re-check of an open row; fixes: set an og:image from the page, not the site logo
- 2026-12-22 rechecked https://frenchyfab.com/best-dog-food-for-french-bulldogs-with-sensitive-stomach/; re-check of an open row; fixes: set an og:image from the page, not the site logo
- 2026-12-22 rechecked https://frenchyfab.com/best-dog-foods-for-french-bulldogs/; re-check of an open row; fixes: shorten the title (71 chars); set an og:image from the page, not the site logo
- 2026-12-22 rechecked https://frenchyfab.com/best-harness-for-french-bulldog-that-pulls/; re-check of an open row; fixes: shorten the title (79 chars); set an og:image from the page, not the site logo
- 2026-12-22 rechecked https://frenchyfab.com/best-wipes-for-french-bulldog-skin-folds/; re-check of an open row; fixes: set an og:image from the page, not the site logo
- 2026-12-22 rechecked https://frenchyfab.com/french-bulldog-product-hub/; re-check of an open row; fixes: add Article/BlogPosting schema; set an og:image from the page, not the site logo
- 2026-12-22 rechecked https://frenchyfab.com/french-bulldog-winter-care-bible/; re-check of an open row; fixes: shorten the meta description (166 chars); set an og:image from the page, not the site logo
- 2026-12-22 rechecked https://frenchyfab.com/what-do-french-bulldogs-usually-die-from/; re-check of an open row; fixes: shorten the meta description (174 chars); set an og:image from the page, not the site logo
- 2026-12-21 rechecked https://frenchyfab.com/french-bulldog-genetic-testing-complete-guide/; re-check of an open row; fixes: shorten the title (82 chars); set an og:image from the page, not the site logo
- 2026-12-21 rechecked https://frenchyfab.com/french-bulldog-instagram-stars/; re-check of an open row; fixes: shorten the meta description (174 chars); set an og:image from the page, not the site logo
- 2026-12-20 published https://frenchyfab.com/training-against-french-bulldog-guarding/; indexing: GSC inspection queued for 2026-12-22; fixes: set an og:image from the page, not the site logo
- 2026-12-20 published https://frenchyfab.com/best-brushes-for-french-bulldogs/; indexing: GSC inspection queued for 2026-12-22; fixes: set an og:image from the page, not the site logo
- 2026-12-20 published https://frenchyfab.com/essential-vitamins-and-minerals-for-french-bulldogs/; indexing: GSC inspection queued for 2026-12-22; fixes: set an og:image from the page, not the site logo
- 2026-12-20 published https://frenchyfab.com/french-bulldog-vs-other-breeds-a-comparison/; indexing: GSC inspection queued for 2026-12-22; fixes: set an og:image from the page, not the site logo
- 2026-12-20 GSC inspection of https://frenchyfab.com/fluffy-french-bulldog-guide/: URL is unknown to Google
- 2026-12-20 GSC inspection of https://frenchyfab.com/french-bulldog-colors-guide/: Discovered - currently not indexed
- 2026-12-20 GSC inspection of https://frenchyfab.com/french-bulldog-health-problems-guide/: Crawled - currently not indexed
- 2026-12-20 GSC inspection of https://frenchyfab.com/french-bulldog-mixes-guide/: Crawled - currently not indexed
- 2026-12-19 published https://frenchyfab.com/french-bulldog-mixes-guide/; indexing: GSC inspection queued for 2026-12-20
- 2026-12-19 published https://frenchyfab.com/french-bulldog-health-problems-guide/; indexing: GSC inspection queued for 2026-12-20
- 2026-12-19 published https://frenchyfab.com/fluffy-french-bulldog-guide/; indexing: GSC inspection queued for 2026-12-20
- 2026-12-19 published https://frenchyfab.com/french-bulldog-colors-guide/; indexing: GSC inspection queued for 2026-12-20
- 2026-12-19 rechecked https://frenchyfab.com/are-french-bulldogs-hypoallergenic/; re-check of an open row; fixes: shorten the title (67 chars)
- 2026-12-19 rechecked https://frenchyfab.com/best-cooling-mat-for-french-bulldogs/; re-check of an open row; fixes: set an og:image from the page, not the site logo
- 2026-12-19 rechecked https://frenchyfab.com/best-dog-food-for-french-bulldogs-with-sensitive-stomach/; re-check of an open row; fixes: set an og:image from the page, not the site logo
- 2026-12-19 rechecked https://frenchyfab.com/best-dog-foods-for-french-bulldogs/; re-check of an open row; fixes: shorten the title (71 chars)
- 2026-12-19 rechecked https://frenchyfab.com/best-harness-for-french-bulldog-that-pulls/; re-check of an open row; fixes: shorten the title (79 chars)
- 2026-12-19 rechecked https://frenchyfab.com/best-wipes-for-french-bulldog-skin-folds/; re-check of an open row; fixes: set an og:image from the page, not the site logo
_… 290 older lines in data/sections/frenchyfab.com/_

## Entity audit

_Checked 2026-12-24. No entity block in sites.yaml: nothing compared._

Surfaces: https://frenchyfab.com/, https://frenchyfab.com/about-us/, https://www.instagram.com/frenchyfab1/, https://www.facebook.com/frenchyfab/, https://www.pinterest.com/myfrenchyfab/
Organization sameAs: https://www.instagram.com/frenchyfab1/, https://www.facebook.com/frenchyfab/, https://www.pinterest.com/myfrenchyfab/

## Comparison gaps

_AI answer tracking is not used (owner decision): which competitors AI answers name is not measured. Your comparison, alternatives and review pages:_

| page | impressions | clicks | last changed | competitors named |
|---|---|---|---|---|
| https://frenchyfab.com/french-bulldog-vs-pug/ | 12.0 | 0.0 | 2026-11-30 | — |
| https://frenchyfab.com/review-methodology/ | 8.0 | 0.0 | 2026-09-24 | — |
| https://frenchyfab.com/french-bulldog-reverse-sneezing-vs-choking/ | 1.0 | 0.0 | 2026-12-23 | — |
| https://frenchyfab.com/french-bulldog-vs-other-breeds-a-comparison/ | 1.0 | 0.0 | 2026-12-20 | — |

## Weekly results

- 2026-12-13–2026-12-19 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 40.0}
- 2026-12-06–2026-12-12 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 40.0}
- 2026-11-29–2026-12-05 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 65.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 8.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 8.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 8.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 3.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 3.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 3.0}
- 2026-11-15–2026-11-21 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 9.0}

## Reddit log

- 2026-12-24 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit refused unauthenticated reads (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-23 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit blocked unauthenticated reads on 2026-12-17 (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-22 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit blocked unauthenticated reads on 2026-12-17 (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-21 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit blocked unauthenticated reads on 2026-12-17 (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-18 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit blocked unauthenticated reads on 2026-12-17 (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-17 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit refused unauthenticated reads (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-16 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit blocked unauthenticated reads on 2026-12-10 (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-15 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit blocked unauthenticated reads on 2026-12-10 (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-14 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit blocked unauthenticated reads on 2026-12-10 (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-11 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit blocked unauthenticated reads on 2026-12-10 (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-10 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit refused unauthenticated reads (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-09 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)
- 2026-12-08 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)
- 2026-12-07 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)
- 2026-12-04 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)
- 2026-12-03 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)
- 2026-12-02 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)
- 2026-12-01 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)
- 2026-11-30 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)
- 2026-11-30 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)
- 2026-11-30 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)
- 2026-11-30 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)
- 2026-11-30 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)
- 2026-11-30 · suggested: none · cited threads this week: 0 · fresh-target research skipped: no approved Reddit API access (REDDIT_CLIENT_ID/SECRET)

## Cited Reddit threads (weekly)

_Week to 2026-12-24_

## Docs answerability

Latest pass: [answerability-2026-12](../data/sections/frenchyfab.com/answerability-2026-12.md)

### Reviewed

- https://frenchyfab.com/bite-prevention-in-french-bulldogs
- https://frenchyfab.com/blog
- https://frenchyfab.com/can-french-bulldogs-swim-and-should-they-guide
- https://frenchyfab.com/common-french-bulldog-breathing-issues
- https://frenchyfab.com/complete-guide-french-bulldog-nutrition
- https://frenchyfab.com/french-bulldog-behavior-issues-guide
- https://frenchyfab.com/french-bulldog-care-guide
- https://frenchyfab.com/french-bulldog-drooling-guide
- https://frenchyfab.com/french-bulldog-heat-cycle-guide
- https://frenchyfab.com/french-bulldog-hydration-tips
- https://frenchyfab.com/french-bulldog-labor-whelping-guide
- https://frenchyfab.com/french-bulldog-mixes-guide
- https://frenchyfab.com/french-bulldog-sleeping-habits
- https://frenchyfab.com/french-bulldog-tail-pocket-infections-guide
- https://frenchyfab.com/french-bulldog-vs-pug
- https://frenchyfab.com/french-bulldog-weight-guide
- https://frenchyfab.com/grooming-your-french-bulldog-complete-guide
- https://frenchyfab.com/homemade-dog-treat-recipes-french-bulldogs
- https://frenchyfab.com/the-origins-of-the-french-bulldog-breed
- https://frenchyfab.com/understanding-common-health-issues-in-french-bulldogs
