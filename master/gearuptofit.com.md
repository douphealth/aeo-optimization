# GearUpToFit — AEO master doc

_Generated 2026-12-03 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/gearuptofit.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 81/100 over 516 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 530 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 20
- Google index: 1/530 sitemap URLs indexed (0%) · 151 crawled-not-indexed · 0 discovered · 378 unknown (inspected 2026-11-27)
- Search Console 2026-10-31..2026-11-27: 2 clicks · 35 impressions · position 13.1 · 0 findings (period-over-period (api))
- 90-day plan: +15 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 151 | Stop bulk date changes: 64 of 501 posts (13%) on gearuptofit.com changed their sitemap date on 2026-11-30, 11 of them engine saves. Change a page's date only wi | quality | Owner | open | 2026-12-01 |  |
| 72 | 378 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to indexable URLs only | index:discovery | agent | open | 2026-11-30 |  |
| 27 | shorten the title on 32 new/updated page(s), e.g. /review/best-compression-boots/ | publish-to-index | Eng | open | 2026-11-28 |  |
| 1 | drop "/ GearUpToFit" from the SEO title template (fixes 435 titles over 65 characters at once) | seo:template | Eng | open | 2026-11-28 |  |
| 164 | replace the intro on https://gearuptofit.com/review/best-yoga-mats-for-beginners/ with the drafted answer to "7 Best Yoga Mats for Beginners 2026: Expert Grip G | docs pass | unassigned | open | 2026-12-01 |  |
| 165 | replace the intro on https://gearuptofit.com/review/best-budget-smartwatches-for-fitness-tracking/ with the drafted answer to "Best Budget Smartwatches for Fitn | docs pass | unassigned | open | 2026-12-01 |  |
| 166 | replace the intro on https://gearuptofit.com/weight-loss/ways-to-lose-weight-for-summer/ with the drafted answer to "How to Lose Weight for Summer: 10 Sustainab | docs pass | unassigned | open | 2026-12-01 |  |
| 167 | replace the intro on https://gearuptofit.com/review/fastest-running-shoes-for-regular-runners/ with the drafted answer to "Fastest Running Shoes 2026: Speed Gui | docs pass | unassigned | open | 2026-12-01 |  |
| 123 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /fitness/fascia-release-methods/ | monetization | owner | open | 2026-11-30 |  |
| 210 | shorten the meta description on 6 new/updated page(s), e.g. /health/supplements/ranking-the-best-pills-to-lose-belly-fat/ | publish-to-index | Eng | open | 2026-12-03 |  |
| 11 | add a relevant affiliate recommendation, display ads or an email opt-in on /shoe-finder/ | monetization | owner | open | 2026-11-28 |  |
| 142 | add to llms.txt on 3 new/updated page(s), e.g. /review/best-sports-watches-for-triathletes/ | publish-to-index | Eng | open | 2026-12-01 |  |
| 12 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /running/cool-down-stretches-outdoor-running/ | monetization | owner | open | 2026-11-28 |  |
| 53 | set name on homepage schema to "GearUpToFit" | entity audit | Eng | open | 2026-11-28 |  |
| 73 | concentrate: Google indexes 1 of 530 URLs (0%). Merge or noindex the weakest 25 (thin or low-scoring) and point internal links at the best 20 not-indexed pages | index:concentrate | owner | open | 2026-11-30 |  |
| 138 | add internal links to 29 pages that need them (plan: data/links/gearuptofit.com.json) · the fixer adds them where the anchor already appears | links | agent | open | 2026-12-01 |  |
| 30 | fix  broken internal link on 1 new/updated page(s), e.g. /fitness-and-health-calculators/meal-calorie-calculator/ | publish-to-index | Eng | open | 2026-11-28 |  |
| 137 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /fitness/the-best-sports-to-play-for-a-good-workout/ | monetization | owner | open | 2026-11-30 |  |
| 75 | drop 3 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | Eng | open | 2026-11-30 |  |
| 117 | Bing indexes 99,067 URLs but the sitemap lists 530: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each patter | bing:bing_bloat | owner | open | 2026-11-30 |  |
| 163 | replace the intro on https://gearuptofit.com/running/ with the drafted answer to "Run smarter with training guides, shoe advice, pace tools, and gear reviews in | docs pass | unassigned | done | 2026-12-01 | 2026-12-02 |
| 143 | shorten the meta description on 2 new/updated page(s), e.g. /review/best-sports-watches-for-triathletes/ | publish-to-index | Eng | done | 2026-12-01 | 2026-12-01 |
| 28 | add FAQPage schema on 4 new/updated page(s), e.g. /fitness/how-to-do-hiit-on-rowing-machine/ | publish-to-index | Eng | done | 2026-11-28 | 2026-11-30 |
| 74 | Search Console reads 828 URLs from the sitemaps but 530 are content pages: drop feeds, tag/category and other non-content sitemaps from the index | index:sitemap_bloat | Eng | done | 2026-11-30 | 2026-11-30 |
| 140 | 21 posts have FAQPage markup in WordPress that never reaches the live page: find the plugin or theme setting that strips <script> from post content, e.g. https: | fix | owner | done | 2026-11-30 | 2026-11-30 |
| 29 | shorten the meta description on 1 new/updated page(s), e.g. /review/best-compression-boots/ | publish-to-index | Eng | done | 2026-11-28 | 2026-11-28 |

## Alert log

_Newest first. LOST NAME / LOST CITE / TAKEOVER / WIN / NEW SOURCE from the daily lost-citation alert._


## 90-day plan

Non-overlapping estimate: **+15 organic clicks a month** across 151 pages after confidence haircuts. Arithmetic against a CTR curve, not a forecast.

**Days 1-30: stop the leaks** · Fixes that need no new content and pay back fastest.
- Rewrite titles and descriptions where the position earns more clicks than the page gets (driver: drop "| GearUpToFit" from the SEO title template (fixes 435 titles over 65 characters at once))
  - drop 3 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages · +0/mo adj. · 50% conf. · 1w
  - Bing indexes 99,003 URLs but the sitemap lists 530: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or  · +0/mo adj. · 50% conf. · 1w
  - drop "| GearUpToFit" from the SEO title template (fixes 435 titles over 65 characters at once) · +0/mo adj. · 50% conf. · 1w

**Days 31-60: convert what already ranks** · Refreshes, consolidation and pages Google knows but skips.
- Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones (driver: 378 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link)
  - 378 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to · +7/mo adj. · 30% conf. · 2w

**Days 61-90: compound** · Slower work started now so it lands in months 4 to 6.
  - concentrate: Google indexes 1 of 530 URLs (0%). Merge or noindex the weakest 25 (thin or low-scoring) and point internal links at the best 2 · +1/mo adj. · 30% conf. · 4w
  - add what competing results lack (first-hand detail, data, comparison table) and link to it from indexed pages: /review/asics-megablast/ · +0/mo adj. · 25% conf. · 4w
  - add what competing results lack (first-hand detail, data, comparison table) and link to it from indexed pages: /review/asics-novablast-4/ · +0/mo adj. · 25% conf. · 4w
  - add what competing results lack (first-hand detail, data, comparison table) and link to it from indexed pages: /weight-loss/the-metabolic-re · +0/mo adj. · 25% conf. · 4w

**AI visibility** (not valued in clicks)
- #28 Eng: add FAQPage schema on 4 new/updated page(s), e.g. /fitness/how-to-do-hiit-on-rowing-machine/
- #53 Eng: set name on homepage schema to "GearUpToFit"
- #117 owner: Bing indexes 99,067 URLs but the sitemap lists 530: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or 

**Monetization** (not valued in clicks)
- #123 owner: add 2-3 recommended products (with rel="sponsored" links) near the answer on /fitness/fascia-release-methods/
- #11 owner: add a relevant affiliate recommendation, display ads or an email opt-in on /shoe-finder/
- #12 owner: add 2-3 recommended products (with rel="sponsored" links) near the answer on /running/cool-down-stretches-outdoor-running/

**Search hygiene** (not valued in clicks)
- #27 Eng: shorten the title on 32 new/updated page(s), e.g. /review/best-compression-boots/
- #30 Eng: fix  broken internal link on 1 new/updated page(s), e.g. /fitness-and-health-calculators/meal-calorie-calculator/

## Changelog

- 2026-12-03 published https://gearuptofit.com/health/supplements/ranking-the-best-pills-to-lose-belly-fat/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (70 chars); shorten the meta description (172 chars)
- 2026-12-03 published https://gearuptofit.com/fitness-and-health-calculators/the-effectiveness-of-digital-blood-pressure-monitors/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (79 chars)
- 2026-12-03 published https://gearuptofit.com/fitness/indoor-climbing-fitness-benefits/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (73 chars)
- 2026-12-03 published https://gearuptofit.com/health/supplements/ranking-the-best-supplements-to-reduce-cortisol/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: shorten the title (68 chars)
- 2026-12-03 published https://gearuptofit.com/review/apple-watch-series-11-for-runners/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (72 chars)
- 2026-12-03 published https://gearuptofit.com/review/apple-watch-series-12/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (73 chars)
- 2026-12-03 published https://gearuptofit.com/review/apple-watch-ultra-3-vs-apple-watch-series-11/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: shorten the title (80 chars)
- 2026-12-03 published https://gearuptofit.com/review/apple-watch-vs-garmin/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (74 chars)
- 2026-12-03 published https://gearuptofit.com/review/best-electrolyte-powders-for-runners/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: shorten the title (105 chars); shorten the meta description (218 chars)
- 2026-12-03 published https://gearuptofit.com/review/best-fitness-trackers/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: shorten the title (68 chars)
- 2026-12-03 published https://gearuptofit.com/review/coros-pace-4/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (83 chars)
- 2026-12-03 published https://gearuptofit.com/review/headphones/aftershokz-trekz-air-review/; indexing: IndexNow skipped, GSC URL is unknown to Google; fixes: shorten the title (77 chars); fix 1 broken internal link(s), e.g. https://gearuptofit.com/are-you-ready-to-run-benefits-versus-risks/
- 2026-12-03 published https://gearuptofit.com/review/hoka-speedgoat-7/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: shorten the title (69 chars)
- 2026-12-03 published https://gearuptofit.com/review/samsung-galaxy-watch-8-classic/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (84 chars); shorten the meta description (169 chars)
- 2026-12-03 published https://gearuptofit.com/running/best-running-shoes-outdoor-workouts/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (71 chars)
- 2026-12-03 published https://gearuptofit.com/running/how-should-trail-running-shoes-fit/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (69 chars)
- 2026-12-03 published https://gearuptofit.com/running/return-to-running-after-injury/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google
- 2026-12-03 published https://gearuptofit.com/review/garmin-venu-2-plus-review/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google
- 2026-12-03 published https://gearuptofit.com/review/garmin-instinct-3-vs-fenix-8/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (82 chars)
- 2026-12-03 published https://gearuptofit.com/review/garmin-venu-sq-2/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (80 chars)
- 2026-12-03 published https://gearuptofit.com/health/supplements/ranking-the-best-over-the-counter-weight-loss-pills/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (80 chars); shorten the meta description (183 chars)
- 2026-12-03 published https://gearuptofit.com/review/best-massage-guns-for-muscle-recovery/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: shorten the title (73 chars)
- 2026-12-03 published https://gearuptofit.com/review/garmin-fenix-8/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (76 chars)
- 2026-12-03 published https://gearuptofit.com/health/ranking-the-best-cough-drops/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04
- 2026-12-03 published https://gearuptofit.com/review/adidas-takumi-sen-11/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04; fixes: shorten the title (72 chars)
- 2026-12-03 published https://gearuptofit.com/review/best-compression-boots/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04; fixes: shorten the title (98 chars); shorten the meta description (201 chars)
- 2026-12-03 published https://gearuptofit.com/review/best-walking-pads-for-weight-loss/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04; fixes: shorten the title (76 chars)
- 2026-12-03 published https://gearuptofit.com/review/garmin-enduro-4-vs-enduro-3/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04; fixes: shorten the title (86 chars)
- 2026-12-03 published https://gearuptofit.com/review/garmin-fenix-8-vs-enduro-3/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04; fixes: shorten the title (78 chars)
- 2026-12-03 published https://gearuptofit.com/review/nike-vaporfly-4/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04; fixes: shorten the title (67 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/suunto-vertical-titanium/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (71 chars)
- 2026-12-03 recovered https://gearuptofit.com/nutrition/vegan-diet-for-fitness/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (76 chars); shorten the meta description (204 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/nike-pegasus-41/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (72 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/best-shoes-for-rowing/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (80 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/coros-pace-3-review/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (73 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness/vo2-max-improving-running-performance/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (78 chars)
- 2026-12-03 recovered https://gearuptofit.com/nutrition/1250-calorie-meal-plan/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (71 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness-and-health-calculators/calculate-your-calorie-burn-today/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (82 chars)
- 2026-12-03 recovered https://gearuptofit.com/weight-loss/lose-20-pounds-in-a-month-diet-plan-free/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (70 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness-and-health-calculators/bmi-vs-bmr/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (73 chars)
- 2026-12-01 published https://gearuptofit.com/fitness/5-effective-ways-to-improve-your-yoga-workouts/; indexing: IndexNow skipped, GSC URL is unknown to Google; fixes: shorten the title (70 chars); add FAQPage schema (10 Q&A visible)
- 2026-12-01 published https://gearuptofit.com/fitness/anaerobic-metabolism-workouts/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (71 chars)
- 2026-12-01 published https://gearuptofit.com/fitness/beginner-tips-surviving-your-first-time-at-the-gym/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (75 chars)
- 2026-12-01 published https://gearuptofit.com/fitness/benefits-of-stretching-before-bed/; indexing: IndexNow skipped, GSC URL is unknown to Google; fixes: shorten the title (80 chars); add FAQPage schema (7 Q&A visible)
- 2026-12-01 published https://gearuptofit.com/fitness/best-clothing-for-staying-active-in-hot-weather/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (74 chars)
- 2026-12-01 published https://gearuptofit.com/fitness/crossfit-workouts-for-beginners/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (66 chars)
- 2026-12-01 published https://gearuptofit.com/fitness/kettlebells-vs-dumbbells/; indexing: IndexNow skipped, GSC URL is unknown to Google; fixes: shorten the title (78 chars); add FAQPage schema (4 Q&A visible)
- 2026-12-01 published https://gearuptofit.com/fitness/mobility-flow-routines/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google
- 2026-12-01 published https://gearuptofit.com/fitness/video-workout/full-body-stretch-routine-15-mins/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google
- 2026-12-01 published https://gearuptofit.com/health/stay-ahead-of-the-game-hydration-tips/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (83 chars)
- 2026-12-01 published https://gearuptofit.com/health/supplements/ranking-the-best-fish-oil-supplements/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (70 chars)
- 2026-12-01 published https://gearuptofit.com/health/supplements/ranking-the-best-iron-supplement-for-women/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (76 chars)
- 2026-12-01 published https://gearuptofit.com/review/adidas-adios-pro-4-vs-nike-alphafly-3/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (93 chars)
- 2026-12-01 published https://gearuptofit.com/review/adidas-takumi-sen-11/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (72 chars)
- 2026-12-01 published https://gearuptofit.com/review/adizero-adios-pro-4-vs-metaspeed-sky-edge-paris/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: shorten the title (73 chars)
- 2026-12-01 published https://gearuptofit.com/review/airpods-pro-3/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (81 chars)
- 2026-12-01 published https://gearuptofit.com/review/best-sports-watches-for-triathletes/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the meta description (208 chars); add to llms.txt
- 2026-12-01 published https://gearuptofit.com/review/best-yoga-mats-for-beginners/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (76 chars)
- 2026-12-01 published https://gearuptofit.com/review/garmin-forerunner-165/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: shorten the title (72 chars); add to llms.txt
- 2026-12-01 published https://gearuptofit.com/review/garmin-forerunner-70/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (76 chars)
- 2026-12-01 published https://gearuptofit.com/review/garmin-forerunner-965-review/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google
- 2026-12-01 published https://gearuptofit.com/review/hoka-clifton-pro/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (74 chars)
- 2026-12-01 published https://gearuptofit.com/review/most-comfortable-shoes/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: shorten the title (83 chars)
- 2026-12-01 published https://gearuptofit.com/review/pixel-watch-5/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (87 chars); add to llms.txt
- 2026-12-01 published https://gearuptofit.com/review/saucony-endorphin-azura/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: shorten the title (75 chars)
- 2026-12-01 published https://gearuptofit.com/running/fueling-tips-for-every-runner/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (75 chars)
- 2026-12-01 published https://gearuptofit.com/running/the-best-running-sneakers-for-achilles-tendonitis/; indexing: IndexNow skipped, GSC URL is unknown to Google; fixes: shorten the title (71 chars); add FAQPage schema (7 Q&A visible)
- 2026-12-01 published https://gearuptofit.com/review/best-running-shoes-for-ball-of-foot-pain/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (74 chars)
- 2026-12-01 published https://gearuptofit.com/review/best-budget-gps-running-watch-under-200/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (84 chars)
- 2026-12-01 published https://gearuptofit.com/review/best-running-shoes-for-plantar-fasciitis/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google
- 2026-12-01 published https://gearuptofit.com/fitness-and-health-calculators/sleep-efficiency-calculator/; indexing: IndexNow skipped, GSC URL is unknown to Google; fixes: shorten the title (82 chars); use exactly one H1 (found 2)
- 2026-12-01 published https://gearuptofit.com/fitness/cardio-workout-for-fat-loss/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (66 chars)
- 2026-12-01 published https://gearuptofit.com/fitness-and-health-calculators/fat-burning-heart-rate-calculator/; indexing: IndexNow skipped, GSC URL is unknown to Google; fixes: shorten the title (71 chars); add FAQPage schema (6 Q&A visible)
- 2026-12-01 published https://gearuptofit.com/health/supplements/best-thermogenic-supplements-for-fat-loss/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (67 chars)
- 2026-12-01 published https://gearuptofit.com/fitness-and-health-calculators/calculate-macronutrients-for-weight-loss/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (75 chars); shorten the meta description (168 chars)
- 2026-12-01 published https://gearuptofit.com/weight-loss/13-tasty-smoothies-to-lose-belly-fat-fast/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (76 chars)
- 2026-12-01 published https://gearuptofit.com/weight-loss/the-best-meal-plan-for-losing-belly-fat/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (75 chars)
- 2026-12-01 published https://gearuptofit.com/nutrition/vegetarian-meals-for-weight-loss/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: shorten the title (69 chars)
- 2026-12-01 published https://gearuptofit.com/fitness/walking-to-reduce-belly-fat/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google
- 2026-12-01 published https://gearuptofit.com/review/best-budget-smartwatches-for-fitness-tracking/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: shorten the title (83 chars)
_… 40 older lines in data/sections/gearuptofit.com/_

## Entity audit

_Checked 2026-12-03. Canonical: {'name': 'GearUpToFit', 'url': 'https://gearuptofit.com/'}. no canonical description in sites.yaml; homepage says "Independent running shoe reviews, GPS watch guides and 16+ free fitness calculators. Find the right shoe for your foot, surface and mileage in two min"_

| surface | field | theirs | canonical | owner | status |
|---|---|---|---|---|---|
| homepage schema | name | Gear Up to Fit | GearUpToFit | Eng | open |

Brand-name variants: {'Gear Up to Fit': 8}
All clear: homepage, about-us, contact
Unchecked (blocked or down): none

## Weekly results

- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 2.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 2.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 2.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 1.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 1.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 1.0}
- 2026-11-15–2026-11-21 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 11.0}

## Reddit log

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

_Week to 2026-12-03_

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
