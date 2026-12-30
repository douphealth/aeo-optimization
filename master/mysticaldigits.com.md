# Mystical Digits — AEO master doc

_Generated 2026-12-30 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/mysticaldigits.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 89/100 over 142 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 149 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 18
- Google index: 46/149 sitemap URLs indexed (31%) · 45 crawled-not-indexed · 40 discovered · 15 unknown (inspected 2026-12-28)
- Search Console 2026-11-28..2026-12-25: 0 clicks · 50 impressions · position 19.4 · 0 findings (period-over-period (api))
- 90-day plan: +1717 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 158 | Stop bulk date changes: 40 of 125 posts (32%) on mysticaldigits.com changed their sitemap date on 2026-12-22 without an engine save. Change a page's date only w | quality | grouped | open | 2026-12-01 |  |
| 286 | unpublished or noindexed: confirm the 2 page(s) that left the sitemap are meant to be gone, e.g. https://mysticaldigits.com/advanced-techniques-in-business-nume | crawler monitor | owner | open | 2026-12-08 |  |
| 322 | restore the full HTML on 1 page(s), e.g. https://mysticaldigits.com/astrological-birth-chart/ | crawler monitor | owner | open | 2026-12-11 |  |
| 49 | shorten the title on 39 new/updated page(s), e.g. /numerology-spiritual-practices/ | publish-to-index | owner | open | 2026-11-28 |  |
| 315 | canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml) | entity audit | grouped | open | 2026-12-10 |  |
| 334 | add Article/BlogPosting schema on 5 new/updated page(s), e.g. /corrections-policy/ | publish-to-index | owner | open | 2026-12-13 |  |
| 226 | fix broken internal link on 4 new/updated page(s), e.g. /how-to-use-astrology-dice/ | publish-to-index | agent | open | 2026-12-03 |  |
| 335 | fix og:image on 1 new/updated page(s), e.g. /angel-number-222-meaning-in-love-twin-flames-career/ | publish-to-index | owner | open | 2026-12-13 |  |
| 354 | add a relevant affiliate recommendation, display ads or an email opt-in on /the-zodiac-signs-in-other-cultures/ | monetization | grouped | open | 2026-12-14 |  |
| 420 | add a relevant affiliate recommendation, display ads or an email opt-in on /chaldean-numerology-calculator/ | monetization | grouped | open | 2026-12-28 |  |
| 22 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /best-numerology-calculator/ | monetization | grouped | open | 2026-11-28 |  |
| 278 | check eligibility for Amazon Content Partners (contentpartners.amazon.com): Amazon's Amazonbot page says sites that allow Amazonbot in robots.txt may be eligibl | monetization | grouped | open | 2026-12-07 |  |
| 88 | concentrate: Google indexes 46 of 149 URLs (31%). Merge or noindex the weakest 6 (thin or low-scoring) and point internal links at the best 20 not-indexed pages | index:concentrate | watch | open | 2026-11-30 |  |
| 89 | 55 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to indexable URLs only | index:discovery | agent | open | 2026-11-30 |  |
| 109 | add internal links to 22 pages that need them (plan: data/links/mysticaldigits.com.json) · the fixer adds them where the anchor already appears | links | agent | open | 2026-11-30 |  |
| 115 | 3 pages Google last crawled with noindex or an error (2026-11-24 to 2026-12-10) are indexable now: get them recrawled (fresh sitemap lastmod, links from indexed | index:stale_verdicts | agent | open | 2026-11-30 |  |
| 122 | Bing indexes 3,477 URLs but the sitemap lists 149: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each pattern | bing:bing_bloat | watch | open | 2026-11-30 |  |
| 259 | 445 of 560 published posts (80%) are live outside the sitemap; 16 of 20 sampled answer noindex (est. 356 noindexed, medium confidence): decide per group in the  | index:noindex_live | grouped | open | 2026-12-07 |  |
| 268 | 301-merge 36 live posts outside the sitemap into the sitemap page with the same slug topic, after checking each pair | triage:noindex | watch | open | 2026-12-07 |  |
| 269 | decide on 358 live posts outside the sitemap with no search history, links or twin (scaled or legacy): 410 them, or keep them noindexed | triage:noindex | watch | open | 2026-12-07 |  |
| 304 | Monetization: 4 page ideas to decide (an affiliate pick, ads or an opt-in) on mysticaldigits.com | group:monetization | owner | open | 2026-12-10 |  |
| 331 | GA4 records no revenue: link AdSense or Ad Manager in GA4 (Admin > Product links) or send purchase / ad_impression events with value and currency; affiliate com | revenue | grouped | open | 2026-12-12 |  |
| 378 | drop 3 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | watch | open | 2026-12-21 |  |
| 382 | lift noindex (and list in the sitemap) on the 51 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them | triage:noindex | grouped | open | 2026-12-21 |  |
| 394 | lift noindex (and list in the sitemap) on the 51 live posts outside the sitemap that have search history or 3+ links from indexable pages, or 301 them (one ask  | group:noindex | owner | open | 2026-12-22 |  |
| 402 | 3 link(s) the engine leaves alone: set by a plugin (e.g. a Link Whisper keyword link) or back in their posts after a fix: the link to https://mysticaldigits.com | fix | owner | open | 2026-12-27 |  |
| 421 | Google's crawl of the sitemap fell: 30% of its URLs crawled within 30 days of inspection on 2026-12-30, against 63% on 2026-12-07: check Search Console > Settin | index:crawl_dropped | owner | open | 2026-12-30 |  |
| 379 | 10 pages earn Bing clicks but are missing from the sitemap: add the ones that should rank, so Google discovers them too | bing:bing_outside_sitemap | owner | done | 2026-12-21 | 2026-12-28 |
| 353 | add a relevant affiliate recommendation, display ads or an email opt-in on /the-enigmatic-life-path-17-8/ | monetization | owner | done | 2026-12-14 | 2026-12-21 |
| 224 | shorten the meta description on 1 new/updated page(s), e.g. /numerology-house-number-1-meaning/ | publish-to-index | watch | done | 2026-12-03 | 2026-12-18 |
| 87 | drop 4 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | watch | done | 2026-11-30 | 2026-12-14 |
| 134 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /life-path-numbers/ | monetization | owner | done | 2026-11-30 | 2026-12-14 |
| 50 | use exactly one H1 on 2 new/updated page(s), e.g. /the-numerology-of-tarot-cards-how-can-tarot-cards-reveal-our-future/ | publish-to-index | owner | done | 2026-11-28 | 2026-12-12 |
| 55 | set name on homepage schema to "Mystical Digits" | entity audit | owner | done | 2026-11-28 | 2026-12-10 |
| 219 | set an og:image on 1 new/updated page(s), e.g. /blog-articles/ | publish-to-index | owner | done | 2026-12-03 | 2026-12-10 |
| 225 | restore HTTP 200 on 1 new/updated page(s), e.g. /how-to-find-numerology-name-for-new-born-baby/ | publish-to-index | agent | done | 2026-12-03 | 2026-12-10 |
| 235 | add Article/BlogPosting schema on 1 new/updated page(s), e.g. /blog-articles/ | publish-to-index | owner | done | 2026-12-04 | 2026-12-10 |
| 47 | add to llms.txt on 40 new/updated page(s), e.g. /blog-articles/ | publish-to-index | owner | done | 2026-11-28 | 2026-12-09 |
| 21 | add an affiliate disclosure above the first link (FTC) on /calculate-your-psychic-number-with-our-calculator/ | monetization | owner | done | 2026-11-28 | 2026-12-07 |
| 194 | replace the intro on https://mysticaldigits.com/best-numerology-calculator/ with the drafted answer to "site:mysticaldigits.com" | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 195 | replace the intro on https://mysticaldigits.com/numerology-meanings-how-to-interpret-the-meaning-of-numbers-in-your-life/ with the drafted answer to "Numerology | docs pass | unassigned | done | 2026-12-01 | 2026-12-05 |
| 193 | replace the intro on https://mysticaldigits.com/blog-articles/ with the drafted answer to "Mystical Digits / Numerology, Life Path & Angel Numbers" | docs pass | unassigned | done | 2026-12-01 | 2026-12-03 |
| 218 | add Article/BlogPosting schema on 1 new/updated page(s), e.g. /blog-articles/ | publish-to-index | Eng | done | 2026-12-03 | 2026-12-03 |
| 196 | replace the intro on https://mysticaldigits.com/the-numerology-of-your-money-how-to-attract-abundance/ with the drafted answer to "8 digits money" | docs pass | unassigned | done | 2026-12-01 | 2026-12-01 |
| 197 | replace the intro on https://mysticaldigits.com/the-wisdom-of-chinese-numerology/ with the drafted answer to "Chinese Numerology 2026: Lucky Numbers" | docs pass | unassigned | done | 2026-12-01 | 2026-12-01 |
| 48 | add FAQPage schema on 31 new/updated page(s), e.g. /the-numerology-of-angel-numbers-what-do-angel-numbers-mean/ | publish-to-index | Eng | done | 2026-11-28 | 2026-11-30 |
| 86 | decide on 2 noindexed URLs listed in the sitemap: take them out of the sitemap, or remove noindex from the ones that should rank | index:noindex_in_sitemap | owner | done | 2026-11-30 | 2026-11-30 |
| 90 | remove the noindex if this page should rank, otherwise drop it from the sitemap: /understanding-the-essence-decoding-numerology-6/ | index:technical | owner | done | 2026-11-30 | 2026-11-30 |
| 91 | remove the noindex if this page should rank, otherwise drop it from the sitemap: /the-secrets-of-life-path-number-11/ | index:technical | owner | done | 2026-11-30 | 2026-11-30 |
| 141 | 2 posts have FAQPage markup in WordPress that never reaches the live page: find the plugin or theme setting that strips <script> from post content, e.g. https:/ | fix | owner | done | 2026-11-30 | 2026-11-30 |

## Alert log

_Newest first. LOST NAME / LOST CITE / TAKEOVER / WIN / NEW SOURCE from the daily lost-citation alert._


## 90-day plan

Non-overlapping estimate: **+1717 organic clicks a month** across 22 pages after confidence haircuts. Arithmetic against a CTR curve, not a forecast.

**Days 1-30: stop the leaks** · Fixes that need no new content and pay back fastest.
- Add contextual links from strong pages to pages that need crawl and ranking help (driver: link /how-to-pick-lottery-numbers-using-numerology/ from /the-numerology-of-your-money-how-to-attract-abundanc)
  - link /how-to-pick-lottery-numbers-using-numerology/ from /the-numerology-of-your-money-how-to-attract-abundance/ · +469/mo adj. · 35% conf. · 1w
  - link /the-role-of-prime-numbers-in-numerology/ from /revealing-the-mysteries-of-19-numerology/ · +423/mo adj. · 35% conf. · 1w
  - link /esoteric-numerology-spiritual-pathways/ from /decoding-the-hidden-meanings-of-number-fourteen/ · +414/mo adj. · 35% conf. · 1w
  - link /career-best-suited-for-life-path-5/ from /angel-number-555-meaning-love-career-money/ · +411/mo adj. · 35% conf. · 1w

**Days 31-60: convert what already ranks** · Refreshes, consolidation and pages Google knows but skips.
- Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones (driver: 3 pages Google last crawled with noindex or an error (2026-11-24 to 2026-12-10) are indexable now: get them re)
  - 3 pages Google last crawled with noindex or an error (2026-11-24 to 2026-12-10) are indexable now: get them recrawled (fresh sitemap lastmod · +0/mo adj. · 30% conf. · 2w
  - 55 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to  · +0/mo adj. · 30% conf. · 2w
  - 445 of 560 published posts (80%) are live outside the sitemap; 16 of 20 sampled answer noindex (est. 356 noindexed, medium confidence): deci · +0/mo adj. · 30% conf. · 2w

**Days 61-90: compound** · Slower work started now so it lands in months 4 to 6.
  - concentrate: Google indexes 46 of 149 URLs (31%). Merge or noindex the weakest 6 (thin or low-scoring) and point internal links at the best  · +0/mo adj. · 30% conf. · 4w

**AI visibility** (not valued in clicks)
- #286 owner: unpublished or noindexed: confirm the 2 page(s) that left the sitemap are meant to be gone, e.g. https://mysticaldigits.com/advanced-techniq · P3 · est. +0 clicks/28d, None conf.
- #322 owner: restore the full HTML on 1 page(s), e.g. https://mysticaldigits.com/astrological-birth-chart/ · P3 · est. +0 clicks/28d, None conf.
- #304 owner: Monetization: 4 page ideas to decide (an affiliate pick, ads or an opt-in) on mysticaldigits.com · P3 · unvalued

**Search hygiene** (not valued in clicks)
- #49 owner: shorten the title on 39 new/updated page(s), e.g. /numerology-spiritual-practices/ · P3 · est. 39 pages, None conf.
- #226 agent: fix broken internal link on 4 new/updated page(s), e.g. /how-to-use-astrology-dice/ · P4 · est. 4 pages, None conf.
- #335 owner: fix og:image on 1 new/updated page(s), e.g. /angel-number-222-meaning-in-love-twin-flames-career/ · P4 · est. 1 pages, None conf.

## Crawler change history

- 2026-12-15 · 6 regressions · 0 fixes
  - REGRESSION https://mysticaldigits.com/advanced-techniques-in-business-numerology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/discover-your-unique-personality-with-personality-number-22 ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/karmic-debt-number-calculator-13-14-16-19 ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/love-compatibility-life-path-one-and-seven ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/marriage-compatibility-life-path-number-seven ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-stress-management ·  · dropped from the sitemap
- 2026-12-14 · 7 regressions · 0 fixes
  - REGRESSION https://mysticaldigits.com/astrological-birth-chart/ · GPTBot · 710,000 → 220,000 bytes
  - REGRESSION https://mysticaldigits.com/dive-into-the-enigmatic-world-of-number-2-in-numerology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/embrace-new-beginnings-with-numerology-1-a-fresh-start ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/free-personal-numerology-reading-calculator ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-business-name-calculator-boost-your-success ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/the-mystical-meaning-of-number-9-in-numerology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/what-are-my-astrology-houses ·  · dropped from the sitemap
- 2026-12-11 · 1 regressions · 0 fixes
  - REGRESSION https://mysticaldigits.com/astrological-birth-chart/ · Googlebot · 710,000 → 190,000 bytes
- 2026-12-10 · 40 regressions · 0 fixes
  - REGRESSION https://mysticaldigits.com/astrology-and-life-purpose ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/astrology-and-numerology-compatibility ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/attitude-number-insights ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/compatibility-between-life-path-5-and-8 ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/decode-the-secrets-of-24-number-numerology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/decode-your-personality-birth-number-7 ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/demystifying-natal-astrology-understanding-your-birth-chart ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/electional-astrology-for-weddings-2025-guide ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/explore-the-power-of-numerology-through-birth-date ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/how-to-learn-numerology-free ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/how-to-use-numerology-to-make-better-decisions ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/journey-to-self-discovery-life-path-number-twelve ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerological-compatibility ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-and-engagement-timing ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-and-feng-shui ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-and-mindfulness ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-compatibility-how-to-determine-compatibility-using-numerology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-conflict-resolution ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-house-number-92-meaning ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-in-architecture-and-design ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-personal-sovereignty ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-self-expression ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-spiritual-ascension ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-spiritual-practices ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/personal-year-forecast ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/personality-number-impact ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/planetary-transits-and-astrology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/soul-destiny-number ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/the-enigmatic-power-of-26-numerology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/the-numerology-of-colors-how-can-colors-enhance-our-lives ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/the-numerology-of-colors-how-to-use-colors-to-enhance-your-life ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/the-power-of-20-numerology-explore-no ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/the-role-of-mundane-astrology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/the-secret-meaning-of-your-birthday-number ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/the-zodiac-signs-and-their-crystals ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/the-zodiac-signs-and-their-elements ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/the-zodiac-signs-and-their-flowers ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/unlocking-the-transformational-energy-of-year-six ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/unveiling-the-personality-of-numerology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/unveiling-the-wisdom-of-numerology-year-7 ·  · dropped from the sitemap
- 2026-12-09 · 25 regressions · 0 fixes
  - REGRESSION https://mysticaldigits.com/about-alexios-papaioannou ·  · dropped from the sitemap
_… 50 older lines in data/sections/mysticaldigits.com/_

## Changelog

- 2026-12-30 rechecked https://mysticaldigits.com/angel-number-888-meaning-money-career-manifestation/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (78 chars); serve GPTBot the full page (24523 chars); add to the sitemap
- 2026-12-30 rechecked https://mysticaldigits.com/astrology-and-yoga-benefits/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (71 chars); serve GPTBot the full page (18145 chars); add to the sitemap
- 2026-12-30 rechecked https://mysticaldigits.com/decode-the-secrets-of-24-number-numerology/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (68 chars); serve GPTBot the full page (19713 chars); add to the sitemap
- 2026-12-30 rechecked https://mysticaldigits.com/exploring-numerological-traditions-within-jewish-culture/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (89 chars); serve GPTBot the full page (7901 chars); add to the sitemap
- 2026-12-30 rechecked https://mysticaldigits.com/get-your-free-personalized-report-on-numerological-insights/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (73 chars); serve GPTBot the full page (11347 chars); add to the sitemap
- 2026-12-30 rechecked https://mysticaldigits.com/how-effective-is-numerology-2025/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (73 chars); serve GPTBot the full page (11151 chars); add to the sitemap
- 2026-12-30 rechecked https://mysticaldigits.com/how-to-use-astrology-dice/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; serve GPTBot the full page (34396 chars); fix 1 broken internal link(s), e.g. https://mysticaldigits.com/astrology-dice-guide; add to the sitemap
- 2026-12-30 rechecked https://mysticaldigits.com/numerology-self-expression/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (78 chars); serve GPTBot the full page (11569 chars); add to the sitemap
- 2026-12-30 rechecked https://mysticaldigits.com/numerology-spiritual-guidance/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (68 chars); serve GPTBot the full page (12656 chars); add to the sitemap
- 2026-12-30 rechecked https://mysticaldigits.com/numerology-spiritual-practices/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (67 chars); serve GPTBot the full page (13855 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/astrology-and-life-purpose/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (66 chars); serve GPTBot the full page (25683 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/astrology-and-spiritual-growth/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (90 chars); serve GPTBot the full page (54485 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/corrections-policy/; re-check of an open row; fixes: add Article/BlogPosting schema
- 2026-12-29 rechecked https://mysticaldigits.com/discover-your-spiritual-number/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (66 chars); serve GPTBot the full page (12685 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/how-to-find-your-true-zodiac-sign/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (84 chars); serve GPTBot the full page (33063 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/numerology-name-numbers-reading-calculator/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (71 chars); serve GPTBot the full page (14134 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/numerology-spiritual-gifts/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (73 chars); serve GPTBot the full page (16146 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/numerology-year-2025/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (78 chars); serve GPTBot the full page (10566 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/personal-year-numbers-and-relationship-planning/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (75 chars); serve GPTBot the full page (8691 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/personal-year-numerology/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (71 chars); serve GPTBot the full page (13228 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/the-art-of-electional-astrology/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (70 chars); serve GPTBot the full page (9915 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/the-essence-of-24-numerology/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (87 chars); serve GPTBot the full page (26024 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/the-magic-behind-28-numerology/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (71 chars); serve GPTBot the full page (24361 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/the-numerology-of-coincidences-how-can-we-understand-the-meaning-of-the-numbers-we-see-in-our-lives/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (75 chars); serve GPTBot the full page (15686 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/the-numerology-of-world-religions/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (70 chars); serve GPTBot the full page (11144 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/the-secret-meaning-of-your-birthday-number/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (81 chars); serve GPTBot the full page (9899 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/the-zodiac-signs-and-their-flowers/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (71 chars); serve GPTBot the full page (24660 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/understanding-the-essence-decoding-numerology-6/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (67 chars); serve GPTBot the full page (13588 chars); add to the sitemap
- 2026-12-29 rechecked https://mysticaldigits.com/zodiac-12-september-sign/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; serve GPTBot the full page (21147 chars); fix 1 broken internal link(s), e.g. https://mysticaldigits.com/birthstone-2026/; add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/about-alexios-papaioannou/; re-check of an open row; fixes: add Article/BlogPosting schema
- 2026-12-28 rechecked https://mysticaldigits.com/about-us/; re-check of an open row; fixes: fix 1 broken internal link(s), e.g. https://mysticaldigits.com/cdn-cgi/l/email-protection
- 2026-12-28 rechecked https://mysticaldigits.com/ai-assisted-content-policy/; re-check of an open row; fixes: add Article/BlogPosting schema
- 2026-12-28 rechecked https://mysticaldigits.com/angel-number-222-meaning-in-love-twin-flames-career/; re-check of an open row; fixes: fix og:image (404)
- 2026-12-28 rechecked https://mysticaldigits.com/astrology-for-beginners-guide/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (95 chars); serve GPTBot the full page (32346 chars); add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/astrology/; re-check of an open row; fixes: add Article/BlogPosting schema
- 2026-12-28 rechecked https://mysticaldigits.com/cookie-policy/; re-check of an open row; fixes: fix 1 broken internal link(s), e.g. https://mysticaldigits.com/cdn-cgi/l/email-protection
- 2026-12-28 rechecked https://mysticaldigits.com/daily-numerology-insights/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (72 chars); serve GPTBot the full page (18139 chars); add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/decoding-the-hidden-meanings-behind-shanvi-numerology/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (72 chars); serve GPTBot the full page (25297 chars); add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/demystifying-natal-astrology-understanding-your-birth-chart/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (73 chars); serve GPTBot the full page (13949 chars); add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/journey-to-self-discovery-life-path-number-twelve/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (72 chars); serve GPTBot the full page (12628 chars); add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/karmic-relationships-and-numerology/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (72 chars); serve GPTBot the full page (11205 chars); add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/navigating-lifes-journey-with-number-6/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (81 chars); serve GPTBot the full page (12439 chars); add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/number-30-in-numerology-discover-its-hidden-meaning/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (73 chars); serve GPTBot the full page (9132 chars); add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/numerology-and-mindfulness/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (72 chars); serve GPTBot the full page (11387 chars); add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/numerology-chart/; re-check of an open row; fixes: add Article/BlogPosting schema
- 2026-12-28 rechecked https://mysticaldigits.com/numerology-compatibility-how-to-determine-compatibility-using-numerology/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (71 chars); serve GPTBot the full page (12512 chars); add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/numerology-for-personal-transformation/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (90 chars); serve GPTBot the full page (11824 chars); add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/numerology-house-number-51-meaning/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (67 chars); serve GPTBot the full page (8866 chars); add to the sitemap
- 2026-12-28 rechecked https://mysticaldigits.com/numerology-in-architecture-and-design/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (73 chars); serve GPTBot the full page (13432 chars); add to the sitemap
- 2026-12-27 GSC inspection of https://mysticaldigits.com/angel-number-1010-meaning/: indexed
- 2026-12-27 GSC inspection of https://mysticaldigits.com/angel-number-1221-meaning/: URL is unknown to Google
- 2026-12-27 GSC inspection of https://mysticaldigits.com/compatibility-check-life-path-numbers-6-and-9/: URL is unknown to Google
- 2026-12-27 GSC inspection of https://mysticaldigits.com/compatibility-guide-life-path-number-5-marriage/: Crawled - currently not indexed
- 2026-12-27 GSC inspection of https://mysticaldigits.com/compatibility/: indexed
- 2026-12-27 GSC inspection of https://mysticaldigits.com/embrace-the-energy-unlocking-life-path-number-5/: Crawled - currently not indexed
- 2026-12-27 GSC inspection of https://mysticaldigits.com/in-numerology-what-does-11-mean/: Discovered - currently not indexed
- 2026-12-27 GSC inspection of https://mysticaldigits.com/marriage-compatibility-life-path-number-seven/: Crawled - currently not indexed
- 2026-12-27 GSC inspection of https://mysticaldigits.com/the-power-of-life-path-number-1-2/: indexed
- 2026-12-27 GSC inspection of https://mysticaldigits.com/unleashing-the-potential-of-life-path-number-22-4/: Discovered - currently not indexed
- 2026-12-27 rechecked https://mysticaldigits.com/angel-number-888-meaning-money-career-manifestation/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (78 chars); serve GPTBot the full page (24519 chars); add to the sitemap
- 2026-12-27 rechecked https://mysticaldigits.com/astrology-and-yoga-benefits/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (71 chars); serve GPTBot the full page (18124 chars); add to the sitemap
- 2026-12-27 rechecked https://mysticaldigits.com/decode-the-secrets-of-24-number-numerology/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (68 chars); serve GPTBot the full page (19673 chars); add to the sitemap
- 2026-12-27 rechecked https://mysticaldigits.com/exploring-numerological-traditions-within-jewish-culture/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (89 chars); serve GPTBot the full page (7882 chars); add to the sitemap
- 2026-12-27 rechecked https://mysticaldigits.com/get-your-free-personalized-report-on-numerological-insights/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (73 chars); serve GPTBot the full page (11332 chars); add to the sitemap
- 2026-12-27 rechecked https://mysticaldigits.com/how-effective-is-numerology-2025/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (73 chars); serve GPTBot the full page (11150 chars); add to the sitemap
- 2026-12-27 rechecked https://mysticaldigits.com/how-to-use-astrology-dice/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; serve GPTBot the full page (34408 chars); fix 1 broken internal link(s), e.g. https://mysticaldigits.com/astrology-dice-guide; add to the sitemap
- 2026-12-27 rechecked https://mysticaldigits.com/numerology-self-expression/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (78 chars); serve GPTBot the full page (11565 chars); add to the sitemap
- 2026-12-27 rechecked https://mysticaldigits.com/numerology-spiritual-guidance/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (68 chars); serve GPTBot the full page (12642 chars); add to the sitemap
- 2026-12-27 rechecked https://mysticaldigits.com/numerology-spiritual-practices/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (67 chars); serve GPTBot the full page (13843 chars); add to the sitemap
- 2026-12-26 GSC inspection of https://mysticaldigits.com/: indexed
- 2026-12-26 GSC inspection of https://mysticaldigits.com/angel-number-555-meaning-love-career-money/: indexed
- 2026-12-26 GSC inspection of https://mysticaldigits.com/calculate-your-soul-number-with-our-free-calculator/: URL is unknown to Google
- 2026-12-26 GSC inspection of https://mysticaldigits.com/decoding-the-mystery-of-31-numerology/: Discovered - currently not indexed
- 2026-12-26 GSC inspection of https://mysticaldigits.com/navigating-lifes-journey-personal-year-6-numerology/: Crawled - currently not indexed
- 2026-12-26 GSC inspection of https://mysticaldigits.com/personality-number-33-6-in-numerology/: Discovered - currently not indexed
- 2026-12-26 rechecked https://mysticaldigits.com/astrology-and-life-purpose/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (66 chars); serve GPTBot the full page (25667 chars); add to the sitemap
- 2026-12-26 rechecked https://mysticaldigits.com/astrology-and-spiritual-growth/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (90 chars); serve GPTBot the full page (54507 chars); add to the sitemap
- 2026-12-26 rechecked https://mysticaldigits.com/corrections-policy/; re-check of an open row; fixes: add Article/BlogPosting schema
- 2026-12-26 rechecked https://mysticaldigits.com/discover-your-spiritual-number/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (66 chars); serve GPTBot the full page (12688 chars); add to the sitemap
- 2026-12-26 rechecked https://mysticaldigits.com/how-to-find-your-true-zodiac-sign/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (84 chars); serve GPTBot the full page (33082 chars); add to the sitemap
_… 1420 older lines in data/sections/mysticaldigits.com/_

## Entity audit

_Checked 2026-12-24. No entity block in sites.yaml: nothing compared._

Surfaces: https://mysticaldigits.com/
Organization sameAs: none

## Comparison gaps

_AI answer tracking is not used (owner decision): which competitors AI answers name is not measured. Your comparison, alternatives and review pages:_

| page | impressions | clicks | last changed | competitors named |
|---|---|---|---|---|
| https://mysticaldigits.com/review-methodology/ | 0 | 0 | 2026-04-15 · stale | — |

## Weekly results

- 2026-12-20–2026-12-26 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 50.0}
- 2026-12-13–2026-12-19 · engines:  · alerts {} · search {'clicks': 1.0, 'weekday': 1.0, 'nonbrand': None, 'impressions': 511.0}
- 2026-12-06–2026-12-12 · engines:  · alerts {} · search {'clicks': 1.0, 'weekday': 1.0, 'nonbrand': None, 'impressions': 534.0}
- 2026-11-29–2026-12-05 · engines:  · alerts {} · search {'clicks': 1.0, 'weekday': 1.0, 'nonbrand': None, 'impressions': 501.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 359.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 359.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 359.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 122.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 122.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 122.0}
- 2026-11-15–2026-11-21 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 56.0}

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

Latest pass: [answerability-2026-12](../data/sections/mysticaldigits.com/answerability-2026-12.md)

### Reviewed

- https://mysticaldigits.com/angel-number-111-meaning-in-love-twin-flames-career
- https://mysticaldigits.com/angel-number-2222-meaning
- https://mysticaldigits.com/angel-number-777-meaning
- https://mysticaldigits.com/angel-number-999-meaning
- https://mysticaldigits.com/best-numerology-calculator
- https://mysticaldigits.com/blog-articles
- https://mysticaldigits.com/calculate-destiny-number-by-name
- https://mysticaldigits.com/exploring-the-magic-of-life-path-number-32-in-numerology
- https://mysticaldigits.com/house-numerology-calculator-guide
- https://mysticaldigits.com/how-to-pick-lottery-numbers-using-numerology
- https://mysticaldigits.com/life-path-number-6-traits-compatibility-and-more
- https://mysticaldigits.com/life-path-number-7
- https://mysticaldigits.com/life-path-number-calculator
- https://mysticaldigits.com/numerology-911-what-does-it-mean-and-how-to-interpret-it
- https://mysticaldigits.com/numerology-meanings-how-to-interpret-the-meaning-of-numbers-in-your-life
- https://mysticaldigits.com/the-enigmatic-life-path-17-8
- https://mysticaldigits.com/the-numerology-of-your-money-how-to-attract-abundance
- https://mysticaldigits.com/the-power-and-symbolism-of-number-seven-in-numerology
- https://mysticaldigits.com/the-wisdom-of-chinese-numerology
- https://mysticaldigits.com/the-zodiac-signs-in-other-cultures
