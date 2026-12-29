# GearUpToFit — AEO master doc

_Generated 2026-12-29 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/gearuptofit.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 78/100 over 561 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 638 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 21
- Google index: 1/638 sitemap URLs indexed (0%) · 46 crawled-not-indexed · 0 discovered · 591 unknown (inspected 2026-12-28)
- Search Console 2026-11-28..2026-12-25: 4 clicks · 24 impressions · position 6.6 · 0 findings (period-over-period (api))
- 90-day plan: +0 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 151 | Stop bulk date changes: 48 of 405 posts (12%) on gearuptofit.com changed their sitemap date on 2026-12-25 without an engine save. Change a page's date only with | quality | grouped | open | 2026-12-01 |  |
| 27 | shorten the title on 438 new/updated page(s), e.g. /watch-match/compare/samsung-galaxy-watch-8-vs-samsung-galaxy-watch-ultra | publish-to-index | owner | open | 2026-11-28 |  |
| 1 | drop "/ GearUpToFit" from the SEO title template (fixes 380 titles over 65 characters at once) | seo:template | grouped | open | 2026-11-28 |  |
| 291 | put the URLs back in the sitemap on 229 page(s), e.g. https://gearuptofit.com/watch-match/compare/amazfit-active-2-vs-apple-watch-se-3 | crawler monitor | owner | open | 2026-12-10 |  |
| 366 | restore the full HTML on 1 page(s), e.g. https://gearuptofit.com/watch-match/compare | crawler monitor | owner | open | 2026-12-21 |  |
| 385 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /watch-match/compare/garmin-forerunner-165-vs-garmin-forerunner-70 | monetization | grouped | open | 2026-12-21 |  |
| 232 | shorten the meta description on 17 new/updated page(s), e.g. /review/best-running-shoes-for-overpronation/ | publish-to-index | owner | open | 2026-12-04 |  |
| 12 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /running/cool-down-stretches-outdoor-running/ | monetization | grouped | open | 2026-11-28 |  |
| 309 | canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml) | entity audit | grouped | open | 2026-12-10 |  |
| 348 | add a relevant affiliate recommendation, display ads or an email opt-in on /fitness/10-health-benefits-of-wearing-a-fitness-tracker/ | monetization | grouped | open | 2026-12-14 |  |
| 349 | put the top pick next to the answer on /fitness/low-impact-workout/ | monetization | grouped | open | 2026-12-14 |  |
| 138 | add internal links to 63 pages that need them (plan: data/links/gearuptofit.com.json) | links | owner | open | 2026-12-01 |  |
| 30 | fix broken internal link on 1 new/updated page(s), e.g. /running/running-is-the-most-convenient-form-of-exercise/ | publish-to-index | owner | open | 2026-11-28 |  |
| 395 | add Article/BlogPosting schema on 43 new/updated page(s), e.g. /watch-match/compare/suunto-vertical-vs-suunto-vertical-2 | publish-to-index | owner | open | 2026-12-22 |  |
| 401 | serve GPTBot the full page on 43 new/updated page(s), e.g. /running/treadmill-weight-loss-workout/ | publish-to-index | grouped | open | 2026-12-26 |  |
| 137 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /fitness/the-best-sports-to-play-for-a-good-workout/ | monetization | grouped | open | 2026-11-30 |  |
| 397 | put the URLs back in llms.txt on 48 page(s), e.g. https://gearuptofit.com | crawler monitor | owner | open | 2026-12-23 |  |
| 404 | find why Google does not index /watch-match ("URL is unknown to Google", inspected 2026-12-21), fix it, then request indexing | lost-citation alert | owner | open | 2026-12-28 |  |
| 369 | add a specific answer for these 6 questions to /health/supplements/ranking-the-best-over-the-counter-weight-loss-pills/, inside the sections that cover them: "z | seo:questions | watch | open | 2026-12-21 |  |
| 370 | add a specific answer for these 5 questions to /watch-match/compare/garmin-forerunner-165-vs-garmin-forerunner-70, inside the sections that cover them: "garmin  | seo:questions | watch | open | 2026-12-21 |  |
| 338 | add a specific answer for these 3 questions to /nutrition/glycogen-metabolism/, inside the sections that cover them: "how does glycogen act as an energy source" | seo:questions | watch | open | 2026-12-14 |  |
| 75 | drop 6 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | watch | open | 2026-11-30 |  |
| 271 | check eligibility for Amazon Content Partners (contentpartners.amazon.com): Amazon's Amazonbot page says sites that allow Amazonbot in robots.txt may be eligibl | monetization | grouped | open | 2026-12-07 |  |
| 117 | Bing indexes 81,907 URLs but the sitemap lists 638: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each patter | bing:bing_bloat | watch | open | 2026-11-30 |  |
| 254 | 1 of 638 sitemap URLs indexed; Google crawled 5 of them within 30 days; no manual action or security issue as of 2026-12-04. Cause: most likely an algorithmic q | index:site_suppression | watch | open | 2026-12-07 |  |
| 255 | 727 of 1169 published posts (62%) are live outside the sitemap; 20 of 20 sampled answer noindex (est. 727 noindexed, medium confidence); 30 sampled indexable pa | index:noindex_live | grouped | open | 2026-12-07 |  |
| 260 | 10 pages earn Bing clicks but are missing from the sitemap: add the ones that should rank, so Google discovers them too | bing:bing_outside_sitemap | grouped | open | 2026-12-07 |  |
| 261 | lift noindex (and list in the sitemap) on the 8 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them | triage:noindex | grouped | open | 2026-12-07 |  |
| 262 | 301-merge 38 live posts outside the sitemap into the sitemap page with the same slug topic, after checking each pair | triage:noindex | grouped | open | 2026-12-07 |  |
| 263 | decide on 681 live posts outside the sitemap with no search history, links or twin (scaled or legacy): 410 them, or keep them noindexed | triage:noindex | watch | open | 2026-12-07 |  |
| 294 | Monetization: 6 page ideas to decide (an affiliate pick, ads or an opt-in) on gearuptofit.com | group:monetization | owner | open | 2026-12-10 |  |
| 319 | Canonical brand facts for 9 sites (an entity block in sites.yaml: description, founder, founding_year, sameAs): only you know them; the entity audit compares no | group:entity-facts | owner | open | 2026-12-10 |  |
| 321 | lift noindex (and list in the sitemap) on the 8 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them (one ask f | group:noindex | owner | open | 2026-12-10 |  |
| 325 | GA4 records no revenue: link AdSense or Ad Manager in GA4 (Admin > Product links) or send purchase / ad_impression events with value and currency; affiliate com | revenue | grouped | open | 2026-12-12 |  |
| 333 | Revenue tracking in GA4 on 8 sites: GA4 records no revenue (no AdSense / Ad Manager link, no purchase or ad_impression events with value); only you can set this | group:revenue-tracking | owner | open | 2026-12-12 |  |
| 403 | Low-value asks on gearuptofit.com: 3 rows at P3/P4 with no value the data supports; kept together for reference, the engine decides none of them | group:low-value | owner | open | 2026-12-27 |  |
| 233 | add a meta description on 1 new/updated page(s), e.g. /running/running-pace-calculator/ | publish-to-index | owner | done | 2026-12-04 | 2026-12-28 |
| 220 | use exactly one H1 on 2 new/updated page(s), e.g. /fitness-and-health-calculators/sleep-efficiency-calculator/ | publish-to-index | owner | done | 2026-12-03 | 2026-12-25 |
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

## Alert log

_Newest first. LOST NAME / LOST CITE / TAKEOVER / WIN / NEW SOURCE from the daily lost-citation alert._


## 90-day plan

Non-overlapping estimate: **+0 organic clicks a month** across 63 pages after confidence haircuts. Arithmetic against a CTR curve, not a forecast.

**Days 1-30: stop the leaks** · Fixes that need no new content and pay back fastest.
- Add contextual links from strong pages to pages that need crawl and ranking help (driver: link /supplement-match/faq from /nutrition/ranking-the-best-stevia/)
- Rewrite titles and descriptions where the position earns more clicks than the page gets (driver: drop "| GearUpToFit" from the SEO title template (fixes 380 titles over 65 characters at once))
  - drop 6 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages · +0/mo adj. · 50% conf. · 1w
  - Bing indexes 81,907 URLs but the sitemap lists 638: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or  · +0/mo adj. · 50% conf. · 1w
  - 10 pages earn Bing clicks but are missing from the sitemap: add the ones that should rank, so Google discovers them too · +0/mo adj. · 50% conf. · 1w
  - link /supplement-match/faq from /nutrition/ranking-the-best-stevia/ · +0/mo adj. · 35% conf. · 1w

**Days 31-60: convert what already ranks** · Refreshes, consolidation and pages Google knows but skips.
- Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones (driver: 1 of 638 sitemap URLs indexed; Google crawled 5 of them within 30 days; no manual action or security issue as )
  - 1 of 638 sitemap URLs indexed; Google crawled 5 of them within 30 days; no manual action or security issue as of 2026-12-04. Cause: most lik · +0/mo adj. · 30% conf. · 2w
  - 727 of 1169 published posts (62%) are live outside the sitemap; 20 of 20 sampled answer noindex (est. 727 noindexed, medium confidence); 30  · +0/mo adj. · 30% conf. · 2w

**Days 61-90: compound** · Slower work started now so it lands in months 4 to 6.

**AI visibility** (not valued in clicks)
- #366 owner: restore the full HTML on 1 page(s), e.g. https://gearuptofit.com/watch-match/compare · P3 · est. +0 clicks/28d, None conf.
- #291 owner: put the URLs back in the sitemap on 229 page(s), e.g. https://gearuptofit.com/watch-match/compare/amazfit-active-2-vs-apple-watch-se-3 · P3 · est. +0 clicks/28d, None conf.
- #319 owner: Canonical brand facts for 9 sites (an entity block in sites.yaml: description, founder, founding_year, sameAs): only you know them; the enti · P2 · est. +47 ai_sessions/28d, None conf.

**Search hygiene** (not valued in clicks)
- #27 owner: shorten the title on 437 new/updated page(s), e.g. /weight-loss/maximum-weight-loss-in-a-month/ · P3 · est. 437 pages, None conf.
- #232 owner: shorten the meta description on 16 new/updated page(s), e.g. /watch-match/watch · P3 · est. 16 pages, None conf.
- #30 owner: fix broken internal link on 1 new/updated page(s), e.g. /running/running-is-the-most-convenient-form-of-exercise/ · P4 · est. 1 pages, None conf.

## Crawler change history

- 2026-12-23 · 48 regressions · 0 fixes
  - REGRESSION https://gearuptofit.com ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness-calculators ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/achieve-your-physical-health-goals ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/benefits-of-walking-for-seniors ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/biggest-fitness-trends ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/gear-up-to-fit ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/hiit-training-great-results-in-a-short-time ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/hiit-weight-loss-techniques ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/how-to-get-fit-with-water-sports ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/leading-a-healthy-life-in-lockdown ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/rowing-machine-workouts-for-fat-loss ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/sleep-optimization-for-muscle-growth ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/the-best-exercise-equipment-to-train-for-a-marathon ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/the-importance-of-proper-recovery-in-hiit ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/the-top-5-benefits-of-endurance-training ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/the-ultimate-guide-to-hiit-workout ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/top-fitness-tips-and-advice-for-getting-in-shape-fast ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/what-are-the-benefits-of-training-in-the-cold ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/fitness/winter-outdoor-fitness-tips ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/health/building-a-strong-immune-system ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/health/high-cortisol-levels ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/health/how-can-you-optimize-your-physical-health ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/health/why-reconnecting-with-nature-is-vital-to-your-health ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/nutrition/best-tasting-protein-powders ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/nutrition/high-calorie-healthy-foods ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/nutrition/meal-planning-for-athletes ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/nutrition/what-is-the-primary-role-of-carbohydrates ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/review/adidas-adizero-boston-13 ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/review/adidas-ultraboost-19-review ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/review/best-running-shoes-for-flat-feet ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/review/low-light-running-headlamps ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/review/mizuno-wave-rider-30 ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/running/beginner-outdoor-running-plan ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/running/best-outdoor-running-shoes ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/running/hill-running-workouts ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/running/how-to-get-better-at-running ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/running/master-proper-running-technique ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/running/running-in-the-morning ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/running/the-benefits-of-running-a-mile-a-day ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/running/tips-for-making-the-most-out-of-your-winter-runs ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/video-workout ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/weight-loss ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/weight-loss/best-foods-to-lose-belly-fat ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/weight-loss/healthy-recipes-with-chicken-for-weight-loss ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/weight-loss/lose-weight-by-walking ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/weight-loss/maximum-weight-loss-in-a-month ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/weight-loss/most-effective-fitness-tips-for-working-women ·  · dropped from llms.txt
  - REGRESSION https://gearuptofit.com/weight-loss/the-beginners-guide-to-keto ·  · dropped from llms.txt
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
_… 336 older lines in data/sections/gearuptofit.com/_

## Changelog

- 2026-12-28 published https://gearuptofit.com/review/best-crossfit-skipping-rope/; indexing: GSC not inspected; fixes: shorten the title (70 chars)
- 2026-12-28 published https://gearuptofit.com/review/on-cloudsurfer-2/; indexing: GSC not inspected; fixes: shorten the title (75 chars)
- 2026-12-28 published https://gearuptofit.com/review/coros-pace-3-review/; indexing: GSC not inspected; fixes: shorten the title (73 chars)
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/coros-pace-4-vs-coros-pace-pro; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/garmin-forerunner-965-vs-garmin-forerunner-970; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-coros-pace-4; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/garmin-forerunner-570-vs-garmin-forerunner-970; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/samsung-galaxy-watch-7-vs-samsung-galaxy-watch-8; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/garmin-forerunner-265-vs-garmin-forerunner-570; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/apple-watch-series-11-vs-apple-watch-ultra-2; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/apple-watch-ultra-3-vs-apple-watch-ultra-4; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/garmin-fenix-8-vs-garmin-forerunner-970; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/apple-watch-series-11-vs-apple-watch-series-12; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/apple-watch-ultra-3-vs-garmin-fenix-8; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/garmin-forerunner-265-vs-garmin-forerunner-965; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/google-pixel-watch-3-vs-google-pixel-watch-4; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/garmin-forerunner-165-vs-garmin-forerunner-70; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/apple-watch-series-10-vs-apple-watch-series-11; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/garmin-forerunner-570-vs-garmin-forerunner-965; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/google-pixel-watch-4-vs-google-pixel-watch-5; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/samsung-galaxy-watch-8-vs-samsung-galaxy-watch-ultra; indexing: GSC inspection queued for 2026-12-27; fixes: shorten the title (67 chars); add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/suunto-vertical-vs-suunto-vertical-2; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/apple-watch-ultra-4-vs-garmin-fenix-9-pro; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/garmin-forerunner-265-vs-garmin-forerunner-970; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/apple-watch-series-10-vs-apple-watch-ultra-3; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/apple-watch-series-11-vs-garmin-venu-4; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-garmin-forerunner-165; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/garmin-fenix-8-vs-garmin-forerunner-965; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/amazfit-active-2-vs-amazfit-active-max; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/apple-watch-ultra-2-vs-garmin-fenix-8; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/coros-pace-4-pro-vs-garmin-forerunner-970; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/coros-pace-4-vs-garmin-forerunner-570; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/google-pixel-watch-4-vs-samsung-galaxy-watch-8; indexing: GSC inspection queued for 2026-12-27; fixes: shorten the title (69 chars); add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/suunto-race-vs-suunto-race-2; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/amazfit-t-rex-3-vs-garmin-instinct-3; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/coros-pace-3-vs-coros-pace-pro; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/garmin-fenix-8-vs-suunto-vertical; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/coros-vertix-2s-vs-suunto-vertical; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/watch-match/compare/garmin-instinct-3-vs-suunto-race; indexing: GSC inspection queued for 2026-12-27; fixes: add Article/BlogPosting schema
- 2026-12-28 published https://gearuptofit.com/review/nike-alphafly-4/; indexing: GSC not inspected
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/brand/adidas/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/brand/altra/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/brand/asics/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/brand/brooks/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/brand/hoka/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/brand/mizuno/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/brand/new-balance/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/brand/nike/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/brand/on/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/brand/saucony/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/budget/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/daily-trainer/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/marathon/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/max-cushion/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/stability/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/best-running-shoes/trail/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/adidas-adios-pro-4-vs-asics-superblast-3/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/adidas-boston-13-vs-adidas-adios-pro-4/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/adidas-boston-13-vs-adidas-evo-sl/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/asics-gel-kayano-32-vs-asics-gel-kayano-33/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/asics-gel-kayano-32-vs-brooks-adrenaline-gts-25/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/asics-novablast-5-vs-asics-novablast-4/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/asics-novablast-5-vs-asics-novablast-6/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/asics-superblast-3-vs-hoka-mach-6/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/brooks-ghost-17-vs-asics-gel-nimbus-28/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/brooks-ghost-17-vs-brooks-ghost-18/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/brooks-ghost-18-vs-brooks-glycerin-23/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/hoka-bondi-9-vs-asics-gel-nimbus-28/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/hoka-bondi-9-vs-brooks-glycerin-max-2/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/hoka-bondi-9-vs-hoka-clifton-10/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/hoka-mach-6-vs-hoka-mach-7/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/hoka-mach-6-vs-saucony-kinvara-15/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/hoka-speedgoat-6-vs-brooks-cascadia-20/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/nb-1080-v14-vs-hoka-bondi-9/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/nb-1080-v14-vs-nb-1080-v15/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/nike-alphafly-3-vs-nike-vaporfly-3/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/nike-pegasus-41-vs-asics-novablast-5/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/nike-pegasus-41-vs-brooks-ghost-17/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/nike-pegasus-41-vs-nike-pegasus-42/: URL is unknown to Google
- 2026-12-28 GSC inspection of https://gearuptofit.com/shoe-finder/compare/nike-pegasus-41-vs-nike-pegasus-premium/: URL is unknown to Google
_… 1420 older lines in data/sections/gearuptofit.com/_

## Entity audit

_Checked 2026-12-24. No entity block in sites.yaml: nothing compared._

Surfaces: https://gearuptofit.com/, https://gearuptofit.com/about-us/, https://gearuptofit.com/contact/
Organization sameAs: none

## Comparison gaps

_AI answer tracking is not used (owner decision): which competitors AI answers name is not measured. Your comparison, alternatives and review pages:_

| page | impressions | clicks | last changed | competitors named |
|---|---|---|---|---|
| https://gearuptofit.com/review/adidas-adizero-evo-sl-exo/ | 1501.0 | 84.0 | 2026-12-16 | — |
| https://gearuptofit.com/watch-match/compare/garmin-forerunner-165-vs-garmin-forerunner-70 | 497.0 | 13.0 | 2026-10-20 | — |
| https://gearuptofit.com/review/best-running-shoes-for-supination-high-arches/ | 274.0 | 8.0 | 2026-12-16 | — |
| https://gearuptofit.com/review/garmin-forerunner-170-music/ | 207.0 | 6.0 | 2026-12-21 | — |
| https://gearuptofit.com/review/apple-watch-series-12/ | 157.0 | 8.0 | 2026-12-16 | — |
| https://gearuptofit.com/watch-match/compare/samsung-galaxy-watch-7-vs-samsung-galaxy-watch-8 | 103.0 | 0.0 | 2026-10-20 | — |
| https://gearuptofit.com/review/best-running-shoes-without-a-carbon-plate/ | 98.0 | 9.0 | 2026-12-18 | — |
| https://gearuptofit.com/review/best-running-shoes-for-ball-of-foot-pain/ | 73.0 | 4.0 | 2026-12-16 | — |
| https://gearuptofit.com/review/li-ning-feidian-6-elite/ | 71.0 | 3.0 | 2026-12-18 | — |
| https://gearuptofit.com/review/best-budget-smartwatches-for-fitness-tracking/ | 69.0 | 0.0 | 2026-12-14 | — |
| https://gearuptofit.com/review/best-yoga-mats-for-beginners/ | 69.0 | 0.0 | 2026-12-16 | — |
| https://gearuptofit.com/review/nike-acg-pegasus-trail/ | 61.0 | 1.0 | 2026-12-18 | — |
| https://gearuptofit.com/review/nike-alphafly-4/ | 58.0 | 1.0 | 2026-12-20 | — |
| https://gearuptofit.com/review/garmin-forerunner-165/ | 52.0 | 0.0 | 2026-12-16 | — |
| https://gearuptofit.com/fitness/crossfit-vs-gym/ | 44.0 | 0.0 | 2026-10-04 | — |
| https://gearuptofit.com/review/amazfit-t-rex-3-pro/ | 43.0 | 2.0 | 2026-12-18 | — |
| https://gearuptofit.com/review/apple-watch-vs-garmin/ | 43.0 | 0.0 | 2026-12-21 | — |
| https://gearuptofit.com/review/garmin-hrm-600/ | 39.0 | 1.0 | 2026-12-16 | — |
| https://gearuptofit.com/review/garmin-training-readiness-score-body-battery-recovery-fix/ | 39.0 | 0.0 | 2026-12-16 | — |
| https://gearuptofit.com/review/resistance-bands-vs-free-weights/ | 35.0 | 0.0 | 2026-12-16 | — |
| https://gearuptofit.com/review/apple-watch-ultra-4/ | 34.0 | 1.0 | 2026-12-16 | — |
| https://gearuptofit.com/review/adidas-adizero-dropset-pro/ | 25.0 | 1.0 | 2026-12-18 | — |
| https://gearuptofit.com/review/fitbit-air/ | 24.0 | 0.0 | 2026-12-16 | — |
| https://gearuptofit.com/review/nike-pegasus-turbo-review/ | 20.0 | 1.0 | 2026-12-16 | — |
| https://gearuptofit.com/review/adidas-takumi-sen-11/ | 19.0 | 0.0 | 2026-12-18 | — |
| https://gearuptofit.com/fitness/crossfit-vs-weightlifting/ | 18.0 | 0.0 | 2026-10-04 | — |
| https://gearuptofit.com/review/most-comfortable-shoes/ | 14.0 | 0.0 | 2026-12-18 | — |
| https://gearuptofit.com/review/garmin-enduro-4-vs-enduro-3/ | 13.0 | 1.0 | 2026-12-17 | — |
| https://gearuptofit.com/review/garmin-instinct-3/ | 12.0 | 0.0 | 2026-12-21 | — |
| https://gearuptofit.com/review/asics-novablast-6/ | 11.0 | 0.0 | 2026-12-16 | — |

## Weekly results

- 2026-12-20–2026-12-26 · engines:  · alerts {} · search {'clicks': 4.0, 'weekday': 3.0, 'nonbrand': None, 'impressions': 24.0}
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

- 2026-12-29 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit blocked unauthenticated reads on 2026-12-24 (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-28 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit blocked unauthenticated reads on 2026-12-24 (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
- 2026-12-25 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit blocked unauthenticated reads on 2026-12-24 (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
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

_Week to 2026-12-29_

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
