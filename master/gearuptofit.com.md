# GearUpToFit — AEO master doc

_Generated 2026-12-22 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/gearuptofit.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 78/100 over 501 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 526 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 22
- Google index: 1/723 sitemap URLs indexed (0%) · 56 crawled-not-indexed · 0 discovered · 666 unknown (inspected 2026-12-21)
- Search Console 2026-11-21..2026-12-18: 3 clicks · 22 impressions · position 16.4 · 0 findings (period-over-period (api))
- 90-day plan: +0 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 151 | Stop bulk date changes: 257 of 398 posts (65%) on gearuptofit.com changed their sitemap date on 2026-12-18 without an engine save. Change a page's date only wit | quality | grouped | open | 2026-12-01 |  |
| 27 | shorten the title on 385 new/updated page(s), e.g. /weight-loss/lose-20-pounds-in-a-month-diet-plan-free/ | publish-to-index | owner | open | 2026-11-28 |  |
| 1 | drop "/ GearUpToFit" from the SEO title template (fixes 345 titles over 65 characters at once) | seo:template | owner | open | 2026-11-28 |  |
| 291 | put the URLs back in the sitemap on 229 page(s), e.g. https://gearuptofit.com/watch-match/compare/amazfit-active-2-vs-apple-watch-se-3 | crawler monitor | owner | open | 2026-12-10 |  |
| 366 | restore the full HTML on 1 page(s), e.g. https://gearuptofit.com/watch-match/compare | crawler monitor | owner | open | 2026-12-21 |  |
| 385 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /watch-match/compare/garmin-forerunner-165-vs-garmin-forerunner-70 | monetization | grouped | open | 2026-12-21 |  |
| 232 | shorten the meta description on 10 new/updated page(s), e.g. /review/best-running-shoes-without-a-carbon-plate/ | publish-to-index | owner | open | 2026-12-04 |  |
| 12 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /running/cool-down-stretches-outdoor-running/ | monetization | grouped | open | 2026-11-28 |  |
| 309 | canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml) | entity audit | grouped | open | 2026-12-10 |  |
| 348 | add a relevant affiliate recommendation, display ads or an email opt-in on /fitness/10-health-benefits-of-wearing-a-fitness-tracker/ | monetization | grouped | open | 2026-12-14 |  |
| 349 | put the top pick next to the answer on /fitness/low-impact-workout/ | monetization | grouped | open | 2026-12-14 |  |
| 138 | add internal links to 66 pages that need them (plan: data/links/gearuptofit.com.json) | links | owner | open | 2026-12-01 |  |
| 30 | fix broken internal link on 4 new/updated page(s), e.g. /running/running-is-the-most-convenient-form-of-exercise/ | publish-to-index | owner | open | 2026-11-28 |  |
| 220 | use exactly one H1 on 2 new/updated page(s), e.g. /fitness-and-health-calculators/sleep-efficiency-calculator/ | publish-to-index | owner | open | 2026-12-03 |  |
| 233 | add a meta description on 1 new/updated page(s), e.g. /running/running-pace-calculator/ | publish-to-index | owner | open | 2026-12-04 |  |
| 395 | add Article/BlogPosting schema on 1 new/updated page(s), e.g. /calculators/ | publish-to-index | agent | open | 2026-12-22 |  |
| 137 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /fitness/the-best-sports-to-play-for-a-good-workout/ | monetization | grouped | open | 2026-11-30 |  |
| 369 | add a specific answer for these 6 questions to /health/supplements/ranking-the-best-over-the-counter-weight-loss-pills/, inside the sections that cover them: "z | seo:questions | watch | open | 2026-12-21 |  |
| 370 | add a specific answer for these 2 questions to /watch-match/compare/garmin-forerunner-165-vs-garmin-forerunner-70, inside the sections that cover them: "garmin  | seo:questions | watch | open | 2026-12-21 |  |
| 338 | add a specific answer for these 3 questions to /nutrition/glycogen-metabolism/, inside the sections that cover them: "how does glycogen act as an energy source" | seo:questions | watch | open | 2026-12-14 |  |
| 75 | drop 4 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | watch | open | 2026-11-30 |  |
| 271 | check eligibility for Amazon Content Partners (contentpartners.amazon.com): Amazon's Amazonbot page says sites that allow Amazonbot in robots.txt may be eligibl | monetization | grouped | open | 2026-12-07 |  |
| 117 | Bing indexes 84,501 URLs but the sitemap lists 747: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each patter | bing:bing_bloat | watch | open | 2026-11-30 |  |
| 254 | 1 of 723 sitemap URLs indexed; Google crawled 6 of them within 30 days; no manual action or security issue as of 2026-12-04. Cause: most likely an algorithmic q | index:site_suppression | watch | open | 2026-12-07 |  |
| 255 | 727 of 1169 published posts (62%) are live outside the sitemap; 20 of 20 sampled answer noindex (est. 727 noindexed, medium confidence); 30 sampled indexable pa | index:noindex_live | grouped | open | 2026-12-07 |  |
| 260 | 11 pages earn Bing clicks but are missing from the sitemap: add the ones that should rank, so Google discovers them too | bing:bing_outside_sitemap | grouped | open | 2026-12-07 |  |
| 261 | lift noindex (and list in the sitemap) on the 13 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them | triage:noindex | grouped | open | 2026-12-07 |  |
| 262 | 301-merge 28 live posts outside the sitemap into the sitemap page with the same slug topic, after checking each pair | triage:noindex | owner | open | 2026-12-07 |  |
| 263 | decide on 686 live posts outside the sitemap with no search history, links or twin (scaled or legacy): 410 them, or keep them noindexed | triage:noindex | watch | open | 2026-12-07 |  |
| 294 | Monetization: 6 page ideas to decide (an affiliate pick, ads or an opt-in) on gearuptofit.com | group:monetization | owner | open | 2026-12-10 |  |
| 319 | Canonical brand facts for 9 sites (an entity block in sites.yaml: description, founder, founding_year, sameAs): only you know them; the entity audit compares no | group:entity-facts | owner | open | 2026-12-10 |  |
| 321 | lift noindex (and list in the sitemap) on the 13 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them (one ask  | group:noindex | owner | open | 2026-12-10 |  |
| 325 | GA4 records no revenue: link AdSense or Ad Manager in GA4 (Admin > Product links) or send purchase / ad_impression events with value and currency; affiliate com | revenue | grouped | open | 2026-12-12 |  |
| 333 | Revenue tracking in GA4 on 8 sites: GA4 records no revenue (no AdSense / Ad Manager link, no purchase or ad_impression events with value); only you can set this | group:revenue-tracking | owner | open | 2026-12-12 |  |
| 11 | add a relevant affiliate recommendation, display ads or an email opt-in on /shoe-finder/ | monetization | owner | done | 2026-11-28 | 2026-12-21 |
| 339 | add a specific answer for these 2 questions to /review/garmin-forerunner-165/, inside the sections that cover them: "garmin forerunner 70 vs 165"; "garmin forer | seo:questions | watch | done | 2026-12-14 | 2026-12-21 |
| 241 | add a specific answer for these 9 questions to /health/supplements/ranking-the-best-over-the-counter-weight-loss-pills/, inside the sections that cover them: "b | seo:questions | watch | done | 2026-12-07 | 2026-12-14 |
| 270 | check the affiliate links still work and put the top pick next to the answer on /fitness/low-impact-workout/ | monetization | agent | done | 2026-12-07 | 2026-12-14 |
| 53 | set name on homepage schema to "GearUpToFit" | entity audit | owner | done | 2026-11-28 | 2026-12-10 |
| 142 | add to llms.txt on 3 new/updated page(s), e.g. /review/best-sports-watches-for-triathletes/ | publish-to-index | owner | done | 2026-12-01 | 2026-12-10 |
| 237 | add Article/BlogPosting schema on 2 new/updated page(s), e.g. / | publish-to-index | owner | done | 2026-12-05 | 2026-12-10 |
| 287 | set an og:image on 4 new/updated page(s), e.g. /review-methodology/testing-log/ | publish-to-index | owner | done | 2026-12-08 | 2026-12-10 |
| 288 | serve GPTBot the full page on 3 new/updated page(s), e.g. /fitness/what-are-resistance-bands-good-for/ | publish-to-index | agent | done | 2026-12-08 | 2026-12-10 |
| 293 | Blocked on gearuptofit.com: Code Snippets executes no snippets on gearuptofit.com (CODE_SNIPPETS_SAFE_MODE in wp-config.php or a code_snippets/execute_snippets  | group:helper | owner | done | 2026-12-10 | 2026-12-10 |
| 295 | lift noindex (and list in the sitemap) on the 8 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them (one ask f | group:noindex | owner | done | 2026-12-10 | 2026-12-10 |
| 318 | Canonical brand facts for 9 sites (an entity block in sites.yaml: description, founder, founding_year, sameAs): only you know them; the entity audit compares no | group:entity-facts | owner | done | 2026-12-10 | 2026-12-10 |
| 72 | 378 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to indexable URLs only | index:discovery | owner | done | 2026-11-30 | 2026-12-07 |
| 73 | concentrate: Google indexes 1 of 530 URLs (0%). Merge or noindex the weakest 25 (thin or low-scoring) and point internal links at the best 20 not-indexed pages | index:concentrate | owner | done | 2026-11-30 | 2026-12-07 |
| 123 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /fitness/fascia-release-methods/ | monetization | owner | done | 2026-11-30 | 2026-12-07 |
| 164 | replace the intro on https://gearuptofit.com/review/best-yoga-mats-for-beginners/ with the drafted answer to "7 Best Yoga Mats for Beginners 2026: Expert Grip G | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 165 | replace the intro on https://gearuptofit.com/review/best-budget-smartwatches-for-fitness-tracking/ with the drafted answer to "Best Budget Smartwatches for Fitn | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 166 | replace the intro on https://gearuptofit.com/weight-loss/ways-to-lose-weight-for-summer/ with the drafted answer to "How to Lose Weight for Summer: 10 Sustainab | docs pass | unassigned | done | 2026-12-01 | 2026-12-03 |
| 167 | replace the intro on https://gearuptofit.com/review/fastest-running-shoes-for-regular-runners/ with the drafted answer to "Fastest Running Shoes 2026: Speed Gui | docs pass | unassigned | done | 2026-12-01 | 2026-12-03 |
| 210 | shorten the meta description on 6 new/updated page(s), e.g. /health/supplements/ranking-the-best-pills-to-lose-belly-fat/ | publish-to-index | Eng | done | 2026-12-03 | 2026-12-03 |
| 163 | replace the intro on https://gearuptofit.com/running/ with the drafted answer to "Run smarter with training guides, shoe advice, pace tools, and gear reviews in | docs pass | unassigned | done | 2026-12-01 | 2026-12-02 |
| 143 | shorten the meta description on 2 new/updated page(s), e.g. /review/best-sports-watches-for-triathletes/ | publish-to-index | Eng | done | 2026-12-01 | 2026-12-01 |
| 28 | add FAQPage schema on 4 new/updated page(s), e.g. /fitness/how-to-do-hiit-on-rowing-machine/ | publish-to-index | Eng | done | 2026-11-28 | 2026-11-30 |
| 74 | Search Console reads 828 URLs from the sitemaps but 530 are content pages: drop feeds, tag/category and other non-content sitemaps from the index | index:sitemap_bloat | Eng | done | 2026-11-30 | 2026-11-30 |
| 140 | 21 posts have FAQPage markup in WordPress that never reaches the live page: find the plugin or theme setting that strips <script> from post content, e.g. https: | fix | owner | done | 2026-11-30 | 2026-11-30 |
| 29 | shorten the meta description on 1 new/updated page(s), e.g. /review/best-compression-boots/ | publish-to-index | Eng | done | 2026-11-28 | 2026-11-28 |

## Alert log

_Newest first. LOST NAME / LOST CITE / TAKEOVER / WIN / NEW SOURCE from the daily lost-citation alert._


## 90-day plan

Non-overlapping estimate: **+0 organic clicks a month** across 66 pages after confidence haircuts. Arithmetic against a CTR curve, not a forecast.

**Days 1-30: stop the leaks** · Fixes that need no new content and pay back fastest.
- Add contextual links from strong pages to pages that need crawl and ranking help (driver: link /review/amazfit-active-max/ from /review/best-budget-smartwatches-for-fitness-tracking/)
- Rewrite titles and descriptions where the position earns more clicks than the page gets (driver: drop "| GearUpToFit" from the SEO title template (fixes 345 titles over 65 characters at once))
  - drop 4 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages · +0/mo adj. · 50% conf. · 1w
  - Bing indexes 84,501 URLs but the sitemap lists 747: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or  · +0/mo adj. · 50% conf. · 1w
  - 11 pages earn Bing clicks but are missing from the sitemap: add the ones that should rank, so Google discovers them too · +0/mo adj. · 50% conf. · 1w
  - link /review/amazfit-active-max/ from /review/best-budget-smartwatches-for-fitness-tracking/ · +0/mo adj. · 35% conf. · 1w

**Days 31-60: convert what already ranks** · Refreshes, consolidation and pages Google knows but skips.
- Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones (driver: 1 of 723 sitemap URLs indexed; Google crawled 6 of them within 30 days; no manual action or security issue as )
  - 1 of 723 sitemap URLs indexed; Google crawled 6 of them within 30 days; no manual action or security issue as of 2026-12-04. Cause: most lik · +0/mo adj. · 30% conf. · 2w
  - 727 of 1169 published posts (62%) are live outside the sitemap; 20 of 20 sampled answer noindex (est. 727 noindexed, medium confidence); 30  · +0/mo adj. · 30% conf. · 2w

**Days 61-90: compound** · Slower work started now so it lands in months 4 to 6.

**AI visibility** (not valued in clicks)
- #366 owner: restore the full HTML on 1 page(s), e.g. https://gearuptofit.com/supplement-match/ · P3 · est. +0 clicks/28d, None conf.
- #291 owner: put the URLs back in the sitemap on 44 page(s), e.g. https://gearuptofit.com/beginner-running-guide · P3 · est. +0 clicks/28d, None conf.
- #319 owner: Canonical brand facts for 9 sites (an entity block in sites.yaml: description, founder, founding_year, sameAs): only you know them; the enti · P2 · est. +55 ai_sessions/28d, None conf.

**Search hygiene** (not valued in clicks)
- #27 owner: shorten the title on 381 new/updated page(s), e.g. /weight-loss/what-is-the-best-time-to-eat-flaxseed-for-weight-loss/ · P3 · est. 381 pages, None conf.
- #232 owner: shorten the meta description on 14 new/updated page(s), e.g. /review/nike-pegasus-trail-5/ · P3 · est. 14 pages, None conf.
- #30 owner: fix broken internal link on 9 new/updated page(s), e.g. /running/running-is-the-most-convenient-form-of-exercise/ · P4 · est. 9 pages, None conf.

## Crawler change history

- 2026-12-22 · 230 regressions · 0 fixes
  - REGRESSION https://gearuptofit.com/watch-match/compare · Googlebot · 160,000 → 58,000 bytes
  - REGRESSION https://gearuptofit.com/watch-match/compare/amazfit-active-2-vs-apple-watch-se-3 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/amazfit-bip-5-vs-amazfit-bip-6 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/amazfit-bip-5-vs-fitbit-charge-6 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/amazfit-cheetah-2-ultra-vs-garmin-forerunner-970 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/amazfit-t-rex-3-vs-amazfit-t-rex-dual-solar ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-se-2-vs-apple-watch-series-10 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-se-2-vs-apple-watch-series-11 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-se-2-vs-apple-watch-ultra-2 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-se-2-vs-apple-watch-ultra-3 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-se-2-vs-garmin-forerunner-165 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-se-2-vs-google-pixel-watch-3 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-se-2-vs-google-pixel-watch-4 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-se-2-vs-samsung-galaxy-watch-7 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-se-2-vs-samsung-galaxy-watch-8 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-se-2-vs-samsung-galaxy-watch-ultra ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-se-2-vs-samsung-galaxy-watch-ultra-2025 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-10-vs-apple-watch-ultra-2 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-10-vs-garmin-forerunner-265 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-10-vs-garmin-forerunner-965 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-10-vs-google-pixel-watch-3 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-10-vs-google-pixel-watch-4 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-10-vs-samsung-galaxy-watch-7 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-10-vs-samsung-galaxy-watch-8 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-10-vs-samsung-galaxy-watch-ultra ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-10-vs-samsung-galaxy-watch-ultra-2025 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-11-vs-apple-watch-ultra-3 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-11-vs-garmin-forerunner-570 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-11-vs-google-pixel-watch-3 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-11-vs-google-pixel-watch-4 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-11-vs-samsung-galaxy-watch-7 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-11-vs-samsung-galaxy-watch-8 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-11-vs-samsung-galaxy-watch-ultra ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-11-vs-samsung-galaxy-watch-ultra-2025 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-series-12-vs-google-pixel-watch-5 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-ultra-2-vs-google-pixel-watch-3 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-ultra-2-vs-google-pixel-watch-4 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-ultra-2-vs-samsung-galaxy-watch-7 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-ultra-2-vs-samsung-galaxy-watch-8 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-ultra-2-vs-samsung-galaxy-watch-ultra ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-ultra-2-vs-samsung-galaxy-watch-ultra-2025 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-ultra-3-vs-google-pixel-watch-3 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-ultra-3-vs-google-pixel-watch-4 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-ultra-3-vs-samsung-galaxy-watch-7 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-ultra-3-vs-samsung-galaxy-watch-8 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-ultra-3-vs-samsung-galaxy-watch-ultra ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/apple-watch-ultra-3-vs-samsung-galaxy-watch-ultra-2025 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/coros-apex-4-46mm-vs-garmin-fenix-8 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/coros-apex-4-46mm-vs-suunto-vertical-2 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-coros-vertix-2s ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-garmin-fenix-8 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-garmin-forerunner-265 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-garmin-forerunner-570 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-garmin-forerunner-965 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-garmin-forerunner-970 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-garmin-instinct-3 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-garmin-instinct-3-amoled ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-polar-vantage-v3 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-suunto-race ·  · dropped from the sitemap
_… 287 older lines in data/sections/gearuptofit.com/_

## Changelog

- 2026-12-22 published https://gearuptofit.com/fitness-and-health-calculators/calorie-counter-and-meal-planner/; indexing: GSC not inspected; fixes: shorten the title (84 chars)
- 2026-12-22 published https://gearuptofit.com/weight-loss/40-40-20-diet-meal-plans/; indexing: GSC inspection queued for 2026-12-10; fixes: shorten the title (71 chars)
- 2026-12-22 published https://gearuptofit.com/fitness/personalized-workout-plan/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (70 chars)
- 2026-12-22 published https://gearuptofit.com/fitness-and-health-calculators/daily-calories-burned-calculation-tool/; indexing: GSC URL is unknown to Google; fixes: shorten the title (76 chars)
- 2026-12-22 published https://gearuptofit.com/nutrition/best-foods-for-increasing-metabolism/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (72 chars)
- 2026-12-22 published https://gearuptofit.com/weight-loss/5-of-the-most-important-vitamins-that-help-with-weight-loss/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (79 chars)
- 2026-12-22 published https://gearuptofit.com/fitness/paleotraining-an-effective-training-method/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (73 chars)
- 2026-12-22 published https://gearuptofit.com/nutrition/eat-like-a-celebrity-and-dont-get-fat/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (82 chars)
- 2026-12-22 published https://gearuptofit.com/fitness/signs-youre-overdoing-cardio/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (75 chars)
- 2026-12-22 published https://gearuptofit.com/running/creatine-for-runners/; indexing: GSC inspection queued for 2026-12-22; fixes: shorten the title (73 chars)
- 2026-12-22 published https://gearuptofit.com/weight-loss/best-waist-trainer-for-weight-loss/; indexing: GSC inspection queued for 2026-12-20; fixes: shorten the title (73 chars)
- 2026-12-22 published https://gearuptofit.com/weight-loss/a-guide-to-calorie-cycling-for-weight-loss/; indexing: GSC inspection queued for 2026-12-20; fixes: shorten the title (76 chars)
- 2026-12-22 published https://gearuptofit.com/calculators/; indexing: GSC not inspected; fixes: add Article/BlogPosting schema
- 2026-12-22 published https://gearuptofit.com/running/; indexing: GSC inspection queued for 2026-12-20
- 2026-12-22 published https://gearuptofit.com/review/best-sports-watches-for-triathletes/; indexing: GSC inspection queued for 2026-12-18
- 2026-12-22 published https://gearuptofit.com/running/vo2-max-calculator/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-22 published https://gearuptofit.com/review/garmin-enduro-4-vs-enduro-3/; indexing: GSC inspection queued for 2026-12-19; fixes: shorten the title (86 chars)
- 2026-12-22 published https://gearuptofit.com/review/best-treadmills-for-home/; indexing: GSC inspection queued for 2026-12-20
- 2026-12-22 published https://gearuptofit.com/review/fastest-running-shoes-for-regular-runners/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (73 chars)
- 2026-12-22 published https://gearuptofit.com/review/best-running-shoes-without-a-carbon-plate/; indexing: GSC inspection queued for 2026-12-20; fixes: shorten the title (74 chars); shorten the meta description (169 chars)
- 2026-12-22 published https://gearuptofit.com/review/adidas-adizero-dropset-pro/; indexing: GSC inspection queued for 2026-12-20; fixes: shorten the title (72 chars)
- 2026-12-22 published https://gearuptofit.com/review/garmin-training-readiness-score-body-battery-recovery-fix/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (97 chars)
- 2026-12-22 published https://gearuptofit.com/review/nike-acg-pegasus-trail/; indexing: GSC inspection queued for 2026-12-20; fixes: shorten the title (106 chars)
- 2026-12-22 published https://gearuptofit.com/review/adidas-adizero-adios-pro-evo-3/; indexing: GSC Crawled - currently not indexed; fixes: shorten the title (89 chars)
- 2026-12-22 published https://gearuptofit.com/review/best-massage-guns-for-muscle-recovery/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (73 chars)
- 2026-12-22 published https://gearuptofit.com/review/amazfit-falcon/; indexing: GSC URL is unknown to Google; fixes: shorten the title (68 chars)
- 2026-12-22 published https://gearuptofit.com/review/hoka-speedgoat-7/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (69 chars)
- 2026-12-22 published https://gearuptofit.com/fitness/best-clothing-for-staying-active-in-hot-weather/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (74 chars)
- 2026-12-22 published https://gearuptofit.com/review/hoka-clifton-10/; indexing: GSC inspection queued for 2026-12-20; fixes: shorten the title (101 chars)
- 2026-12-22 published https://gearuptofit.com/review/best-electrolyte-powders-for-runners/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (105 chars)
- 2026-12-22 published https://gearuptofit.com/review/amazfit-t-rex-ultra-2/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (90 chars)
- 2026-12-22 published https://gearuptofit.com/review/asics-superblast-3/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (80 chars)
- 2026-12-22 published https://gearuptofit.com/review/saucony-endorphin-azura/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (75 chars)
- 2026-12-22 published https://gearuptofit.com/fitness-and-health-calculators/fat-loss-protein-calculator/; indexing: GSC not inspected; fixes: shorten the title (77 chars)
- 2026-12-22 published https://gearuptofit.com/review/suunto-vertical-2-2/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (81 chars)
- 2026-12-22 published https://gearuptofit.com/review/best-daily-running-shoes/; indexing: GSC inspection queued for 2026-12-17; fixes: shorten the title (70 chars)
- 2026-12-22 published https://gearuptofit.com/review/smartwatch-awards/; indexing: GSC URL is unknown to Google; fixes: shorten the title (93 chars)
- 2026-12-22 published https://gearuptofit.com/review/asics-gel-nimbus-28/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (73 chars); shorten the meta description (173 chars)
- 2026-12-22 published https://gearuptofit.com/review/new-balance-fresh-foam-x-more-v6/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (81 chars)
- 2026-12-22 published https://gearuptofit.com/review/coros-pace-4/; indexing: GSC inspection queued for 2026-12-23; fixes: shorten the title (74 chars)
- 2026-12-22 GSC inspection of https://gearuptofit.com/nutrition/high-calorie-healthy-foods/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/fitness/top-fitness-tips-and-advice-for-getting-in-shape-fast/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/running/beginner-outdoor-running-plan/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/fitness/biggest-fitness-trends/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/review/adidas-ultraboost-19-review/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/running/hill-running-workouts/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/fitness/rowing-machine-workouts-for-fat-loss/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/fitness/crossfit-vs-gym/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/fitness/crossfit-vs-weightlifting/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/fitness/the-best-sports-to-play-for-a-good-workout/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/fitness/the-ultimate-guide-to-hiit-workout/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/nutrition/breakfast-recipes-to-lose-belly-fat/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/nutrition/intermittent-fasting-for-women/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/nutrition/what-is-the-role-of-glycogen/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/review/apple-watch-series-10-vs-ultra-2/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/review/coros-pace-pro/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/running/best-outdoor-running-shoes/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/running/best-running-routes/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/running/running-motivation/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/weight-loss/leptitox-review-boost-weight-loss/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/weight-loss/ways-to-lose-weight-for-summer/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/nutrition/protein-intake-for-muscle-growth-2026-science-backed-guide/: Crawled - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptofit.com/running/mistakes-to-avoid-as-a-beginner-runner/: Crawled - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptofit.com/nutrition/how-to-perform-long-fasts/: Crawled - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptofit.com/weight-loss/the-metabolic-reset-diet-plan/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/running/how-to-breathe-while-running/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/macro-calculator/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/meal-calorie-calculator/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/meal-planning-with-calorie-control/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/nutrition/1250-calorie-meal-plan/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/nutrition/high-calorie-breakfast-for-weight-gain/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/weight-loss/how-many-hours-of-fasting-should-i-do/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/nutrition/top-10-fat-burners-of-2025/: Crawled - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptofit.com/review/headphones/aftershokz-trekz-air-review/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/review/best-racquetball-glove/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/nutrition/5000-calories-a-day/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/nutrition/nutrition-plan-for-half-marathon/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/review/amazfit-band-7/: Crawled - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptofit.com/review/best-shoes-for-rowing/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptofit.com/review/garmin-forerunner-970/: URL is unknown to Google
_… 1420 older lines in data/sections/gearuptofit.com/_

## Entity audit

_Checked 2026-12-17. No entity block in sites.yaml: nothing compared._

Surfaces: https://gearuptofit.com/, https://gearuptofit.com/about-us/, https://gearuptofit.com/contact/
Organization sameAs: none

## Comparison gaps

_AI answer tracking is not used (owner decision): which competitors AI answers name is not measured. Your comparison, alternatives and review pages:_

| page | impressions | clicks | last changed | competitors named |
|---|---|---|---|---|
| https://gearuptofit.com/review/adidas-adizero-evo-sl-exo/ | 1615.0 | 91.0 | 2026-11-28 | — |
| https://gearuptofit.com/review/best-running-shoes-for-supination-high-arches/ | 369.0 | 10.0 | 2026-11-28 | — |
| https://gearuptofit.com/review/garmin-forerunner-170-music/ | 218.0 | 7.0 | 2026-12-10 | — |
| https://gearuptofit.com/review/best-running-shoes-without-a-carbon-plate/ | 118.0 | 9.0 | 2026-11-28 | — |
| https://gearuptofit.com/review/nike-alphafly-4/ | 118.0 | 1.0 | 2026-12-12 | — |
| https://gearuptofit.com/review/apple-watch-series-12/ | 110.0 | 8.0 | 2026-12-09 | — |
| https://gearuptofit.com/review/li-ning-feidian-6-elite/ | 96.0 | 4.0 | 2026-11-28 | — |
| https://gearuptofit.com/review/best-running-shoes-for-ball-of-foot-pain/ | 89.0 | 6.0 | 2026-11-30 | — |
| https://gearuptofit.com/review/best-budget-smartwatches-for-fitness-tracking/ | 79.0 | 2.0 | 2026-12-14 | — |
| https://gearuptofit.com/review/nike-acg-pegasus-trail/ | 77.0 | 2.0 | 2026-11-28 | — |
| https://gearuptofit.com/review/best-yoga-mats-for-beginners/ | 69.0 | 1.0 | 2026-12-08 | — |
| https://gearuptofit.com/review/garmin-forerunner-165/ | 67.0 | 0.0 | 2026-12-04 | — |
| https://gearuptofit.com/review/adidas-adizero-dropset-pro/ | 61.0 | 2.0 | 2026-12-12 | — |
| https://gearuptofit.com/fitness/crossfit-vs-gym/ | 44.0 | 0.0 | 2026-10-04 | — |
| https://gearuptofit.com/review/amazfit-t-rex-3-pro/ | 43.0 | 2.0 | 2026-12-10 | — |
| https://gearuptofit.com/review/apple-watch-ultra-4/ | 43.0 | 1.0 | 2026-12-12 | — |
| https://gearuptofit.com/review/apple-watch-vs-garmin/ | 43.0 | 0.0 | 2026-12-09 | — |
| https://gearuptofit.com/review/garmin-hrm-600/ | 39.0 | 1.0 | 2026-11-28 | — |
| https://gearuptofit.com/review/garmin-training-readiness-score-body-battery-recovery-fix/ | 36.0 | 0.0 | 2026-11-28 | — |
| https://gearuptofit.com/review/resistance-bands-vs-free-weights/ | 33.0 | 0.0 | 2026-11-28 | — |
| https://gearuptofit.com/review/adidas-takumi-sen-11/ | 31.0 | 1.0 | 2026-12-09 | — |
| https://gearuptofit.com/review/asics-novablast-6/ | 30.0 | 0.0 | 2026-11-28 | — |
| https://gearuptofit.com/review/nike-pegasus-42/ | 25.0 | 0.0 | 2026-12-09 | — |
| https://gearuptofit.com/review/fitbit-air/ | 24.0 | 0.0 | 2026-11-28 | — |
| https://gearuptofit.com/review/nike-vomero-plus/ | 22.0 | 0.0 | 2026-12-10 | — |
| https://gearuptofit.com/review/most-comfortable-shoes/ | 21.0 | 0.0 | 2026-12-11 | — |
| https://gearuptofit.com/review/garmin-instinct-3/ | 20.0 | 0.0 | 2026-10-04 | — |
| https://gearuptofit.com/fitness/crossfit-vs-weightlifting/ | 18.0 | 0.0 | 2026-10-04 | — |
| https://gearuptofit.com/review/garmin-enduro-4-vs-enduro-3/ | 12.0 | 1.0 | 2026-12-02 | — |
| https://gearuptofit.com/review/adidas-adios-pro-4-vs-nike-alphafly-3/ | 6.0 | 1.0 | 2026-12-11 | — |

## Weekly results

- 2026-12-13–2026-12-19 · engines:  · alerts {} · search {'clicks': 3.0, 'weekday': 3.0, 'nonbrand': None, 'impressions': 22.0}
- 2026-12-06–2026-12-12 · engines:  · alerts {} · search {'clicks': 3.0, 'weekday': 3.0, 'nonbrand': None, 'impressions': 29.0}
- 2026-11-29–2026-12-05 · engines:  · alerts {} · search {'clicks': 1.0, 'weekday': 1.0, 'nonbrand': None, 'impressions': 33.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 2.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 2.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 2.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 1.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 1.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 1.0}
- 2026-11-15–2026-11-21 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 11.0}

## Reddit log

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

_Week to 2026-12-22_

## Docs answerability

Latest pass: [answerability-2026-12](../data/sections/gearuptofit.com/answerability-2026-12.md)

### Reviewed

- https://gearuptofit.com/fitness/fascia-release-methods
- https://gearuptofit.com/fitness/low-impact-workout
- https://gearuptofit.com/fitness/strength-training-with-dumbbells-at-home-for-women-over-60
- https://gearuptofit.com/health/supplements/best-supplements-for-increasing-muscle-mass-after-60
- https://gearuptofit.com/health/supplements/ranking-the-best-over-the-counter-weight-loss-pills
- https://gearuptofit.com/nutrition/how-to-gain-weight-with-a-fast-metabolism
- https://gearuptofit.com/nutrition/nutrition-plan-for-an-athlete
- https://gearuptofit.com/review/adidas-adizero-evo-sl-exo
- https://gearuptofit.com/review/best-budget-smartwatches-for-fitness-tracking
- https://gearuptofit.com/review/best-running-shoes-for-ball-of-foot-pain
- https://gearuptofit.com/review/best-running-shoes-for-supination-high-arches
- https://gearuptofit.com/review/best-yoga-mats-for-beginners
- https://gearuptofit.com/review/fastest-running-shoes-for-regular-runners
- https://gearuptofit.com/review/garmin-forerunner-170-music
- https://gearuptofit.com/review/li-ning-feidian-6-elite
- https://gearuptofit.com/running
- https://gearuptofit.com/running/how-to-choose-the-right-running-shoes
- https://gearuptofit.com/shoe-finder
- https://gearuptofit.com/weight-loss/how-to-lose-weight-in-2-weeks
- https://gearuptofit.com/weight-loss/ways-to-lose-weight-for-summer
