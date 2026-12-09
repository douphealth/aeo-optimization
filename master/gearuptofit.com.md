# GearUpToFit — AEO master doc

_Generated 2026-12-09 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/gearuptofit.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 79/100 over 516 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 530 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 27
- Google index: 1/530 sitemap URLs indexed (0%) · 103 crawled-not-indexed · 0 discovered · 426 unknown (inspected 2026-12-07)
- Search Console 2026-11-07..2026-12-04: 1 clicks · 33 impressions · position 16.7 · 0 findings (period-over-period (api))
- 90-day plan: +0 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 151 | Stop bulk date changes: 72 of 501 posts (14%) on gearuptofit.com changed their sitemap date on 2026-12-07 without an engine save. Change a page's date only with | quality | owner | open | 2026-12-01 |  |
| 27 | shorten the title on 32 new/updated page(s), e.g. /review/best-compression-boots/ | publish-to-index | owner | open | 2026-11-28 |  |
| 1 | drop "/ GearUpToFit" from the SEO title template (fixes 435 titles over 65 characters at once) | seo:template | owner | open | 2026-11-28 |  |
| 232 | shorten the meta description on 9 new/updated page(s), e.g. /review/amazfit-balance-2/ | publish-to-index | owner | open | 2026-12-04 |  |
| 11 | add a relevant affiliate recommendation, display ads or an email opt-in on /shoe-finder/ | monetization | owner | open | 2026-11-28 |  |
| 287 | set an og:image on 4 new/updated page(s), e.g. /review-methodology/testing-log/ | publish-to-index | owner | open | 2026-12-08 |  |
| 142 | add to llms.txt on 3 new/updated page(s), e.g. /review/best-sports-watches-for-triathletes/ | publish-to-index | owner | open | 2026-12-01 |  |
| 12 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /running/cool-down-stretches-outdoor-running/ | monetization | owner | open | 2026-11-28 |  |
| 53 | set name on homepage schema to "GearUpToFit" | entity audit | owner | open | 2026-11-28 |  |
| 237 | add Article/BlogPosting schema on 2 new/updated page(s), e.g. / | publish-to-index | owner | open | 2026-12-05 |  |
| 288 | serve GPTBot the full page on 2 new/updated page(s), e.g. /editorial-standards/ | publish-to-index | owner | open | 2026-12-08 |  |
| 270 | check the affiliate links still work and put the top pick next to the answer on /fitness/low-impact-workout/ | monetization | owner | open | 2026-12-07 |  |
| 138 | add internal links to 29 pages that need them (plan: data/links/gearuptofit.com.json) · the fixer adds them where the anchor already appears | links | agent | open | 2026-12-01 |  |
| 30 | fix broken internal link on 1 new/updated page(s), e.g. /fitness-and-health-calculators/meal-calorie-calculator/ | publish-to-index | owner | open | 2026-11-28 |  |
| 220 | use exactly one H1 on 1 new/updated page(s), e.g. /fitness-and-health-calculators/advanced-fitness-calculator/ | publish-to-index | owner | open | 2026-12-03 |  |
| 233 | add a meta description on 1 new/updated page(s), e.g. /running/running-pace-calculator/ | publish-to-index | owner | open | 2026-12-04 |  |
| 137 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /fitness/the-best-sports-to-play-for-a-good-workout/ | monetization | owner | open | 2026-11-30 |  |
| 241 | add a specific answer for these 9 questions to /health/supplements/ranking-the-best-over-the-counter-weight-loss-pills/, inside the sections that cover them: "b | seo:questions | owner | open | 2026-12-07 |  |
| 75 | drop 3 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | owner | open | 2026-11-30 |  |
| 271 | check eligibility for Amazon Content Partners (contentpartners.amazon.com): Amazon's Amazonbot page says sites that allow Amazonbot in robots.txt may be eligibl | monetization | owner | open | 2026-12-07 |  |
| 117 | Bing indexes 99,067 URLs but the sitemap lists 530: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each patter | bing:bing_bloat | owner | open | 2026-11-30 |  |
| 254 | No manual action or security issue (checked 2026-12-04): Google's algorithmic quality judgement is limiting crawling. Watch: the engine's content-triage queue ( | index:site_suppression | owner | open | 2026-12-07 |  |
| 255 | 849 of 1350 published posts (63%) are live outside the sitemap; 19 of 20 sampled answer noindex (est. 807 noindexed, medium confidence); 30 sampled indexable pa | index:noindex_live | owner | open | 2026-12-07 |  |
| 260 | 7 pages earn Bing clicks but are missing from the sitemap: add the ones that should rank, so Google discovers them too | bing:bing_outside_sitemap | owner | open | 2026-12-07 |  |
| 261 | lift noindex (and list in the sitemap) on the 8 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them | triage:noindex | owner | open | 2026-12-07 |  |
| 262 | 301-merge 62 live posts outside the sitemap into the sitemap page with the same slug topic, after checking each pair | triage:noindex | owner | open | 2026-12-07 |  |
| 263 | decide on 779 live posts outside the sitemap with no search history, links or twin (scaled or legacy): 410 them, or keep them noindexed | triage:noindex | owner | open | 2026-12-07 |  |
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

## Changelog

- 2026-12-09 published https://gearuptofit.com/fitness/walking-to-reduce-belly-fat/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://gearuptofit.com/fitness/is-hiit-bad-for-you/; indexing: GSC URL is unknown to Google; fixes: shorten the title (66 chars)
- 2026-12-09 published https://gearuptofit.com/review/apple-watch-ultra-4/; indexing: GSC URL is unknown to Google; fixes: shorten the title (73 chars); shorten the meta description (169 chars)
- 2026-12-09 published https://gearuptofit.com/fitness/top-10-fitness-trends/; indexing: GSC URL is unknown to Google; fixes: shorten the title (79 chars)
- 2026-12-09 published https://gearuptofit.com/nutrition/ranking-the-best-choline-supplements/; indexing: GSC URL is unknown to Google; fixes: shorten the title (78 chars)
- 2026-12-09 published https://gearuptofit.com/nutrition/ranking-the-best-stevia/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (68 chars)
- 2026-12-09 published https://gearuptofit.com/running/what-does-running-do-to-your-body-by-a-medical-doctor/; indexing: GSC inspection queued for 2026-12-09; fixes: shorten the title (70 chars)
- 2026-12-09 published https://gearuptofit.com/nutrition/ranking-the-best-bone-broth/; indexing: GSC URL is unknown to Google; fixes: shorten the title (66 chars)
- 2026-12-09 published https://gearuptofit.com/fitness/exercising-with-kids/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (66 chars)
- 2026-12-09 published https://gearuptofit.com/nutrition/how-a-vegan-diet-can-affect-your-intelligence/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (73 chars)
- 2026-12-09 published https://gearuptofit.com/nutrition/difference-between-dieting-and-healthy-eating/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://gearuptofit.com/nutrition/how-to-control-emotional-eating-and-stop-cravings/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (73 chars)
- 2026-12-09 published https://gearuptofit.com/running/when-was-running-invented/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (76 chars)
- 2026-12-09 published https://gearuptofit.com/fitness/how-long-does-it-take-for-hiit-results/; indexing: GSC URL is unknown to Google; fixes: shorten the title (76 chars)
- 2026-12-09 published https://gearuptofit.com/running/hiit-running/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (71 chars)
- 2026-12-09 published https://gearuptofit.com/nutrition/stop-eating-refined-carbs/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (75 chars)
- 2026-12-09 published https://gearuptofit.com/fitness/different-types-of-fitness/; indexing: GSC URL is unknown to Google
- 2026-12-09 published https://gearuptofit.com/weight-loss/13-tasty-smoothies-to-lose-belly-fat-fast/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (76 chars)
- 2026-12-09 published https://gearuptofit.com/health/athletes-with-asthma/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (77 chars)
- 2026-12-09 published https://gearuptofit.com/health/supplements/best-thermogenic-supplements-for-fat-loss/; indexing: GSC URL is unknown to Google; fixes: shorten the title (67 chars)
- 2026-12-09 published https://gearuptofit.com/fitness/how-long-does-it-take-to-increase-flexibility/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (82 chars)
- 2026-12-09 published https://gearuptofit.com/fitness/boxing-for-weight-loss-results-the-complete-guide/; indexing: GSC URL is unknown to Google; fixes: shorten the title (72 chars)
- 2026-12-09 published https://gearuptofit.com/review/best-smartwatches-for-weightlifters/; indexing: GSC inspection queued for 2026-12-10; fixes: shorten the title (71 chars)
- 2026-12-09 published https://gearuptofit.com/fitness/hiit-for-flexibility/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://gearuptofit.com/running/barefoot-running/; indexing: GSC URL is unknown to Google; fixes: shorten the title (68 chars)
- 2026-12-09 published https://gearuptofit.com/running/understanding-vo2-max/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (75 chars)
- 2026-12-09 published https://gearuptofit.com/running/impact-of-running-surfaces-and-injury-risk/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (77 chars)
- 2026-12-09 published https://gearuptofit.com/running/elite-runners-optimizing-training-for-race-performance/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (73 chars)
- 2026-12-09 published https://gearuptofit.com/fitness/hiit-for-mental-health/; indexing: GSC URL is unknown to Google; fixes: shorten the title (72 chars)
- 2026-12-09 published https://gearuptofit.com/health/stay-ahead-of-the-game-hydration-tips/; indexing: GSC URL is unknown to Google; fixes: shorten the title (83 chars)
- 2026-12-09 published https://gearuptofit.com/fitness-and-health-calculators/calories-unveiled-mastering-daily-calorie-needs-and-meal-planning/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (74 chars); use exactly one H1 (found 2)
- 2026-12-09 published https://gearuptofit.com/fitness/how-to-track-your-fitness-progress/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (75 chars)
- 2026-12-09 published https://gearuptofit.com/fitness/crossfit-vs-bootcamp/; indexing: GSC URL is unknown to Google; fixes: shorten the title (68 chars)
- 2026-12-09 published https://gearuptofit.com/fitness/push-ups-with-rings/; indexing: GSC URL is unknown to Google
- 2026-12-09 published https://gearuptofit.com/fitness/swimming-workouts-for-runners/; indexing: GSC URL is unknown to Google; fixes: shorten the title (82 chars); shorten the meta description (192 chars)
- 2026-12-09 published https://gearuptofit.com/fitness/indoor-climbing-fitness-benefits/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (73 chars)
- 2026-12-09 published https://gearuptofit.com/nutrition/trail-running-nutrition-guide/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (75 chars)
- 2026-12-09 published https://gearuptofit.com/fitness-and-health-calculators/bmi-reduction-tips/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (76 chars)
- 2026-12-09 published https://gearuptofit.com/nutrition/diet-for-calisthenics/; indexing: GSC URL is unknown to Google; fixes: shorten the title (75 chars)
- 2026-12-09 published https://gearuptofit.com/running/running-outside-weather-conditions/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (71 chars)
- 2026-12-09 GSC inspection of https://gearuptofit.com/running/running-mental-training/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/running/the-best-running-sneakers-for-achilles-tendonitis/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/weight-loss/24-hour-fast/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/weight-loss/how-to-lose-weight-after-a-tummy-tuck/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/fitness-and-health-calculators/body-mass-index-calculation-tool/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/fitness/12-week-crossfit-program-for-beginners/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/health/ranking-the-best-cough-drops/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/review/best-protein-powders-for-muscle-gain/: Crawled - currently not indexed
- 2026-12-09 GSC inspection of https://gearuptofit.com/review/huawei-watch-gt-runner-2/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/health/supplements/best-supplements-for-increasing-muscle-mass-after-60/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/nutrition/ranking-the-best-nuts-for-keto/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/review/amazfit-gts-4-mini-review/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/review/best-smartwatches-for-seniors/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/review/coros-pace-4/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/review/oneplus-watch-3/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/fitness/5-effective-ways-to-improve-your-yoga-workouts/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/fitness/beginner-tips-surviving-your-first-time-at-the-gym/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/fitness/how-much-cardio-should-i-do-a-day/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/fitness/how-to-avoid-injuries-while-working-out/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/fitness/tabata-vs-hiit/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/fitness/walking-on-an-incline-vs-running/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/health/ranking-the-best-vitamins-for-energy-and-tiredness/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/health/supplements/ranking-the-best-protein-powder-for-weight-loss-female/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/nutrition/best-almonds/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/nutrition/best-vitamin-e-supplements/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/nutrition/healthy-weight-management-strategies/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/nutrition/low-carb-diet/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/nutrition/ranking-the-best-keto-protein-powder/: Crawled - currently not indexed
- 2026-12-09 GSC inspection of https://gearuptofit.com/nutrition/ranking-the-best-paleo-protein-powders/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/review/apple-watch-vs-garmin/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/review/asics-megablast/: URL is unknown to Google
- 2026-12-09 GSC inspection of https://gearuptofit.com/review/google-pixel-watch-4/: Crawled - currently not indexed
- 2026-12-09 GSC inspection of https://gearuptofit.com/review/nike-alphafly-4/: Crawled - currently not indexed
- 2026-12-09 GSC inspection of https://gearuptofit.com/running/half-marathon-training-guide/: URL is unknown to Google
- 2026-12-08 published https://gearuptofit.com/review/airpods-pro-3/; indexing: GSC not inspected; fixes: shorten the title (81 chars)
- 2026-12-08 published https://gearuptofit.com/review/coros-pace-4/; indexing: GSC inspection queued for 2026-12-08; fixes: shorten the title (74 chars)
- 2026-12-08 published https://gearuptofit.com/review/new-balance-fresh-foam-x-more-v6/; indexing: GSC Crawled - currently not indexed; fixes: shorten the title (81 chars)
- 2026-12-08 published https://gearuptofit.com/review/huawei-watch-gt-runner-2/; indexing: GSC inspection queued for 2026-12-07; fixes: shorten the title (74 chars)
- 2026-12-08 published https://gearuptofit.com/running/best-running-sunglasses/; indexing: GSC URL is unknown to Google; fixes: shorten the title (71 chars)
- 2026-12-08 published https://gearuptofit.com/review/best-budget-gps-running-watch-under-200/; indexing: GSC not inspected; fixes: shorten the title (84 chars)
_… 658 older lines in data/sections/gearuptofit.com/_

## Entity audit

_Checked 2026-12-03. Canonical: {'name': 'GearUpToFit', 'url': 'https://gearuptofit.com/'}. no canonical description in sites.yaml; homepage says "Independent running shoe reviews, GPS watch guides and 16+ free fitness calculators. Find the right shoe for your foot, surface and mileage in two min"_

| surface | field | theirs | canonical | owner | status |
|---|---|---|---|---|---|
| homepage schema | name | Gear Up to Fit | GearUpToFit | Eng | open |

Brand-name variants: {'Gear Up to Fit': 8}
All clear: homepage, about-us, contact
Unchecked (blocked or down): none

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

_Week to 2026-12-09_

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
