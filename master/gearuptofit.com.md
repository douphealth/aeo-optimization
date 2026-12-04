# GearUpToFit — AEO master doc

_Generated 2026-12-04 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/gearuptofit.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 80/100 over 516 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 530 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 18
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
| 123 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /fitness/fascia-release-methods/ | monetization | owner | open | 2026-11-30 |  |
| 11 | add a relevant affiliate recommendation, display ads or an email opt-in on /shoe-finder/ | monetization | owner | open | 2026-11-28 |  |
| 142 | add to llms.txt on 3 new/updated page(s), e.g. /review/best-sports-watches-for-triathletes/ | publish-to-index | Eng | open | 2026-12-01 |  |
| 12 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /running/cool-down-stretches-outdoor-running/ | monetization | owner | open | 2026-11-28 |  |
| 53 | set name on homepage schema to "GearUpToFit" | entity audit | Eng | open | 2026-11-28 |  |
| 73 | concentrate: Google indexes 1 of 530 URLs (0%). Merge or noindex the weakest 25 (thin or low-scoring) and point internal links at the best 20 not-indexed pages | index:concentrate | owner | open | 2026-11-30 |  |
| 138 | add internal links to 29 pages that need them (plan: data/links/gearuptofit.com.json) · the fixer adds them where the anchor already appears | links | agent | open | 2026-12-01 |  |
| 30 | fix  broken internal link on 1 new/updated page(s), e.g. /fitness-and-health-calculators/meal-calorie-calculator/ | publish-to-index | Eng | open | 2026-11-28 |  |
| 220 | use exactly one H on 1 new/updated page(s), e.g. /fitness-and-health-calculators/advanced-fitness-calculator/ | publish-to-index | Eng | open | 2026-12-03 |  |
| 137 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /fitness/the-best-sports-to-play-for-a-good-workout/ | monetization | owner | open | 2026-11-30 |  |
| 75 | drop 3 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | Eng | open | 2026-11-30 |  |
| 117 | Bing indexes 99,067 URLs but the sitemap lists 530: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each patter | bing:bing_bloat | owner | open | 2026-11-30 |  |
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

- 2026-12-03 published https://gearuptofit.com/review/running-shoes/asics-mens-gel-kayano-32/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04
- 2026-12-03 published https://gearuptofit.com/nutrition/vegan-nutrition-for-athletes/; indexing: IndexNow skipped, GSC inspection queued for 2026-12-04; fixes: shorten the title (71 chars); fix 4 broken internal link(s), e.g. https://gearuptofit.com/12-life-changing-tips-for-healthy-transformation/
- 2026-12-03 published https://gearuptofit.com/health/athletes-with-asthma/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04; fixes: shorten the title (77 chars)
- 2026-12-03 published https://gearuptofit.com/weight-loss/how-to-get-rid-of-a-pooch-stomach/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04; fixes: shorten the title (70 chars)
- 2026-12-03 published https://gearuptofit.com/nutrition/eat-like-a-celebrity-and-dont-get-fat/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04; fixes: shorten the title (82 chars)
- 2026-12-03 published https://gearuptofit.com/review/best-sports-watches-for-interval-training/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04
- 2026-12-03 published https://gearuptofit.com/review/asics-gel-nimbus-27/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04; fixes: shorten the title (71 chars)
- 2026-12-03 published https://gearuptofit.com/review/nike-alphafly-4/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-04; fixes: shorten the title (68 chars)
- 2026-12-03 published https://gearuptofit.com/fitness/anaerobic-metabolism-workouts/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-05; fixes: shorten the title (71 chars)
- 2026-12-03 published https://gearuptofit.com/fitness/breathing-exercises-for-runners/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-05
- 2026-12-03 published https://gearuptofit.com/fitness/breathwork-athletic-performance/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-05; fixes: shorten the title (71 chars)
- 2026-12-03 published https://gearuptofit.com/review/best-sports-watches-for-triathletes/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-05; fixes: shorten the meta description (208 chars)
- 2026-12-03 published https://gearuptofit.com/review/garmin-forerunner-965-review/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-05
- 2026-12-03 published https://gearuptofit.com/weight-loss/13-tasty-smoothies-to-lose-belly-fat-fast/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-05; fixes: shorten the title (76 chars)
- 2026-12-03 published https://gearuptofit.com/review/best-racquetball-glove/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-05; fixes: shorten the title (72 chars)
- 2026-12-03 published https://gearuptofit.com/running/why-are-you-running/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-05; fixes: shorten the title (83 chars)
- 2026-12-03 published https://gearuptofit.com/fitness/crossfit-vs-pilates/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-05; fixes: shorten the title (68 chars)
- 2026-12-03 published https://gearuptofit.com/nutrition/diet-for-calisthenics/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-05; fixes: shorten the title (75 chars)
- 2026-12-03 published https://gearuptofit.com/weight-loss/best-waist-trainer-for-weight-loss/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC inspection queued for 2026-12-05; fixes: shorten the title (73 chars)
- 2026-12-03 recovered https://gearuptofit.com/nutrition/5000-calories-a-day/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (81 chars)
- 2026-12-03 recovered https://gearuptofit.com/health/ranking-the-best-vitamins-for-energy-and-tiredness/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (83 chars)
- 2026-12-03 recovered https://gearuptofit.com/running/new-to-running-here-are-11-tips-to-help-you-get-started/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (81 chars)
- 2026-12-03 recovered https://gearuptofit.com/weight-loss/the-physician-weight-loss-diet-plan/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (73 chars)
- 2026-12-03 recovered https://gearuptofit.com/weight-loss/why-am-i-not-in-ketosis/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://gearuptofit.com/fitness/video-workout/the-best-abs-workout/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (79 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness/does-planet-fitness-have-showers/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (69 chars)
- 2026-12-03 recovered https://gearuptofit.com/health/supplements/ranking-the-best-energy-supplements-for-chronic-fatigue/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (76 chars)
- 2026-12-03 recovered https://gearuptofit.com/health/supplements/ranking-the-best-calcium-supplement-for-women/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (75 chars)
- 2026-12-03 recovered https://gearuptofit.com/nutrition/post-workout-protein-shakes-recipes/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (71 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness-and-health-calculators/bmi-for-active-lifestyles/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (69 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness-and-health-calculators/bmi-and-body-composition/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (72 chars); fix 1 broken internal link(s), e.g. https://gearuptofit.com/benefits-of-the-stair-master/
- 2026-12-03 recovered https://gearuptofit.com/fitness-and-health-calculators/bmi-guide-for-beginners/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (76 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness-and-health-calculators/advanced-fitness-calculator/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (70 chars); use exactly one H1 (found 2)
- 2026-12-03 recovered https://gearuptofit.com/fitness/top-10-strength-training-exercises/; indexing: IndexNow skipped, GSC not inspected; fixes: fix 1 broken internal link(s), e.g. https://gearuptofit.com/author/fitness-team/
- 2026-12-03 recovered https://gearuptofit.com/fitness/essential-oils-in-sports-recovery/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (76 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness/deadlift-squat-program/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://gearuptofit.com/fitness/push-ups-with-rings/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (68 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/polar-pacer-pro-gps-watch/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (70 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/best-crossfit-skipping-rope/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (70 chars)
- 2026-12-03 recovered https://gearuptofit.com/running/running-for-seniors/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (67 chars)
- 2026-12-03 recovered https://gearuptofit.com/weight-loss/a-guide-to-calorie-cycling-for-weight-loss/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (76 chars)
- 2026-12-03 recovered https://gearuptofit.com/running/barefoot-running/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (68 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness/hiit-for-endurance-athletes/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (75 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness/alternatives-to-hiit/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://gearuptofit.com/nutrition/low-carb-diet/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (69 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness-and-health-calculators/unlocking-your-fitness-potential-beyond-bmi-and-body-fat-percentage/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (82 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness-and-health-calculators/body-fat-percentage-for-men-and-women/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (71 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/running-shoes/new-balance-trail-running-shoes/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (84 chars)
- 2026-12-03 recovered https://gearuptofit.com/running/new-technologies-in-running-shoes/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (68 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness-and-health-calculators/find-your-ideal-weight/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (76 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/nike-vomero-18/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (74 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/best-running-shoes-for-heavy-runners/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (87 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/suunto-vertical-2-2/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (81 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/amazfit-active-max/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (82 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/garmin-venu-x1/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (74 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/puma-magmax-2/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (74 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/asics-gel-nimbus-28/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (73 chars); shorten the meta description (173 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/fitbit-sense-2-review/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (72 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/asics-megablast/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://gearuptofit.com/review/suunto-race-2/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (70 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/garmin-venu-4/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (73 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/garmin-fenix-8-pro/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (80 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/on-cloudsurfer-2/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (75 chars)
- 2026-12-03 recovered https://gearuptofit.com/nutrition/keto-diet-in-endurance-sports/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (84 chars)
- 2026-12-03 recovered https://gearuptofit.com/nutrition/eating-proteins-for-breakfast/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (68 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/galaxy-watch-ultra/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (71 chars)
- 2026-12-03 recovered https://gearuptofit.com/running/running-shoe-trends/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://gearuptofit.com/nutrition/the-best-times-to-drink-water-throughout-the-day/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (76 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness-and-health-calculators/body-fat-calculator/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (69 chars)
- 2026-12-03 recovered https://gearuptofit.com/running/outdoor-running-vs-treadmill/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (74 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness/how-to-set-fitness-goals/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (74 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/samsung-galaxy-watch-7/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (66 chars)
- 2026-12-03 recovered https://gearuptofit.com/nutrition/ranking-the-best-bone-broth/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (66 chars)
- 2026-12-03 recovered https://gearuptofit.com/nutrition/ranking-the-best-choline-supplements/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (78 chars)
- 2026-12-03 recovered https://gearuptofit.com/nutrition/ranking-the-best-superfoods/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (78 chars)
- 2026-12-03 recovered https://gearuptofit.com/fitness-and-health-calculators/daily-calories-burned-calculation-tool/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (76 chars)
- 2026-12-03 recovered https://gearuptofit.com/running/long-run-nutrition/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://gearuptofit.com/review/suunto-9-peak-pro/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (79 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/suunto-race-titanium/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (74 chars)
- 2026-12-03 recovered https://gearuptofit.com/review/calisthenics-bars/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (71 chars)
_… 139 older lines in data/sections/gearuptofit.com/_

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

_Week to 2026-12-04_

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
