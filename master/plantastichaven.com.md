# PlantasticHaven — AEO master doc

_Generated 2026-12-03 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/plantastichaven.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 86/100 over 155 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 161 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 35
- Google index: 152/161 sitemap URLs indexed (94%) · 9 crawled-not-indexed · 0 discovered · 0 unknown (inspected 2026-11-30)
- Search Console 2026-10-31..2026-11-27: 171 clicks · 19781 impressions · position 17.4 · 22 findings (period-over-period (api))
- 90-day plan: +131 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 58 | Bot protection stops the autopilot's crawler checks on 161 page(s), so they were skipped: add a WAF rule that skips challenges when header X-AEO-Engine equals t | crawler monitor | Owner | open | 2026-11-28 |  |
| 66 | clicks fell 43% (331→188, 28 days vs the 28 before): add the GSC_SERVICE_ACCOUNT_JSON secret so next Monday's run names the pages and queries that lost them | gsc:site_drop | owner | open | 2026-11-30 |  |
| 2 | answer "how often to water philodendron" in its own H2 with a 40-60 word direct answer, and use the query in the title on /watering-needs-of-philodendrons/ | seo:striking | agent | open | 2026-11-28 |  |
| 152 | Stop bulk date changes: 48 of 134 posts (36%) on plantastichaven.com changed their sitemap date on 2026-11-30, 24 of them engine saves. Change a page's date onl | quality | Owner | open | 2026-12-01 |  |
| 144 | restore HTTP on 40 new/updated page(s), e.g. /philodendron-propagation-methods-guide/ | publish-to-index | Eng | open | 2026-12-01 |  |
| 132 | Position held but impressions fell on /plants-that-look-like-spider-plants/; likely lower demand. Monitor; no on-page fix indicated by the data. | gsc:declining_page | owner | open | 2026-11-30 |  |
| 168 | replace the intro on https://plantastichaven.com/about/ with the drafted answer to "site:plantastichaven.com" | docs pass | unassigned | open | 2026-12-01 |  |
| 3 | answer "string of pearls indoor care" in its own H2 with a 40-60 word direct answer, and use the query in the title on /string-of-pearls-plant-care/ | seo:striking | agent | open | 2026-11-28 |  |
| 104 | add internal links to 7 pages that need them (plan: data/links/plantastichaven.com.json) · the fixer adds them where the anchor already appears | links | agent | open | 2026-11-30 |  |
| 4 | answer "how to grow philodendron" in its own H2 with a 40-60 word direct answer, and use the query in the title on /how-to-start-a-philodendron/ | seo:striking | agent | open | 2026-11-28 |  |
| 169 | replace the intro on https://plantastichaven.com/string-of-pearls-plant-care/ with the drafted answer to "string of pearls indoor care" | docs pass | unassigned | open | 2026-12-01 |  |
| 170 | replace the intro on https://plantastichaven.com/house-plant-appreciation-day/ with the drafted answer to "Houseplant Appreciation Day: January 10 Ideas & Care  | docs pass | unassigned | open | 2026-12-01 |  |
| 171 | replace the intro on https://plantastichaven.com/california-house-plants/ with the drafted answer to "best house plants for southern california" | docs pass | unassigned | open | 2026-12-01 |  |
| 172 | replace the intro on https://plantastichaven.com/watering-needs-of-philodendrons/ with the drafted answer to "how often to water philodendron" | docs pass | unassigned | open | 2026-12-01 |  |
| 124 | Push "string of pearls indoor care" from position 8.83 onto page 1: expand /string-of-pearls-plant-care/ and add internal links. | gsc:page1_opportunity | agent | open | 2026-11-30 |  |
| 63 | Push "string of pearls indoor care" from position 8.86 onto page 1: expand /string-of-pearls-plant-care/ and add internal links. | gsc:page1_opportunity | agent | open | 2026-11-30 |  |
| 133 | Position held but impressions fell on /dripping-water-in-philodendron-plants/; likely lower demand. Monitor; no on-page fix indicated by the data. | gsc:declining_page | owner | open | 2026-11-30 |  |
| 13 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /blue-house-plants/ | monetization | owner | open | 2026-11-28 |  |
| 64 | Consolidate "how to grow philodendron" onto /philodendron-propagation-methods-guide/; merge or redirect the competing URLs after an intent check. | gsc:cannibalization | agent | open | 2026-11-30 |  |
| 32 | shorten the title on 7 new/updated page(s), e.g. /string-of-pearls-plant-care/ | publish-to-index | Eng | open | 2026-11-28 |  |
| 33 | fix og:image on 7 new/updated page(s), e.g. /african-house-plants/ | publish-to-index | Eng | open | 2026-11-28 |  |
| 125 | Check /plants-that-look-like-spider-plants/ for recent edits, indexing or canonical changes; refresh content for "plant that looks like a spider plant but isn t | gsc:declining_page | owner | open | 2026-11-30 |  |
| 65 | Consolidate "plants that look like spider plants" onto /plants-that-look-like-spider-plants/; merge or redirect the competing URLs after an intent check. | gsc:cannibalization | agent | open | 2026-11-30 |  |
| 111 | Push "when to plant philodendron" from position 8.15 onto page 1: expand /how-to-start-a-philodendron/ and add internal links. | gsc:page1_opportunity | agent | open | 2026-11-30 |  |
| 69 | answer "pink spider plant" in its own H2 with a 40-60 word direct answer, and use the query in the title on /pink-spider-plant/ | seo:striking | agent | open | 2026-11-30 |  |
| 54 | set name on homepage schema to "PlantasticHaven" | entity audit | Eng | open | 2026-11-28 |  |
| 34 | add to llms.txt on 2 new/updated page(s), e.g. /string-of-pearls-plant-care/ | publish-to-index | Eng | open | 2026-11-28 |  |
| 112 | answer "quiet houseplant ideas" in its own H2 with a 40-60 word direct answer, and use the query in the title on /houseplants-for-mental-health/ | seo:striking | agent | open | 2026-11-30 |  |
| 131 | answer "purple spider plant" in its own H2 with a 40-60 word direct answer, and use the query in the title on /purple-spider-plant/ | seo:striking | agent | open | 2026-11-30 |  |
| 14 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /california-house-plants/ | monetization | owner | open | 2026-11-28 |  |
| 118 | Bing indexes 2,341 URLs but the sitemap lists 161: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each pattern | bing:bing_bloat | owner | open | 2026-11-30 |  |
| 135 | Add the WP_AUTH_PLANTASTICHAVEN_COM secret so approved content refreshes can publish (.venv\Scripts\python.exe infra\setup_secrets.py --wordpress) | refresh | owner | open | 2026-11-30 |  |
| 160 | Paste the approved SEO fields for https://plantastichaven.com/philodendron-light-requirements/ in the SEO plugin: Yoast SEO title → Philodendron Light Requireme | refresh | owner | open | 2026-12-01 |  |
| 161 | Paste the approved SEO fields for https://plantastichaven.com/houseplants-for-air-conditioning/ in the SEO plugin: Yoast SEO title → Best Indoor Plants for Airc | refresh | owner | open | 2026-12-01 |  |
| 162 | Add your own first-hand evidence to the 2 Claude-written refreshes published without any (no revert needed). /philodendron-light-requirements/ (r-plantastichave | refresh | owner | open | 2026-12-01 |  |
| 31 | add FAQPage schema on 29 new/updated page(s), e.g. /plants-that-look-like-spider-plants/ | publish-to-index | Eng | done | 2026-11-28 | 2026-11-30 |

## Alert log

_Newest first. LOST NAME / LOST CITE / TAKEOVER / WIN / NEW SOURCE from the daily lost-citation alert._


## 90-day plan

Non-overlapping estimate: **+131 organic clicks a month** across 27 pages after confidence haircuts. Arithmetic against a CTR curve, not a forecast.

**Days 1-30: stop the leaks** · Fixes that need no new content and pay back fastest.
- Rewrite titles and descriptions where the position earns more clicks than the page gets (driver: Rewrite the title and meta description for "indoor plants low light" (ranks 4.46, CTR -7.1pp vs. benchmark).)
- Add contextual links from strong pages to pages that need crawl and ranking help (driver: link /houseplants-for-low-light/ from /houseplants-for-air-conditioning/)
- Scope and baseline the indexation work so month 3 starts from evidence (driver: add what competing results lack (first-hand detail, data, comparison table) and link to it from indexed pages:)
  - Rewrite the title and meta description for "indoor plants low light" (ranks 4.46, CTR -7.1pp vs. benchmark). · +10/mo adj. · 50% conf. · 1w
  - Rewrite the title and meta description for "comosum alternatives" (ranks 1.08, CTR -27.0pp vs. benchmark). · +8/mo adj. · 50% conf. · 1w
  - link /houseplants-for-low-light/ from /houseplants-for-air-conditioning/ · +7/mo adj. · 35% conf. · 1w
  - Rewrite the title and meta description for "plants that look like spider plants" (ranks 3.09, CTR -9.4pp vs. benchmark). · +4/mo adj. · 50% conf. · 1w

**Days 31-60: convert what already ranks** · Refreshes, consolidation and pages Google knows but skips.
- Refresh pages that lost clicks: facts, dates, answer-first intro, internal links (driver: Position held but impressions fell on /plants-that-look-like-spider-plants/; likely lower demand. Monitor; no )
- Expand near-page-1 pages with what the top results have and they lack (driver: answer "how often to water philodendron" in its own H2 with a 40-60 word direct answer, and use the query in t)
- One URL per query: merge split pages and redirect the rest (driver: Consolidate "how to grow philodendron" onto /philodendron-propagation-methods-guide/; merge or redirect the co)
  - Position held but impressions fell on /plants-that-look-like-spider-plants/; likely lower demand. Monitor; no on-page fix indicated by the d · +30/mo adj. · 40% conf. · 2w
  - answer "how often to water philodendron" in its own H2 with a 40-60 word direct answer, and use the query in the title · +14/mo adj. · 35% conf. · 2w
  - Position held but impressions fell on /dripping-water-in-philodendron-plants/; likely lower demand. Monitor; no on-page fix indicated by the · +11/mo adj. · 40% conf. · 2w
  - Consolidate "how to grow philodendron" onto /philodendron-propagation-methods-guide/; merge or redirect the competing URLs after an intent c · +11/mo adj. · 40% conf. · 3w

**Days 61-90: compound** · Slower work started now so it lands in months 4 to 6.
- Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones (driver: add what competing results lack (first-hand detail, data, comparison table) and link to it from indexed pages:)
  - Push "string of pearls indoor care" from position 8.83 onto page 1: expand /string-of-pearls-plant-care/ and add internal links. · +9/mo adj. · 30% conf. · 4w
  - Push "when to plant philodendron" from position 8.08 onto page 1: expand /how-cold-can-philodendron-tolerate/ and add internal links. · +6/mo adj. · 30% conf. · 4w
  - Push "difference between fish tank and houseplant" from position 8.47 onto page 1: expand /house-plants-in-fish-tank/ and add internal links · +2/mo adj. · 30% conf. · 4w
  - Push "yellow indoor plants" from position 10.88 onto page 1: expand /yellow-house-plants/ and add internal links. · +2/mo adj. · 30% conf. · 4w

**AI visibility** (not valued in clicks)
- #58 Owner: Bot protection stops the autopilot's crawler checks on 161 page(s), so they were skipped: add a WAF rule that skips challenges when header X
- #31 Eng: add FAQPage schema on 29 new/updated page(s), e.g. /plants-that-look-like-spider-plants/
- #54 Eng: set name on homepage schema to "PlantasticHaven"

**Monetization** (not valued in clicks)
- #13 owner: add 2-3 recommended products (with rel="sponsored" links) near the answer on /blue-house-plants/
- #14 owner: add 2-3 recommended products (with rel="sponsored" links) near the answer on /california-house-plants/

**Search hygiene** (not valued in clicks)
- #32 Eng: shorten the title on 7 new/updated page(s), e.g. /string-of-pearls-plant-care/
- #33 Eng: fix og:image on 7 new/updated page(s), e.g. /african-house-plants/

## Changelog

- 2026-12-01 published https://plantastichaven.com/philodendron-propagation-methods-guide/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/dripping-water-in-philodendron-plants/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/plants-that-look-like-spider-plants/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/yellow-house-plants/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/blue-house-plants/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/pink-spider-plant/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/rare-philodendron-varieties/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/house-plants-with-purple-leaves/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/philodendron-plants-pests-and-diseases/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/houseplants-for-office-spaces/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/houseplants-with-colorful-foliage/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/snake-plant-soil-mix/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/houseplants-for-mental-health/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/troubleshooting-philodendron-plants/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/overwatered-spider-plant/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/mold-on-houseplant-soil/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/what-does-philodendron-look-like/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/indoor-plant-care/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/monstera-yellow-leaves/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/preventing-drooping-leaves-in-philodendrons/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/snake-plant-light-requirements/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/succulent-soil-mix/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/house-plants-with-variegated-leaves/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/philodendron-light-requirements/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/houseplants-for-air-conditioning/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/philodendron-birkin/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/snake-plant-mushy-leaves/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/spider-plant-vs-dracaena/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/african-house-plants/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/spider-cactus-plant/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/maranta-vs-calathea/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/monstera-light-requirements/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/monstera-not-splitting/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/lemon-lime-philodendron-care/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/why-is-philodendron-turning-yellow/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/philodendron-mayoi/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/monstera-care-guide/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/snake-plant-yellow-leaves/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/snake-plant-leaves-curling-causes-and-fixes/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-12-01 published https://plantastichaven.com/pruning-spider-plants/; indexing: IndexNow skipped, GSC indexed; fixes: restore HTTP 200 (Googlebot got 403)
- 2026-11-28 published https://plantastichaven.com/plants-that-look-like-spider-plants/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (8 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/string-of-pearls-plant-care/; indexing: IndexNow report-only, GSC not inspected; fixes: shorten the title (77 chars); add to llms.txt
- 2026-11-28 published https://plantastichaven.com/dripping-water-in-philodendron-plants/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (9 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/can-spider-plants-live-outside/; indexing: IndexNow report-only, GSC not inspected
- 2026-11-28 published https://plantastichaven.com/blue-house-plants/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (2 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/troubleshooting-philodendron-plants/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (5 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/african-house-plants/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (2 Q&A visible); fix og:image (404)
- 2026-11-28 published https://plantastichaven.com/maranta-vs-calathea/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (74 chars); add FAQPage schema (4 Q&A visible); add to llms.txt
- 2026-11-28 published https://plantastichaven.com/spider-cactus-plant/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (3 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/best-environment-for-philodendron-care/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (71 chars); add FAQPage schema (6 Q&A visible); fix og:image (404)
- 2026-11-28 published https://plantastichaven.com/brick-planter-in-front-of-house/; indexing: IndexNow report-only, GSC not inspected
- 2026-11-28 published https://plantastichaven.com/house-plants-in-fish-tank/; indexing: IndexNow skipped, GSC not inspected; fixes: fix og:image (404)
- 2026-11-28 published https://plantastichaven.com/house-plants-with-white-flowers/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (3 Q&A visible); fix og:image (404)
- 2026-11-28 published https://plantastichaven.com/houseplants-with-colorful-foliage/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (6 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/japanese-house-plants/; indexing: IndexNow report-only, GSC not inspected
- 2026-11-28 published https://plantastichaven.com/philodendron-splendid/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (5 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/rare-houseplants-2025-guide/; indexing: IndexNow report-only, GSC not inspected
- 2026-11-28 published https://plantastichaven.com/snake-plant-toxic-to-cats-and-dogs/; indexing: IndexNow report-only, GSC not inspected; fixes: shorten the title (66 chars)
- 2026-11-28 published https://plantastichaven.com/snake-plant-leaves-curling-causes-and-fixes/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (5 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/snake-plant-propagation/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (5 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/brown-spots-on-houseplant-leaves/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (5 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/pothos-toxic-to-cats-and-dogs/; indexing: IndexNow report-only, GSC not inspected; fixes: shorten the title (67 chars)
- 2026-11-28 published https://plantastichaven.com/pothos-care-guide/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (10 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/snake-plant-mushy-leaves/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (68 chars); add FAQPage schema (3 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/monstera-light-requirements/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (3 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/pothos-light-requirements/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (6 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/indoor-plant-care/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (7 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/kitchen-houseplants/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (3 Q&A visible); fix og:image (404)
- 2026-11-28 published https://plantastichaven.com/houseplants-for-bedrooms/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (4 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/houseplants-for-bathrooms/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (6 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/houseplants-for-mental-health/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (4 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/fertilizing-philodendron-plants-for-optimal-growth/; indexing: IndexNow skipped, GSC not inspected; fixes: fix og:image (404)
- 2026-11-28 published https://plantastichaven.com/philodendron-plants-pests-and-diseases/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (5 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/philodendron-silver-stripe-care/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (2 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/white-princess-philodendron-care/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (67 chars); add FAQPage schema (4 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/philodendron-burle-marx/; indexing: IndexNow report-only, GSC not inspected
- 2026-11-28 published https://plantastichaven.com/how-to-stake-philodendron/; indexing: IndexNow report-only, GSC not inspected
- 2026-11-28 published https://plantastichaven.com/how-to-repot-a-philodendron/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (4 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/pruning-spider-plants/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (3 Q&A visible)
- 2026-11-28 published https://plantastichaven.com/transplanting-spider-plants/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (3 Q&A visible); fix og:image (404)

## Entity audit

_Checked 2026-12-03. Canonical: {'name': 'PlantasticHaven', 'url': 'https://plantastichaven.com/'}. no canonical description in sites.yaml; homepage says "PlantasticHaven is an expert-driven online platform dedicated to houseplant enthusiasts, offering comprehensive resources, plant care guides, and qual"_

| surface | field | theirs | canonical | owner | status |
|---|---|---|---|---|---|
| homepage schema | name | Plantastic Haven | PlantasticHaven | Eng | open |

Brand-name variants: {'Plantastic Haven': 3}
All clear: homepage, about, contact
Unchecked (blocked or down): none

## Weekly results

- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 1771.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 1771.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 1771.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 11.0, 'weekday': 8.0, 'nonbrand': None, 'impressions': 1228.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 11.0, 'weekday': 8.0, 'nonbrand': None, 'impressions': 1228.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 11.0, 'weekday': 8.0, 'nonbrand': None, 'impressions': 1228.0}
- 2026-11-15–2026-11-21 · engines:  · alerts {} · search {'clicks': 14.0, 'weekday': 10.0, 'nonbrand': None, 'impressions': 3875.0}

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
