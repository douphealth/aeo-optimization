# Mystical Digits — AEO master doc

_Generated 2026-12-04 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/mysticaldigits.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 88/100 over 465 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 474 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 20
- Google index: 47/474 sitemap URLs indexed (10%) · 250 crawled-not-indexed · 125 discovered · 50 unknown (inspected 2026-11-27)
- Search Console 2026-10-31..2026-11-27: 1 clicks · 495 impressions · position 53.9 · 0 findings (period-over-period (api))
- 90-day plan: +0 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 158 | Stop bulk date changes: 255 of 450 posts (57%) on mysticaldigits.com changed their sitemap date on 2026-11-30, 10 of them engine saves. Change a page's date onl | quality | Owner | open | 2026-12-01 |  |
| 47 | add to llms.txt on 40 new/updated page(s), e.g. /blog-articles/ | publish-to-index | Eng | open | 2026-11-28 |  |
| 49 | shorten the title on 17 new/updated page(s), e.g. /numerology-spiritual-guidance/ | publish-to-index | Eng | open | 2026-11-28 |  |
| 194 | replace the intro on https://mysticaldigits.com/best-numerology-calculator/ with the drafted answer to "site:mysticaldigits.com" | docs pass | unassigned | open | 2026-12-01 |  |
| 195 | replace the intro on https://mysticaldigits.com/numerology-meanings-how-to-interpret-the-meaning-of-numbers-in-your-life/ with the drafted answer to "Numerology | docs pass | unassigned | open | 2026-12-01 |  |
| 224 | shorten the meta description on 3 new/updated page(s), e.g. /the-zodiac-signs-and-their-compatibility/ | publish-to-index | Eng | open | 2026-12-03 |  |
| 55 | set name on homepage schema to "Mystical Digits" | entity audit | Eng | open | 2026-11-28 |  |
| 50 | use exactly one H on 1 new/updated page(s), e.g. /blog-articles/ | publish-to-index | Eng | open | 2026-11-28 |  |
| 219 | set an og:image on 1 new/updated page(s), e.g. /blog-articles/ | publish-to-index | Eng | open | 2026-12-03 |  |
| 225 | restore HTTP on 1 new/updated page(s), e.g. /how-to-find-numerology-name-for-new-born-baby/ | publish-to-index | Eng | open | 2026-12-03 |  |
| 226 | fix  broken internal link on 1 new/updated page(s), e.g. /how-to-use-astrology-dice/ | publish-to-index | Eng | open | 2026-12-03 |  |
| 21 | add an affiliate disclosure above the first link (FTC) on /calculate-your-psychic-number-with-our-calculator/ | monetization | owner | open | 2026-11-28 |  |
| 22 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /best-numerology-calculator/ | monetization | owner | open | 2026-11-28 |  |
| 134 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /life-path-numbers/ | monetization | owner | open | 2026-11-30 |  |
| 87 | drop 4 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | Eng | open | 2026-11-30 |  |
| 88 | concentrate: Google indexes 47 of 474 URLs (10%). Merge or noindex the weakest 14 (thin or low-scoring) and point internal links at the best 20 not-indexed page | index:concentrate | owner | open | 2026-11-30 |  |
| 89 | 175 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to indexable URLs only | index:discovery | agent | open | 2026-11-30 |  |
| 109 | add internal links to 14 pages that need them (plan: data/links/mysticaldigits.com.json) · the fixer adds them where the anchor already appears | links | agent | open | 2026-11-30 |  |
| 115 | 2 pages Google last crawled with noindex or an error (2026-05-29 to 2026-06-16) are indexable now: get them recrawled (fresh sitemap lastmod, links from indexed | index:stale_verdicts | agent | open | 2026-11-30 |  |
| 122 | Bing indexes 3,687 URLs but the sitemap lists 474: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each pattern | bing:bing_bloat | owner | open | 2026-11-30 |  |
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

Non-overlapping estimate: **+0 organic clicks a month** across 8 pages after confidence haircuts. Arithmetic against a CTR curve, not a forecast.

**Days 1-30: stop the leaks** · Fixes that need no new content and pay back fastest.
- Add contextual links from strong pages to pages that need crawl and ranking help (driver: link /what-are-my-astrology-houses/ from /house-numerology-calculator-guide/)
  - drop 4 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages · +0/mo adj. · 50% conf. · 1w
  - Bing indexes 3,692 URLs but the sitemap lists 474: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or k · +0/mo adj. · 50% conf. · 1w
  - link /what-are-my-astrology-houses/ from /house-numerology-calculator-guide/ · +0/mo adj. · 35% conf. · 1w
  - link /what-is-my-master-number-in-numerology/ from /the-power-trio-decoding-numerology-numbers-11-22-and-33/ · +0/mo adj. · 35% conf. · 1w

**Days 31-60: convert what already ranks** · Refreshes, consolidation and pages Google knows but skips.
- Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones (driver: 175 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link)
  - 175 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to · +0/mo adj. · 30% conf. · 2w
  - 2 pages Google last crawled with noindex or an error (2026-05-29 to 2026-06-16) are indexable now: get them recrawled (fresh sitemap lastmod · +0/mo adj. · 30% conf. · 2w

**Days 61-90: compound** · Slower work started now so it lands in months 4 to 6.
  - concentrate: Google indexes 47 of 474 URLs (10%). Merge or noindex the weakest 12 (thin or low-scoring) and point internal links at the best · +0/mo adj. · 30% conf. · 4w

**AI visibility** (not valued in clicks)
- #47 Eng: add to llms.txt on 40 new/updated page(s), e.g. /blog-articles/
- #48 Eng: add FAQPage schema on 31 new/updated page(s), e.g. /the-numerology-of-angel-numbers-what-do-angel-numbers-mean/
- #55 Eng: set name on homepage schema to "Mystical Digits"

**Monetization** (not valued in clicks)
- #21 owner: add an affiliate disclosure above the first link (FTC) on /calculate-your-psychic-number-with-our-calculator/
- #22 owner: add 2-3 recommended products (with rel="sponsored" links) near the answer on /best-numerology-calculator/
- #134 owner: add 2-3 recommended products (with rel="sponsored" links) near the answer on /life-path-numbers/

**Search hygiene** (not valued in clicks)
- #49 Eng: shorten the title on 17 new/updated page(s), e.g. /numerology-spiritual-guidance/
- #50 Eng: use exactly one H on 1 new/updated page(s), e.g. /blog-articles/

## Changelog

- 2026-12-03 recovered https://mysticaldigits.com/love-compatibility-life-path-five-and-six-guide/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (74 chars)
- 2026-12-03 recovered https://mysticaldigits.com/essence-of-number-five-exploration/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/unveiling-the-power-of-numerology-number-10-in-marriage-life/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/star-signs-numerology-impact-guide/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/electional-astrology-for-weddings-2025-guide/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/finding-harmony-compatibility-life-path-3-and-8/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/how-effective-is-numerology-2025/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (73 chars)
- 2026-12-03 recovered https://mysticaldigits.com/numerology-career-guidance/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (71 chars)
- 2026-12-03 recovered https://mysticaldigits.com/demystifying-numerology-delving-into-life-path-number-35/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/how-to-check-numerology-for-baby-names/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/how-to-find-numerology-name-for-new-born-baby/; indexing: IndexNow skipped, GSC not inspected; fixes: restore HTTP 200 (Googlebot got 520)
- 2026-12-03 recovered https://mysticaldigits.com/how-to-use-numerology-to-plan-important-events-like-weddings/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/numerology-compatibility-how-to-determine-compatibility-using-numerology/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (71 chars)
- 2026-12-03 recovered https://mysticaldigits.com/cafe-astrology-numerology-insights-into-your-destiny/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/career-best-suited-for-life-path-5/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (86 chars)
- 2026-12-03 recovered https://mysticaldigits.com/decoding-the-essence-of-birth-number-2-personality/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (83 chars)
- 2026-12-03 recovered https://mysticaldigits.com/numerology-life-change-age/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/the-influence-of-numerology-in-career-and-success/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (85 chars)
- 2026-12-03 recovered https://mysticaldigits.com/discover-your-true-self-with-birthday-numerology-calculations/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/the-personality-traits-of-numerology-number-three-explored/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/biblical-meaning-of-number-10-numerology/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/how-to-use-numerology-to-manifest-your-goals/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/astrology-what-are-my-houses/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/business-partnerships-and-astrology-finding-the-perfect-match/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/attitude-number-insights/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/numerology-for-career-change/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/compatibility-guide-life-path-number-5-marriage/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/astrological-birth-chart/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (97 chars)
- 2026-12-03 recovered https://mysticaldigits.com/numerology-and-feng-shui/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/the-zodiac-signs-and-their-compatibility/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the meta description (168 chars)
- 2026-12-03 recovered https://mysticaldigits.com/astrology-and-life-path-numbers/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/numerology-year-2025/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (78 chars)
- 2026-12-03 recovered https://mysticaldigits.com/unlocking-the-hidden-meanings-behind-number-two/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/astrology-and-aromatherapy/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/the-zodiac-signs-and-their-colors/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/numerology-house-number-1-meaning/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the meta description (179 chars)
- 2026-12-03 recovered https://mysticaldigits.com/decode-the-alphabet-with-numerological-numbers/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/understanding-the-essence-of-house-three/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/meaning-of-name-number-55-in-numerology/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/the-zodiac-signs-and-their-crystals/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/the-influence-of-number-eight-on-your-homes-energy/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/dive-into-the-enigmatic-life-pattern-number/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/discover-compatibility-between-life-path-3-and-11/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (66 chars)
- 2026-12-03 recovered https://mysticaldigits.com/how-to-learn-vedic-numerology-at-home/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/navigating-lifes-journey-with-number-6/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (81 chars)
- 2026-12-03 recovered https://mysticaldigits.com/where-does-numerology-come-from/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (69 chars); shorten the meta description (171 chars)
- 2026-12-03 recovered https://mysticaldigits.com/unlocking-karma-the-secrets-behind-karmic-number-sixteen/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/numerology-for-personal-development/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/personality-number-33-6-in-numerology/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (74 chars)
- 2026-12-03 recovered https://mysticaldigits.com/life-path-number-9-marriage/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/the-power-trio-decoding-numerology-numbers-11-22-and-33/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/the-power-of-20-numerology-explore-no/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/unlocking-the-transformational-energy-of-year-six/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/numerology-for-creativity/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/discover-your-life-path-number-and-its-significance/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/the-vibrant-world-of-number-5-in-numerology/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (72 chars)
- 2026-12-03 recovered https://mysticaldigits.com/discover-the-power-of-numerology-in-personal-development/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/calculate-your-karmic-number-with-our-calculator/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/the-geometry-of-numbers-in-numerology/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/explore-harmony-and-balance-with-the-power-of-five/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/unraveling-the-insights-the-meaning-of-number-twenty-five/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/expression-number-insight/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/embrace-the-energy-of-15-numerology/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/numerology-conflict-resolution/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/revealing-the-birth-number-3-personality/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/how-calculate-numerology-for-name/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/decoding-the-symbolism-behind-number-3-in-numerology/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/dive-into-vibrant-energies-exploring-numerology-5/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/embrace-new-beginnings-with-numerology-1-a-fresh-start/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/master-numbers-exploration/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/using-numerology-to-find-your-lifes-purpose/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/how-to-use-numerology-to-choose-the-perfect-career/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/numerology-and-gemstones/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/unveiling-the-secrets-of-master-number-33-in-life-paths/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/how-to-learn-numerology-at-home/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/how-to-use-astrology-dice/; indexing: IndexNow skipped, GSC not inspected; fixes: fix 1 broken internal link(s), e.g. https://mysticaldigits.com/astrology-dice-guide
- 2026-12-03 recovered https://mysticaldigits.com/planetary-transits-and-astrology/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/the-numerology-of-your-lucky-numbers/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
- 2026-12-03 recovered https://mysticaldigits.com/numerology-for-personal-transformation/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected; fixes: shorten the title (90 chars)
- 2026-12-03 recovered https://mysticaldigits.com/navigating-lifes-journey-personal-year-6-numerology/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC not inspected
_… 125 older lines in data/sections/mysticaldigits.com/_

## Entity audit

_Checked 2026-12-03. Canonical: {'name': 'Mystical Digits', 'url': 'https://mysticaldigits.com/'}. no canonical description in sites.yaml; homepage says "Free numerology calculators, Life Path and angel number guides, and compatibility readings. Transparent methods, private in-browser tools, honest limi"_

| surface | field | theirs | canonical | owner | status |
|---|---|---|---|---|---|
| homepage schema | name | MysticalDigits.com | Mystical Digits | Eng | open |

Brand-name variants: {'MysticalDigits': 1}
All clear: homepage
Unchecked (blocked or down): none

## Weekly results

- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 359.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 359.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 359.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 122.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 122.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 122.0}
- 2026-11-15–2026-11-21 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 56.0}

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
