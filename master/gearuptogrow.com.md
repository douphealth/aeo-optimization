# Gear Up to Grow — AEO master doc

_Generated 2026-12-30 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/gearuptogrow.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 90/100 over 73 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 80 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 12
- Google index: 42/80 sitemap URLs indexed (52%) · 13 crawled-not-indexed · 13 discovered · 9 unknown (inspected 2026-12-28)
- Search Console 2026-11-28..2026-12-25: 5 clicks · 3606 impressions · position 34.0 · 4 findings (period-over-period (api))
- 90-day plan: +1216 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 154 | Stop bulk date changes: 25 of 56 posts (45%) on gearuptogrow.com changed their sitemap date on 2026-12-20 without an engine save. Change a page's date only with | quality | grouped | open | 2026-12-01 |  |
| 283 | unpublished or noindexed: confirm the 1 page(s) that left the sitemap are meant to be gone, e.g. https://gearuptogrow.com/productivity/how-to-prioritize-tasks-w | crawler monitor | owner | open | 2026-12-08 |  |
| 312 | canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml) | entity audit | grouped | open | 2026-12-10 |  |
| 236 | add Article/BlogPosting schema on 2 new/updated page(s), e.g. /growth-plan/ | publish-to-index | owner | open | 2026-12-05 |  |
| 15 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /productivity/best-todo-list-apps/ | monetization | grouped | open | 2026-11-28 |  |
| 16 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /productivity/best-habit-tracker-apps/ | monetization | grouped | open | 2026-11-28 |  |
| 409 | Build on momentum for "habit formation": strengthen the ranking page or create a dedicated page. | gsc:rising_query | grouped | open | 2026-12-28 |  |
| 248 | add a specific answer for these 12 questions to /productivity/best-habit-tracker-apps/, inside the sections that cover them: "best habit tracker"; "best habit t | seo:questions | grouped | open | 2026-12-07 |  |
| 249 | add a specific answer for these 12 questions to /productivity/weekly-review-checklist/, inside the sections that cover them: "weekly review template"; "weekly r | seo:questions | grouped | open | 2026-12-07 |  |
| 250 | add a specific answer for these 12 questions to /productivity/best-todo-list-apps/, inside the sections that cover them: "best to do list app"; "best to do app" | seo:questions | grouped | open | 2026-12-07 |  |
| 77 | 22 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to indexable URLs only | index:discovery | agent | open | 2026-11-30 |  |
| 274 | check eligibility for Amazon Content Partners (contentpartners.amazon.com): Amazon's Amazonbot page says sites that allow Amazonbot in robots.txt may be eligibl | monetization | grouped | open | 2026-12-07 |  |
| 106 | add internal links to 7 pages that need them (plan: data/links/gearuptogrow.com.json) · the fixer adds them where the anchor already appears | links | agent | open | 2026-11-30 |  |
| 410 | Build on momentum for "productivity hub": strengthen the ranking page or create a dedicated page. | gsc:rising_query | grouped | open | 2026-12-28 |  |
| 411 | Build on momentum for "reduce context switching slack teams": strengthen the ranking page or create a dedicated page. | gsc:rising_query | grouped | open | 2026-12-28 |  |
| 114 | 3 pages Google last crawled with noindex or an error (2026-08-28 to 2026-12-22) are indexable now: get them recrawled (fresh sitemap lastmod, links from indexed | index:stale_verdicts | agent | open | 2026-11-30 |  |
| 120 | Bing indexes 2,486 URLs but the sitemap lists 80: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each pattern | bing:bing_bloat | watch | open | 2026-11-30 |  |
| 257 | 29 of 84 published posts (34%) are live outside the sitemap; 17 of 20 sampled answer noindex (est. 25 noindexed, medium confidence): decide per group in the tri | index:noindex_live | grouped | open | 2026-12-07 |  |
| 264 | decide on 26 live posts outside the sitemap with no search history, links or twin (scaled or legacy): 410 them, or keep them noindexed | triage:noindex | watch | open | 2026-12-07 |  |
| 299 | Content that needs first-hand facts: 6 pages on gearuptogrow.com (questions, rising queries, striking distance, video, own evidence); the engine cannot write ex | group:content | owner | open | 2026-12-10 |  |
| 300 | Monetization: 3 page ideas to decide (an affiliate pick, ads or an opt-in) on gearuptogrow.com | group:monetization | owner | open | 2026-12-10 |  |
| 328 | GA4 records no revenue: link AdSense or Ad Manager in GA4 (Admin > Product links) or send purchase / ad_impression events with value and currency; affiliate com | revenue | grouped | open | 2026-12-12 |  |
| 359 | 1 link(s) the engine leaves alone: set by a plugin (e.g. a Link Whisper keyword link) or back in their posts after a fix: the link to https://gearuptogrow.com/m | fix | owner | open | 2026-12-17 |  |
| 383 | lift noindex (and list in the sitemap) on the 2 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them | triage:noindex | grouped | open | 2026-12-21 |  |
| 384 | 301-merge 1 live posts outside the sitemap into the sitemap page with the same slug topic, after checking each pair | triage:noindex | agent | open | 2026-12-21 |  |
| 392 | lift noindex (and list in the sitemap) on the 2 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them (one ask f | group:noindex | owner | open | 2026-12-22 |  |
| 126 | Build on momentum for "time blocking": strengthen the ranking page or create a dedicated page. | gsc:rising_query | owner | done | 2026-11-30 | 2026-12-28 |
| 256 | fix the errors Search Console reports in /feed/ | index:sitemap_errors | watch | done | 2026-12-07 | 2026-12-28 |
| 367 | Push "time blocking" from position 9.18 onto page 1: expand /productivity/time-blocking-guide/ and add internal links. | gsc:page1_opportunity | owner | done | 2026-12-21 | 2026-12-28 |
| 127 | Build on momentum for "context switching": strengthen the ranking page or create a dedicated page. | gsc:rising_query | owner | done | 2026-11-30 | 2026-12-21 |
| 128 | Build on momentum for "active recall": strengthen the ranking page or create a dedicated page. | gsc:rising_query | owner | done | 2026-11-30 | 2026-12-21 |
| 240 | Build on momentum for "content switching productivity solutions": strengthen the ranking page or create a dedicated page. | gsc:rising_query | owner | done | 2026-12-07 | 2026-12-21 |
| 358 | fix og:image on 1 new/updated page(s), e.g. /productivity/habit-stacking-executive-dysfunction/ | publish-to-index | owner | done | 2026-12-16 | 2026-12-19 |
| 76 | concentrate: Google indexes 38 of 109 URLs (35%). Merge or noindex the weakest 1 (thin or low-scoring) and point internal links at the best 20 not-indexed pages | index:concentrate | watch | done | 2026-11-30 | 2026-12-14 |
| 214 | set an og:image on 2 new/updated page(s), e.g. /health/ | publish-to-index | owner | done | 2026-12-03 | 2026-12-10 |
| 146 | use exactly one H1 on 1 new/updated page(s), e.g. /learning-development/self-expression/ | publish-to-index | owner | done | 2026-12-01 | 2026-12-09 |
| 136 | put the URLs back in llms.txt on 1 page(s), e.g. https://m.media-amazon.com/images/I/41Jl5tcGkNL._SL160_.jpg | crawler monitor | Eng | done | 2026-11-30 | 2026-12-05 |
| 178 | replace the intro on https://gearuptogrow.com/personal-development/self-improvement/ with the drafted answer to "Self-Improvement That Feels Useful, Not Overwhe | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 179 | replace the intro on https://gearuptogrow.com/learning/ with the drafted answer to "Learning Hub: The Complete Practical System" | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 208 | put the URLs back in llms.txt on 3 page(s), e.g. https://amazon.com/dp/B077K8JVW4 | crawler monitor | Eng | done | 2026-12-02 | 2026-12-05 |
| 213 | add Article/BlogPosting schema on 4 new/updated page(s), e.g. /blog/ | publish-to-index | Eng | done | 2026-12-03 | 2026-12-03 |
| 145 | add Article/BlogPosting schema on 2 new/updated page(s), e.g. /blog/ | publish-to-index | Eng | done | 2026-12-01 | 2026-12-01 |
| 180 | replace the intro on https://gearuptogrow.com/productivity/best-habit-tracker-apps/ with the drafted answer to "best habit tracker app" | docs pass | unassigned | done | 2026-12-01 | 2026-12-01 |
| 181 | replace the intro on https://gearuptogrow.com/productivity/free-time-blocking-template/ with the drafted answer to "Free Time Blocking Template: Daily, Weekly,  | docs pass | unassigned | done | 2026-12-01 | 2026-12-01 |
| 182 | replace the intro on https://gearuptogrow.com/productivity/context-switching/ with the drafted answer to "context switching" | docs pass | unassigned | done | 2026-12-01 | 2026-12-01 |
| 70 | answer "time blocking" in its own H2 with a 40-60 word direct answer, and use the query in the title on /productivity/time-blocking-guide/ | seo:striking | agent | done | 2026-11-30 | 2026-11-30 |
| 78 | decide on 1 noindexed URLs listed in the sitemap: take them out of the sitemap, or remove noindex from the ones that should rank | index:noindex_in_sitemap | owner | done | 2026-11-30 | 2026-11-30 |
| 79 | remove the noindex if this page should rank, otherwise drop it from the sitemap: /personal-development/ | index:technical | owner | done | 2026-11-30 | 2026-11-30 |

## Alert log

_Newest first. LOST NAME / LOST CITE / TAKEOVER / WIN / NEW SOURCE from the daily lost-citation alert._


## 90-day plan

Non-overlapping estimate: **+1216 organic clicks a month** across 20 pages after confidence haircuts. Arithmetic against a CTR curve, not a forecast.

**Days 1-30: stop the leaks** · Fixes that need no new content and pay back fastest.
- Add contextual links from strong pages to pages that need crawl and ranking help (driver: link /mental-wellness/journaling-benefits/ from /productivity/time-management/)
  - link /mental-wellness/journaling-benefits/ from /productivity/time-management/ · +412/mo adj. · 35% conf. · 1w
  - link /personal-development/life-management/ from /personal-development/development-plan/ · +401/mo adj. · 35% conf. · 1w
  - link /mental-wellness/burnout-symptoms/ from /personal-development/stop-comparing-yourself/ · +398/mo adj. · 35% conf. · 1w
  - link /habits/ from /personal-development/self-improvement-steps/ · +3/mo adj. · 35% conf. · 1w

**Days 31-60: convert what already ranks** · Refreshes, consolidation and pages Google knows but skips.
- Expand near-page-1 pages with what the top results have and they lack (driver: Build on momentum for "habit formation": strengthen the ranking page or create a dedicated page.)
- Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones (driver: 22 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link )
  - Build on momentum for "habit formation": strengthen the ranking page or create a dedicated page. · +3/mo adj. · 35% conf. · 2w
  - Build on momentum for "productivity hub": strengthen the ranking page or create a dedicated page. · +0/mo adj. · 35% conf. · 2w
  - 22 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to  · +0/mo adj. · 30% conf. · 2w
  - Build on momentum for "reduce context switching slack teams": strengthen the ranking page or create a dedicated page. · +0/mo adj. · 35% conf. · 2w

**Days 61-90: compound** · Slower work started now so it lands in months 4 to 6.
  - add what competing results lack (first-hand detail, data, comparison table) and link to it from indexed pages: /personal-development/build-c · +0/mo adj. · 25% conf. · 4w
  - add what competing results lack (first-hand detail, data, comparison table) and link to it from indexed pages: /mental-wellness/beat-fomo/ · +0/mo adj. · 25% conf. · 4w
  - add what competing results lack (first-hand detail, data, comparison table) and link to it from indexed pages: /personal-development/habit-s · +0/mo adj. · 25% conf. · 4w
  - add what competing results lack (first-hand detail, data, comparison table) and link to it from indexed pages: /personal-development/life-ma · +0/mo adj. · 25% conf. · 4w

**AI visibility** (not valued in clicks)
- #283 owner: unpublished or noindexed: confirm the 1 page(s) that left the sitemap are meant to be gone, e.g. https://gearuptogrow.com/productivity/how-t · P3 · est. +0 clicks/28d, None conf.
- #299 owner: Content that needs first-hand facts: 8 pages on gearuptogrow.com (questions, rising queries, striking distance, video, own evidence); the en · P3 · est. +22 clicks/28d, None conf.
- #300 owner: Monetization: 3 page ideas to decide (an affiliate pick, ads or an opt-in) on gearuptogrow.com · P3 · unvalued

## Crawler change history

- 2026-12-20 · 0 regressions · 1 fixes
  - FIX https://gearuptogrow.com/privacy-policy/ · GPTBot · noindex removed
- 2026-12-19 · 1 regressions · 1 fixes
  - REGRESSION https://gearuptogrow.com/productivity/how-to-prioritize-tasks-when-everything-feels-urgent ·  · dropped from the sitemap
  - FIX https://gearuptogrow.com/privacy-policy/ · Googlebot · noindex removed
- 2026-12-09 · 5 regressions · 0 fixes
  - REGRESSION https://gearuptogrow.com/mental-wellness/chronic-stress ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/mental-wellness/gratitude-power ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/personal-development/self-improvement ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/productivity/neuroplastic-micro-habits-stress-focus ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/productivity/virtual-body-doubling-adhd ·  · dropped from the sitemap
- 2026-12-08 · 25 regressions · 0 fixes
  - REGRESSION https://gearuptogrow.com/health/brain-foods ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/health/mental-health-sleep ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/health/quick-workouts ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/health/sleep-better ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/health/sleep-productivity ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/learning-development/assertiveness-training ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/learning-development/conscious-practice ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/learning-development/rapid-skill-learning ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/learning-development/self-expression ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/mental-wellness/gratitude-depression ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/mental-wellness/mental-wellness-guide ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/mental-wellness/positive-affirmations ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/mental-wellness/quick-meditation ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/personal-development/boost-motivation ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/personal-development/comfort-zone ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/personal-development/find-passion ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/personal-development/stop-excuses ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/personal-development/visualization ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/privacy-policy ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/productivity/deep-work ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/productivity/ditch-todo-lists ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/productivity/focus-at-work-when-interrupted ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/productivity/how-to-recover-from-burnout-while-working ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/productivity/productivity-secrets ·  · dropped from the sitemap
  - REGRESSION https://gearuptogrow.com/review-methodology ·  · dropped from the sitemap
- 2026-12-02 · 3 regressions · 0 fixes
  - REGRESSION https://amazon.com/dp/B077K8JVW4 ·  · dropped from llms.txt
  - REGRESSION https://m.media-amazon.com/images/I/41UR6cSuB6L._SL160_.jpg ·  · dropped from llms.txt
  - REGRESSION https://m.media-amazon.com/images/I/41zoRfWTDlL._SL160_.jpg ·  · dropped from llms.txt
- 2026-11-30 · 1 regressions · 0 fixes
  - REGRESSION https://m.media-amazon.com/images/I/41Jl5tcGkNL._SL160_.jpg ·  · dropped from llms.txt

## Changelog

- 2026-12-29 rechecked https://gearuptogrow.com/focus-habit-reset/; re-check of an open row; fixes: add Article/BlogPosting schema
- 2026-12-29 rechecked https://gearuptogrow.com/growth-plan/; re-check of an open row; fixes: add Article/BlogPosting schema
- 2026-12-27 GSC inspection of https://gearuptogrow.com/blog/: indexed
- 2026-12-27 GSC inspection of https://gearuptogrow.com/habits/: indexed
- 2026-12-27 GSC inspection of https://gearuptogrow.com/productivity/best-habit-tracker-apps/: indexed
- 2026-12-26 GSC inspection of https://gearuptogrow.com/: indexed
- 2026-12-26 rechecked https://gearuptogrow.com/focus-habit-reset/; re-check of an open row; fixes: add Article/BlogPosting schema
- 2026-12-26 rechecked https://gearuptogrow.com/growth-plan/; re-check of an open row; fixes: add Article/BlogPosting schema
- 2026-12-25 published https://gearuptogrow.com/blog/; indexing: GSC inspection queued for 2026-12-27
- 2026-12-25 published https://gearuptogrow.com/productivity/best-habit-tracker-apps/; indexing: GSC inspection queued for 2026-12-27
- 2026-12-25 published https://gearuptogrow.com/; indexing: GSC inspection queued for 2026-12-26
- 2026-12-25 published https://gearuptogrow.com/habits/; indexing: GSC inspection queued for 2026-12-27
- 2026-12-23 rechecked https://gearuptogrow.com/focus-habit-reset/; re-check of an open row; fixes: add Article/BlogPosting schema
- 2026-12-23 rechecked https://gearuptogrow.com/growth-plan/; re-check of an open row; fixes: add Article/BlogPosting schema
- 2026-12-22 GSC inspection of https://gearuptogrow.com/blog/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/focus-habit-reset/: Crawled - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/growth-plan/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/guides/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/health/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/health/cognitive-function/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptogrow.com/health/focus-supplements/: Crawled - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/learning/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/mental-wellness/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/mental-wellness/burnout-symptoms/: Discovered - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/mental-wellness/journaling-benefits/: Discovered - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/mental-wellness/mindfulness-exercises/: Crawled - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/mental-wellness/stress-relief/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptogrow.com/personal-development/: Excluded by ‘noindex’ tag
- 2026-12-22 GSC inspection of https://gearuptogrow.com/personal-development/break-habits/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/personal-development/development-plan/: Discovered - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/personal-development/goal-achievement/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/personal-development/goal-setting/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/personal-development/life-management/: Crawled - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/personal-development/mini-habits/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/personal-development/morning-routine/: Discovered - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/personal-development/self-discipline/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/productivity/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/productivity/ai-cognitive-offloading/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/productivity/deep-work-schedule-examples/: Discovered - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/productivity/end-procrastination/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/productivity/free-time-blocking-template/: Crawled - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/productivity/improve-focus-7-day-protocol/: indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/productivity/interleaving-vs-blocked-practice/: Discovered - currently not indexed
- 2026-12-22 GSC inspection of https://gearuptogrow.com/productivity/mental-clarity-guide/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptogrow.com/productivity/stop-multitasking/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptogrow.com/productivity/task-priority/: URL is unknown to Google
- 2026-12-22 GSC inspection of https://gearuptogrow.com/productivity/vagus-nerve-desk-workers/: indexed
- 2026-12-20 published https://gearuptogrow.com/learning/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/mental-wellness/burnout-vs-stress/; indexing: GSC indexed
- 2026-12-20 published https://gearuptogrow.com/habits/; indexing: GSC indexed
- 2026-12-20 published https://gearuptogrow.com/blog/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/mental-wellness/stress-relief/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/health/cognitive-function/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/personal-development/goal-setting/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/personal-development/break-habits/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/personal-development/goal-achievement/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/productivity/stop-multitasking/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/mental-wellness/journaling-benefits/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/personal-development/development-plan/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/personal-development/life-management/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/productivity/task-priority/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/personal-development/self-discipline/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/health/focus-supplements/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/productivity/end-procrastination/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/mental-wellness/burnout-symptoms/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/mental-wellness/mindfulness-exercises/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/productivity/mental-clarity-guide/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/personal-development/morning-routine/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/productivity/vagus-nerve-desk-workers/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/productivity/free-time-blocking-template/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/productivity/ai-cognitive-offloading/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/productivity/improve-focus-7-day-protocol/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/personal-development/mini-habits/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/productivity/deep-work-schedule-examples/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/productivity/interleaving-vs-blocked-practice/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/productivity/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/mental-wellness/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/personal-development/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/health/; indexing: GSC inspection queued for 2026-12-22
- 2026-12-20 published https://gearuptogrow.com/focus-habit-reset/; indexing: GSC inspection queued for 2026-12-22; fixes: add Article/BlogPosting schema
_… 230 older lines in data/sections/gearuptogrow.com/_

## Entity audit

_Checked 2026-12-24. No entity block in sites.yaml: nothing compared._

Surfaces: https://gearuptogrow.com/, https://gearuptogrow.com/about/, https://gearuptogrow.com/contact/, https://facebook.com/gearuptogrow, https://pinterest.com/GearUpto_Grow/, https://www.instagram.com/gear.up.to.grow/
Organization sameAs: https://facebook.com/gearuptogrow, https://pinterest.com/GearUpto_Grow/, https://www.instagram.com/gear.up.to.grow/

## Comparison gaps

_AI answer tracking is not used (owner decision): which competitors AI answers name is not measured. Your comparison, alternatives and review pages:_

| page | impressions | clicks | last changed | competitors named |
|---|---|---|---|---|
| https://gearuptogrow.com/productivity/weekly-review-checklist/ | 461.0 | 0.0 | 2026-12-15 | — |
| https://gearuptogrow.com/productivity/pomodoro-technique-vs-deep-work/ | 55.0 | 1.0 | 2026-12-15 | — |
| https://gearuptogrow.com/mental-wellness/burnout-vs-stress/ | 32.0 | 0.0 | 2026-12-18 | — |
| https://gearuptogrow.com/productivity/interleaving-vs-blocked-practice/ | 7.0 | 0.0 | 2026-12-20 | — |
| https://gearuptogrow.com/review-methodology/ | 0 | 0 | 2026-07-31 · stale | — |

## Weekly results

- 2026-12-20–2026-12-26 · engines:  · alerts {} · search {'clicks': 5.0, 'weekday': 3.0, 'nonbrand': None, 'impressions': 3606.0}
- 2026-12-13–2026-12-19 · engines:  · alerts {} · search {'clicks': 4.0, 'weekday': 2.0, 'nonbrand': None, 'impressions': 3248.0}
- 2026-12-06–2026-12-12 · engines:  · alerts {} · search {'clicks': 3.0, 'weekday': 2.0, 'nonbrand': None, 'impressions': 2905.0}
- 2026-11-29–2026-12-05 · engines:  · alerts {} · search {'clicks': 5.0, 'weekday': 3.0, 'nonbrand': None, 'impressions': 2248.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 402.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 402.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 402.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 346.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 346.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 346.0}
- 2026-11-15–2026-11-21 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 637.0}

## Reddit log

- 2026-12-30 · suggested: none · cited threads this week: 0 · fresh-target research skipped: Reddit blocked unauthenticated reads on 2026-12-24 (HTTP 403 blocked by network security); next try after 7 days (no approved Reddit API access, REDDIT_CLIENT_ID/SECRET)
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

_Week to 2026-12-30_

## Docs answerability

Latest pass: [answerability-2026-12](../data/sections/gearuptogrow.com/answerability-2026-12.md)

### Reviewed

- https://gearuptogrow.com/about-the-editor
- https://gearuptogrow.com/affiliate-disclosure
- https://gearuptogrow.com/focus
- https://gearuptogrow.com/habits
- https://gearuptogrow.com/learning
- https://gearuptogrow.com/learning/active-recall
- https://gearuptogrow.com/learning/spaced-repetition
- https://gearuptogrow.com/mental-wellness
- https://gearuptogrow.com/personal-development/development-plan
- https://gearuptogrow.com/personal-development/self-improvement
- https://gearuptogrow.com/productivity
- https://gearuptogrow.com/productivity/best-habit-tracker-apps
- https://gearuptogrow.com/productivity/best-todo-list-apps
- https://gearuptogrow.com/productivity/context-switching
- https://gearuptogrow.com/productivity/free-time-blocking-template
- https://gearuptogrow.com/productivity/how-to-prioritize-tasks-when-everything-feels-urgent
- https://gearuptogrow.com/productivity/pomodoro-technique-vs-deep-work
- https://gearuptogrow.com/productivity/time-blocking-for-adhd-adults
- https://gearuptogrow.com/productivity/time-blocking-guide
- https://gearuptogrow.com/productivity/weekly-review-checklist
