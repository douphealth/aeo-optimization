# crawler — 2026-12-09

## micegoneguide.com

*AEO crawler check — Wednesday, Dec 9* · 6 regressions on 3 pages · 0 fixed
*Do next*
1. Eng: remove the robots noindex/nofollow/noarchive on 3 pages, e.g. https://micegoneguide.com/review-methodology/, https://micegoneguide.com/editorial-policy-micegoneguide/ — now serves noindex — repro: curl -A "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)" https://micegoneguide.com/review-methodology/
*Why*
Details → https://github.com/douphealth/aeo-optimization/blob/main/master/micegoneguide.com.md#crawler-change-history

## gearuptogrow.com

*AEO crawler check — Wednesday, Dec 9* · 5 regressions on 5 pages · 0 fixed
*Do next*
1. Eng: put the URLs back in the sitemap on 5 pages, e.g. https://gearuptogrow.com/mental-wellness/chronic-stress, https://gearuptogrow.com/mental-wellness/gratitude-power — dropped from the sitemap — repro: curl -A "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)" https://gearuptogrow.com/mental-wellness/chronic-stress
*Why*
Details → https://github.com/douphealth/aeo-optimization/blob/main/master/gearuptogrow.com.md#crawler-change-history

## mysticaldigits.com

*AEO crawler check — Wednesday, Dec 9* · 25 regressions on 25 pages · 0 fixed
*Do next*
1. Eng: put the URLs back in the sitemap on 25 pages, e.g. https://mysticaldigits.com/about-alexios-papaioannou, https://mysticaldigits.com/ancestor-attributes-calculator — dropped from the sitemap — repro: curl -A "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)" https://mysticaldigits.com/about-alexios-papaioannou
*Why*
Details → https://github.com/douphealth/aeo-optimization/blob/main/master/mysticaldigits.com.md#crawler-change-history
