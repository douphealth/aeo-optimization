**Status: not_tracked** · GA4 recorded no revenue of any kind in any channel, 2026-11-18..2026-12-15

- Period 2026-11-18..2026-12-15 (28 days, aligned with gsc) · GA4 session default channel group, property reporting attribution model
- Organic Search: 19 sessions · revenue missing (not tracked)
- Revenue per organic visit: missing · excludes ad revenue, affiliate commissions
- 0 affiliate clicks, not revenue (GA4 outbound clicks to affiliate hosts; commissions are not measured), 2026-11-20..2026-12-17

**Tracking gaps**
- GA4 records no revenue: revenue per visit is missing, not zero: 0 revenue, purchases and ad revenue in every channel; 0 ad impressions → Link AdSense or Ad Manager in GA4 (Admin > Product links), or send purchase / ad_impression events with value and currency
- Ads are on the site but no ad revenue reaches GA4: 1 pages carry ad code; GA4 ad revenue 0 and 0 ad impressions, 2026-11-18..2026-12-15 → Link the ad account to GA4 (AdSense / Ad Manager product link) or send ad_impression events with value
- Affiliate clicks are not measured: 36 pages carry affiliate links; GA4 recorded 0 outbound clicks and 0 affiliate events, 2026-11-18..2026-12-15 → Turn on Enhanced measurement > Outbound clicks in GA4, or send an affiliate_click event from the links
- This property reports USD; other sites report EUR: 1 sites differ: frenchyfab.com → Totals are kept per currency; set one reporting currency across the GA4 properties to compare sites
- Affiliate commissions are not in GA4 and no earnings source is connected: 36 pages carry affiliate links → Export network earnings (e.g. Associates reports) for the same period; until then revenue per visit excludes commissions
