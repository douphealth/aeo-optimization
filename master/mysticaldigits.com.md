# Mystical Digits — AEO master doc

_Generated 2026-12-03 from data/ by the AEO engine. Do not edit by hand: change sites.yaml, data/panel/mysticaldigits.com.yaml, or close actions with `python -m aeo done <id>`._

## Status at a glance

- AEO page score: 87/100 over 465 articles
- AI answers (7 days): 0 · named 0 · cited 0
- Alerts (7 days): 0 lost · 0 takeovers · 0 wins · 0 new sources
- Crawlers: 474 sitemap URLs · AI tokens blocked in robots.txt: none · llms.txt 200
- Open actions: 17
- Google index: 47/474 sitemap URLs indexed (10%) · 250 crawled-not-indexed · 125 discovered · 50 unknown (inspected 2026-11-27)
- Search Console 2026-10-31..2026-11-27: 1 clicks · 495 impressions · position 53.9 · 0 findings (period-over-period (api))
- 90-day plan: +0 organic clicks/month est. (non-overlapping, after confidence haircuts)

## Action tracker

| # | Action | Source | Owner | Status | Added | Done |
|---|---|---|---|---|---|---|
| 158 | Stop bulk date changes: 255 of 450 posts (57%) on mysticaldigits.com changed their sitemap date on 2026-11-30, 10 of them engine saves. Change a page's date onl | quality | Owner | open | 2026-12-01 |  |
| 47 | add to llms.txt on 40 new/updated page(s), e.g. /blog-articles/ | publish-to-index | Eng | open | 2026-11-28 |  |
| 193 | replace the intro on https://mysticaldigits.com/blog-articles/ with the drafted answer to "Mystical Digits / Numerology, Life Path & Angel Numbers" | docs pass | unassigned | open | 2026-12-01 |  |
| 49 | shorten the title on 17 new/updated page(s), e.g. /numerology-spiritual-guidance/ | publish-to-index | Eng | open | 2026-11-28 |  |
| 194 | replace the intro on https://mysticaldigits.com/best-numerology-calculator/ with the drafted answer to "site:mysticaldigits.com" | docs pass | unassigned | open | 2026-12-01 |  |
| 195 | replace the intro on https://mysticaldigits.com/numerology-meanings-how-to-interpret-the-meaning-of-numbers-in-your-life/ with the drafted answer to "Numerology | docs pass | unassigned | open | 2026-12-01 |  |
| 55 | set name on homepage schema to "Mystical Digits" | entity audit | Eng | open | 2026-11-28 |  |
| 50 | use exactly one H on 1 new/updated page(s), e.g. /blog-articles/ | publish-to-index | Eng | open | 2026-11-28 |  |
| 21 | add an affiliate disclosure above the first link (FTC) on /calculate-your-psychic-number-with-our-calculator/ | monetization | owner | open | 2026-11-28 |  |
| 22 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /best-numerology-calculator/ | monetization | owner | open | 2026-11-28 |  |
| 134 | add 2-3 recommended products (with rel="sponsored" links) near the answer on /life-path-numbers/ | monetization | owner | open | 2026-11-30 |  |
| 87 | drop 4 utility URLs (search, archive, legal, contact) from the sitemap; Google will not index them and they dilute crawl of content pages | index:utility_in_sitemap | Eng | open | 2026-11-30 |  |
| 88 | concentrate: Google indexes 47 of 474 URLs (10%). Merge or noindex the weakest 14 (thin or low-scoring) and point internal links at the best 20 not-indexed page | index:concentrate | owner | open | 2026-11-30 |  |
| 89 | 175 URLs are unknown to Google or not crawled yet: add links to them from indexed pages (see the internal-link plan) and keep the sitemap to indexable URLs only | index:discovery | agent | open | 2026-11-30 |  |
| 109 | add internal links to 14 pages that need them (plan: data/links/mysticaldigits.com.json) · the fixer adds them where the anchor already appears | links | agent | open | 2026-11-30 |  |
| 115 | 2 pages Google last crawled with noindex or an error (2026-05-29 to 2026-06-16) are indexable now: get them recrawled (fresh sitemap lastmod, links from indexed | index:stale_verdicts | agent | open | 2026-11-30 |  |
| 122 | Bing indexes 3,687 URLs but the sitemap lists 474: list the extra URL patterns (Bing Webmaster > Site Explorer) and decide 410, noindex or keep for each pattern | bing:bing_bloat | owner | open | 2026-11-30 |  |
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

- 2026-12-01 published https://mysticaldigits.com/blog-articles/; indexing: IndexNow skipped, GSC URL is unknown to Google; fixes: use exactly one H1 (found 0); add Article/BlogPosting schema; set an og:image; add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/life-transition-numbers/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/mastering-the-basics-of-natal-astrology-a-comprehensive-guide/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Discovered - currently not indexed; fixes: add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/how-to-read-astrology-houses/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (10 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/birthday-number-numerology/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/numerology-love-meter-calculator/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: use exactly one H1 (found 2); add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/the-zodiac-signs-and-their-coincidences/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/astrology-and-master-numbers-meaning/; indexing: IndexNow skipped, GSC Discovered - currently not indexed; fixes: add FAQPage schema (10 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/numerology-name-correction-for-success/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/the-numerology-of-colors-how-can-colors-enhance-our-lives/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/the-zodiac-signs-and-their-elements/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (7 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/decode-the-magic-of-numerology-with-27-date-of-birth/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (9 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/bible-meaning-of-888-angel-number/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Discovered - currently not indexed; fixes: add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/karmic-debt-number-13-in-past-lives/; indexing: IndexNow skipped, GSC Discovered - currently not indexed; fixes: add FAQPage schema (10 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/dive-into-the-enigmatic-world-of-number-2-in-numerology/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/delving-deeper-understanding-the-meaning-of-number-nine/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/free-personal-numerology-reading-calculator/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Discovered - currently not indexed; fixes: add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/2-22-numerology/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (3 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/unveiling-the-wisdom-of-numerology-year-7/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC URL is unknown to Google; fixes: add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/numerology-love-compatibility/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/personality-number-impact/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (7 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/what-are-my-astrology-houses/; indexing: IndexNow skipped, GSC Discovered - currently not indexed; fixes: add FAQPage schema (10 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/uncover-the-energies-within-your-home-with-number-six/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/how-to-learn-numerology-free/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Discovered - currently not indexed; fixes: add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/karmic-lessons-profiles/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/scorpio-and-aquarius-compatibility/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (6 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/exploring-your-path-the-essence-of-number-five/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (7 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/exploring-your-life-path-through-natal-astrology/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Discovered - currently not indexed; fixes: add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/the-essence-and-significance-of-numerology-number-four-revealed/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: shorten the title (67 chars); add FAQPage schema (3 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/numerology-meanings-how-to-interpret-the-meaning-of-numbers-in-your-life/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/numerology-business-name-calculator-boost-your-success/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Crawled - currently not indexed; fixes: add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/how-to-interpret-astrology-signs/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (7 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/revealing-the-significance-of-23-in-numerology/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/love-compatibility-life-path-one-and-seven/; indexing: IndexNow skipped: no INDEXNOW_KEY, GSC Discovered - currently not indexed; fixes: shorten the title (75 chars); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/astrology-and-life-purpose/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: shorten the title (66 chars); add FAQPage schema (8 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/numerology-number-meanings-1-9/; indexing: IndexNow skipped, GSC Discovered - currently not indexed; fixes: shorten the title (75 chars); add FAQPage schema (4 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/the-mystical-world-of-numerology-dive-into-96/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/discover-your-unique-personality-with-personality-number-22/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/understanding-birth-number-5-personality/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-12-01 published https://mysticaldigits.com/explore-the-characteristics-of-birth-number-8-personality/; indexing: IndexNow skipped, GSC Crawled - currently not indexed; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-11-30 published https://mysticaldigits.com/blog-articles/; indexing: IndexNow skipped, GSC not inspected; fixes: use exactly one H1 (found 0); add Article/BlogPosting schema; set an og:image; add to llms.txt
- 2026-11-30 published https://mysticaldigits.com/why-do-i-keep-seeing-1111/; indexing: IndexNow report-only, GSC not inspected; fixes: shorten the title (79 chars); shorten the meta description (201 chars); add to llms.txt
- 2026-11-30 published https://mysticaldigits.com/numerological-analysis-of-historical-events/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (8 Q&A visible); add to llms.txt
- 2026-11-30 published https://mysticaldigits.com/astrology-and-spiritual-growth/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (90 chars); add FAQPage schema (8 Q&A visible); add to llms.txt
- 2026-11-30 published https://mysticaldigits.com/the-intriguing-secrets-behind-1212-numerology/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/blog-articles/; indexing: IndexNow skipped, GSC not inspected; fixes: use exactly one H1 (found 0); add Article/BlogPosting schema; set an og:image; add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/numerology-spiritual-guidance/; indexing: IndexNow report-only, GSC not inspected; fixes: shorten the title (68 chars); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/the-role-of-birthdays-in-relationships/; indexing: IndexNow report-only, GSC not inspected; fixes: shorten the title (79 chars); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/the-numerology-of-twin-flames-what-your-numbers-reveal-about-your-soulmate/; indexing: IndexNow report-only, GSC not inspected; fixes: shorten the title (93 chars); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/free-numerology-love-compatibility-score/; indexing: IndexNow report-only, GSC not inspected; fixes: shorten the title (69 chars); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/discover-your-spiritual-number/; indexing: IndexNow report-only, GSC not inspected; fixes: shorten the title (66 chars); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/the-numerology-of-angel-numbers-what-do-angel-numbers-mean/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (8 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/how-to-use-numerology-to-make-better-decisions/; indexing: IndexNow report-only, GSC not inspected; fixes: add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/astrology-and-self-discovery/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (8 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/decoding-the-hidden-meanings-of-number-fourteen/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (8 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/star-signs-impact-numerology-true-impact/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (81 chars); add FAQPage schema (2 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/how-numerology-can-help-you-manifest-your-dreams/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (8 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/numerology-parent-child-relationships-compatibility-guide/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (95 chars); add FAQPage schema (3 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/the-numerology-of-coincidences-what-do-they-mean/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (8 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/esoteric-numerology-spiritual-pathways/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (97 chars); add FAQPage schema (3 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/numerology-name-change-after-divorce/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (8 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/calculating-your-birthday-number/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/demystifying-numerology-3-secrets-revealed/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (96 chars); add FAQPage schema (3 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/karmic-debt-number-calculator-13-14-16-19/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (92 chars); add FAQPage schema (12 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/the-role-of-prime-numbers-in-numerology/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (7 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/11-22-angel-number-unlocking-hidden-meanings/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/in-numerology-what-does-11-mean/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (8 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/find-your-perfect-match-with-compatibility-numbers-guide/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (7 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/the-zodiac-signs-in-feng-shui/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/numerology-personal-sovereignty/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (8 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/numerology-spiritual-practices/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (67 chars); add FAQPage schema (7 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/numerology-soul-purpose/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (7 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/numerology-spiritual-healing/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (6 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/numerology-shadow-work/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (66 chars); add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/numerology-spiritual-symbols/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/numerology-boundary-setting/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (6 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/natal-astrology-unlocking-your-inner-potential-and-purpose/; indexing: IndexNow report-only, GSC not inspected; fixes: add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/number-7-meaning-in-bible-numerology/; indexing: IndexNow report-only, GSC not inspected; fixes: add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/numerology-spiritual-gifts/; indexing: IndexNow skipped, GSC not inspected; fixes: shorten the title (73 chars); add FAQPage schema (7 Q&A visible); add to llms.txt
- 2026-11-28 published https://mysticaldigits.com/numerology-spiritual-awakening/; indexing: IndexNow skipped, GSC not inspected; fixes: add FAQPage schema (5 Q&A visible); add to llms.txt
_… 5 older lines in data/sections/mysticaldigits.com/_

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
