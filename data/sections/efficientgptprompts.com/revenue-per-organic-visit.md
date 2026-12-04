**Status: missing** · GA4 recorded no sessions in 2026-11-04..2026-12-01

**Tracking gaps**
- GA4 recorded no sessions, so organic sessions and revenue per visit are missing: property 546666742: 0 channel rows, 0 sessions, 2026-11-04..2026-12-01 → Check that the site's pages carry the GA4 tag of property 546666742 (GA4 Admin > Data streams) and that ga4_properties in sites.yaml names that property, then run `python -m aeo pull`
- This property reports USD; other sites report EUR: 1 sites differ: frenchyfab.com → Totals are kept per currency; set one reporting currency across the GA4 properties to compare sites
- Affiliate commissions are not in GA4 and no earnings source is connected: 45 pages carry affiliate links → Export network earnings (e.g. Associates reports) for the same period; until then revenue per visit excludes commissions
