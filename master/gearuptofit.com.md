# GearUpToFit — AEO master doc

_Generated 2026-12-18 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/gearuptofit.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 79/100 over 455 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 469 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 19
- Google index: 1/468 sitemap URLs indexed (0%) · 73 crawled-not-indexed · 0 discovered · 394 unknown (inspected 2026-12-13)
- Search Console 2026-11-14..2026-12-11: 3 clicks · 29 impressions · position 14.9 · 0 findings (period-over-period (api))
- 90-day plan: +0 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 151 | Stop bulk date changes: 188 of 440 posts (43%) on gearuptofit.com changed their sitemap date on 2026-12-16 without an engine save. Change a page's date only wit | quality | grouped | open | 2026-12-01 |  |
| 27 | shorten the title on 381 new/updated page(s), e.g. /weight-loss/what-to-wear-in-a-sauna-to-lose-weight/ | publish-to-index | owner | open | 2026-11-28 |  |
| 1 | drop "/ GearUpToFit" from the SEO title template (fixes 375 titles over 65 characters at once) | seo:template | owner | open | 2026-11-28 |  |
| 291 | unpublished or noindexed: confirm the 2 page(s) that left the sitemap are meant to be gone, e.g. https://gearuptofit.com/fitness/5-effective-ways-to-improve-you | crawler monitor | owner | open | 2026-12-10 |  |
| 232 | shorten the meta description on 14 new/updated page(s), e.g. /review/asics-gel-nimbus-28/ | publish-to-index | agent | open | 2026-12-04 |  |
| 11 | add a relevant affiliate recommendation, display ads or an email opt-in on /shoe-finder/ | monetization | grouped | open | 2026-11-28 |  |
| 12 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /running/cool-down-stretches-outdoor-running/ | monetization | grouped | open | 2026-11-28 |  |
| 309 | canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml) | entity audit | grouped | open | 2026-12-10 |  |
| 348 | add a relevant affiliate recommendation, display ads or an email opt-in on /fitness/10-health-benefits-of-wearing-a-fitness-tracker/ | monetization | grouped | open | 2026-12-14 |  |
| 349 | put the top pick next to the answer on /fitness/low-impact-workout/ | monetization | grouped | open | 2026-12-14 |  |
| 138 | add internal links to 67 pages that need them (plan: data/links/gearuptofit.com.json) · the fixer adds them where the anchor already appears | links | agent | open | 2026-12-01 |  |
| 30 | fix broken internal link on 9 new/updated page(s), e.g. /fitness/12-week-crossfit-program-for-beginners/ | publish-to-index | agent | open | 2026-11-28 |  |
| 220 | use exactly one H1 on 3 new/updated page(s), e.g. /fitness-and-health-calculators/sleep-efficiency-calculator/ | publish-to-index | owner | open | 2026-12-03 |  |
| 233 | add a meta description on 1 new/updated page(s), e.g. /running/running-pace-calculator/ | publish-to-index | owner | open | 2026-12-04 |  |
| 137 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /fitness/the-best-sports-to-play-for-a-good-workout/ | monetization | grouped | open | 2026-11-30 |  |
| 338 | add a specific answer for these 2 questions to /nutrition/glycogen-metabolism/, inside the sections that cover them: "what is stored as glycogen"; "how does gly | seo:questions | watch | open | 2026-12-14 |  |
| 339 | add a specific answer for these 2 questions to /review/garmin-forerunner-165/, inside the sections that cover them: "garmin forerunner 70 vs 165"; "garmin forer | seo:questions | watch | open | 2026-12-14 |  |
| 75 | drop 3 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | watch | open | 2026-11-30 |  |
| 271 | check eligibility for Amazon Content Partners (contentpartners.amazon.com): Amazon's Amazonbot page says sites that allow Amazonbot in robots.txt may be eligibl | monetization | grouped | open | 2026-12-07 |  |
| 117 | Bing indexes 88,448 URLs but the sitemap lists 468: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each patter | bing:bing_bloat | watch | open | 2026-11-30 |  |
| 254 | 1 of 468 sitemap URLs indexed; Google crawled 10 of them within 30 days; no manual action or security issue as of 2026-12-04. Cause: most likely an algorithmic  | index:site_suppression | watch | open | 2026-12-07 |  |
| 255 | 849 of 1350 published posts (63%) are live outside the sitemap; 19 of 20 sampled answer noindex (est. 807 noindexed, medium confidence); 30 sampled indexable pa | index:noindex_live | grouped | open | 2026-12-07 |  |
| 260 | 9 pages earn Bing clicks but are missing from the sitemap: add the ones that should rank, so Google discovers them too | bing:bing_outside_sitemap | grouped | open | 2026-12-07 |  |
| 261 | lift noindex (and list in the sitemap) on the 6 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them | triage:noindex | grouped | open | 2026-12-07 |  |
| 262 | 301-merge 52 live posts outside the sitemap into the sitemap page with the same slug topic, after checking each pair | triage:noindex | owner | open | 2026-12-07 |  |
| 263 | decide on 791 live posts outside the sitemap with no search history, links or twin (scaled or legacy): 410 them, or keep them noindexed | triage:noindex | watch | open | 2026-12-07 |  |
| 294 | Monetization: 6 page ideas to decide (an affiliate pick, ads or an opt-in) on gearuptofit.com | group:monetization | owner | open | 2026-12-10 |  |
| 319 | Canonical brand facts for 9 sites (an entity block in sites.yaml: description, founder, founding_year, sameAs): only you know them; the entity audit compares no | group:entity-facts | owner | open | 2026-12-10 |  |
| 321 | lift noindex (and list in the sitemap) on the 6 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them (one ask f | group:noindex | owner | open | 2026-12-10 |  |
| 325 | GA4 records no revenue: link AdSense or Ad Manager in GA4 (Admin > Product links) or send purchase / ad_impression events with value and currency; affiliate com | revenue | grouped | open | 2026-12-12 |  |
| 333 | Revenue tracking in GA4 on 8 sites: GA4 records no revenue (no AdSense / Ad Manager link, no purchase or ad_impression events with value); only you can set this | group:revenue-tracking | owner | open | 2026-12-12 |  |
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

Non-overlapping estimate: **+0 organic clicks a month** across 67 pages after confidence haircuts. Arithmetic against a CTR curve, not a forecast.

**Days 1-30: stop the leaks** · Fixes that need no new content and pay back fastest.
- Add contextual links from strong pages to pages that need crawl and ranking help (driver: link /running/zone-2-running-calculator/ from /review/garmin-training-readiness-score-body-battery-recovery-fi)
- Rewrite titles and descriptions where the position earns more clicks than the page gets (driver: drop "| GearUpToFit" from the SEO title template (fixes 375 titles over 65 characters at once))
  - drop 3 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages · +0/mo adj. · 50% conf. · 1w
  - Bing indexes 88,448 URLs but the sitemap lists 468: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or  · +0/mo adj. · 50% conf. · 1w
  - 9 pages earn Bing clicks but are missing from the sitemap: add the ones that should rank, so Google discovers them too · +0/mo adj. · 50% conf. · 1w
  - link /running/zone-2-running-calculator/ from /review/garmin-training-readiness-score-body-battery-recovery-fix/ · +0/mo adj. · 35% conf. · 1w

**Days 31-60: convert what already ranks** · Refreshes, consolidation and pages Google knows but skips.
- Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones (driver: 1 of 468 sitemap URLs indexed; Google crawled 10 of them within 30 days; no manual action or security issue as)
  - 1 of 468 sitemap URLs indexed; Google crawled 10 of them within 30 days; no manual action or security issue as of 2026-12-04. Cause: most li · +0/mo adj. · 30% conf. · 2w
  - 849 of 1350 published posts (63%) are live outside the sitemap; 19 of 20 sampled answer noindex (est. 807 noindexed, medium confidence); 30  · +0/mo adj. · 30% conf. · 2w

**Days 61-90: compound** · Slower work started now so it lands in months 4 to 6.

**AI visibility** (not valued in clicks)
- #291 owner: unpublished or noindexed: confirm the 2 page(s) that left the sitemap are meant to be gone, e.g. https://gearuptofit.com/fitness/5-effective · P3 · est. +0 clicks/28d, None conf.
- #319 owner: Canonical brand facts for 9 sites (an entity block in sites.yaml: description, founder, founding_year, sameAs): only you know them; the enti · P2 · est. +56 ai_sessions/28d, None conf.
- #262 owner: 301-merge 52 live posts outside the sitemap into the sitemap page with the same slug topic, after checking each pair · P3 · unvalued

**Monetization** (not valued in clicks)
- #270 agent: check the affiliate links still work and put the top pick next to the answer on /fitness/low-impact-workout/ · P3 · unvalued

**Search hygiene** (not valued in clicks)
- #27 owner: shorten the title on 384 new/updated page(s), e.g. /weight-loss/the-best-meal-plan-for-losing-belly-fat/ · P3 · est. 384 pages, None conf.
- #232 agent: shorten the meta description on 16 new/updated page(s), e.g. /nutrition/vegan-diet-for-fitness/ · P3 · est. 16 pages, None conf.
- #30 agent: fix broken internal link on 9 new/updated page(s), e.g. /review/headphones/aftershokz-trekz-air-review/ · P4 · est. 9 pages, None conf.

## Crawler change history

- 2026-12-10 · 63 regressions · 0 fixes
  - REGRESSION https://gearuptofit.com/fitness/10-ways-to-charge-your-body ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/5-effective-ways-to-improve-your-yoga-workouts ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/advanced-fitness-techniques ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/alternatives-to-hiit ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/beginners-guide-to-pilates ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/benefits-of-squats-for-men ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/benefits-of-stretching-before-bed ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/crossfit-for-endurance ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/crossfit-vs-pilates ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/crossfit-vs-powerlifting ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/crossfit-workouts-for-beginners ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/does-calisthenics-burn-fat ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/essential-oils-in-sports-recovery ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/excuses-for-not-exercising ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/exercises-to-get-rid-of-back-fat ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/hiit-for-endurance-athletes ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/how-to-avoid-injuries-while-working-out ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/how-to-train-after-the-age-of-40 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/improve-posture-with-hiit-workouts ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/kettlebells-vs-dumbbells ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/maximizing-small-space-workouts ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/power-lifting-exercises ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/recovery-smoothies-post-running ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/roller-skating-vs-running-which-is-better-for-your-health ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/tabata-vs-hiit ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/the-beginners-guide-to-the-gym ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/video-workout/10-min-abs-workout-for-beginners ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/video-workout/10-min-intense-full-upper-body-workout ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/vo2-max-improving-running-performance ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/walking-on-an-incline-vs-running ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/what-are-resistance-bands-good-for ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/fitness/why-back-and-biceps-workouts-are-effective ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/health/how-to-speed-up-metabolism-after-60 ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/health/metabolism-slow-symptoms ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/health/ranking-the-best-vitamins-for-energy-and-tiredness ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/health/supplements/ranking-the-best-fish-oil-supplements ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/health/supplements/ranking-the-best-protein-powder-for-weight-loss-female ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/nutrition/are-broiler-eggs-good-for-your-health-or-not ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/nutrition/best-almonds ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/nutrition/best-vitamin-e-supplements ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/nutrition/healthy-weight-management-strategies ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/nutrition/low-carb-diet ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/nutrition/meal-planning-for-athletes ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/review/asics-megablast ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/review/calisthenics-bars ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/core-exercises-for-runners ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/half-marathon-training-guide ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/how-to-increase-running-cadence ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/is-running-30-minutes-a-day-enough ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/new-to-running-here-are-11-tips-to-help-you-get-started ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/running-calorie-calculator ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/running-economy ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/running-for-weight-loss ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/running-gut-health ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/running-is-the-most-convenient-form-of-exercise ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/running-mental-training ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/the-best-running-sneakers-for-achilles-tendonitis ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/treadmill-weight-loss-workout ·  · dropped from the sitemap
  - REGRESSION https://gearuptofit.com/running/what-does-running-do-to-your-body-by-a-medical-doctor ·  · dropped from the sitemap
_… 4 older lines in data/sections/gearuptofit.com/_

## Changelog

- 2026-12-17 published https://gearuptofit.com/review/bowflex-selecttech-552/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (70 chars)
- 2026-12-17 published https://gearuptofit.com/review/fitbit-sense-2-review/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (72 chars)
- 2026-12-17 published https://gearuptofit.com/review/garmin-instinct-2x-review/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (84 chars)
- 2026-12-17 published https://gearuptofit.com/review/garmin-venu-4/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (73 chars)
- 2026-12-17 published https://gearuptofit.com/review/on-cloudsurfer-2/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (75 chars)
- 2026-12-17 published https://gearuptofit.com/nutrition/ranking-the-best-multivitamins-for-women/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (79 chars)
- 2026-12-17 published https://gearuptofit.com/nutrition/vegetarian-meals-for-weight-loss/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (69 chars)
- 2026-12-17 published https://gearuptofit.com/review/adidas-adios-9/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (82 chars)
- 2026-12-17 published https://gearuptofit.com/review/adidas-adios-pro-4-vs-nike-alphafly-3/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (93 chars)
- 2026-12-17 published https://gearuptofit.com/review/adidas-adizero-dropset-pro/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (72 chars)
- 2026-12-17 published https://gearuptofit.com/review/adidas-hyperboost-edge/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (76 chars); shorten the meta description (179 chars)
- 2026-12-17 published https://gearuptofit.com/review/adidas-takumi-sen-11/; indexing: GSC inspection queued for 2026-12-19; fixes: shorten the title (72 chars)
- 2026-12-17 published https://gearuptofit.com/review/adidas-ultra-boost-uncaged-review/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (81 chars)
- 2026-12-17 published https://gearuptofit.com/review/adizero-adios-pro-4-vs-metaspeed-sky-edge-paris/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (73 chars)
- 2026-12-17 published https://gearuptofit.com/review/airpods-pro-3/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (81 chars)
- 2026-12-17 published https://gearuptofit.com/review/amazfit-active-max/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (82 chars)
- 2026-12-17 published https://gearuptofit.com/review/amazfit-stratos-3/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (71 chars)
- 2026-12-17 published https://gearuptofit.com/review/amazfit-t-rex-ultra-2/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (90 chars)
- 2026-12-17 published https://gearuptofit.com/review/apple-watch-series-12/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (73 chars)
- 2026-12-17 published https://gearuptofit.com/review/apple-watch-ultra-3/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (72 chars)
- 2026-12-17 published https://gearuptofit.com/review/apple-watch-ultra-4/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (73 chars)
- 2026-12-17 published https://gearuptofit.com/review/asics-gel-nimbus-28/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (73 chars); shorten the meta description (173 chars)
- 2026-12-17 published https://gearuptofit.com/review/asics-novablast-5/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (74 chars)
- 2026-12-17 published https://gearuptofit.com/review/asics-novablast-6/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (79 chars)
- 2026-12-17 published https://gearuptofit.com/review/asics-sonicblast/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (72 chars)
- 2026-12-17 published https://gearuptofit.com/review/asics-superblast-3/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (80 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-compression-boots/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (98 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-crossfit-skipping-rope/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (70 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-dumbbells-for-home-workouts/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (74 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-electrolyte-powders-for-runners/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (105 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-fitness-trackers/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (68 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-massage-guns-for-muscle-recovery/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (73 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-protein-powders-for-muscle-gain/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (68 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-running-shoes-for-ball-of-foot-pain/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (74 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-running-shoes-for-heavy-runners/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (80 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-running-shoes-for-overpronation/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (72 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-running-shoes-for-plantar-fasciitis/; indexing: GSC inspection queued for 2026-12-18
- 2026-12-17 published https://gearuptofit.com/review/best-running-shoes-for-supination-high-arches/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (73 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-running-shoes-for-wide-feet/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (82 chars)
- 2026-12-17 published https://gearuptofit.com/review/best-running-shoes-for-women/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (88 chars)
- 2026-12-17 GSC inspection of https://gearuptofit.com/fitness/video-workout/full-body-stretch-routine-15-mins/: URL is unknown to Google
- 2026-12-17 GSC inspection of https://gearuptofit.com/nutrition/ranking-the-best-keto-protein-powder/: Crawled - currently not indexed
- 2026-12-17 GSC inspection of https://gearuptofit.com/nutrition/ranking-the-best-lecithin-supplements/: URL is unknown to Google
- 2026-12-17 GSC inspection of https://gearuptofit.com/review/best-daily-running-shoes/: Crawled - currently not indexed
- 2026-12-17 GSC inspection of https://gearuptofit.com/review/best-running-shoes-for-beginners/: Crawled - currently not indexed
- 2026-12-17 GSC inspection of https://gearuptofit.com/review/best-smartwatches-for-runners/: URL is unknown to Google
- 2026-12-17 rechecked https://gearuptofit.com/weight-loss/24-hour-fast/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (74 chars); serve GPTBot the full page (19313 chars); add to the sitemap
- 2026-12-17 rechecked https://gearuptofit.com/weight-loss/how-many-hours-of-fasting-should-i-do/; re-check of an open row; fixes: shorten the title (73 chars)
- 2026-12-17 rechecked https://gearuptofit.com/weight-loss/what-to-wear-in-a-sauna-to-lose-weight/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (70 chars); serve GPTBot the full page (50183 chars); add to the sitemap
- 2026-12-17 rechecked https://gearuptofit.com/; re-check of an open row
- 2026-12-17 rechecked https://gearuptofit.com/fitness-and-health-calculators/fat-loss-protein-calculator/; re-check of an open row; fixes: shorten the title (77 chars)
- 2026-12-17 rechecked https://gearuptofit.com/fitness/stretching-101-a-beginners-guide-to-flexibility-and-mobility/; re-check of an open row; fixes: shorten the title (82 chars)
- 2026-12-17 rechecked https://gearuptofit.com/health/supplements/ranking-the-best-fish-oil-supplements/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (70 chars); serve GPTBot the full page (27157 chars); add to the sitemap
- 2026-12-17 rechecked https://gearuptofit.com/nutrition/top-10-fat-burners-of-2025/; re-check of an open row; fixes: shorten the title (78 chars)
- 2026-12-17 rechecked https://gearuptofit.com/review/amazfit-band-7/; re-check of an open row; fixes: shorten the title (80 chars)
- 2026-12-17 rechecked https://gearuptofit.com/review/amazfit-gtr-4-review/; re-check of an open row; fixes: shorten the title (76 chars)
- 2026-12-17 rechecked https://gearuptofit.com/review/best-shoes-for-rowing/; re-check of an open row; fixes: shorten the title (80 chars)
- 2026-12-17 rechecked https://gearuptofit.com/review/coros-pace-3-review/; re-check of an open row; fixes: shorten the title (73 chars)
- 2026-12-17 rechecked https://gearuptofit.com/review/garmin-forerunner-970/; re-check of an open row; fixes: shorten the title (77 chars)
- 2026-12-17 rechecked https://gearuptofit.com/review/sports-watch/garmin-forerunner-55-review/; re-check of an open row; fixes: shorten the title (83 chars)
- 2026-12-17 rechecked https://gearuptofit.com/review/suunto-5-peak-review/; re-check of an open row; fixes: shorten the title (87 chars)
- 2026-12-16 published https://gearuptofit.com/fitness-and-health-calculators/find-your-ideal-weight/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (76 chars)
- 2026-12-16 published https://gearuptofit.com/fitness-and-health-calculators/how-body-fat-is-calculated/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (77 chars)
- 2026-12-16 published https://gearuptofit.com/fitness-and-health-calculators/ideal-body-weight-ibw-calculator/; indexing: GSC inspection queued for 2026-12-18
- 2026-12-16 published https://gearuptofit.com/fitness-and-health-calculators/lean-body-mass-calculator/; indexing: GSC inspection queued for 2026-12-18
- 2026-12-16 published https://gearuptofit.com/fitness-and-health-calculators/the-effectiveness-of-digital-blood-pressure-monitors/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (79 chars)
- 2026-12-16 published https://gearuptofit.com/fitness-and-health-calculators/unlocking-your-fitness-potential-beyond-bmi-and-body-fat-percentage/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (82 chars)
- 2026-12-16 published https://gearuptofit.com/fitness/12-week-crossfit-program-for-beginners/; indexing: GSC inspection queued for 2026-12-18; fixes: fix 1 broken internal link(s), e.g. https://gearuptofit.com/calculate-bmi-bmr-and-whr-now/
- 2026-12-16 published https://gearuptofit.com/fitness/beginner-tips-surviving-your-first-time-at-the-gym/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (75 chars)
- 2026-12-16 published https://gearuptofit.com/fitness/best-clothing-for-staying-active-in-hot-weather/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (74 chars)
- 2026-12-16 published https://gearuptofit.com/fitness/body-weight-amrap-workouts/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (72 chars)
- 2026-12-16 published https://gearuptofit.com/fitness/boxing-for-weight-loss-results-the-complete-guide/; indexing: GSC inspection queued for 2026-12-18
- 2026-12-16 published https://gearuptofit.com/fitness/breathing-exercises-for-runners/; indexing: GSC inspection queued for 2026-12-18
- 2026-12-16 published https://gearuptofit.com/fitness/breathwork-athletic-performance/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (71 chars)
- 2026-12-16 published https://gearuptofit.com/fitness/crossfit-vs-bootcamp/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (68 chars)
- 2026-12-16 published https://gearuptofit.com/fitness/crossfit-vs-orangetheory/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (72 chars)
- 2026-12-16 published https://gearuptofit.com/fitness/deadlift-squat-program/; indexing: GSC inspection queued for 2026-12-18
- 2026-12-16 published https://gearuptofit.com/fitness/does-planet-fitness-have-showers/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (69 chars)
- 2026-12-16 published https://gearuptofit.com/fitness/does-skating-help-you-lose-weight/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (71 chars)
- 2026-12-16 published https://gearuptofit.com/fitness/how-to-do-hiit-on-rowing-machine/; indexing: GSC inspection queued for 2026-12-18; fixes: shorten the title (69 chars)
_… 1288 older lines in data/sections/gearuptofit.com/_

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

_Week to 2026-12-18_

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
