# GearUpToFit — AEO master doc

_Generated 2026-12-12 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/gearuptofit.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 79/100 over 454 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 468 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 19
- Google index: 1/530 sitemap URLs indexed (0%) · 103 crawled-not-indexed · 0 discovered · 426 unknown (inspected 2026-12-07)
- Search Console 2026-11-07..2026-12-04: 1 clicks · 33 impressions · position 16.7 · 0 findings (period-over-period (api))
- 90-day plan: +0 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 151 | Stop bulk date changes: 197 of 439 posts (45%) on gearuptofit.com changed their sitemap date on 2026-12-09 without an engine save (1 engine saves that day are n | quality | grouped | open | 2026-12-01 |  |
| 27 | shorten the title on 367 new/updated page(s), e.g. /weight-loss/the-best-meal-plan-for-losing-belly-fat/ | publish-to-index | owner | open | 2026-11-28 |  |
| 1 | drop "/ GearUpToFit" from the SEO title template (fixes 435 titles over 65 characters at once) | seo:template | owner | open | 2026-11-28 |  |
| 291 | unpublished or noindexed: confirm the 2 page(s) that left the sitemap are meant to be gone, e.g. https://gearuptofit.com/fitness/5-effective-ways-to-improve-you | crawler monitor | owner | open | 2026-12-10 |  |
| 232 | shorten the meta description on 21 new/updated page(s), e.g. /review/adidas-hyperboost-edge/ | publish-to-index | agent | open | 2026-12-04 |  |
| 11 | add a relevant affiliate recommendation, display ads or an email opt-in on /shoe-finder/ | monetization | grouped | open | 2026-11-28 |  |
| 12 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /running/cool-down-stretches-outdoor-running/ | monetization | grouped | open | 2026-11-28 |  |
| 309 | canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml) | entity audit | grouped | open | 2026-12-10 |  |
| 270 | check the affiliate links still work and put the top pick next to the answer on /fitness/low-impact-workout/ | monetization | agent | open | 2026-12-07 |  |
| 138 | add internal links to 29 pages that need them (plan: data/links/gearuptofit.com.json) · the fixer adds them where the anchor already appears | links | agent | open | 2026-12-01 |  |
| 30 | fix broken internal link on 9 new/updated page(s), e.g. /review/new-balance-1080-v14/ | publish-to-index | agent | open | 2026-11-28 |  |
| 220 | use exactly one H1 on 3 new/updated page(s), e.g. /fitness-and-health-calculators/advanced-fitness-calculator/ | publish-to-index | owner | open | 2026-12-03 |  |
| 233 | add a meta description on 1 new/updated page(s), e.g. /running/running-pace-calculator/ | publish-to-index | owner | open | 2026-12-04 |  |
| 137 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /fitness/the-best-sports-to-play-for-a-good-workout/ | monetization | grouped | open | 2026-11-30 |  |
| 241 | add a specific answer for these 9 questions to /health/supplements/ranking-the-best-over-the-counter-weight-loss-pills/, inside the sections that cover them: "b | seo:questions | watch | open | 2026-12-07 |  |
| 75 | drop 3 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | watch | open | 2026-11-30 |  |
| 271 | check eligibility for Amazon Content Partners (contentpartners.amazon.com): Amazon's Amazonbot page says sites that allow Amazonbot in robots.txt may be eligibl | monetization | grouped | open | 2026-12-07 |  |
| 117 | Bing indexes 99,067 URLs but the sitemap lists 530: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each patter | bing:bing_bloat | watch | open | 2026-11-30 |  |
| 254 | No manual action or security issue (checked 2026-12-04): Google's algorithmic quality judgement is limiting crawling. Watch: the engine's content-triage queue ( | index:site_suppression | watch | open | 2026-12-07 |  |
| 255 | 849 of 1350 published posts (63%) are live outside the sitemap; 19 of 20 sampled answer noindex (est. 807 noindexed, medium confidence); 30 sampled indexable pa | index:noindex_live | grouped | open | 2026-12-07 |  |
| 260 | 7 pages earn Bing clicks but are missing from the sitemap: add the ones that should rank, so Google discovers them too | bing:bing_outside_sitemap | grouped | open | 2026-12-07 |  |
| 261 | lift noindex (and list in the sitemap) on the 8 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them | triage:noindex | grouped | open | 2026-12-07 |  |
| 262 | 301-merge 62 live posts outside the sitemap into the sitemap page with the same slug topic, after checking each pair | triage:noindex | owner | open | 2026-12-07 |  |
| 263 | decide on 779 live posts outside the sitemap with no search history, links or twin (scaled or legacy): 410 them, or keep them noindexed | triage:noindex | watch | open | 2026-12-07 |  |
| 294 | Monetization: 4 page ideas to decide (an affiliate pick, ads or an opt-in) on gearuptofit.com | group:monetization | owner | open | 2026-12-10 |  |
| 319 | Canonical brand facts for 9 sites (an entity block in sites.yaml: description, founder, founding_year, sameAs): only you know them; the entity audit compares no | group:entity-facts | owner | open | 2026-12-10 |  |
| 321 | lift noindex (and list in the sitemap) on the 8 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them (one ask f | group:noindex | owner | open | 2026-12-10 |  |
| 325 | GA4 records no revenue: link AdSense or Ad Manager in GA4 (Admin > Product links) or send purchase / ad_impression events with value and currency; affiliate com | revenue | grouped | open | 2026-12-12 |  |
| 333 | Revenue tracking in GA4 on 8 sites: GA4 records no revenue (no AdSense / Ad Manager link, no purchase or ad_impression events with value); only you can set this | group:revenue-tracking | owner | open | 2026-12-12 |  |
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

Non-overlapping estimate: **+0 organic clicks a month** across 6 pages after confidence haircuts. Arithmetic against a CTR curve, not a forecast.

**Days 1-30: stop the leaks** · Fixes that need no new content and pay back fastest.
- Add contextual links from strong pages to pages that need crawl and ranking help (driver: link /weight-loss/a-long-walk-or-a-short-hiit-workout/ from /fitness/how-long-does-it-take-for-hiit-results/)
- Rewrite titles and descriptions where the position earns more clicks than the page gets (driver: drop "| GearUpToFit" from the SEO title template (fixes 433 titles over 65 characters at once))
  - drop 3 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages · +0/mo adj. · 50% conf. · 1w
  - Bing indexes 96,607 URLs but the sitemap lists 530: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or  · +0/mo adj. · 50% conf. · 1w
  - 7 pages earn Bing clicks but are missing from the sitemap: add the ones that should rank, so Google discovers them too · +0/mo adj. · 50% conf. · 1w
  - link /weight-loss/a-long-walk-or-a-short-hiit-workout/ from /fitness/how-long-does-it-take-for-hiit-results/ · +0/mo adj. · 35% conf. · 1w

**Days 31-60: convert what already ranks** · Refreshes, consolidation and pages Google knows but skips.
- Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones (driver: No manual action or security issue (checked 2026-12-04): Google's algorithmic quality judgement is limiting cr)
  - No manual action or security issue (checked 2026-12-04): Google's algorithmic quality judgement is limiting crawling. Watch: the engine's co · +0/mo adj. · 30% conf. · 2w
  - 849 of 1350 published posts (63%) are live outside the sitemap; 19 of 20 sampled answer noindex (est. 807 noindexed, medium confidence); 30  · +0/mo adj. · 30% conf. · 2w

**Days 61-90: compound** · Slower work started now so it lands in months 4 to 6.

**AI visibility** (not valued in clicks)
- #53 owner: set name on homepage schema to "GearUpToFit" · P2 · est. +57 ai_sessions/28d, None conf.
- #151 owner: Stop bulk date changes: 175 of 501 posts (35%) on gearuptofit.com changed their sitemap date on 2026-12-04 without an engine save. Change a  · P3 · est. +0 clicks/28d, None conf.
- #117 owner: Bing indexes 99,067 URLs but the sitemap lists 530: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or  · P3 · unvalued

**Monetization** (not valued in clicks)
- #11 owner: add a relevant affiliate recommendation, display ads or an email opt-in on /shoe-finder/ · P3 · unvalued
- #12 owner: add 2-3 recommended products (with rel="sponsored" links) near the answer on /running/cool-down-stretches-outdoor-running/ · P3 · unvalued
- #123 owner: add 2-3 recommended products (with rel="sponsored" links) near the answer on /fitness/fascia-release-methods/ · P3 · unvalued

**Search hygiene** (not valued in clicks)
- #27 owner: shorten the title on 32 new/updated page(s), e.g. /review/best-compression-boots/ · P3 · est. 32 pages, None conf.
- #232 owner: shorten the meta description on 9 new/updated page(s), e.g. /review/amazfit-balance-2/ · P4 · est. 9 pages, None conf.
- #30 owner: fix broken internal link on 1 new/updated page(s), e.g. /fitness-and-health-calculators/meal-calorie-calculator/ · P4 · est. 1 pages, None conf.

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

- 2026-12-11 published https://gearuptofit.com/review/asics-superblast-3/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (80 chars)
- 2026-12-11 published https://gearuptofit.com/review/best-daily-running-shoes/; indexing: GSC inspection queued for 2026-12-12; fixes: shorten the title (70 chars)
- 2026-12-11 published https://gearuptofit.com/review/most-comfortable-shoes/; indexing: GSC inspection queued for 2026-12-13; fixes: shorten the title (83 chars)
- 2026-12-11 published https://gearuptofit.com/fitness/breathing-exercises-for-runners/; indexing: GSC URL is unknown to Google
- 2026-12-11 published https://gearuptofit.com/running/return-to-running-after-injury/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-11 published https://gearuptofit.com/fitness/negative-side-effects-of-rebounding/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (75 chars)
- 2026-12-11 published https://gearuptofit.com/review/nike-pegasus-42/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (84 chars)
- 2026-12-11 published https://gearuptofit.com/running/running-stress-management/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (67 chars)
- 2026-12-11 published https://gearuptofit.com/review/adidas-takumi-sen-11/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (72 chars)
- 2026-12-11 published https://gearuptofit.com/fitness-and-health-calculators/lean-body-mass-calculator/; indexing: GSC URL is unknown to Google
- 2026-12-11 published https://gearuptofit.com/fitness/how-to-set-fitness-goals/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (74 chars)
- 2026-12-11 published https://gearuptofit.com/review/best-sports-watches-for-interval-training/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-11 published https://gearuptofit.com/fitness/the-psychology-of-fitness-motivation-discipline-and-success/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (71 chars)
- 2026-12-11 published https://gearuptofit.com/fitness/what-time-does-planet-fitness-close/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (72 chars)
- 2026-12-11 published https://gearuptofit.com/fitness/mobility-flow-routines/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-11 published https://gearuptofit.com/fitness/paleotraining-an-effective-training-method/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (73 chars)
- 2026-12-11 published https://gearuptofit.com/running/dynamic-warmup-routines-outdoor-running/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-11 published https://gearuptofit.com/fitness/how-carbs-can-impact-performance/; indexing: GSC URL is unknown to Google; fixes: shorten the title (68 chars)
- 2026-12-11 published https://gearuptofit.com/fitness/body-weight-amrap-workouts/; indexing: GSC URL is unknown to Google; fixes: shorten the title (72 chars)
- 2026-12-11 published https://gearuptofit.com/running/running-outside-for-beginners/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (68 chars)
- 2026-12-11 published https://gearuptofit.com/fitness/high-intensity-interval-training-hiit-for-beginners-over-50/; indexing: GSC URL is unknown to Google; fixes: shorten the title (83 chars)
- 2026-12-11 published https://gearuptofit.com/fitness/signs-youre-overdoing-cardio/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (75 chars)
- 2026-12-11 published https://gearuptofit.com/running/running-2-miles-a-day/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (78 chars)
- 2026-12-11 published https://gearuptofit.com/fitness/personalized-workout-plan/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (70 chars)
- 2026-12-11 published https://gearuptofit.com/nutrition/eat-like-a-celebrity-and-dont-get-fat/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (82 chars)
- 2026-12-11 published https://gearuptofit.com/running/tapering-strategies/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (75 chars)
- 2026-12-11 published https://gearuptofit.com/fitness/how-effective-is-20-minutes-of-hiit/; indexing: GSC URL is unknown to Google; fixes: shorten the title (72 chars)
- 2026-12-11 published https://gearuptofit.com/weight-loss/eating-right-for-an-endomorphic-body-type/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (71 chars)
- 2026-12-11 published https://gearuptofit.com/fitness/deadlift-squat-program/; indexing: GSC URL is unknown to Google
- 2026-12-11 published https://gearuptofit.com/running/why-are-you-running/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (83 chars)
- 2026-12-11 published https://gearuptofit.com/review/adidas-hyperboost-edge/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (76 chars); shorten the meta description (179 chars)
- 2026-12-11 published https://gearuptofit.com/review/garmin-instinct-3-crossover-amoled/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (81 chars)
- 2026-12-11 published https://gearuptofit.com/running/running-biomechanics-and-injury-prevention/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (74 chars)
- 2026-12-11 published https://gearuptofit.com/running/heart-rate-training-for-runners/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (81 chars)
- 2026-12-11 published https://gearuptofit.com/fitness-and-health-calculators/calorie-counter-and-meal-planner/; indexing: GSC URL is unknown to Google; fixes: shorten the title (88 chars)
- 2026-12-11 published https://gearuptofit.com/running/essential-outdoor-running-gear/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-11 published https://gearuptofit.com/nutrition/best-foods-for-increasing-metabolism/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (72 chars)
- 2026-12-11 published https://gearuptofit.com/fitness-and-health-calculators/how-body-fat-is-calculated/; indexing: GSC URL is unknown to Google; fixes: shorten the title (77 chars)
- 2026-12-11 published https://gearuptofit.com/running/running-before-or-after-a-workout/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (85 chars)
- 2026-12-11 published https://gearuptofit.com/running/impact-of-weather-conditions-on-running-performance/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (82 chars)
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/advanced-fitness-calculator/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/bmi-and-body-composition/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/bmi-and-metabolic-health/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/bmi-guide-for-beginners/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/bmi-reduction-tips/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/body-fat-percentage-for-men-and-women/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/calculate-bmi-bmr-and-whr-now/: Crawled - currently not indexed
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/calculate-macronutrients-for-weight-loss/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/calories-burned-unveiled-what-daily-activities-really-contribute/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/calories-unveiled-mastering-daily-calorie-needs-and-meal-planning/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/fat-burning-heart-rate-calculator/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/find-your-ideal-weight/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/health-and-fitness-calculators/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/nutritional-value-analyzer/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/sleep-efficiency-calculator/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/the-effectiveness-of-digital-blood-pressure-monitors/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/unlocking-your-fitness-potential-beyond-bmi-and-body-fat-percentage/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/10-health-benefits-of-wearing-a-fitness-tracker/: Crawled - currently not indexed
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/anaerobic-metabolism-workouts/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/beginners-guide-to-strength-training-for-women-over-50/: Crawled - currently not indexed
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/benefits-of-fasted-training/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/boxing-for-weight-loss-results-the-complete-guide/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/breathwork-athletic-performance/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/cardio-workout-for-fat-loss/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/crossfit-vs-bodybuilding/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/crossfit-vs-bootcamp/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/crossfit-vs-orangetheory/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/different-types-of-fitness/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/does-planet-fitness-have-showers/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/exercising-easier-when-you-feel-overwhelmed/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/exercising-with-kids/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/get-out-of-shape/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/hiit-for-flexibility/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/how-good-are-hiit-workouts/: Crawled - currently not indexed
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/how-good-is-hiit-for-weight-loss/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/how-long-does-it-take-for-hiit-results/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/how-long-does-it-take-to-increase-flexibility/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/how-long-does-it-take-to-walk-2-miles/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/how-many-calories-does-hiit-burn/: URL is unknown to Google
- 2026-12-11 GSC inspection of https://gearuptofit.com/fitness/how-much-rest-between-hiit-workouts/: URL is unknown to Google
_… 820 older lines in data/sections/gearuptofit.com/_

## Entity audit

_Checked 2026-12-10. No entity block in sites.yaml: nothing compared._

Surfaces: https://gearuptofit.com/, https://gearuptofit.com/about-us/, https://gearuptofit.com/contact/
Organization sameAs: none

## Weekly results

- 2026-11-29–2026-12-05 · engines:  · alerts {} · search {'clicks': 1.0, 'weekday': 1.0, 'nonbrand': None, 'impressions': 33.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 2.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 2.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 2.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 1.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 1.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 1.0}
- 2026-11-15–2026-11-21 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 11.0}

## Reddit log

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

_Week to 2026-12-11_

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
