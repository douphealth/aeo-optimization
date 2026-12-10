# PlantasticHaven — AEO master doc

_Generated 2026-12-10 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/plantastichaven.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 86/100 over 155 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 162 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 9
- Google index: 151/161 sitemap URLs indexed (94%) · 10 crawled-not-indexed · 0 discovered · 0 unknown (inspected 2026-12-04)
- Search Console 2026-11-07..2026-12-04: 103 clicks · 18162 impressions · position 24.7 · 21 findings (period-over-period (api))
- 90-day plan: +133 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 230 | November 2026 core update: clicks per day fell 87% (11.7→1.6). Self-assess the pages that dropped with Google's helpful-content questions (the engine already co | updates | grouped | open | 2026-12-04 |  |
| 152 | Stop bulk date changes: 16 of 135 posts (12%) on plantastichaven.com changed their sitemap date on 2026-12-09 without an engine save. Change a page's date only  | quality | grouped | open | 2026-12-01 |  |
| 239 | Check /dripping-water-in-philodendron-plants/ for recent edits, indexing or canonical changes; refresh content for "philodendron dripping water from leaves". | gsc:declining_page | grouped | open | 2026-12-07 |  |
| 104 | add internal links to 7 pages that need them (plan: data/links/plantastichaven.com.json) · the fixer adds them where the anchor already appears | links | agent | open | 2026-11-30 |  |
| 124 | Push "string of pearls indoor care" from position 8.83 onto page 1: expand /string-of-pearls-plant-care/ and add internal links. | gsc:page1_opportunity | grouped | open | 2026-11-30 |  |
| 13 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /blue-house-plants/ | monetization | grouped | open | 2026-11-28 |  |
| 64 | Consolidate "how to grow philodendron" onto /philodendron-propagation-methods-guide/; merge or redirect the competing URLs after an intent check. | gsc:cannibalization | owner | open | 2026-11-30 |  |
| 125 | Check /plants-that-look-like-spider-plants/ for recent edits, indexing or canonical changes; refresh content for "plant that looks like a spider plant but isn t | gsc:declining_page | grouped | open | 2026-11-30 |  |
| 111 | Push "when to plant philodendron" from position 8.15 onto page 1: expand /how-to-start-a-philodendron/ and add internal links. | gsc:page1_opportunity | grouped | open | 2026-11-30 |  |
| 310 | canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml) | entity audit | owner | open | 2026-12-10 |  |
| 112 | answer "quiet houseplant ideas" in its own H2 with a 40-60 word direct answer, and use the query in the title on /houseplants-for-mental-health/ | seo:striking | grouped | open | 2026-11-30 |  |
| 242 | answer "how to care for string of pearls" directly in the section that covers it (its first one or two sentences) on /string-of-pearls-plant-care/ | seo:striking | grouped | open | 2026-12-07 |  |
| 14 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /california-house-plants/ | monetization | grouped | open | 2026-11-28 |  |
| 243 | answer "blue house plants" directly in the section that covers it (its first one or two sentences) on /blue-house-plants/ | seo:striking | grouped | open | 2026-12-07 |  |
| 118 | Bing indexes 2,341 URLs but the sitemap lists 161: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each pattern | bing:bing_bloat | watch | open | 2026-11-30 |  |
| 160 | Paste the approved SEO fields for https://plantastichaven.com/philodendron-light-requirements/ in the SEO plugin: Yoast SEO title → Philodendron Light Requireme | refresh | owner | open | 2026-12-01 |  |
| 161 | Paste the approved SEO fields for https://plantastichaven.com/houseplants-for-air-conditioning/ in the SEO plugin: Yoast SEO title → Best Indoor Plants for Airc | refresh | owner | open | 2026-12-01 |  |
| 162 | Add your own first-hand evidence to the 2 Claude-written refreshes published without any (no revert needed). /philodendron-light-requirements/ (r-plantastichave | refresh | grouped | open | 2026-12-01 |  |
| 244 | record a short video answering "plants that look like spider plants" and embed it on /plants-that-look-like-spider-plants/ | seo:video | grouped | open | 2026-12-07 |  |
| 292 | Watch: bulk sitemap-date changes without an engine save on 7 sites; no date is moved to look fresh | group:bulk-dates | watch | open | 2026-12-10 |  |
| 296 | Content that needs first-hand facts: 10 pages on plantastichaven.com (questions, rising queries, striking distance, video, own evidence); the engine cannot writ | group:content | owner | open | 2026-12-10 |  |
| 297 | Monetization: 2 page ideas to decide (an affiliate pick, ads or an opt-in) on plantastichaven.com | group:monetization | owner | open | 2026-12-10 |  |
| 54 | set name on homepage schema to "PlantasticHaven" | entity audit | owner | done | 2026-11-28 | 2026-12-10 |
| 135 | Add the WP_AUTH_PLANTASTICHAVEN_COM secret so approved content refreshes can publish (.venv\Scripts\python.exe infra\setup_secrets.py --wordpress) | refresh | owner | done | 2026-11-30 | 2026-12-10 |
| 144 | restore HTTP 200 on 40 new/updated page(s), e.g. /philodendron-propagation-methods-guide/ | publish-to-index | owner | done | 2026-12-01 | 2026-12-10 |
| 32 | shorten the title on 7 new/updated page(s), e.g. /string-of-pearls-plant-care/ | publish-to-index | owner | done | 2026-11-28 | 2026-12-09 |
| 33 | fix og:image on 7 new/updated page(s), e.g. /african-house-plants/ | publish-to-index | owner | done | 2026-11-28 | 2026-12-09 |
| 34 | add to llms.txt on 2 new/updated page(s), e.g. /string-of-pearls-plant-care/ | publish-to-index | owner | done | 2026-11-28 | 2026-12-09 |
| 2 | answer "how often to water philodendron" in its own H2 with a 40-60 word direct answer, and use the query in the title on /watering-needs-of-philodendrons/ | seo:striking | owner | done | 2026-11-28 | 2026-12-07 |
| 3 | answer "string of pearls indoor care" in its own H2 with a 40-60 word direct answer, and use the query in the title on /string-of-pearls-plant-care/ | seo:striking | owner | done | 2026-11-28 | 2026-12-07 |
| 4 | answer "how to grow philodendron" in its own H2 with a 40-60 word direct answer, and use the query in the title on /how-to-start-a-philodendron/ | seo:striking | owner | done | 2026-11-28 | 2026-12-07 |
| 63 | Push "string of pearls indoor care" from position 8.86 onto page 1: expand /string-of-pearls-plant-care/ and add internal links. | gsc:page1_opportunity | owner | done | 2026-11-30 | 2026-12-07 |
| 65 | Consolidate "plants that look like spider plants" onto /plants-that-look-like-spider-plants/; merge or redirect the competing URLs after an intent check. | gsc:cannibalization | owner | done | 2026-11-30 | 2026-12-07 |
| 69 | answer "pink spider plant" in its own H2 with a 40-60 word direct answer, and use the query in the title on /pink-spider-plant/ | seo:striking | owner | done | 2026-11-30 | 2026-12-07 |
| 131 | answer "purple spider plant" in its own H2 with a 40-60 word direct answer, and use the query in the title on /purple-spider-plant/ | seo:striking | owner | done | 2026-11-30 | 2026-12-07 |
| 58 | Bot protection stops the autopilot's crawler checks on 161 page(s), so they were skipped: add a WAF rule that skips challenges when header X-AEO-Engine equals t | crawler monitor | Owner | done | 2026-11-28 | 2026-12-05 |
| 66 | clicks fell 43% (331→188, 28 days vs the 28 before): add the GSC_SERVICE_ACCOUNT_JSON secret so next Monday's run names the pages and queries that lost them | gsc:site_drop | owner | done | 2026-11-30 | 2026-12-05 |
| 132 | Position held but impressions fell on /plants-that-look-like-spider-plants/; likely lower demand. Monitor; no on-page fix indicated by the data. | gsc:declining_page | owner | done | 2026-11-30 | 2026-12-05 |
| 133 | Position held but impressions fell on /dripping-water-in-philodendron-plants/; likely lower demand. Monitor; no on-page fix indicated by the data. | gsc:declining_page | owner | done | 2026-11-30 | 2026-12-05 |
| 168 | replace the intro on https://plantastichaven.com/about/ with the drafted answer to "site:plantastichaven.com" | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 169 | replace the intro on https://plantastichaven.com/string-of-pearls-plant-care/ with the drafted answer to "string of pearls indoor care" | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 170 | replace the intro on https://plantastichaven.com/house-plant-appreciation-day/ with the drafted answer to "Houseplant Appreciation Day: January 10 Ideas & Care  | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 171 | replace the intro on https://plantastichaven.com/california-house-plants/ with the drafted answer to "best house plants for southern california" | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 172 | replace the intro on https://plantastichaven.com/watering-needs-of-philodendrons/ with the drafted answer to "how often to water philodendron" | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 31 | add FAQPage schema on 29 new/updated page(s), e.g. /plants-that-look-like-spider-plants/ | publish-to-index | Eng | done | 2026-11-28 | 2026-11-30 |

## Alert log

_Newest first. LOST NAME / LOST CITE / TAKEOVER / WIN / NEW SOURCE from the daily lost-citation alert._


## 90-day plan

Non-overlapping estimate: **+133 organic clicks a month** across 23 pages after confidence haircuts. Arithmetic against a CTR curve, not a forecast.

**Days 1-30: stop the leaks** · Fixes that need no new content and pay back fastest.
- Add contextual links from strong pages to pages that need crawl and ranking help (driver: link /string-of-pearls-plant-care/ from )
- Rewrite titles and descriptions where the position earns more clicks than the page gets (driver: Rewrite the title and meta description for "indoor plants low light" (ranks 4.35, CTR -7.3pp vs. benchmark).)
- Scope and baseline the indexation work so month 3 starts from evidence (driver: add what competing results lack (first-hand detail, data, comparison table) and link to it from indexed pages:)
  - link /string-of-pearls-plant-care/ from  · +11/mo adj. · 35% conf. · 1w
  - Rewrite the title and meta description for "indoor plants low light" (ranks 4.35, CTR -7.3pp vs. benchmark). · +11/mo adj. · 50% conf. · 1w
  - link /how-cold-can-philodendron-tolerate/ from  · +8/mo adj. · 35% conf. · 1w
  - link /houseplants-for-low-light/ from /houseplants-for-air-conditioning/ · +7/mo adj. · 35% conf. · 1w

**Days 31-60: convert what already ranks** · Refreshes, consolidation and pages Google knows but skips.
- Refresh pages that lost clicks: facts, dates, answer-first intro, internal links (driver: Check /plants-that-look-like-spider-plants/ for recent edits, indexing or canonical changes; refresh content f)
- Expand near-page-1 pages with what the top results have and they lack (driver: Build on momentum for "indoor plants low light": strengthen the ranking page or create a dedicated page.)
- One URL per query: merge split pages and redirect the rest (driver: Consolidate "how to grow philodendron" onto /philodendron-propagation-methods-guide/; merge or redirect the co)
  - Check /plants-that-look-like-spider-plants/ for recent edits, indexing or canonical changes; refresh content for "plant that looks like a sp · +42/mo adj. · 40% conf. · 2w
  - Check /dripping-water-in-philodendron-plants/ for recent edits, indexing or canonical changes; refresh content for "philodendron dripping wa · +21/mo adj. · 40% conf. · 2w
  - Build on momentum for "indoor plants low light": strengthen the ranking page or create a dedicated page. · +7/mo adj. · 35% conf. · 2w
  - Consolidate "how to grow philodendron" onto /philodendron-propagation-methods-guide/; merge or redirect the competing URLs after an intent c · +11/mo adj. · 40% conf. · 3w

**Days 61-90: compound** · Slower work started now so it lands in months 4 to 6.
- Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones (driver: add what competing results lack (first-hand detail, data, comparison table) and link to it from indexed pages:)
  - Push "string of pearls indoor care" from position 8.77 onto page 1: expand /string-of-pearls-plant-care/ and add internal links. · +10/mo adj. · 30% conf. · 4w
  - Push "when to plant philodendron" from position 8.08 onto page 1: expand /how-cold-can-philodendron-tolerate/ and add internal links. · +6/mo adj. · 30% conf. · 4w
  - Push "difference between fish tank and houseplant" from position 8.39 onto page 1: expand /house-plants-in-fish-tank/ and add internal links · +3/mo adj. · 30% conf. · 4w
  - Push "purple spider plant" from position 8.47 onto page 1: expand /purple-spider-plant/ and add internal links. · +2/mo adj. · 30% conf. · 4w

**AI visibility** (not valued in clicks)
- #152 owner: Stop bulk date changes: 48 of 134 posts (36%) on plantastichaven.com changed their sitemap date on 2026-11-30, 24 of them engine saves. Chan · P3 · est. +2 clicks/28d, None conf.
- #34 owner: add to llms.txt on 2 new/updated page(s), e.g. /string-of-pearls-plant-care/ · P3 · unvalued
- #54 owner: set name on homepage schema to "PlantasticHaven" · P3 · unvalued

**Monetization** (not valued in clicks)
- #13 owner: add 2-3 recommended products (with rel="sponsored" links) near the answer on /blue-house-plants/ · P3 · unvalued
- #14 owner: add 2-3 recommended products (with rel="sponsored" links) near the answer on /california-house-plants/ · P3 · unvalued

**Search hygiene** (not valued in clicks)
- #144 owner: restore HTTP 200 on 40 new/updated page(s), e.g. /philodendron-propagation-methods-guide/ · P3 · est. +0 clicks/28d, None conf.
- #32 owner: shorten the title on 7 new/updated page(s), e.g. /string-of-pearls-plant-care/ · P4 · est. 7 pages, None conf.
- #33 owner: fix og:image on 7 new/updated page(s), e.g. /african-house-plants/ · P4 · est. 7 pages, None conf.

## Changelog

- 2026-12-09 published https://plantastichaven.com/houseplants-for-mental-health/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-09 published https://plantastichaven.com/philodendron-cordatum-care/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-09 published https://plantastichaven.com/heart-shaped-leaves/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-09 published https://plantastichaven.com/can-spider-plants-live-outside/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-09 published https://plantastichaven.com/philodendron-red-emerald-care/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-09 published https://plantastichaven.com/lemon-lime-philodendron-care/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-09 published https://plantastichaven.com/how-to-propagate-philodendron-selloum/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-09 published https://plantastichaven.com/houseplant-styling-tips/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-09 published https://plantastichaven.com/fuzzy-petiole-philodendron-care/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-09 GSC inspection of https://plantastichaven.com/airplane-plant-vs-spider-plant/: indexed
- 2026-12-09 GSC inspection of https://plantastichaven.com/houseplant-vs-fish-tank/: indexed
- 2026-12-09 GSC inspection of https://plantastichaven.com/how-often-to-water-pothos/: indexed
- 2026-12-09 GSC inspection of https://plantastichaven.com/pet-friendly-houseplants/: indexed
- 2026-12-09 GSC inspection of https://plantastichaven.com/plant-room-in-house/: indexed
- 2026-12-09 GSC inspection of https://plantastichaven.com/transform-your-home-with-philodendrons/: indexed
- 2026-12-08 published https://plantastichaven.com/airplane-plant-vs-spider-plant/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-08 published https://plantastichaven.com/houseplant-vs-fish-tank/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-08 published https://plantastichaven.com/hydrangeas-where-to-plant-them/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-08 published https://plantastichaven.com/how-to-start-a-philodendron/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-08 published https://plantastichaven.com/how-cold-can-philodendron-tolerate/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-08 GSC inspection of https://plantastichaven.com/bonnie-spider-plant/: indexed
- 2026-12-07 published https://plantastichaven.com/houseplant-styling-tips/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-07 published https://plantastichaven.com/how-often-to-water-pothos/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-07 published https://plantastichaven.com/pet-friendly-houseplants/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-07 published https://plantastichaven.com/plant-room-in-house/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-07 published https://plantastichaven.com/transform-your-home-with-philodendrons/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-06 published https://plantastichaven.com/how-often-to-water-pothos/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-06 GSC inspection of https://plantastichaven.com/why-is-my-philodendron-turning-brown/: Crawled - currently not indexed
- 2026-12-05 published https://plantastichaven.com/bonnie-spider-plant/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-05 GSC inspection of https://plantastichaven.com/how-often-to-water-pothos/: indexed
- 2026-12-05 GSC inspection of https://plantastichaven.com/pothos-yellow-leaves/: indexed
- 2026-12-04 published https://plantastichaven.com/why-is-my-philodendron-turning-brown/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/philodendron-gloriosum/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/philodendron-imperial-red-care/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/winter-houseplant-care-guide/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/spider-plant-repotting/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/houseplants-with-fragrant-flowers/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/how-to-make-spider-plant-bushier/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/purple-spider-plant/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/monstera-watering-guide/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/terracotta-pots-for-indoor-plants/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/pothos-propagation/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/air-purifying-houseplants/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/philodendron-soil-mix/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/are-spider-plants-toxic-to-cats/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/diy-macrame-plant-hangers/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/pet-friendly-houseplants/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/why-is-my-philodendron-turning-brown/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/watering-needs-of-philodendrons/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/how-to-start-a-philodendron/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/pothos-and-philodendron-differences/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/snake-plant-watering-guide/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/house-plant-appreciation-day/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/houseplant-subscription-boxes/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/spider-plant-leaves-curling/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/houseplants-for-low-light/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/plant-care-checklist/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/diagnose/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/shop/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/best-indoor-plants/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/house-plants-with-orange-flowers/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/how-to-repot-houseplants/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/plant-propagation-guide/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/yellow-leaves-on-houseplants/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/houseplant-pest-control/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/plant-light-requirements/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/easy-indoor-plants-for-beginners/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/how-often-to-water-indoor-plants/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/plant-care-starter/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 published https://plantastichaven.com/how-often-to-water-pothos/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 published https://plantastichaven.com/pothos-yellow-leaves/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/how-cold-can-philodendron-tolerate/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/silver-sword-philodendron/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/philodendron-undulata-cinderella/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/philodendron-melanochrysum/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/philodendron-shangri-la/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/prince-of-orange-philodendron/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/philodendron-squamiferum/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
- 2026-12-03 recovered https://plantastichaven.com/fuzzy-petiole-philodendron-care/; unverifiable from this runner: bot challenge (HTTP 403) to Googlebot's user agent from this runner
_… 110 older lines in data/sections/plantastichaven.com/_

## Entity audit

_Checked 2026-12-10. No entity block in sites.yaml: nothing compared._

Surfaces: https://plantastichaven.com/, https://plantastichaven.com/about/, https://plantastichaven.com/contact/, https://www.facebook.com/people/Plantastichavencom/100095472306721/
Organization sameAs: https://www.facebook.com/people/Plantastichavencom/100095472306721/

## Weekly results

- 2026-11-29–2026-12-05 · engines:  · alerts {} · search {'clicks': 103.0, 'weekday': 73.0, 'nonbrand': None, 'impressions': 18162.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 1771.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 1771.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 1771.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 11.0, 'weekday': 8.0, 'nonbrand': None, 'impressions': 1228.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 11.0, 'weekday': 8.0, 'nonbrand': None, 'impressions': 1228.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 11.0, 'weekday': 8.0, 'nonbrand': None, 'impressions': 1228.0}
- 2026-11-15–2026-11-21 · engines:  · alerts {} · search {'clicks': 14.0, 'weekday': 10.0, 'nonbrand': None, 'impressions': 3875.0}

## Reddit log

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

_Week to 2026-12-10_

## Docs answerability

Latest pass: [answerability-2026-12](../data/sections/plantastichaven.com/answerability-2026-12.md)

### Reviewed

- https://plantastichaven.com/about
- https://plantastichaven.com/blue-house-plants
- https://plantastichaven.com/california-house-plants
- https://plantastichaven.com/can-spider-plants-live-outside
- https://plantastichaven.com/dripping-water-in-philodendron-plants
- https://plantastichaven.com/house-plant-appreciation-day
- https://plantastichaven.com/house-plants-with-purple-leaves
- https://plantastichaven.com/houseplants-for-air-conditioning
- https://plantastichaven.com/houseplants-for-low-light
- https://plantastichaven.com/how-cold-can-philodendron-tolerate
- https://plantastichaven.com/how-to-start-a-philodendron
- https://plantastichaven.com/philodendron-plants-pests-and-diseases
- https://plantastichaven.com/philodendron-propagation-methods-guide
- https://plantastichaven.com/pink-spider-plant
- https://plantastichaven.com/plants-that-look-like-spider-plants
- https://plantastichaven.com/rare-philodendron-varieties
- https://plantastichaven.com/string-of-pearls-plant-care
- https://plantastichaven.com/terrarium-building-for-beginners
- https://plantastichaven.com/watering-needs-of-philodendrons
- https://plantastichaven.com/yellow-house-plants
