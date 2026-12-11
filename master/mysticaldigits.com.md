# Mystical Digits — AEO master doc

_Generated 2026-12-11 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/mysticaldigits.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 87/100 over 130 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 134 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 16
- Google index: 48/474 sitemap URLs indexed (10%) · 261 crawled-not-indexed · 118 discovered · 45 unknown (inspected 2026-12-04)
- Search Console 2026-11-07..2026-12-04: 1 clicks · 501 impressions · position 54.0 · 0 findings (period-over-period (api))
- 90-day plan: +0 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 158 | Stop bulk date changes: 54 of 116 posts (47%) on mysticaldigits.com changed their sitemap date on 2026-12-10 without an engine save. Change a page's date only w | quality | grouped | open | 2026-12-01 |  |
| 286 | unpublished or noindexed: confirm the 3 page(s) that left the sitemap are meant to be gone, e.g. https://mysticaldigits.com/astrology-and-life-purpose (noindex) | crawler monitor | owner | open | 2026-12-08 |  |
| 322 | restore the full HTML on 1 page(s), e.g. https://mysticaldigits.com/astrological-birth-chart/ | crawler monitor | owner | open | 2026-12-11 |  |
| 49 | shorten the title on 116 new/updated page(s), e.g. /why-do-i-keep-seeing-1111/ | publish-to-index | owner | open | 2026-11-28 |  |
| 224 | shorten the meta description on 7 new/updated page(s), e.g. /why-do-i-keep-seeing-1111/ | publish-to-index | agent | open | 2026-12-03 |  |
| 315 | canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml) | entity audit | grouped | open | 2026-12-10 |  |
| 50 | use exactly one H1 on 3 new/updated page(s), e.g. /the-numerology-of-tarot-cards-how-can-tarot-cards-reveal-our-future/ | publish-to-index | owner | open | 2026-11-28 |  |
| 226 | fix broken internal link on 3 new/updated page(s), e.g. /how-to-use-astrology-dice/ | publish-to-index | agent | open | 2026-12-03 |  |
| 22 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /best-numerology-calculator/ | monetization | grouped | open | 2026-11-28 |  |
| 134 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /life-path-numbers/ | monetization | grouped | open | 2026-11-30 |  |
| 278 | check eligibility for Amazon Content Partners (contentpartners.amazon.com): Amazon's Amazonbot page says sites that allow Amazonbot in robots.txt may be eligibl | monetization | grouped | open | 2026-12-07 |  |
| 87 | drop 4 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | watch | open | 2026-11-30 |  |
| 88 | concentrate: Google indexes 47 of 474 URLs (10%). Merge or noindex the weakest 14 (thin or low-scoring) and point internal links at the best 20 not-indexed page | index:concentrate | watch | open | 2026-11-30 |  |
| 89 | 175 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to indexable URLs only | index:discovery | agent | open | 2026-11-30 |  |
| 109 | add internal links to 14 pages that need them (plan: data/links/mysticaldigits.com.json) · the fixer adds them where the anchor already appears | links | agent | open | 2026-11-30 |  |
| 115 | 2 pages Google last crawled with noindex or an error (2026-05-29 to 2026-06-16) are indexable now: get them recrawled (fresh sitemap lastmod, links from indexed | index:stale_verdicts | agent | open | 2026-11-30 |  |
| 122 | Bing indexes 3,687 URLs but the sitemap lists 474: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each pattern | bing:bing_bloat | watch | open | 2026-11-30 |  |
| 259 | 111 of 560 published posts (20%) are live outside the sitemap; 19 of 20 sampled answer noindex (est. 105 noindexed, medium confidence); 30 sampled indexable pag | index:noindex_live | watch | open | 2026-12-07 |  |
| 268 | 301-merge 9 live posts outside the sitemap into the sitemap page with the same slug topic, after checking each pair | triage:noindex | watch | open | 2026-12-07 |  |
| 269 | decide on 102 live posts outside the sitemap with no search history, links or twin (scaled or legacy): 410 them, or keep them noindexed | triage:noindex | watch | open | 2026-12-07 |  |
| 304 | Monetization: 3 page ideas to decide (an affiliate pick, ads or an opt-in) on mysticaldigits.com | group:monetization | owner | open | 2026-12-10 |  |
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

Non-overlapping estimate: **+0 organic clicks a month** across 20 pages after confidence haircuts. Arithmetic against a CTR curve, not a forecast.

**Days 1-30: stop the leaks** · Fixes that need no new content and pay back fastest.
- Add contextual links from strong pages to pages that need crawl and ranking help (driver: link /how-to-calculate-your-gift-number-in-numerology/ from /numerology-spiritual-gifts/)
  - drop 3 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages · +0/mo adj. · 50% conf. · 1w
  - Bing indexes 3,693 URLs but the sitemap lists 474: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or k · +0/mo adj. · 50% conf. · 1w
  - link /how-to-calculate-your-gift-number-in-numerology/ from /numerology-spiritual-gifts/ · +0/mo adj. · 35% conf. · 1w
  - link /how-to-learn-numerology-free/ from /best-books-to-learn-chaldean-numerology/ · +0/mo adj. · 35% conf. · 1w

**Days 31-60: convert what already ranks** · Refreshes, consolidation and pages Google knows but skips.
- Fix technical rejections, keep sitemaps to indexable content, and link not-indexed pages from indexed ones (driver: 163 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link)
  - 163 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to · +0/mo adj. · 30% conf. · 2w
  - 2 pages Google last crawled with noindex or an error (2026-05-29 to 2026-06-16) are indexable now: get them recrawled (fresh sitemap lastmod · +0/mo adj. · 30% conf. · 2w
  - 111 of 560 published posts (20%) are live outside the sitemap; 19 of 20 sampled answer noindex (est. 105 noindexed, medium confidence); 30 s · +0/mo adj. · 30% conf. · 2w

**Days 61-90: compound** · Slower work started now so it lands in months 4 to 6.
  - concentrate: Google indexes 48 of 474 URLs (10%). Merge or noindex the weakest 13 (thin or low-scoring) and point internal links at the best · +0/mo adj. · 30% conf. · 4w

**AI visibility** (not valued in clicks)
- #158 owner: Stop bulk date changes: 255 of 450 posts (57%) on mysticaldigits.com changed their sitemap date on 2026-11-30, 10 of them engine saves. Chan · P3 · est. +0 clicks/28d, None conf.
- #47 owner: add to llms.txt on 40 new/updated page(s), e.g. /blog-articles/ · P3 · unvalued
- #55 owner: set name on homepage schema to "Mystical Digits" · P3 · unvalued

**Monetization** (not valued in clicks)
- #21 owner: add an affiliate disclosure above the first link (FTC) on /calculate-your-psychic-number-with-our-calculator/ · P3 · unvalued
- #22 owner: add 2-3 recommended products (with rel="sponsored" links) near the answer on /best-numerology-calculator/ · P3 · unvalued
- #134 owner: add 2-3 recommended products (with rel="sponsored" links) near the answer on /life-path-numbers/ · P3 · unvalued

**Search hygiene** (not valued in clicks)
- #225 owner: restore HTTP 200 on 1 new/updated page(s), e.g. /how-to-find-numerology-name-for-new-born-baby/ · P3 · est. +0 clicks/28d, None conf.
- #49 owner: shorten the title on 17 new/updated page(s), e.g. /numerology-spiritual-guidance/ · P3 · est. 17 pages, None conf.
- #224 owner: shorten the meta description on 3 new/updated page(s), e.g. /the-zodiac-signs-and-their-compatibility/ · P4 · est. 3 pages, None conf.

## Crawler change history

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
  - REGRESSION https://mysticaldigits.com/ancestor-attributes-calculator ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/astrology-and-chakras-alignment ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/astrology-and-self-discovery ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/astrology-who-will-i-marry ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/cracking-the-code-unveiling-insights-into-numerology-number-28 ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/demystifying-the-science-of-numerology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/dive-into-the-enigma-of-21-numerology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/how-to-choose-a-business-name-using-numerology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/how-to-use-numerology-to-improve-your-relationships ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/master-numbers-exploration ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/meaning-of-name-number-55-in-numerology ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/navigating-lifes-journey-with-number-6 ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-and-personal-empowerment ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-artificial-creativity ·  · dropped from the sitemap
  - REGRESSION https://mysticaldigits.com/numerology-life-balance ·  · dropped from the sitemap
_… 35 older lines in data/sections/mysticaldigits.com/_

## Changelog

- 2026-12-10 published https://mysticaldigits.com/the-truth-about-zodiac-signs/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/the-zodiac-signs-and-their-spiritual-journey/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/numerology-in-business-choosing-successful-names/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (73 chars)
- 2026-12-10 published https://mysticaldigits.com/numerology-911-what-does-it-mean-and-how-to-interpret-it/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (72 chars)
- 2026-12-10 published https://mysticaldigits.com/astrology-and-master-numbers-meaning/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/birth-number-4-and-destiny-number-4-a-perfect-match/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (80 chars)
- 2026-12-10 published https://mysticaldigits.com/overcoming-relationship-challenges-with-numerology/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/numerology-soul-purpose/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/astrology-numerology-and-life-path-numbers/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/life-path-number-4-compatibility/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/the-numerology-of-historical-events-what-do-the-numbers-reveal/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/the-power-trio-decoding-numerology-numbers-11-22-and-33/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/how-numerology-can-help-you-manifest-your-dreams/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/numerology-spiritual-community/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/how-to-read-astrology-houses/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/free-personal-numerology-reading-calculator/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/numerology-stress-management/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/the-zodiac-signs-and-their-dreams/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/how-to-learn-numerology-at-home/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/karmic-lessons-profiles/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/numerology-revealed-the-secrets-of-number-7/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (73 chars)
- 2026-12-10 published https://mysticaldigits.com/compatibility-revealed-life-path-number-10/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/exploring-the-meaning-of-angel-numbers-in-numerology/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/zero-in-numerology-the-gateway-to-infinite-possibilities/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/numerology-spiritual-healing/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/the-geometry-of-numbers-in-numerology/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/explore-harmony-and-balance-with-the-power-of-five/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/dive-into-vibrant-energies-exploring-numerology-5/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/embrace-new-beginnings-with-numerology-1-a-fresh-start/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/how-to-use-astrology-dice/; indexing: GSC inspection queued for 2026-12-11; fixes: fix 1 broken internal link(s), e.g. https://mysticaldigits.com/astrology-dice-guide
- 2026-12-10 published https://mysticaldigits.com/exploring-compatibility-with-life-path-number-33/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/numerology-spiritual-symbols/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/the-zodiac-signs-and-their-coincidences/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/karmic-debt-number-13-in-past-lives/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/twosday-meaning-numerology/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (71 chars)
- 2026-12-10 published https://mysticaldigits.com/personal-transformation-guide/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 published https://mysticaldigits.com/understanding-the-influence-of-number-4-in-numerology/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (70 chars)
- 2026-12-10 published https://mysticaldigits.com/how-is-number-3-in-numerology/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (70 chars)
- 2026-12-10 published https://mysticaldigits.com/get-your-free-personalized-report-on-numerological-insights/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (73 chars)
- 2026-12-10 published https://mysticaldigits.com/the-numerology-of-crystals-how-can-crystals-help-us-manifest-our-goals/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-10 GSC inspection of https://mysticaldigits.com/the-significance-of-life-path-numbers-and-how-to-calculate-yours/: Discovered - currently not indexed
- 2026-12-10 GSC inspection of https://mysticaldigits.com/the-power-and-symbolism-of-number-seven-in-numerology/: Discovered - currently not indexed
- 2026-12-10 rechecked https://mysticaldigits.com/demystifying-numerology-3-secrets-revealed/; re-check of an open row; fixes: shorten the title (96 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/discover-the-meaning-of-your-birth-number/; re-check of an open row; fixes: shorten the title (72 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/discover-your-spiritual-number/; re-check of an open row; fixes: shorten the title (66 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/esoteric-numerology-spiritual-pathways/; re-check of an open row; fixes: shorten the title (97 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/free-numerology-love-compatibility-score/; re-check of an open row; fixes: shorten the title (69 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/karmic-debt-number-calculator-13-14-16-19/; re-check of an open row; fixes: shorten the title (92 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/numerology-parent-child-relationships-compatibility-guide/; re-check of an open row; fixes: shorten the title (95 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/numerology-self-expression/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (78 chars); serve GPTBot the full page (10828 chars); add to the sitemap
- 2026-12-10 rechecked https://mysticaldigits.com/numerology-shadow-work/; re-check of an open row; fixes: shorten the title (66 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/numerology-spiritual-guidance/; re-check of an open row; fixes: shorten the title (68 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/numerology-spiritual-practices/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (67 chars); serve GPTBot the full page (13050 chars); add to the sitemap
- 2026-12-10 rechecked https://mysticaldigits.com/star-signs-impact-numerology-true-impact/; re-check of an open row; fixes: shorten the title (81 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/the-meaning-and-significance-of-master-numbers-in-numerology/; re-check of an open row; fixes: shorten the title (79 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/the-numerology-of-twin-flames-what-your-numbers-reveal-about-your-soulmate/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (93 chars); serve GPTBot the full page (9215 chars); add to the sitemap
- 2026-12-10 rechecked https://mysticaldigits.com/the-numerology-of-your-name-what-does-it-say-about-your-personality/; re-check of an open row; fixes: shorten the title (72 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/the-role-of-birthdays-in-relationships/; re-check of an open row; fixes: shorten the title (79 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/astrology-and-spiritual-growth/; re-check of an open row; fixes: shorten the title (90 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/why-do-i-keep-seeing-1111/; re-check of an open row; fixes: shorten the title (79 chars); shorten the meta description (201 chars)
- 2026-12-10 rechecked https://mysticaldigits.com/astrology-and-life-purpose/; re-check of an open row; fixes: remove noindex; make the canonical self-referencing; shorten the title (66 chars); serve GPTBot the full page (24852 chars); add to the sitemap
- 2026-12-10 rechecked https://mysticaldigits.com/love-compatibility-life-path-one-and-seven/; re-check of an open row; fixes: shorten the title (75 chars)
- 2026-12-09 published https://mysticaldigits.com/blog-articles/; indexing: GSC inspection queued for 2026-12-11; fixes: use exactly one H1 (found 0); add Article/BlogPosting schema; set an og:image
- 2026-12-09 published https://mysticaldigits.com/the-power-and-symbolism-of-number-seven-in-numerology/; indexing: GSC inspection queued for 2026-12-10
- 2026-12-09 published https://mysticaldigits.com/why-astrology-is-nonsense/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/astrology-and-life-path-numbers/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/the-myths-and-legends-of-the-zodiac-signs/; indexing: GSC inspection queued for 2026-12-11; fixes: fix 1 broken internal link(s), e.g. https://mysticaldigits.com/astronomy-basics/
- 2026-12-09 published https://mysticaldigits.com/embrace-the-journey-life-path-number-fourteen/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/numerology-in-relationship-counseling/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/how-to-learn-vedic-numerology-at-home/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/find-your-perfect-match-with-compatibility-numbers-guide/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/numerology-life-change-age/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/the-zodiac-signs-and-their-planetary-rulers/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/numerological-analysis-of-historical-events/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/life-path-3-8-compatibility-guide/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (69 chars)
- 2026-12-09 published https://mysticaldigits.com/demystifying-numerology-delving-into-life-path-number-35/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/life-transition-numbers/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/your-daily-horoscope-what-the-stars-have-in-store-for-you/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/numerology-for-kids/; indexing: GSC inspection queued for 2026-12-11
- 2026-12-09 published https://mysticaldigits.com/unlocking-hidden-meanings-the-power-of-numerology-2/; indexing: GSC inspection queued for 2026-12-11; fixes: shorten the title (68 chars)
_… 451 older lines in data/sections/mysticaldigits.com/_

## Entity audit

_Checked 2026-12-10. No entity block in sites.yaml: nothing compared._

Surfaces: https://mysticaldigits.com/
Organization sameAs: none

## Weekly results

- 2026-11-29–2026-12-05 · engines:  · alerts {} · search {'clicks': 1.0, 'weekday': 1.0, 'nonbrand': None, 'impressions': 501.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 359.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 359.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': 0.0, 'impressions': 359.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 122.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 122.0}
- 2026-11-22–2026-11-28 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 122.0}
- 2026-11-15–2026-11-21 · engines:  · alerts {} · search {'clicks': 0.0, 'weekday': 0.0, 'nonbrand': None, 'impressions': 56.0}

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
