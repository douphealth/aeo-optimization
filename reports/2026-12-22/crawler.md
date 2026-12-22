# crawler — 2026-12-22

## gearuptofit.com

*AEO crawler check — Tuesday, Dec 22* · 230 regressions on 230 pages · 0 fixed
*Do next*
1. Eng: put the URLs back in the sitemap on 229 pages, e.g. https://gearuptofit.com/watch-match/compare/amazfit-active-2-vs-apple-watch-se-3, https://gearuptofit.com/watch-match/compare/amazfit-bip-5-vs-amazfit-bip-6 — dropped from the sitemap — repro: curl -A "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)" https://gearuptofit.com/watch-match/compare/amazfit-active-2-vs-apple-watch-se-3
2. Eng: restore the full HTML on https://gearuptofit.com/watch-match/compare — 160,000 → 58,000 bytes — repro: curl -A "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)" https://gearuptofit.com/watch-match/compare
*Why*
Details → https://github.com/douphealth/aeo-optimization/blob/main/master/gearuptofit.com.md#crawler-change-history
