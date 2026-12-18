# Engine data contracts (December 2026 upgrade)

The modules and the dashboard agree on these shapes. Change a contract here first, then both sides.
Dates are `YYYY-MM-DD`; times are ISO 8601 UTC. Every reader treats a missing file as "no data", never as zero.

## C1. Google update awareness (`aeo/modules/updates.py`)
Source: `https://status.search.google.com/incidents.json` (Ranking product id `rGHU1u87FJnkP6W2GwMi`), plus the
Search Central changelog RSS `https://developers.google.com/search/updates/search_docs_updates.rss`, the Search
Central blog RSS `https://developers.google.com/search/blog/feed.xml` and the crawling changelog RSS
`https://developers.google.com/crawling/docs/changelog/crawling_docs_updates.rss`. Read-only, once a day.

`data/google/updates.json`
```json
{"fetched": "2026-12-01T05:00:00Z",
 "updates": [{"id": "AXrq…", "name": "December 2026 core update", "kind": "core|spam|discover|other",
              "state": "preannounced|rolling_out|complete", "start": "2026-12-xx|null", "end": "…|null",
              "announced": "2026-11-24", "url": "https://status.search.google.com/incidents/…"}],
 "docs": [{"date": "2026-11-24", "title": "…", "url": "…", "source": "docs|blog|crawling"}]}
```
A pre-announced incident has `begin` set but only "Preannounced" update text: its state is `preannounced`, its
`start` is null until an update says it released ("Released …", "has begun rolling out", "is rolling out now",
"the rollout has started"; never a postponement). Its `begin` is the announcement, never the start: without a release
text, `start` is `begin` only once Google has moved `begin` past the announcement, else null (also when complete).
`docs` keeps the newest 60 items; each carries `first_seen` (the standup lists items first seen today).

Python API (all read `data/google/updates.json`; a missing file means quiet):
- `phase_on(day) -> {"state": "quiet|preannounced|rolling_out|settling", "update", "eval_from", "url"}`: Google's
  calendar, for people. `settling` is the week after a **core or spam** rollout; `eval_from` is `end + 7`, the day
  that completes a week of post-rollout data.
- `evaluation_hold(day, domain=None, skip=None) -> (bool, reason)`: the engine's gate. True while a **core or spam**
  update rolls out (from `start`, or with no `end` yet), and after it ends until the newest Search Console data day
  reaches `end + 7`. That day is the domain's `meta.json` `gsc.end` (the window gsc analyses), else the newest date in
  its `gsc_daily.csv`; with no domain or no data it is `day - 3` (Search Console's lag), so the hold lasts until
  `end + 10`. `skip` leaves one update id out (that update's own impact measurement).
- `data_through(domain, day) -> (date, bool)`: that newest data day, and whether it was read (False: `day - 3`).
- `overlaps(start, end) -> [update]`: core and spam windows (rolling out or complete) intersecting the range.

Per-site impact of a completed update, measured from `end + 7` once Search Console has 7 days after `end`, and
never while another update holds evaluation for the site:
`data/google/impact/<update-id>/<domain>.json`
```json
{"site": "…", "update": "November 2026 core update", "pre": {"start","end","clicks","impressions"},
 "post": {"start","end","clicks","impressions"}, "change_pct": -12.5,
 "pages": [{"url","pre_clicks","post_clicks","change"}], "includes": ["…"], "note": "…"}
```
and `reports/<day>/google-update/<update-id>/<domain>.md` (the owner action links there).
Overlapping core and spam updates are counted once: rollouts that overlap are measured by the one that ends last;
the post window stops the day before the next update starts; the pre window starts after an earlier update when 7+
clean days remain, else it ends before that update and the change `includes` it (named in `includes` and the note).
An update left with no clean 7-day window gets `{"site", "update", "confounded": "<other update>", "pre": {},
"post": {}, "change_pct": null, "pages": [], "note"}`: no report, no action; the other update's record counts it.

## C2. Search data additions (`aeo/searchdata.py`)
In `data/search/<domain>/`:
- `gsc_page_daily.csv`: `date,page,clicks,impressions,position`, rolling 120 days (Search Console, type web).
  `meta.json` `page_daily.settled_through` is the newest day fetched at least 5 days after it (LAG 3 + 3 settling
  days - 1); every later day is asked for again on the next pull, as is a stored day with no rows while
  `gsc_daily.csv` shows impressions for it.
- `gsc_brand_daily.csv`: `date,branded_clicks,branded_impressions,nonbranded_clicks,nonbranded_impressions`, only
  where the property supports `brandedClassification` (data from 2026-02-21); absent otherwise.
- `ga4_affiliate.csv`: `page,link_domain,clicks,sessions` for the last 28 days (GA4 enhanced-measurement outbound
  `click` events on affiliate hosts); absent when GA4 is not connected. GA4 records no outbound click for a
  same-host `/go/`-style link (it does not leave the site), so a page whose affiliate links are all such links has
  0 clicks here whatever readers do: it is not measurable from this file.
- `ga4_sources.csv` / `ai_referrals.csv` also count GA4's default channel group **AI Assistant**.

## C3. Content refresh evidence and approval (`aeo/modules/refresh.py`, dashboard, control API)
A draft spec may carry
```json
"evidence_needed": [{"id": "e1", "ask": "Which window does your philodendron sit in, and how many hours of light?",
                     "kind": "experience|measurement|photo|source", "anchor": "<heading text the answer goes under>"}]
```
and every refresh record carries `"requires": {"fact_check": true, "evidence": ["e1", …]}`.

Approving sends the decision note as a JSON string (max 4000 characters):
```json
{"fact_checked": true, "evidence": {"e1": "owner's own words"}, "waived": "reason, when evidence is skipped"}
```
The engine applies an approval only when `fact_checked` is true and every required evidence id has text or a
`waived` reason is given; otherwise the refresh stays `awaiting` with `blocked: "<reason>"`. Owner evidence is
inserted verbatim (HTML-escaped) under its anchor heading. `python -m aeo decide refresh <id> approve --note '<json>'`
accepts the same note.

Narrowed 2026-12-08 (owner decision): edits that add no new facts (Tier A, C15) publish without this approval.
Everything else needs the owner's fact check, which a batch approval provides: one owner comment `/approve-all` (or
`/approve 1,3`) on the morning's "AEO drafts <date>" issue records, per listed draft,
```json
{"fact_checked": true, "waived": "owner batch approval #41: no first-hand evidence given", "batch": 41, "content_hash": "<12 hex>"}
```
and the approved record carries `approved.batch` and `approved.fact_check_evidence: "owner batch approval #41"`. An
approval whose `content_hash` differs from the draft's current `refresh.content_hash` (its ops, SEO fields, evidence
asks and page) is refused: a number approves only the content it was listed with.

## C4. Quality signals (`aeo/score.py`, `aeo/page.py`, crawler)
Audit rows keep `issues` as dicts (`code, category, points, message, fix, owner, auto`) whose codes are all keys of
`score.ISSUES`, plus `affiliate_hosts` (distinct affiliate link hosts). The FAQ-markup and llms.txt
codes are no longer scored (Google: FAQ rich results ended 2026-05-07; Search ignores llms.txt).

`data/quality/<domain>.json`
```json
{"day": "…",
 "site_signals": {"about": true, "editorial_policy": false, "author_pages": true, "contact": true},
 "edit_velocity": {"days": [{"date": "…", "modified": 12, "share": 0.03, "engine": 2}], "posts": 465,
                   "max_share": 0.5, "alert": true},
 "exposed": [{"url", "title", "intent": "best|vs|review|alternatives|list",
              "missing": ["first_hand", "author", "methodology", "own_photos", "disclosure", "citations"],
              "affiliate_links": 9, "clicks_28d": 14}],
 "content": {"day": "…", "year": 2026, "audited": 95, "wordpress_day": "…|null", "wordpress_posts": 120,
             "stale_year_pages": 3, "claim_pages": 1,
             "pages": [{"url", "title", "source": "audit|wordpress|audit+wordpress",
                        "stale_years": [{"where": "title|h1|h2|intro", "year": 2025, "text": "…", "source": "audit|wordpress"}],
                        "claims": [{"kind": "money|result", "text": "…", "source": "audit|wordpress"}]}]}}
```
`content` (aeo/quality.py `content_findings`): deterministic checks, no AI. `stale_years`: a past year (current year
minus 1 or older) presented as current in the title, H1, an H2 or the first paragraph; history ("since 2019", "In 2024,
…", ranges, past-tense sentences) and fields that also name the current year are not flagged. `claims`: first-person
money results (earnings of 100+, spending of 1,000+, "… in revenue" with an earning verb about the author's own work)
and growth figures (%, x, visitors, pounds). The crawler's daily run re-derives the audit part (title, H1, intro) with
no request; the refresh step re-reads the public WordPress post listing on drafting days (`scan_content`, read-only) and
the last listing's findings stand until the next one (and, after a partial listing, `wordpress_complete: false`, for
the posts it did not reach). The listing is read until it ends, at most 5,000 posts, and only when the run can draft (a
provider is set and drafting is not held). Questions, quotations and a statistic's baseline year ("up from 41% in 2020")
are not flagged. Each page has `refreshable`: a claim, or a stale year in an H2 or the first paragraph. A page whose only
finding is a year in the post title or H1 is `info` (a refresh cannot change it): it is never drafted and raises no
owner to-do. Pages are sorted refreshable first, then claims, then a stale title or H1; at most 400 are kept.
Refresh drafting order (C3, `refresh.draft_order`): pages that both lost rankings and are flagged (biggest drop first),
then a ranking drop and a flagged page in turn, so one of a site's 2 weekly drafts goes to a ranking drop while there
is one. A page the owner rejected is not drafted again while its findings are the ones it was rejected with
(`rejected.findings`, `quality.findings_key`); a failed or stale draft pauses its page for 30 days. The engine never
changes a year itself.

## C5. WordPress helper (`aeo/wp.py`, `infra/wordpress/aeo-engine-helper.php`)
- `WordPress.helper_features() -> frozenset` of `{"keep_modified", "seo_meta"}` from `GET /wp-json/aeo/v1/ping`
  (authenticated); empty when the helper is not installed. Cached per instance.
- `WordPress.save(kind, id, content, keep_modified=False)`: `keep_modified` is honoured only with the helper.
- `WordPress.set_seo_meta(kind, id, title=None, description=None) -> bool`: writes Yoast or Rank Math fields through
  the helper; False when not possible.
- Fix classes: a refresh is a substantive change (the modified date moves). FAQ markup, internal links and
  affiliate `rel` changes are non-substantive: saved with `keep_modified=True`; without the helper they are capped
  per site per day (`non_substantive_daily_cap`, default 5).

- Fixer and refresh save records carry `at` (UTC time of the save). publish-index treats a timed sitemap lastmod
  as the engine's own save only within 15 minutes of a record's `at`; saves with `kept_modified: true` never
  count, since they cannot have moved lastmod.
- `WordPress.get_seo_meta(kind, id) -> {"title", "description"} | None`: the SEO plugin's fields as they are
  now; None when they cannot be read. The refresh writes approved SEO fields only while they still hold what
  they held when the draft was made.

## C6. Owner actions (`aeo/store.py`)
- `store.add_action(..., key=None)`: an explicit stable key wins over the text-derived key (a row still keyed by its text is adopted); every call stamps `last_seen`.
- `store.action_keys(action, key=None) -> [key, text key]`: the keys add_action knows an action by.
- Closing is opt-in. A module that recomputes ALL its findings on a site returns `"current_keys": {"<source or source prefix>": [action_keys of every current finding, held, capped and not promoted ones included]}`. A source it could not evaluate is left out; an empty list means evaluated, nothing found. `cli.run_step` collects these as {(source, site): keys} and keeps them out of the run summary.
- `store.sweep(current, day) -> int`: for each reported (source, site), closes open actions of that site whose `source` equals it, or whose part before ":" equals it, and whose key is not listed. Evidence: "not re-detected on <day>". An action added or seen on `day` is kept. Pairs that were not reported (paused, failed, skipped or no-data sites, steps that did not run) are never touched.
- Opted in: gsc (per type `gsc:<type>`, stable keys `gsc <type> <query|page>`; `gsc:declining_page`/`gsc:rising_query` are not reported in current-only mode; `gsc:site_drop`), bing (`bing:<finding>` only for findings its data could judge), monetize (`monetization`, every item plus the Amazon key), links (`links`). Also opted in: opportunities (`seo:<type>`, stable keys `seo <type> <suffix|page|query|page query>`, a type the run could not evaluate is left out) and triage (`triage`, every URL still in a review class, plus the 5xx ask), and the crawler's robots.txt actions (`crawler monitor:robots`, stable keys `robots search <domain>` and `robots policy <domain>`) only on a run that read robots.txt and the whole sitemap with no failed sub-sitemap; a partial or failed sitemap read still raises the blocks it proves but reports no keys. An AI-training opt-out (`robots policy`) the owner closed, done or dismissed (never the sweep's close), is not raised again until robots.txt blocks another training token or blocks one again after lifting it (`data/crawl/<domain>.json` `robots_policy`: `accepted`, the tokens the closed action named, kept while still blocked; `decided`, the id of that owner close, read once). Not swept: indexation (its own reliable-read close) and event-style sources, the crawler's other actions (`crawler monitor`) included.

## C7. Run summaries (`aeo/cli.py`)
`data/runs/<day>-<slot>.json`: `{"day", "slot", "steps": {step: {domain: result}}, "errors": [{"step", "site",
"error"}], "seconds"}`. The process exits 1 when `errors` is not empty (the commit step still runs).

Only portfolio-wide autopilot runs write `data/runs/<day>-<slot>.json` and count attempts, in `data/runs/attempts/<day>-<slot>.json` (never read as runs). An autopilot run limited by --site writes `data/runs/<day>-<slot>-site-<domains>.json` with `sites`. Every slot starts with `control` (the afternoon slot is control + publish-index), and so does any other write command when decisions are pending. A wake-up with nothing due but pending decisions runs control + refresh and writes `<day>-control.json` (GitHub output due=control).

## C8. Dashboard payload (`aeo/site.py`)
`dist/data.json` is the summary; `dist/pages.json` (page audit) and `dist/index.json` (index verdicts) load only when
their view opens. Issues are codes plus one `issue_types` table; lazy files carry `defaults` and `same_as_url`, and a
row leaves out fields equal to a default. All three are served `Cache-Control: no-cache`.

## C9. Revenue per organic visit (`aeo/searchdata.py` pull, `aeo/modules/revenue.py`)
`python -m aeo revenue` runs in the morning cadence after `alert`; it only reads files the pull wrote (no API calls).
Revenue is what GA4 sees (purchases, subscriptions, linked ad revenue); affiliate commissions never reach GA4.

`data/search/<domain>/ga4_revenue.json` (written by `pull_ga4_revenue`, exactly the Search Console window in
`meta.json` `gsc`, else the same 28-day rule marked `computed`; a file covering a newer window is never replaced)
```json
{"property": "123456789", "start": "2026-11-03", "end": "2026-11-30", "aligned_with": "gsc|computed",
 "pulled": "2026-12-03", "currency": "USD|null", "time_zone": "Europe/Athens|null",
 "attribution": "GA4 session default channel group, property reporting attribution model",
 "metrics": ["sessions", "totalRevenue", "purchaseRevenue", "totalAdRevenue", "publisherAdImpressions"],
 "ad_impressions_available": true,
 "channels": [{"channel": "Organic Search", "sessions": 1000, "total_revenue": 25.5, "purchase_revenue": 5.5,
               "ad_revenue": 20.0, "ad_impressions": 4000}],
 "events": [{"kind": "outbound_click|other_click|affiliate_event|purchase|ad_impression", "event": "click",
             "channel": "Organic Search", "count": 40}],
 "events_error": "only when the events report failed"}
```
`currency` is the response's `metadata.currencyCode` (null when GA4 sent none). `ad_impressions` is null when the
property refused `publisherAdImpressions` (a 400 drops that metric only). `events` null means not pulled (the
events report failed); `[]` means pulled, none recorded. `channels: []` means GA4 recorded no sessions in the window.
`meta.json` gains `ga4_revenue: {"source": "api", "property", "start", "end", "pulled", "currency", "aligned_with"}`.

`data/revenue/<domain>.json`
```json
{"updated": "2026-12-03", "domain": "example.com",
 "status": "measured|not_tracked|owner_set|no_ga4|missing", "ga4_status": "measured|not_tracked|no_ga4|missing",
 "reason": "GA4 Organic Search revenue / Organic Search sessions, 2026-11-03..2026-11-30",
 "attribution": "GA4 session default channel group, property reporting attribution model", "attribution_note": "…",
 "period": {"start", "end", "aligned_with", "days"} | null, "currency": "USD|null",
 "source": {"kind": "ga4", "property", "pulled", "time_zone"},
 "organic": {"channel": "Organic Search", "sessions": 1000, "ad_impressions": 4000,
             "revenue": {"total", "purchase", "ad", "subscription_net_of_refunds"} | null} | null,
 "all_channels": {"sessions", "revenue": {…} | null, "ad_impressions"} | null,
 "revenue_per_organic_visit": 0.025 | null,
 "value_per_visit": {"value", "source": "measured|owner_set", "label", "currency", "period", "lower_bound"} | null,
 "excludes": ["ad revenue", "affiliate commissions"], "lower_bound": true | false | null,
 "tracking_gaps": [{"key", "gap", "evidence", "fix", "owner"}]}
```
- `ga4_status` is what GA4 says; `status` is the value the plan uses: `owner_set` (sites.yaml `value_per_visit`, an
  owner input, labelled not measured, `currency: null`) wins over it, else `status` equals `ga4_status`.
- `missing`: GA4 configured but no usable report: not pulled yet; a window that differs from the Search Console
  window (refused, never paired); **GA4 recorded no sessions in the window** (no channel rows, or only 0-session
  rows: reason `GA4 recorded no sessions in <start>..<end>`, gap `ga4_no_sessions` naming the property and the tag;
  `organic` and `all_channels` stay null and no revenue, ad or click gap is read from the empty report); or no
  Organic Search sessions. `not_tracked`: sessions recorded but no revenue of any kind in any channel; `revenue`
  is null there, never 0. A measured 0.0 exists only when the property records revenue in another channel.
- `source` is present only when a report for the window was read. `period` and `currency` are null otherwise.
- `lower_bound` is true when `excludes` is not empty, null when the monetization audit has not run.
- Gap keys: `no_ga4`, `window_mismatch`, `ga4_no_sessions`, `no_revenue_tracking`, `currency_unknown`,
  `no_ad_revenue_link`, `no_affiliate_click_events`, `currency_mismatch`, `affiliate_commissions_not_measured`.
- `revenue.value_per_visit(site)` (for `plan.py`): the owner's value, else the measured `value_per_visit` only
  while its period still equals the Search Console window in `meta.json`; else None.

`data/revenue/portfolio.json` (written after the per-site step)
```json
{"updated": "2026-12-03", "attribution": "…",
 "groups": [{"currency": "USD", "start": "2026-11-03", "end": "2026-11-30", "sites": ["a.example"],
             "organic_sessions": 2000, "organic_revenue": {"total", "purchase", "ad"},
             "revenue_per_organic_visit": 0.015, "lower_bound_sites": []}],
 "currencies": ["EUR", "USD"], "currency_mismatch": true,
 "currency_unknown": [{"site", "start", "end", "organic_sessions", "organic_revenue": {"total", "purchase", "ad"},
                       "revenue_per_organic_visit", "lower_bound"}],
 "status": {"measured": ["…"], "not_tracked": [], "owner_set": [], "no_ga4": [], "missing": []},
 "owner_set": [{"site", "value_per_visit", "label": "owner input, not measured"}], "note": "…"}
```
Only `ga4_status: measured` records with organic revenue are grouped, one group per (currency, start, end); groups
are never added together and there is no portfolio total. A measured record without a currency code is listed on its
own in `currency_unknown` (its own figures, never summed: two such properties may report different currencies) and is
not in `currencies` or `currency_mismatch`. Owner inputs are listed in `owner_set`, never summed with measurements.

## C3a. Drafting providers (`aeo/llm.py`)
`Drafter.json(system, prompt, schema, max_tokens, tier)` / `Drafter.text(system, prompt, max_tokens, tier)`, tier
`cheap` (titles, meta, extraction), `standard` (intros, outlines, replies) or `flagship` (refresh drafts). Each tier
goes to the first provider whose key is set, Anthropic → OpenAI → Gemini (model ids in `llm.MODELS`, verified
2026-12-08; OpenAI and Gemini ids missing from the provider's model list, read once per run, are skipped), and falls
back on 429, 5xx, a missing model, a 403 on one model (only that model is skipped), a refused key, an empty answer or
unparsable JSON. A drafting call may take 600 s and is retried only on 429, 5xx or a connection that never sent the
request; a read timeout is never retried, here or at another provider (it may still run, and be billed). A provider still
answering 429 after the retries is `limit reached` for the rest of the run; when every provider is, `Drafter.limit_reached`
is true, drafting stops and the refresh step's run summary says `"drafting": "limit reached"` (never a failure). A
refusal is not retried elsewhere. Every engine refresh draft records `drafted_by: {"provider", "model", "tier"}` and,
when the content checks flagged its page, `quality` (the C4 findings it was drafted for); both are dropped when newer
content replaces the draft. Screening drops any edit that only sets a year (`year_bump`, or an inserted date stamp) and
an SEO title that only changes the year of the live one (`seo_current`, read from the page's `<title>`); an edit
anchored on a heading only a dropped edit would add goes too. When screening drops a required edit the refresh is
`stale` with a `stale_reason`, never applied in part.
Web search (`ask_with_search`) is Anthropic only (`llm.has_search()`): no other provider stands in for the AI-answer
tracker or the citation hunt. GitHub Models is not a provider: GitHub retired it on 2026-07-30.

## C10. Data check (`aeo/modules/doctor.py`)
`data/connections.json`, written after the daily pull; a run for some sites keeps the other configured sites' last check. `inbox`: the run could write the owner inbox issue (GitHub Actions with its token;
`docs/control-and-refresh.md`), which counts as the delivery step in the dashboard's "Unlock next".
```json
{"checked": "2026-12-03", "secrets_in_this_run": {"GSC_SERVICE_ACCOUNT_JSON": true},
 "inbox": true,
 "drafting": {"available": true, "providers": ["openai"], "search": false, "verified": "2026-12-08",
              "tiers": {"cheap": "openai:gpt-6-luna", "standard": "openai:gpt-6.1-terra", "flagship": "openai:gpt-6.2-astra"}},
 "problems": [{"kind": "gsc|url_inspection|bing|ga4|gsc_coverage|index_coverage", "sites": ["…"], "text": "…"}],
 "sites": {"<domain>": {"gsc|url_inspection|bing|ga4": {"source": "api|copy from …|none", "end": "…|null",
                                                       "age_days": 3, "status": "ok|stale|missing"},
                        "wordpress": {"secret": "WP_AUTH_…", "set_in_this_run": true}}},
 "freshness": {"cadence_days": {"publish_index": 1, "url_inspection": 7, "gsc": 5, "ga4": 3, "bing": 3},
               "stale": [{"site", "source", "age_days", "max_age_days", "status", "end"}],
               "<domain>": {"<source>": {"end": "…|null", "age_days": 2, "max_age_days": 1, "status": "ok|stale|missing"}}}}
```
Every object under `sites.<domain>` except `wordpress` is one source with a `status` (`stale` past 10 days): the
dashboard's "Data sources and freshness" table makes one row of each, and a site's `data_status` reads the same map.
A site whose data could not be read is `{"error": "…"}`. Per-source freshness against its cadence sits only at
`freshness.<domain>` (the Growth intelligence view reads it there); `freshness.stale` lists the sources that are not ok.

## C11. Engine v4 (December 2026): priorities, AI visibility without keys, internal links, own clock

### C11.A Action priority fields (written by the PRIO stream's aeo/priority.py onto every OPEN action in data/actions.json)
- "priority": "P1" | "P2" | "P3" | "P4". P1 is the highest. app.js already sorts on `a.priority` first.
- "value": number | null. An estimate, always "est." and in `unit`; null = unvalued.
- "unit": "clicks/28d" | "ai_sessions/28d" | "pages" | null. Never added across units.
- "basis": short text naming the evidence, e.g. "GSC 28d: 1,676 impr at pos 6.4" or "constant (no data)".
- "confidence": "high" | "medium" | "low".
- "executor": "auto" (an auto_fix kind the fixer will do), "owner" (needs the owner), or "info" (monitor only, never in Do next).
Existing fields are unchanged; `impact` stays for backward compatibility.

### C11.B AI visibility without keys (written by the GEO stream into data/geo/<domain>.json under "ai_visibility")
```
"ai_visibility": {
  "status": "measured" | "too_few" | "missing",       # too_few = under 10 AI sessions in the period
  "period": {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"},          # last 28 days of GA4 data
  "prior":  {"start": ..., "end": ...} | null,                     # the 28 days before, when the history covers them
  "sessions": int | null, "prior_sessions": int | null,
  "by_source": [{"source": "chatgpt.com", "sessions": int, "prior": int | null}],              # max 10
  "pages": [{"url": str, "sessions": int, "sources": [str],
             "google_index": "indexed" | "not_indexed" | "unknown", "google_verdict": str | null,
             "bing_ai_citations": int | null, "answer_first": bool | null, "crawlers_ok": bool | null}],  # max 20
  "eligible": {"checked": int, "eligible": int},       # important pages that are indexed, crawlable by AI search bots and answer-first
  "bing_ai": {"status": "measured" | "missing", "period": {"start", "end"} | null, "citations": int | null,
              "pages": [{"url": str, "citations": int}], "queries": [{"query": str, "citations": int}]},   # max 10 each
  "losses": [{"url": str, "prior": int, "recent": int, "note": str}],
  "updated": "YYYY-MM-DD"
}
```
Missing data is null or "missing", never 0. Sessions are never added to clicks or money.

### C11.C Internal redirect findings (written by the ENG stream's crawler as data/crawl/<domain>-redirects.json; read by the FIX stream)
```
{"checked": "YYYY-MM-DD",
 "links": [{"source": url, "href": exact href as written, "status": 301|302|404|..., "location": url | null,
            "final_status": int | null, "final_canonical_self": bool | null, "checked": "YYYY-MM-DD"}]}
```
Capped at 50 unique hrefs checked per site per run. v25: `checked` per link is the day that href was last asked (absent
on older files); the fixer's link pass reuses only links asked the same day (C36.H).

### C11.D Autopilot health (doctor, GEO stream)
data/connections.json "freshness" gains the source "autopilot": {"status", "end" (last finished slot date),
"age_days", "cadence_days": 1, "stale": bool, "last_morning": "YYYY-MM-DD" | null, "last_afternoon": "YYYY-MM-DD" | null}.

### C11.E Other v4 files
- `data/fixes/<domain>-duplicates.json`: `{"checked", "duplicates": [{"url", "post_ids", "served_id"}]}`. Two published
  posts at one address; one owner action per site asks to trash the unserved copy (never deleted by the engine).
- New fix records in `data/fixes/<domain>.json`: `meta_trim` (before, after, backup), `internal_redirect` (links, hrefs,
  redirects), `seo_meta` / `seo_meta_revert` (before, after, backup, by); older records may gain `rechecked`.
- v6 fixer: `internal_404` records (links, unlinked, hrefs, left, changed, dead); `internal_redirect` records gain
  `changed` (exact keys of the addresses changed). Fixes saved together in one post carry `batch` (the fix kinds of that
  save) and share `at` and one `backup`. `internal_links` records carry `how` (exact | stem | pair | related). A link
  the engine changed that is back in its post is one record with result `info` (post_id, href, detail naming the
  link, e.g. a Link Whisper keyword link) and is not edited again. Backups are `backups/<domain>/<id>-<day>-<fix[+fix…]>.html.gz`
  (older ones `.html`; `fixer.read_backup` reads both). The corpus cache `.cache/wp/<domain>.json.gz` (aeo/corpus.py) is
  outside git (the autopilot workflow keeps `.cache/wp` with actions/cache, key `wp-corpus-<run id>-<attempt>`,
  restore key `wp-corpus-`); deleting it costs one full read. Its `checked` map (exact key -> day, status, location)
  orders link resolution (never checked, then longest ago, 400 a run) and stands in for a request: a 200 for 7 days,
  a 301/308 for 3 (`corpus.REDIRECT_DAYS`; the fixer re-checks a final page that allows a fix every run, C22), any other answer (a 404,
  an error) the same day, since a 404 unlinks a link. A dead link is pointed at a same-slug page only when that page is in the sitemap
  (data/crawl) and can carry links; an engine Related line whose link goes is removed whole.
- `data/search/<domain>/ai_referrals_history.csv` (date, property, source, landing, channel, sessions, new_users,
  key_events): append-only; each pull re-fetches the last 3 covered days and replaces only those rows. Two GA4 properties
  of one site are never added unless `ga4_streams: separate`.
- `data/search/<domain>/gsc_daily_16m.csv`, `gsc_page_weekly_16m.csv` (16-month backfill, monthly), `index_stale.json`
  (sitemap leavers, labelled stale after one re-inspection), `data/google/loss/<domain>.json` (drop weeks vs updates).
- `data/indexation/<domain>.json` gains `suppression` (`suppressed`, `crawl_recency`, `linked_unknown`), `inventory` and
  `crawl_signal`; history rows are daily. `site_suppression` replaces per-page discovery work on a suppressed site.
- `data/actions-archive/<yyyy-mm>.jsonl`: done actions older than 30 days (`priority.archive`; `priority.history` reads
  them back).
- `data/bing/ai-performance/<domain>/*.csv`: Bing Webmaster AI Performance exports dropped in by the owner (no API).
- Own clock: `.github/workflows/aeo-tick.yml` waits in the `aeo-tick` environment (50-minute wait timer), runs
  `python -m aeo.wake` (standard library only) and dispatches the autopilot when a slot is due; `aeo.wake.slot_due` is the
  single rule `cli.resolve_slot` also uses. A morning catches up yesterday's missed publish-to-index (before the doctor)
  and the weekday-bound steps of the past six days that no run record lists (`cli.catch_up`).

Drafting volume (2026-12-08): the refresh step drafts in every morning chain, at most
`drafting.drafts_per_site_per_day` (default 2) a site a day; without a provider key `Drafter.available` is false and
nothing is drafted (Tier A claim removals still run: they use no AI). Tier A summaries use the `standard` tier with
`SUMMARY_SCHEMA` `{"summary": str}`; `drafted_by` goes on the edit. The `insert_at_start` op exists for Tier A's
YMYL summaries only and is not offered to the drafting model (`refresh.DRAFT_OPS`).

## C12. Engine v5 (December 2026): resolve or classify the remaining to-dos

- `data/google/search-console-checks.json` (committed, owner-verified, `aeo/scchecks.py`): `{"about", "sites": {<domain>:
  {"property", "checked": "YYYY-MM-DD", "source": "Search Console UI, read <date>", "manual_actions" | "security_issues" |
  "removals": {"state": "none" | ..., "shown"}, "page_indexing"?: {counts as shown}, "crawl_stats"?: {"window_days"?,
  "requests_shown", "by_response", "by_purpose", "host_status", "host_problems"?, "notes"?}}}}`. Values are copied from
  the UI, never estimated. `scchecks.manual_clear(domain, day)` is the check day when manual actions and security issues
  were both "none" within 90 days. Then the indexation `site_suppression` finding (and `crawl_dropped` / `crawl_resumed`)
  states the observation apart from the hypothesis (v13): "<N> of <M> sitemap URLs indexed; Google crawled <K> of them
  within 30 days; no manual action or security issue as of <date>. Cause: most likely an algorithmic quality
  assessment, not proven (Search Console rules out only a manual action and security issues)" (`indexation.
  CAUSE_HYPOTHESIS`; the cause is never stated as a fact), asks for no Search Console check, names the content-triage queue (`aeo triage`) as the remedy, carries
  `"executor": "info"` and `"checked"`, and its open row takes that text; `priority.executor_of` makes those rows `info`
  (watch, never a Do next). The doctor's `index_coverage` text and the standup data line say the same. Without a check on
  record the old asks stand. Crawl-stats notes (e.g. 404s for a removed plugin's files) appear once in the evidence.
- IndexNow: `publish_index.indexnow_submit` returns `"not used"` without `INDEXNOW_KEY` (Bing URL Submission covers Bing);
  the run record keeps `submit: "not used"` and page lines leave IndexNow out. `INDEXNOW_KEY` is not in the dashboard's
  secret list or `setup_secrets.py --search`; a key, if ever set, is still used.
- Crawl baseline `data/crawl/<domain>.json` gains `vantage`: `{"day", "unverifiable_live" (pages the runner could not
  see), "google_verified", "unverifiable" (left), "covered" (google_verified >= 0.9 of unverifiable_live), "host_walled", "oldest_crawl" (the oldest
  last_crawl used), "ai_outside" (see below)}`
  and `google_fetch`: `{<norm url>: {"last_crawl", "verdict", "coverage"}}` from URL Inspection rows with page_fetch
  SUCCESSFUL, indexing_state INDEXING_ALLOWED and a last_crawl at most 120 days old (`GOOGLE_FETCH_MAX_DAYS`), only for pages whose own Googlebot fetch the runner
  could not see (a challenge on AI crawlers alone stays unverifiable: Google's fetch says nothing about it). These pages are reported as "verified by Google's fetch
  on <last_crawl>", never as a live check: they stay out of the rows and raise or close no regression. Crawler results
  gain `google_verified`; `unverifiable` counts only the pages left. Where `covered`, the `crawler vantage <domain>`
  owner action closes (publish-index raises none, but only on a `vantage.day` of today or yesterday). The dashboard
  Unlock step `bypass` counts as done when the token is set or every site with a crawl record has a `vantage` record
  that is seen live or covered; a site walled and not covered, or crawled without a `vantage` record, keeps it open
  (detail names the sites), and without any crawl record the token alone decides.
- `data/crawl/outside-checks.json` (committed, owner-recorded): per site `{"checked", "source", "vantage", "agents":
  {<user agent>: {"real_page", "challenge", "title", "size"}}, "robots_txt"}`, fetches from an outside address (not a
  GitHub runner). For a site whose AI crawlers the runner is walled from, a record within 90 days words the crawler's
  line as "AI crawlers: not verifiable from GitHub's runners; reachable from an outside address on <date> (<agents>)"
  (run log, Monday post, result `ai_note`, `vantage.ai_outside`): information only, never a live check, never an action.
- `duplicate_draft` (auto_fix kind, opt-in; `control.FIXES` and the API's FIXES carry the switch): one job per site per
  run from `data/fixes/<domain>-duplicates.json` (entries gain `kinds`: `{post id: "posts"|"pages"}`), never for the
  homepage or an address whose served copy is unknown. Duplicates are grouped by `exact_key` (a `?lang=` copy at its own
  address is none), and a copy whose own link is another exact address is never changed. Fix record: `{"fix": "duplicate_draft", "url", "served_id",
  "draft_id", "post_id", "before": {"status", "slug"}, "after": {"status": "draft"}, "backup":
  "backups/<domain>/<id>-<day>-duplicate_draft.json", "live_status", "result": live | reverted | skipped | deferred |
  error | unconfirmed}`. A live re-check that does not show 200 serving the kept post (asked twice when it cannot be
  judged) restores the status and slug at once (`reverted`, retried after 7 days) and reads the post back: status, slug
  and link must equal the backup's. A restore that fails, or reads back anything else, is `error` with an owner action
  `duplicate-restore-<domain>-<id>`. The plan entry is risk `medium`. If updating the duplicates file or the ask fails
  after a live draft, the record (draft_id, after) stays and still counts against the cap. A status change that raised and cannot be re-read gets the same
  live re-check (restored when it fails); passing, it is `unconfirmed` and the next run reads the status again. The status change counts against `non_substantive_daily_cap` even
  with the helper. A drafted copy leaves the duplicates file; the `duplicate-permalinks-<domain>` action closes when
  none is left (executor `auto` while every listed address has a known served copy).

## C13. Engine v6 (December 2026): parallel per-site steps, pruning, repository growth

### C13.A Parallel per-site steps (`aeo/cli.py`, `aeo/searchdata.py`)
- `cli.PARALLEL_STEPS = {crawl, publish-index, indexation, triage, bing, fix, links, seo-auto, execute}` (fix since
  v12, links and seo-auto since v16, execute since v17 (C26.B): each writes only `data/links/<domain>.json` / its own site's fields and records, reads
  the corpus cache read-only and never reads `store.actions()` to save rows itself) run their sites
  `cli.SITE_WORKERS` (4) at a time; results are merged in sites.yaml order. Each of these touches only its own site's files and remote properties;
  shared files (`data/actions.json`, `data/runlog.jsonl`, posts, sections) are written only through the `store`
  helpers, which hold `store.LOCK`. Serial on purpose: `refresh` (while AI is on: it shares the run's AI budget), `prune`, `consolidate` (live writes, own caps), `entity` and
  `answerability` (they read `actions.json`, change rows and save outside the lock; answerability also shares
  `data/answerability/<retired>.json`), `bing-submit` (one Bing key, its quota and throttle state).
- One exception (v22): with `ai.provider: none` and no drafter, `refresh` (Tier A included) runs its sites in two
  lanes. Checked line by line: `refresh.py` and `tier_a.py` then read and write only `data/{refresh,fixes,tier_a,quality,
  evidence,audit}/<domain>…`, backups and the corpus cache of their own site; `actions.json`, `runlog.jsonl`, the journal,
  the owner's limits (check and "sent" line under one lock), coord claims and the shared-lock counters go through helpers
  that hold a lock; rows of `actions.json` are changed by id through `store`, never saved back whole; `restoring()` is a
  context variable, so one lane's rollback is none in the other; the AI clock and drafter counters are not used. The
  daily caps count per site from that site's files. Two lanes and one leave the same files (`tests/test_growth_os_fixes.py`).
  With any AI provider on, refresh is serial again.
- `searchdata.pull(..., workers=4)` (cli passes `SITE_WORKERS`): sites pulled in parallel, status dict in site order.
  URL Inspection time is shared through `_InspectBudget` (each site takes an equal part of what is left for the sites
  not yet started and gives back what it did not use, so concurrent sites never hold more than `INSPECT_BUDGET_S`);
  the 2,000/day URL Inspection quota is per property, so per site, and the sibling engines' use of it is read from
  `coord` (its own lock). The Bing API calls of the sites stay one at a time (`_BING_LOCK`). A site raising an
  unexpected error is re-raised after the other sites finished.
- Run records gain `step_seconds: {step: wall seconds}` (a parallel step's per-site `seconds` overlap).

### C13.B GA4 page visits over 90 days (`aeo/searchdata.py`)
- `data/search/<domain>/ga4_pages_90d.csv`: `page,sessions,views` (GA4 `pagePath`, `sessions`, `screenPageViews`) for
  the last 90 days ending yesterday, summed over every configured GA4 property. Re-read weekly. meta.json
  `ga4_pages_90d: {"source", "properties": [read], "failed": [unread or thresholded], "forbidden": [HTTP 403],
  "thresholded": [metadata.subjectToThresholding], "start", "end", "pulled", "complete"}`; `complete` is false when
  any configured property could not be read or answered thresholded. A pull whose only missing properties are
  forbidden or thresholded is not repeated for 7 days (other failures are asked again the next day), unless the
  configured properties changed since. Only properties sites.yaml configures now count (C17.B). Only reader:
  `aeo/modules/prune.py`.
- Bing (`aeo/bingapi.py`): `bing_pages_all.csv` `page,clicks,impressions` over every weekly bucket GetPageStats
  answers (about 6 months); meta `bing` gains `pages_all_start`, `pages_all_end`, `pages_all_weeks`. Only reader:
  prune.
- Bing inbound links (`aeo/bingapi.py` `pull_links`, v10): `bing_links.csv` `url,count` from GetLinkCounts (paged:
  pages 0..TotalPages-1, at most `LINKS_MAX_PAGES` 50), Bing's count of inbound links per page of the site, exact
  addresses as Bing reports them. Read inside the daily Bing pull (same client, same `_BING_LOCK`, not patient on
  throttling) only when due (`links_due`): never read, the last read incomplete, the file missing, another Bing site
  URL, or the last complete read 7 days old (`LINKS_REFRESH_DAYS`). Meta `bing` gains `links_day` (day of the newest
  read), `links_complete` (every page answered), `links_pages` (pages read), `links_total_pages`, `links_error` (why it
  is incomplete: a failed or throttled call, an answer without a `Links` list or with an unreadable row, the page cap);
  the fields carry over on the days it is not read. The file is written only by a complete read: a failed read keeps
  the old file on disk but marks the report incomplete (readers block), and never writes an empty file. GetUrlLinks
  (referring URLs) is not read. Readers: prune and consolidate (through `prune.load_evidence`).

### C13.C Pruning (`aeo/modules/prune.py`, auto_fix kind `prune_noindex`)
- Switch: `prune_noindex` in a site's `auto_fix` (sites.yaml) or the dashboard switch (`control.FIXES`, the API's and
  the dashboard's FIXES). cli step `prune` runs in the morning chain after the Monday steps (after `triage`) and before
  `refresh` whenever a site has the switch; `--no-fix` skips it. `python -m aeo prune [--apply]` runs it by hand
  (report only without `--apply`); `python -m aeo unprune <url> --site <domain>` restores a page.
- Selection (`prune.plan`, `prune.select`), only on sites whose `data/indexation/<domain>.json` `rate` is under 0.5.
  A page is picked when every condition holds: audit status 200; not the homepage; not a trust or utility page
  (`prune.TRUST`, `prune.UTILITY_TYPES`); not already noindex (triage); published more than 180 days ago and not
  edited by the owner within 90 days (audit dates, re-read from WordPress `date_gmt` / `modified_gmt` before the
  write). A modified date within 90 days is the owner's unless `prune.engine_saves` explains it: a save within 1 day
  (15 minutes when the record and WordPress both carry a time, in UTC) by one of this engine's automatic fixes in
  `data/fixes` (`prune.ENGINE_FIXES`, results that may have saved, not `kept_modified`), a prune write that moved the
  date, or a sibling's per-post save read through the run's `coord.Coord` (one save per sibling, post and day). Refresh
  and `seo_meta` records are the owner's words and explain nothing; a sibling whose saves cannot be read (index-engine,
  any sibling that does not answer, every sibling outside a run) explains nothing (`plan()["engine_edits"]` lists them
  and counts the explained pages per engine; a pick's evidence names the save in `modified_by`), or a stored revision
  review of that date (C17.A). Before the write `prune.judge` reads the post's revisions and counts only prose edits
  no engine save explains (C17.A; unreadable, none kept or unmeasurable revisions leave the page); Google
  clicks 0 in `gsc_page_weekly_16m.csv` plus the `gsc_page_daily.csv` rows dated after its end, and in each newer
  page file (`gsc_page_daily.csv`, `gsc_pages.csv`, `gsc_pages_prior.csv`, `windows/*.csv`); impressions under 20
  in the last `IMPRESSION_DAYS` (90) days of `gsc_page_daily.csv` (`google_impressions_window`, window in
  `windows.google_impressions`; 2026-12-09: impressions Google stopped giving months ago no longer shield a page),
  or, when the daily rows do not reach back 90 days, over the stored history (largest of that 16-month-plus-daily
  total and each newer file's total); web search only, the evidence says so;
  Bing clicks 0 over every stored weekly bucket (`bing_pages_all.csv`); GA4 sessions + views 0 in `ga4_pages_90d.csv`; AI referrals 0
  (`ai_referrals_history.csv`, `ai_referrals.csv`; landing path, case and trailing slash ignored); under 600 words or
  triage class `thin` / `missing-no-known-value`; linked from at most 5 internal pages (the larger of the audit's
  `inlinks` and a count over the audit rows' `links`); no refresh item other than `rejected`, no pending control
  decision and no open `refresh*` / `seo_meta*` / `docs pass` action naming it; not linked from the homepage's nav,
  header, footer, aside or menu elements (`page._is_chrome`; the homepage is fetched once, and a homepage that does not
  answer blocks every pick). A site-level blocker stops every pick: no 16-month page history (or under 365 days),
  daily page rows ending more than 10 days ago or starting after the 16-month file's end + 1 day, no Bing API pull
  with `bing_pages_all.csv` within 10 days, no complete GA4 90-day file ending within 10 days (a 403 or thresholded
  property is named), no readable GA4 property (AI referrals unmeasured), Bing's inbound-link report missing (no
  `links_complete` in meta `bing`, or the file gone), incomplete (`links_error` named) or with `links_day` more than
  14 days old (`LINKS_MAX_AGE_DAYS`): unknown backlinks are never read as 0. Backlinks (v10): a page with any inbound
  link in `bing_links.csv` is left ("inbound links (Bing)"); Bing's addresses join the page by `norm_url` (http/https,
  www, trailing slash and query merged; a bare host is read as https) and through the same redirect aliases as the
  click data. Bing's link graph is partial evidence: it holds only the links Bing found, so 0 means "no link Bing
  knows of", not "no backlinks"; it is the only backlink source the engine reads. When GA4 is the
  only blocker, `waiting_for_ga4` lists the pages that meet everything else (evidence `ga4_visits_90d: "not available"`),
  never written.
- Utility pages: while the site's `index-utility_in_sitemap` action is open, its utility URLs whose path is a thank-you,
  cart, checkout, account, login, register or search page and that WordPress serves as a page (`kind == "pages"`) are
  noindexed with the same safety (not the traffic conditions). Legal, contact and archive URLs are never touched. The
  action's evidence gains what was noindexed and what is left; it closes when nothing is left.
- Writes, one page at a time, only with the switch, `--apply` or autopilot, a WP_AUTH secret, the site not paused, no
  `updates.evaluation_hold`, the helper answering version 3 or later with Yoast or Rank Math (else "needs helper"),
  the robots field exposed in the post's REST `meta` (else skipped), the portfolio-growth validator passing the action
  plan (`action_type: noindex`, P4, `approval_required`, `historical_review`, backup, rollback), at most
  `CAP_PER_DAY` (10) writes per site per day (`prune.COUNTED`: records with result noindexed, reverted, revert_failed,
  saving, interrupted, unpruned dated that day; a crash after "saving" still counts and an unprune frees no slot). A
  Rank Math field holding a directive outside the helper's `$known` list is skipped (a save or revert would drop it). Yoast: `_yoast_wpseo_meta-robots-noindex` = "1"; Rank Math:
  `rank_math_robots` keeps its other directives, drops `index`, adds `noindex`. Every write sends `aeo_keep_modified`;
  a save that moved the modified date stops prune writes for the run.
- Backup `backups/<domain>/<id>-<day>-prune_noindex.json`: `{"post_id", "kind", "url", "key", "value", "seo_plugin"}`
  (the field before the save). The record keeps the same value in `before`, so a revert never needs the backup file
  (fixer's backup pruning may delete it after its keep window).
- Live re-check: the page fetched with a one-off query parameter must answer 200 (no bot challenge) with a noindex
  robots meta or X-Robots-Tag; one more look after 5 s. Anything else puts the old value back (unset when it was
  empty; Yoast's unset and "0" are the same setting) and reads the answer: `reverted`, or `revert_failed` with an
  owner action carrying the backup path. The save, check and revert run inside try/finally: a run stopped there (a
  cancelled job) leaves the record `saving`. Each run with `--apply` first settles every `saving` record
  (`prune.reconcile`): field equal to the engine's value and the live page noindex -> `noindexed`; engine's value
  without a live noindex -> put back (`reverted` / `revert_failed`); field still the old value -> `interrupted`;
  anything else -> `interrupted` and an owner action, field untouched. A record that cannot be read stays `saving` and
  no new write runs. A field that already says noindex because of an earlier engine save (record `saving`,
  `interrupted`, `noindexed`, `revert_failed`) is recorded `already` with `engine_noindex: true` and the owner's
  original `before`, so `unprune` restores that, never the engine's value.
- Records `data/prune/<domain>.json` (list): `{"id", "date", "url", "why": prune|utility, "fix", "evidence": {
  "google_clicks", "google_clicks_16m", "google_impressions", "google_impressions_16m", "bing_clicks", "ga4_visits_90d",
  "ai_referrals", "words", "triage_class", "published", "modified", "internal_inlinks", "inbound_links", "backlinks"},
  "backlinks": "<count> (Bing inbound links, <links_day>)" (utility records: "not known (...)"), "post_id", "kind", "seo_plugin", "key", "before", "after",
  "published", "modified_before", "modified_after", "backup", "recheck", "result": noindexed | already | reverted |
  revert_failed | saving | interrupted | unpruned, "revert", "engine_noindex", "settled"}`; evidence also has
  `"google_search_types": "web only"` and `"windows": {"google", "bing", "ga4", "ai", "backlinks"}` (the date range of
  each source; `backlinks` names the link report's day and that it is partial).
- `prune.revert_page` (`aeo unprune`) takes records `noindexed`, `revert_failed`, `saving` or engine `already`; the old
  value comes from `before`, else the backup. It reads the field first: already the old value -> `unpruned` without a
  write; neither the old nor the engine's value -> `refused` (changed by someone else), nothing written. The day's plan (every pick with its evidence, blockers, skip reasons) is
  `data/prune/plans/<domain>.json`, overwritten each run.
- Helper version 3 (`infra/wordpress/aeo-engine-helper.php`): ping features gain `robots`; registers
  `_yoast_wpseo_meta-robots-noindex` (string; "0" | "1" | "2" | "" unless Yoast's sanitizer runs) and
  `rank_math_robots` (array of index, noindex, follow, nofollow, noarchive, noimageindex, nosnippet unless Rank Math's
  sanitizer runs) for posts and pages, writable only by a user who may edit that post. `aeo helper` upgrades sites that
  answer an older version (owner-dispatched).

### C13.D Repository growth (`aeo/housekeeping.py`)
- Measured 2026-12-08 over the last 10 autopilot commits (3.8 days): see README "Repository size". Git stores every
  version delta-compressed, so a file rewritten daily costs only its changed lines; gzip inside the repository defeats
  that (each version becomes a new blob), so history files stay plain text.
- `housekeeping.run(day)` (end of every command that writes, in cli `_execute`) deletes per-run artefacts that no
  module, the dashboard or the control API reads, older than their keep window: `data/fixes/plans/<domain>-<day>.json`
  (30 days) and opportunity snapshots `data/search/<domain>/snapshots/<day>.json` older than 63 days, always keeping
  the newest one at least 21 days old (the one `opportunities._snapshot` reads). Nothing else is deleted.

## C14.D Demand briefs (`aeo/modules/demand.py`, auto_fix kind `demand_draft`; owner decision 2026-12-08)
- Step `demand`: Thursday, right after `entity` (cli `_weekday_steps`, caught up like the other weekday steps);
  `python -m aeo demand [--apply]`. In `cli.WRITES` (it may create drafts), so pending decisions apply first and a
  paused site is skipped. Drafts only from the autopilot or `--apply`, never with `--no-fix`.
- Input: the page x query windows: `data/search/<domain>/gsc_queries.csv`, then the prior window as gsc.find_prior
  reads it (`gsc_queries_prior.csv` when meta.json has `prior_start`, else the archived window of the same length
  ending just before), then the other `windows/*.csv`, newest first, never overlapping, up to 90 days. `coverage.days`
  is what was actually read: on 2026-12-08 it was 56 days on every site (current + prior; every archived window
  overlaps them). Branded queries are left out with gsc.settings_for's `brand_terms` (the joined form of each brand
  name, a spaced name only when the site's topics do not use it as a generic phrase, the owner's `brand_terms`),
  matched as whole words: "outdoormisting" never drops "outdoor misting system for patio".
- Spelling: a misspelt word folds onto the site's spelling before clustering (`spell_fold`): one edit apart inside
  the word (5+ letters, same first letter, not the same stem, not differing only at the end), onto the ranking page's
  title/H1/slug word when those hold half the search's other words, else onto a better-attested spelling (site
  headings, site text, more queries) that appears with another word of the search in a query or a page heading. A
  word the site itself uses is not folded by the second rule. Briefs show the spelled form; `queries[].searched_as`
  keeps what was searched. Pages: `data/audit/<domain>.json` (title, H1, slug, intro, FAQ questions) and, when the fixer has
  cached it, `.cache/wp/<domain>.json.gz` (aeo/corpus.py: every post's prose); H2s of the pages a brief targets are
  read live (at most 15 pages a site a run; a failed read is "not read", never "none").
- Topics: queries cluster on IDF-weighted key words (weights over the site's own queries, so "plant" on a plant site
  glues nothing): a query joins the topic of a more-searched head query when it shares 60% of the weight and two key
  words, or is the head with a modifier. One brief per topic; expand topics on one page merge into one brief; new-page
  topics sharing 34% of the weight merge. H2s come from the distinct questions (a variant whose key words another
  heading holds is not a section); an H2 the target already has is left out; at most 6 (new) or 3 (expand).
- Opportunity: 50+ impressions; no page with 10%+ of the topic's impressions in the top 10; no page whose title, H1,
  slug or H2s hold 80% of the topic's weighted key words; no post whose text (50+ words) has TF-IDF similarity 0.45+.
  Expand: the page Google shows most for it, when it holds half the key words, or any of them and it is in the top
  20 or gets 80%+ of the topic's impressions (Google already maps the searches to it); else the nearest page holding
  half of them. Otherwise new page.
- Update hold (`updates.evaluation_hold`, as refresh reads it; an unreadable feed holds): briefs are still written,
  but no new owner ask (`status` held, `held` names the update) and no draft.
- `data/demand/<domain>.json`: `{"updated", "coverage": {"days", "start", "end", "windows"}, "stats", "counts": {"new",
  "expand", "asked"}, "briefs": [...], "drafts": [...] (last 50), "drafted_keys" (every key ever drafted, kept apart
  from the capped list), "last_new_page", "new_topics", "draft_status"}`. A brief: `key` ("demand expand <norm url>"
  or "demand new <stems>"; a new-page topic that matches one in `new_topics` (a third of its key words) keeps that
  topic's key, so a shifted head query never sweeps the owner's open ask), `type` new|expand, `head`, `why`, `impressions`, `clicks`,
  `days`, `best_position`, `best_page`, `ranking_page`, `ranking_position`, `queries` [{query, impressions, clicks,
  position, searched_as?}] (top 15), `outline`, `first_hand`, `est_clicks` (impressions per 28 days x 1.8%, the CTR at position 10;
  0 when counted in another ask), `target`/`existing_h2`/`h2_read`/`section` (expand) or `title`/`nearest` (new),
  `links_from`, `links_to`, `status` asked|held|covered, `action`, `held`, `covered_by`, `draft`.
  `reports/<day>/demand-<domain>.md` holds every brief in full; the channel post is `reports/<day>/demand.md`.
- Owner actions: source `demand`, owner the configured owner, `key` the brief's key, `impact` its `est_clicks`;
  priority.py values it in clicks/28d at low confidence. Top 3 briefs a site; a new page only when the last one was
  raised 30+ days ago (`last_new_page`). A brief whose page has an open `seo:questions` ask, or whose query an open
  `seo:questions`/`seo:gap` ask quotes, raises nothing (`status` covered); nor does a key the owner closed in the last
  90 days (`status` closed; a sweep close "not re-detected" does not count), nor a new-page topic sharing a third of
  its key words with one already asked (`new_topics`: another wording of the same page). `current_keys: {"demand":
  [...]}` lists every brief's keys, held ones too (C6).
- Drafts (`demand_draft` in the site's fixes, an AI provider available, WordPress with WP_AUTH): one a site per 7
  days, a new page one per 30 days; the top asked brief, an expand brief before a new page with under twice its
  impressions. The model returns JSON (title, intro, sections of paragraphs and bullets); the engine escapes all of it
  (no model markup) and writes every square bracket outside its own placeholders as `&#91;`/`&#93;` (no shortcode
  runs), turns every sentence with a digit into `[CHECK THIS NUMBER: ...]`, ends each section without one with an
  `[ADD YOUR EXPERIENCE: ...]` from the brief, and refuses a text or heading with a first-person claim (I, we, our,
  my, me, lower-case "us"; "US" the country is not one). `POST /wp/v2/posts` with `status: draft` (comments and pings
  closed); a reported status other than draft is set back to draft and read again (`post_state`). Once WordPress
  returned a post id it is always recorded and uses the week; if the post is still not a draft (or its status cannot
  be read), `result` "not a draft", an owner action (key `demand draft status <id>`, kept in `current_keys` until the
  owner closes it) and a DM go out at once. A draft record: `{date, key, type, head, target, post_id, status, title,
  result, drafted_by, edit, saved_as?, revert_error?, read_error?, warning?}`; attempts with no post id (refused, no
  model output, the POST failed) are recorded without `post_id` and do not use the week.

## C14.W What works (`aeo/modules/impact.py` `what_works`, `switch_off`; owner decision 2026-12-08)
- Runs inside `impact` (Monday; `impact.run(ctx, site, write)`, `write` False with `--no-fix`).
  `data/impact/<domain>.json` gains `"works": {kind: row}` and `"works_history": {kind: [{"day", "verdict", "n",
  "clusters", "effect"}]}` (one entry per day, a rerun the same day replaces it, last 12); the dashboard payload
  carries `works` as `impact[<domain>].works` (Results → "What works").
- Kinds: internal_links, internal_redirect, internal_404, meta_trim, affiliate_rel, faq_schema, duplicate_draft,
  prune_noindex, content_tier_a, consolidate, refresh, demand_draft, plus any other `fix:<kind>` change. A kind's
  units come from the impact change list (`fix:<kind>` records from data/fixes and published refreshes) and
  `data/prune/<domain>.json`; a kind that writes `{"fix": "<kind>", "result": "live"|"saved"|"unverified", "date",
  "target" or "url"}` into data/fixes is measured with no further change.
- Data: Search Console page clicks and impressions per Monday week (gsc_page_daily.csv for the weeks it covers
  whole, else gsc_page_weekly_16m.csv up to its last whole week); GA4 AI referrals per landing page
  (ai_referrals_history.csv); AI-answer citations per page (data/answers/<domain>/*.jsonl, whole weeks only). A
  source without data is "n 0, no data source", never zeros.
- Unit and control: one page per kind at its first change of that kind; PRE 4 weeks before the change week, POST 4
  weeks from the first Monday 7+ days after, TREND 4 weeks before PRE. Mixed (another kind on the page in the span)
  and confounded (the span overlaps a core or spam rollout) units are left out. Controls: the 5 pages closest in PRE
  level and PRE-vs-TREND trend, never a page changed in the span, a page changed earlier by the same kind, or the
  source post of a link fix (data/fixes `url` when it differs from `target`).
- Interval: clustered by change week (CR1 standard error, Student t with G - 1 degrees of freedom; exact quantiles
  up to 30): units changed the same week share dates, controls and that week's shocks. Verdict "not enough data"
  under 20 pages or under 3 distinct change weeks.
- Row: `{"units", "mixed", "confounded", "waiting", "clicks"|"impressions"|"ai_referrals"|"ai_citations": {"n",
  "clusters", "effect" (mean log1p difference in differences), "ci95", "ci99", "effect_pct", "ci95_pct"}, "primary",
  "weeks" (change weeks of the primary metric), "halves" (mean effect of the earlier and the later change weeks),
  "verdict" (helps | no effect | hurts | not enough data | held | not judged), "why", "note" (hygiene), "switch" (why a
  hurting kind stayed on), "switched_off" (decision id)}`.
- Switch-off: `control.record("fix", "<domain>:<kind>", "disable", by="engine:impact", note=<JSON evidence>)`, then
  `control.apply_settings`; one owner-inbox message (owner_dm, module "impact"). Conditions, all: verdict hurts with
  3+ change weeks; the 99% interval's upper end below log(0.95); impressions not helped (95%); a "hurts" in
  `works_history` 6+ days earlier AND new evidence since (more units than then, or both `halves` at a 5%+ loss: the
  same units measured again add nothing); no evaluation hold; the site not paused and the run writing (not
  `--no-fix`); the kind in `impact.SWITCHABLE` (internal_links, internal_redirect, internal_404, meta_trim,
  faq_schema, duplicate_draft: the fixer's own per-page kinds), in `control.FIXES` and switched on for the site;
  never affiliate_rel (hygiene), prune_noindex/demand_draft (not judged), consolidate or refresh (owner's call); and
  no owner `enable` after an engine `disable` of the same switch.

## C15. Tier A content edits, previews and the drafts issue (December 2026, `aeo/modules/tier_a.py`)
- auto_fix kind `content_tier_a` (control.FIXES, functions/api FIXES, dashboard switch). sites.yaml
  `content_tier_a: {daily_cap: 3}` (pages per site per day; attempts that saved or tried to save count).
- `data/fixes/<domain>.json` records `fix: "content_tier_a"` (id `ta-<site>-<post id>-<YYYYMMDD>`) and
  `fix: "content_revert"` (id `tr-…`, `of: <ta id>`); shape in docs/control-and-refresh.md "Tier A". `result` in
  `live | saved | unverified | unconfirmed` means the edit is on the post; `saving` is settled on the next run
  (`reconcile`: `unconfirmed` or `interrupted`). Both kinds are engine saves for prune (`prune.ENGINE_FIXES`) and the
  3-day own-edit hold (`fixer.own_edits`).
- `data/tier_a/<domain>.json` (overwritten each run): `{"day", "candidates", "ymyl_pages", "picked": [{"url", "id",
  "result"}], "skipped": [{"url", "reason"}], "owner": [{"url", "refresh", "why"}], "sections": [{"url", "findings":
  [{"type": "empty_section | duplicate_heading | contradiction", …}]}], "held"?, "counts"}`. `held` is "site paused"
  only: a Google update hold (`updates.evaluation_hold`) does not stop Tier A (2026-12-09), whose edits add no fact
  and judge no traffic change; impact leaves edits made during a rollout out of its verdicts. The content listing
  (`quality.scan_content`) is read for Tier A once a week (`refresh._scan_stale`); Tier A re-reads each post before
  it writes.
- YMYL (`tier_a.is_ymyl(title, h1, url, categories, headings=, body=, summary=)` → `(bool, term)`) and product
  (`tier_a.is_product(title, h1, url, raw, summary)` → `(bool, why)`): deterministic keyword matches; a guarded page
  gets claim removals only, its summary becomes a refresh with `source: "tier a summary"`. Tier A owner drafts
  (`tier a summary`, `tier a claims`) count in `refresh.drafted_today` (`refresh.DRAFT_SOURCES`).
- Dates: Tier A saves and reverts pass `keep_modified` when the helper offers it and record `kept_modified`; both
  kinds are in `fixer.NON_SUBSTANTIVE`, so without the helper (or with `kept_modified: false`) they count in
  `fixer.moved_today` against `non_substantive_daily_cap`. `fixer.OWN_HELD` includes `saved` and `saving` (no same-day double save).
- `data/tier_a/<domain>-summaries.json`: `{<norm_url>: {"date", "url", "problem"}}`, summary attempts that failed their
  checks or found no room in today's drafts as an owner draft (no new attempt for 30 days).
- Claims: `tier_a.claim_plan(raw, title)` → `{"edits": [{"start", "end", "replacement", "sentences", "anchors",
  "paragraph_before", "paragraph_after", "paragraph_removed", "match" (the whole removed text), "hrefs"}], "why",
  "owner": [reasons]}`. A claim goes with its paragraph's cluster (own-figure companions, dependent sentences, a
  stranded question after, a lead-in before); a non-empty `owner` means nothing on the page publishes on its own and
  the edits become a refresh with `source: "tier a claims"` and ops `tier_a.owner_ops`: `{"op": "remove_sentences",
  "match", "paragraph_before", "sentences", "paragraph_after", "paragraph_removed", "required": true, "allow_drop"}`,
  applied by `tier_a.remove_sentences` (the same cut; the paragraph must still read `paragraph_before`, else `Stale`).
  Older drafts with `replace_paragraph` / `remove_paragraph` ops still apply as before. `plan.owner[].why` is
  `"claims need the owner"` or `"summary needs the owner"`. Tier A owner drafts are written after the refresh drafts
  (`tier_a.run(..., reserve=, deferred=)`, `tier_a.write_owner_drafts`).
- Previews: refresh records gain `preview_file` (`reports/<day>/previews/<id>.html`); the dashboard payload gains
  `preview_url`, `content_edits` and `drafts_issue` (docs/control-and-refresh.md "Dashboard data").
- `data/drafts/batches.json`: `{"batches": [{"issue", "date", "updated", "title", "items": [{"n", "id", "site", "url",
  "hash", "source", "listed", "state": "open | settled | changed (listed again below)"}]}]}` (last 60 issues).

## C16. Engine v7 (December 2026): merging (`aeo/modules/consolidate.py`, auto_fix kind `consolidate`)
Owner decision 2026-12-08 (chat): "merge, not just noindex, on the suppressed sites: fold thin and overlapping posts
into the strongest one on the topic, then redirect the old addresses; reversible like pruning."
- Switch: `consolidate` in a site's `auto_fix` or the dashboard switch (`control.FIXES`, the API's and the dashboard's
  FIXES). cli step `consolidate` runs in the morning chain after `fix` (its corpus sync) and `prune`, before `refresh`,
  whenever a site has the switch; `--no-fix` skips it. `python -m aeo consolidate [--apply]` runs it by hand (report
  only without `--apply`); `python -m aeo unmerge <old url> --site <domain>` undoes one merge.
- Sites: `data/indexation/<domain>.json` `rate` under 0.5 (prune's gate); WordPress posts only (never pages).
- Clusters (`consolidate.plan`): from the fixer's corpus cache (`aeo/corpus.py` VERSION 2: entries carry `heads`, the
  H2/H3 texts; an older cache is read again in full). A pair is one topic when the TF-IDF cosine of title x3 +
  headings x2 + prose is at least 0.40 and the titles share at least 0.5 of the heavier title's words (each word
  weighted log(1 + max(posts, 100) / titles holding it); template words weigh 0: every stem of a run of 3 title stems
  found in 3+ titles ("... What the Comparison Means and Where It Stops") and every stem in 10% of the titles (at least
  5); a site name after " | " is left out), or 0.4 when the pages' query sets (Search Console 28 days and the 28 before,
  Bing page queries; an old address redirecting to a page counts as the page) overlap 0.5 or more. Without that query
  overlap the prose alone (corpus paragraphs) must have TF-IDF cosine 0.55 or more, or 0.40 when one of the two pages
  has no traffic at all (0 Google clicks, 0 Bing clicks, 0 GA4 visits, 0 AI referrals: `no_traffic`) and the
  template-discounted title score is 0.7 or more (owner decision 2026-12-08); such a pair is marked `relaxed` and
  only its page without traffic may be the weak one. A list count ("7 ... Recipes" / "10 ... Recipes") is no item.
  Never one topic
  (`subject_problem`, in neither direction): titles whose model or item numbers differ, or only one of which names one
  (a general page never goes into a page on one item: "Angel Numbers" / "Angel Number 1212"); numbers right after a word
  ("Race 2", "Life Path 1 & 11"), model codes ("S23", "GPT-4") and years naming a model ("Ultraboost 2020") count,
  recent years (this year - 3 to next year) and list counts do not; an "X vs Y" (or "compared to") title whose every
  side the keeper's title does not name; a product review (title with "review", or a YMYL roundup) whose title words
  (review words and numbers left out) the other post's title does not hold at 0.8 (headings do not count: "Kinsta vs
  WPX" in a Kinsta review is no WPX review); a money or health (YMYL) title whose own words are not all in the keeper's
  title; two pages with 3+ queries each and none shared. Clusters are stars: pages strongest first, each takes
  up to 4 not yet taken pages directly similar to it (most similar first). Strength order: Google + Bing clicks
  (16-month history), inbound links (Bing's link report, v10), GA4 visits 90d + AI referrals, indexed (triage `indexed`, else URL Inspection PASS), Google
  impressions, internal inlinks (corpus links or the audit, the larger), words.
- A weak page merges only when every condition holds (else `why` in the plan): audit 200 and self-served; not the
  homepage, a trust or utility path (`prune.TRUST`, `prune.UTILITY_TYPES`), noindex (triage) or pruned; not the keeper
  of an earlier merge; published more than 180 days ago; not edited by the owner in 90 days (prune's engine-save
  explanation, plus this module's own keeper saves); no open refresh or decision; not in the homepage's navigation;
  `subject_problem` clear (above) in the weak -> keeper direction; thin (prune's rule: under 600 words or triage class
  thin / missing-no-known-value), or short enough that 70% of it can move (planned only up to 857 words; at the write
  the moved words must be 70% of the post's words, else nothing is written: a long page is never folded away);
  affiliate links only into a keeper
  with its own (the weak page's affiliate links are dropped with it, never moved); traffic none (prune's: 0 Google
  clicks, under 20 impressions over the stored history, 0 Bing clicks, 0 GA4 visits, 0 AI referrals) or small (at most
  10 Google clicks, 3 Bing clicks, 30 GA4 visits, 500 impressions, 0 AI referrals) when the keeper has 5x its clicks and
  visits and at least half of its queries also bring up the keeper; backlinks (v10, `link_direction`): a weak page
  with inbound links may merge (the 301 carries them to the keeper) but never into a keeper with fewer inbound links
  than it ("more inbound links than the keeper (W vs K, Bing)"), and an unknown count on either side leaves it
  ("backlinks not known"). The keeper must answer 200, self-canonical, not noindex, not blocked, and not edited by the
  owner in 90 days. Any `prune.load_evidence` blocker stops the site's writes, the Bing inbound-link report included
  (missing, incomplete or over 14 days old: C13.C).
- Content (`consolidate.prepare`): a weak top-level H2 section (not inside a container block) moves when no keeper
  heading shares 0.6 of its words, its text has TF-IDF cosine under 0.6 with every keeper section, it is not a closing
  or boilerplate section (conclusion, FAQ, sources, table of contents, disclosure, top picks, author bio, methodology),
  not a numbered list item ("2. Oatmeal"), and it keeps 40+ words
  after cleaning. Only `p`, `ul`, `ol`, `h3`, `h4`, rebuilt from their text with links (absolute; rel limited to
  nofollow/ugc/noopener/noreferrer; links to the keeper, the weak post or another weak post of the run unwrapped), bold,
  italics, code. Never images, tables, embeds, forms, shortcodes, plugin blocks, product/affiliate/callout boxes,
  affiliate or sponsored links, disclosures or reference lines (the element is left out). Sentences `quality.claims`
  flags (first-person money or result claims) are dropped; an element with markup holding one is left out whole. At
  most 3 sections and 600 words a merge. The sections go before the keeper's closing run of H2 sections, else before its last H2; a
  keeper with no top-level H2 takes nothing (redirect only). Every moved element carries the classes `aeo-merged` and
  `aeo-merge-<id>` (8 hex digits of the record id; a class, since Gutenberg keeps `className` and calls a core block
  with an unknown attribute invalid); Gutenberg keepers get block markup. The fixer's link passes never treat an
  `aeo-merged` paragraph as prose (`fixer._prose`), so nothing is added inside moved text. The keeper's own links to
  the weak post (prose; an engine Related line to it goes whole) are unwrapped in the same save, their text kept, and
  recorded (`unlinked`: 40 characters of context each side) so an undo puts them back; `fixer.rewrite_links` and the
  link pass also never map a link to the post that holds it. The words lived on the owner's site, so they are no new
  fact (owner decision).
- Redirect: helper version 4 feature `redirects` (`infra/wordpress/aeo-engine-helper.php`): option
  `aeo_engine_redirects` (not autoloaded) maps a path key (path without trailing slash, lower case; no query, nothing
  under wp-admin, wp-json, wp-content, wp-includes, feed; at most 300 characters; at most 2000 entries) to a post id.
  `template_redirect` priority 1 answers 301 (`wp_safe_redirect`) only when WordPress answers 404 for the path, only to a
  published post or page, never to the same path; the old path's `/feed/` (and `/feed/<type>/`), `/amp/`, `/page/N/` and
  `/comment-page-N/` go to the same post; the query string goes along. `GET /wp-json/aeo/v1/redirects`
  (edit_others_posts) lists; `POST {path, post_id}` (edit_others_posts and edit_post on the target; target published and
  not at the same path) adds and answers `{path, post_id, target}`; `DELETE ?path=` (edit_others_posts, and edit_post
  on the target while that post exists) removes. The engine never sends a path over 300 characters (the merge is
  skipped before any write). The Redirection plugin is detected and named in the reason, never written: the helper is
  the only mechanism. A 301 may be cached by browsers and CDNs: after an unmerge the old address answers 200 again at
  the origin at once, in caches only as they expire, so an unmerge is best-effort for visitors who saw the 301.
- Writes (`consolidate.merge_one`), only with the switch, `--apply` or autopilot, a WP_AUTH secret, the site not
  paused, no `updates.evaluation_hold`, the helper answering version 4 with `redirects`, the portfolio-growth
  validator passing the plan (`action_type: redirect`, P4, approval, historical review, equivalent intent, backup,
  rollback), no plan blocker, no unsettled `saving` record, at most 2 merges per site per day (`COUNTED` results dated
  that day) and one per keeper per run. For each: both posts found at their addresses (`WordPress.find`), both
  `publish` with WordPress links equal to the planned addresses; the sibling 3-day hold and own 3-day hold on both;
  WordPress `date_gmt` older than 180 days; `prune.owner_edit` (revisions) clear for both; the affiliate rule and
  `subject_problem` again on the fresh titles and content; keeper live (200, self-canonical, no noindex) and the weak
  address 200 naming the weak post id; the thin rule on the post's own words (thin, or 70% of them moving). Then: backups `backups/<domain>/<keeper id>-<day>-consolidate.json` (content,
  modified) and `<weak id>-<day>-consolidate.json` (status, slug, link, modified); the record written `saving`; keeper
  saved (a real edit, its modified date moves) and re-checked live (every moved heading shown); redirect added; weak
  post set to draft (`WordPress.set_status`, never trash or delete); old address (cache-busted, no follow) must answer
  301 to the keeper and the keeper 200 again. Any failure undoes (`_undo`), keeper first: the keeper is read fresh and
  this merge's elements are cut by their `aeo-merge-<id>` class (with their block comments, whatever was edited inside
  them since), the unwrapped links put back where their context is found (one that is not is noted, not fatal), and
  saved with `keep_modified` where the helper offers it. Refused (nothing else touched) when the keeper cannot be read,
  when elements of this merge are left after the cut, or when a moved heading is on the page without this merge's
  class; a keeper changed by WordPress beyond the moved part on the merge's own save gets its whole backup back only
  while its content still hashes as saved (`keeper_saved_sha`). Then the weak post's status and slug back and read
  back (kept as a draft while the keeper still holds its words); then the redirect removed (kept while the post is
  not published again, so the address never 404s). A save that raised and never landed leaves no element of this
  merge, so its undo is "nothing to do", never a false `restore_failed`. Undo results `reverted`, or `restore_failed`
  with an owner action. Publishing the post again goes through WordPress's REST status change, which fires the usual
  publish hooks (`transition_post_status`, `publish_post`): plugins that act on a first publication (social sharing,
  newsletters) usually check that and stay quiet, others may treat it as new; the engine has no quieter way that keeps
  WordPress's caches and slug handling. A run with `--apply` first settles `saving` records
  (`reconcile`: fully in place, keeper carrying this merge's class, and live -> `merged`; otherwise undone), then looks
  at every `merged` weak post (`watch`): one published again by someone else is recorded `owner_restored` with an
  owner action (its keeper still holds the moved sections; `aeo unmerge` takes them out) and never touched again. A
  pair undone twice (`reverted` / `restore_failed`) is not tried again: an owner action says so. Merged weak addresses
  are dropped from the corpus's remembered link answers (`forget_old`), so the fixer's next link resolution sees the
  301 and `internal_redirect` points links at the keeper. Every keeper save (the merge, its undo, an unmerge) is in
  `keeper_saves` as `{"day", "at" (modified time read back, when it moved), "moved"}`; `fixer.own_edits` holds the
  keeper 3 days from the latest, `coord` reports an `edit` claim per save day, and `prune.engine_saves` reads them
  (a kept-date save explains no date and no revision). `prune.select` never picks a keeper whose merge may still hold
  moved sections (`merged`, `saving`, `restore_failed`, `unmerge_partial`, `owner_restored`).
- Records `data/consolidate/<domain>.json` (list): `{"id", "date", "fix", "url" (the weak address), "keeper": {"url",
  "post_id", "kind"}, "weak": {"url", "post_id", "kind"}, "rule", "similarity": {"cosine", "title", "queries"},
  "query_share", "evidence": {"keeper": {...}, "weak": {...}} (google_clicks_16m, google_impressions, bing_clicks,
  ga4_visits_90d, ai_referrals, indexed, internal_inlinks, words, published, title, windows, inbound_links,
  backlinks), "backlinks": "weak <count> (Bing inbound links, <day>); keeper <count> (...)",
  "affiliate_links": {"weak", "keeper", "moved": 0}, "moved": [{"heading", "words", "left_out", "claims_dropped"}],
  "skipped_sections", "words_added", "weak_words", "content_note", "merge_id", "unlinked": [{"before", "old", "new",
  "after"}], "redirect": {"via", "path", "key", "post_id"}, "keeper_backup", "weak_backup", "weak_before": {"status",
  "slug", "link"}, "keeper_modified_before", "keeper_saves", "keeper_saved_sha", "keeper_restore", "steps"
  (keeper_save_sent, keeper_saved, keeper_save_raised, redirect_added, weak_status_sent, weak_drafted), "inserted"
  (for reading only; the undo cuts by class), "recheck", "undo": {"ok", "keeper", "weak", "redirect", "note"},
  "settled", "unmerged", "owner_restored", "result": merged | reverted | restore_failed | saving | deferred | skipped |
  unmerged | unmerge_partial | owner_restored, "detail"}` (skipped and deferred ones are reported, not stored). The
  day's plan (clusters, keepers, weak pages with evidence and reasons, blockers) is `data/consolidate/plans/<domain>.json`.
- `consolidate.unmerge` (`aeo unmerge`) takes the latest record `merged`, `saving`, `restore_failed`, `unmerge_partial`
  or `owner_restored` for the address and runs the same undo (an `owner_restored` post is left as the owner published
  it): `unmerged`, or `unmerge_partial` with an owner action.

## C19 Engine SEO titles and descriptions (`aeo/modules/seo_auto.py`, auto_fix kinds `seo_title`, `seo_description`; owner decision 2026-12-08)

- Step `seo-auto` (`python -m aeo seo-auto [--apply]`), in the morning chain after the fixer, prune and consolidate
  where a site has either kind switched on; writes only from the autopilot or `--apply`, never with `--no-fix`. Each
  kind is a fix switch of its own (control.FIXES, the control API, the dashboard's toggles) with a daily cap per site
  (`seo_title.daily_cap` / `seo_description.daily_cap` in sites.yaml, default 5 pages) and the reasons it acts on
  (`<kind>.reasons`, default all). Defaults since the review of 2026-12-09: `seo_title` off (the owner switches it on
  per site); `seo_description` on with `reasons: [missing]`.
- Candidates: Search Console page x query rows (data/search, 28 days, positions 1-20, branded queries left out: the
  brand written as one word or an owner brand term anywhere as a whole word, a brand written as ordinary words only as
  the whole query or with navigational words) and the crawler's audit. `no_query` and `ctr` need 50+ non-branded
  impressions at measured positions behind them; `missing` and `truncated` need 1+ page-level impression in the 28-day
  window (gsc_pages.csv, or any query row) or an indexed URL Inspection verdict (v15, C25.3). Reasons per field: `ctr` (100+ such impressions,
  fewer than half the expected clicks, 2+ short and Poisson P(X <= clicks | expected) < 0.05; expected = gsc's
  industry curve at the exact position times the site's own non-branded clicks / curve-expected clicks, shrunk toward
  1 by 20 clicks, at most 1, without the page itself; a site with under 5 such clicks gets no verdict: suppression,
  not a snippet problem), `missing`, `truncated` (a title over 60 characters only by its brand suffix; a description
  ending in an ellipsis; a long hand-set one is meta_trim's), `no_query` (the field lacks a word of the page's top
  non-branded query with 10+ impressions; a title never for a query that is the top query of two pages). Never: a
  page about the site or a utility or listing page (prune.TRUST, prune.UTILITY_TYPES, faq, blog, methodology,
  category, tag, archive), a page in any prune or consolidate record or plan that is not undone, skipped or failed, a
  page with an open or recent refresh, a page the owner gave a title or description (any `seo_meta` /
  `seo_meta_revert` record or a pending `seo_meta` decision), a field this module wrote within 90 days or that was
  ever reverted, a post the engine or a sibling saved within fixer.EDIT_HOLD_DAYS, a site that is paused, a title
  or a CTR/no-query description under an update hold (a description where none exists still runs then: it judges no
  traffic change; the plan says `update_hold`), a page whose SEO plugin field differs from what it serves, a page the live re-read finds noindex.
- Text: deterministic first. `compose_title`: with `no_query` the query's words as a heading (H1-H3) or a page
  sentence with no negation, myth, claim or hearsay writes them, a question only whole with its "?", capitals not
  kept, leading the current title or its leading part (the current title always stays; never the query alone), never
  on a YMYL or product page (tier_a.is_ymyl / is_product); `truncated`: only the brand suffix goes, and not when it is
  the site's consistent pattern; `missing`: the H1. `compose_description`: the page's first answer-like running-text
  sentence(s) about the page's topic (a content word of the H1, title or main query), 70-155 characters, never a
  disclaimer, disclosure (tier_a.disclosure), author line, breadcrumb, a sentence reporting or refuting a claim, a
  paragraph with a shortcode or "[", or the engine's own answer or summary block; a 156+ character sentence is cut
  at a clause end that drops no qualifier (but, only, unless, if...); a written description is never swapped for a
  page sentence. With a drafting provider (C3a), on pages that are neither YMYL nor product pages, a model proposal
  is used only when it passes `grounding_problem`. Every text, AI or not: no markup or ellipsis, no year or first
  person the current field lacks, tier_a.fact_problem (address, number, quantity with its unit, name, claim word,
  superlative, comparative all on the page), tier_a._new_facts; a description's every sentence restates one page
  sentence or two adjacent ones (tier_a._span_problem: same words in the page's order, the same negations on the same
  words), never one that reports, refutes or asks; a title's every part (the brand suffix aside) restates a heading,
  a part of the current title or a plain page sentence, a question only as the page asks it. No title or description
  equal or nearly equal (difflib 0.9) to another page's on the site, and no two titles led by the same phrase. The
  page's punctuation (dashes, quotes) is written as the page has it.
- Write: helper `seo_meta` with keep_modified only (no helper, no write), validate_plan first, a JSON backup
  `backups/<domain>/<id>-<day>-seo_auto.json` (`{"before", "after"}`), records `saving` before the write, a
  cache-busted live re-check; a page that stops answering 200 gets its fields back (`reverted`). A moved modified
  date stops the site for the day.
- Records in `data/fixes/<domain>.json`, one per field: `{"id" (shared by the fields of one write), "date", "at",
  "url", "fix": "seo_title" | "seo_description", "post_id", "kind", "result": saving | live | saved | unverified |
  unconfirmed | reverted | revert_failed | error, "detail", "before": {field}, "after": {field}, "served_before",
  "reasons", "how", "query", "impressions", "clicks", "expected_clicks", "drafted_by"?, "backup", "kept_modified",
  "reverted"?}`. impact.py measures them like any fixer kind and may switch a kind off (C14.W). `gsc.recent_seo_meta`
  counts them, so search-console-seo does not ask the owner to rewrite a field the engine just wrote.
- Undo: `aeo decide seo_meta_revert <url>` (seo_meta.revert) restores the fields of the newest engine write (records
  sharing its id and time) that still hold the engine's text (one changed since is left as it is; none left:
  result `skipped`) and marks them `reverted`; the module never writes that page's field again.
- Dry run without the WordPress login: nothing is listed for a site whose public REST index lacks the helper's
  `aeo/v1` route or whose home page has no Yoast or Rank Math mark (`waiting`). Record writes hold store.LOCK.
- The run's picks and skips with reasons: `data/seo_auto/<domain>.json` `{"day", "kinds", "picked": [{"url",
  "query", "gap", "changes": [{"kind", "before", "after", "reasons", "how"}], "result"?}], "skipped": [{"url",
  "kind"?, "reason"}], "stats", "counts", "stopped"?}`.
- Not built (measured 2026-12-08): alt text (47 images without alt over 16 posts on the six helper sites, every one
  with no caption or title attribute: only a file name, mostly hashes or Amazon/stock ids) and structured data (every
  sampled page already carries Article with author Person, WebPage, BreadcrumbList, WebSite and Organization from
  Yoast or the theme; micegoneguide's own markup has the same).

## C17. Engine v8 gates (December 2026)

### C17.A Owner edits judged by what a revision did (`aeo/revisions.py`, `prune.judge`, `prune.review_posts`)
- `revisions.prose_change(old_html, new_html) -> int`: visible words changed between two versions (inserted + deleted,
  a replaced run counting its longer side). Every visible word counts wherever it stands (paragraphs, headings, lists,
  tables, quotes, callouts, `<details>`, "Notes" sections, roundup items, classic text without `<p>`): who wrote a
  word cannot be told from where it stands, so the fixer's no-link zones are not used. Not counted: words inside an
  element whose start tag carries `fixer.BOX_MARK` (product boxes), shortcodes, a `<p>` of at most `CTA_MAX_WORDS`
  (12) words that is at least half affiliate-link text, and a written date (month + year, day month year, ISO,
  slashed: one token `#date`; a month name alone, "may", "march", is a word). Tokens: lower case, one apostrophe,
  outer punctuation off; numbers, prices and ratings stay as written and a changed one counts `NUMBER_WEIGHT` (3) words (9 changed numbers are an edit on their own); CJK text one token per
  character. So markup, links put on or taken off words, boxes, shortcodes, CTA lines, date refreshes, whitespace and
  entity spelling change nothing. `PROSE_MIN_WORDS = 25` (more than one average sentence).
- `prune.judge(wp, kind, id, state, saves, day) -> revisions.Verdict {"owner", "explained", "quiet", "words",
  "revisions"}`; `prune.owner_edit` returns `(owner, explanation)` from it. Reads `/<kind>/<id>/revisions` (context
  edit, `id,date_gmt`, 100) and, for each revision time within 90 days (one change per time, read from the newest
  revision of that time) and the one before it, `/<kind>/<id>/revisions/<rid>` (`content.rendered`, else `raw`).
  Every in-window revision enters a one-to-one matching with the engine saves that saved the post (`Save.revision`)
  near it (`_near`: 15 minutes with both times, else 1 day), the smallest change first, so a save that could explain
  either is spent on the quiet revision (a revision with 0 changed words prefers a save that writes no words). A
  revision that changed words (or whose change cannot be measured) is explained only by a save that writes words
  (`Save.content`: `CONTENT_FIXES` content_tier_a and content_revert, a merge's keeper save, a sibling save whose
  change is in `SIBLING_CONTENT` claims_rewritten, content_refreshed, restored, disclosure_added) or by a save stamped
  within 15 minutes of it (that revision is the save's own). The words of the unexplained ones add up: 25+ is an owner
  edit. Fail closed (an owner edit): the list unreadable, no revisions kept, 100+ revisions all within 90 days, the
  oldest kept revision inside the window (history trimmed), more than `MAX_TEXT_READS` (30) times to read, an
  unexplained revision whose text is unreadable, and a modified date with no revision within `SAME_TIME_S` (60 s) of
  it, unless a field-only engine save (`Save.revision` false) explains the date or the post's current `content.raw`
  equals the newest revision's (read with context edit; unreadable: an owner edit).
- Reviews `data/prune/revisions/<domain>.json`: `{norm url: {"url", "post_id", "kind", "modified_gmt", "checked",
  "owner_edit" (why, or ""), "explained"}}`, written by every write-time check (prune and consolidate) and by
  `prune.review_posts`. Planning (`prune.select`, `consolidate._owner_edited`) lets a recent modified date pass when a
  review of the same post found no owner edit at the same date (exact `modified_gmt` in consolidate; the same
  crawled day in prune, never a neighbouring day's); its pick says `modified_by: "revision check ..."` and `engine_edits.explained` counts
  `"revision check"`. Every write still judges the post again from WordPress.
- `prune.plan()["edit_review"]` (pages every other check but GA4 passes, the navigation included; empty when the
  navigation was not read or the site is blocked for another reason than GA4) and
  `consolidate.plan()["edit_review"]` (keepers and weak posts left by "owner edit"): with the site's WP_AUTH login, not
  paused, `prune.run` / `consolidate.run` call `prune.review_posts` (read-only; `REVIEW_CAP` 25 pages looked up a site
  and run, failed lookups and kept verdicts included, pages never judged first; a stored verdict for the post's
  current `modified_gmt` is not judged again) and plan again when one cleared.
  Results `revision_review: {"read", "cleared", "owner", "kept", "failed"}` and `edit_review` (count).

### C17.B Only GA4 properties sites.yaml configures (`aeo/searchdata.py`)
- `searchdata.configured_ga4(domain) -> [id] | None` (None: sites.yaml unreadable or the site not in it: nothing is
  filtered). `searchdata.current_meta(domain, meta, props=None)` returns meta.json as the configured properties see
  it: `ga4_properties` and `ga4_stream` keep configured ids (dropped when empty); an API (`source: api`) `ga4`,
  `ga4_affiliate` or `ga4_revenue` entry of a property no longer configured is dropped; `ga4_pages_90d` keeps configured
  ids in `properties`, `failed`, `forbidden`, `thresholded`, adds `not_asked` (configured, never asked: also in
  `failed`) and `complete` = every configured property read, none failed; with none configured it is dropped. Sibling
  copies (`source: github:...`) are left as they are. `searchdata.read_meta(domain)` = current_meta of the file.
- Readers: `searchdata.load` (doctor, geo, monetize, revenue through it; `ga4_affiliate.csv` is not read when its meta
  entry was dropped; `ai_referrals.csv` rows of other properties are left out), `searchdata.ai_stream`,
  `prune.load_evidence` (consolidate through it; a `not_asked` property blocks as "not asked yet"), `revenue.run`
  (a `ga4_revenue.json` of another property is treated as not pulled), the dashboard (`site._meta`, `site._ai_csv`).
- The pull: `pull_ga4` first rewrites meta.json through `drop_stale_ga4` (logged), even for a site with no property
  configured; `pull_ga4_pages_90d` is "fresh" only when its stored `properties` + `failed` equal the configured ids.

### C17.C The owner queue (`aeo/priority.py`, `aeo/store.py`, `aeo/control.py`, dashboard, `standup.py`)
- Duplicates. `store.add_action` also matches an open row of the same site and `source` whose words are the same
  (`store._key` of the text) under another key: one row, its `key` set to the newest key (the sweep, C6, checks this
  run's keys) and `last_seen` stamped. `priority.merge_duplicates(domain, day)` (in `priority.apply`) closes the
  younger of two such open rows: "duplicate of #<id> (same source, same words)"; the oldest takes the most recently
  seen twin's `last_seen` and `key` (the key its source reports now, so the sweep still finds it).
- Cross-site templates. `priority.group_key(r)` = `store.template_key(r)` = `"<source>|<text key>"`. Same words on
  several sites are one ask only when `store.site_free(rows)`: every row has the same non-empty `link` and that link
  is on none of their sites (a third party's page, as Amazon's Content Partners); asks without a link or with links
  on the sites (a sitemap's URLs, a page) depend on each site's own data and stay per site.
  `priority.mark_groups(rows, order)` (each `priority.apply`) writes `group` and `group_sites` (domains in sites.yaml
  order) on every open row of such a group open on 2+ sites, and clears both elsewhere and on closed rows. The
  dashboard shows one row per group (badge "N sites"); the Monday post names it once, in the post of the site whose
  row leads (`priority.group_lead`: the best-sorted in-focus row, else the best-sorted: a P1 on any site reaches a
  post), with "same ask on N more sites (...)". `store.close_group(id, day, evidence) -> int` closes the row and, for
  a site-free group, every open row of it on other sites: those carry `closed_with: <id>` and the evidence "done:
  closed with #<id> on <site> (<evidence>)", which `impact.CHANGE_CLOSE` does not read as a change to their pages and
  the Monday "done" count leaves out; `priority._keep_forever` keeps them as owner decisions. Used by `control.apply`
  (dashboard Done/Dismiss, issue-comment /done, /dismiss) and `aeo done <id>`.
- Expiry (separate from `store.sweep`, never a C6 source). `priority.EXPIRE_SOURCES` = {"publish-to-index":
  "publish-index", "entity audit": "entity", "lost-citation alert": "alert"} (source -> run step). These modules raise
  an ask when they see something and stamp `last_seen` when they see it again, but do not recompute all their
  findings, so the sweep may not close them. `priority.expire_events(domain, day)` (end of `priority.apply`) closes an
  open owner row (executor not auto or info) of such a source when it is not in the default view (`in_focus` false:
  never P1/P2, never valued), its action is not a blocker (`EXPIRE_NEVER`: restore HTTP, HTTP 4xx/5xx, noindex,
  canonical, robots; publish-index re-checks a page only when its lastmod changes, so its silence proves nothing
  there), its `last_seen` is `EXPIRE_DAYS` (7) or more days old, and the step finished `EXPIRE_RUNS` (3) clean runs on
  that site after that day (`data/runs/*.json` `steps.<step>.<domain>`, `priority.clean_run`): not failed, not
  skipped; publish-index with no `unverifiable` (bot wall), `pending_checks` or `recovery_pending` (its cap);
  entity with `unchecked` 0 (the run reports it since v8; a record without it is not clean); alert not skipped,
  except that a run skipped for "no engines" still judged the GA4 AI landing pages and is clean for those asks (key
  "ai landing loss ...") when `ai_losses` is not null, never for answer-engine asks (with no engines configured
  they do not expire). Evidence "expired: <source> has not raised it since <day>, over N clean runs of `<step>` ...".
  A daily step needs 7 days, a weekly one 3 weeks. Not expiring:
  C6 sources (the sweep closes them), quality (closes its own ask), refresh (the owner's obligations, C3), updates,
  indexation, crawler regressions, fix:*. Raised again later, the ask opens a new row.
  `priority.apply` returns `expired` and `groups` counts too.
- Default view. `priority.in_focus(r)`: doable (C11) and P1/P2, or `value` >= `FOCUS_MIN_VALUE` (1) in clicks/28d or
  ai_sessions/28d (a page count sizes the work, not its worth). The dashboard's "You decide or do" and Today's inbox
  list only those by default; "Show all (N more)" (`state.ownerAll`) lists the rest. The Monday post's "This week's
  priorities" lists only in-focus rows (up to 6) and ends with "+N more open, P3/P4 without a value: dashboard Inbox,
  "show all"". The daily "Do today" is unchanged (`priority.do_next`).

## C18. Engine v8 (December 2026): link throughput, index-aware impact, where redirecting addresses come from

### C18.A Link plan checked against the corpus (`aeo/modules/links.py`, `aeo/modules/fixer.py`)
- `fixer.post_summary` (the corpus cache entry, `aeo/corpus.py`) gains `"related": bool`: a Related line could go
  in the post now (a top-level paragraph of running text, no Related line yet). Entries cached before v8 lack it
  (unknown: treated as possible); no cache version bump.
- `links.site_corpus(domain, exclude, today)` reads that cache, read only (None without one or when older than
  14 days); `links.CorpusCheck` runs the fixer's cheap check (`fixer._may_hold`: an anchor as written, another word
  form, a two-word name in a post with relevance >= `fixer.STRONG`) per target, then the Related fallback (best post
  with relevance >= `fixer.RELATED_MIN`, `related` not False, no Related line in data/fixes). Room per post: 3 engine
  links minus the ones it has and the ones the plan gave it. On a suppressed site only posts with value count. The
  cheap filters (room, already linked, may_source, the phrases in the cached text) run first; only the posts left are
  scored, the Related fallback only for posts that can still reach `RELATED_MIN` (`CorpusCheck._above`: exact scores,
  max-score pruning). Synthetic 1,350 posts / 530 low-share targets: 35.7 s before, 14.8 s after.
- `data/links/<domain>.json` suggestions gain `"how": "anchor" | "related"` (anchor ones first) and, when the cache
  was read, the plan gains `"corpus"` (posts), `"checked"`, `"no_anchor"` (left out), `"anchor"`, `"related"`, `"cap"`.
  Sources of a corpus plan are the posts holding an anchor, best relevance first (or the one Related post).
- Index share under `links.LOW_SHARE` (0.5, data/indexation `rate`): `"low_share": true`, `"expanded"` (indexable
  sitemap articles of 300+ words Google has not indexed, added as `not indexed (in the sitemap)`, est_clicks 0), cap
  `MAX_TARGETS_LOW_SHARE` (150) with the cache (40 otherwise). `fixer.link_budget(site)` -> (20 link jobs per run,
  10 Related lines per day) there, (10, 3) elsewhere. One engine edit per post per run, 3 engine links per post and
  one Related line per post, ever, are unchanged. A Related-only job past the day's Related lines, or stopped by
  `non_substantive_daily_cap`, ends `"deferred"` ("waiting: today's Related lines are used up ...") and is tried again
  next run, never parked as skipped.
- Never a target (`links.held_back`, `"held_back"`: how many audit pages it holds): pages prune would noindex today
  (`prune.plan` picks and `waiting_for_ga4`, homepage navigation not read), pages whose newest prune record leaves
  them noindexed or mid-write (`links.prune_held`), and the weak post of a merge that is active (`consolidate.ACTIVE`)
  or in the day's merge plan (`links.merge_held`). The plan is weekly, prune and merges daily: `fixer.plan` drops a
  link job whose target `prune_held` or `merge_held` holds.

### C18.B Index and crawl reads, Bing weeks (`aeo/modules/impact.py`, `aeo/bingapi.py`)
- `data/impact/inspections/<domain>.json`: `{norm url: [[first_inspected, last_inspected, bucket, last_crawl], ...]}`
  from gsc_index.csv after every daily pull (`searchdata.pull`, so each 6-12 day inspection is kept, not only the
  newest row on a Monday) and each impact run; a new entry only when the bucket (indexation.bucket) or last_crawl
  changed; 12 kept per URL. `state_at(rows, d)` (None when a crawl may have happened between the log's inspections),
  `logged_after(rows, d)` and `seen_before(rows, d)` (pre-change information only).
- Each change in `data/impact/<domain>.json` gains `"index": {"before", "before_crawl", "after", "after_crawl",
  "crawled_since", "unreadable"}` (after = 14 days later; None until then or when the log cannot tell; `unreadable`
  true when the log has passed that day but cannot tell, because Google crawled again before the next inspection).
- `works[kind]["index"] = {"days": 14, "waiting", "unreadable", "no_control", "confounded", "mixed", "crawl": {...},
  "index": {...}}`, each
  `{"n", "clusters", "effect_pp", "ci95_pp", "verdict"}`: unit outcome (crawled in the 14 days; indexed by then, for
  pages not indexed before) minus the mean of 5+ matched unchanged pages (same before group and last-crawl age band),
  clustered by change week, the same 20 pages / 3 weeks minimum, update and mixed rules as the clicks read (a unit
  whose page had another kind of change in d - 28 .. d + 14 is `mixed`, left out). `waiting`: no logged inspection
  after d + 14 yet; `unreadable`: the log has passed it and cannot tell. Only an index "helps" keeps a hurting kind
  on (`switch`: "kept on: Google indexes the changed pages ... (est. +X pts, n=N)"); a crawl read never does (more
  crawling is what any edit does); nothing here switches a kind off.
- `bing_page_weekly.csv` (bingapi.pull_site): `page, week_start, clicks, impressions`, every GetPageStats bucket with
  a click or an impression (week_start = bucket date - 7). impact keys a bucket by the Monday of its last day.
  Metrics `bing_clicks`, `bing_impressions`; the verdict's metric (`primary`, `impact.pick_primary`) is the first of
  `PRIMARY_ORDER` (clicks, bing_clicks) with 20+ measured pages in 3+ change weeks, else impressions; the switch-off
  rules are the same for either, with that engine's impressions as the "impressions helped" check
  (`IMPRESSIONS_OF`: bing_clicks -> bing_impressions). `why` and the dashboard name the metric (`impact.LABELS`:
  "Google clicks", "Bing clicks", ...).
- `works_history` entries gain `"primary"`; a switch-off is confirmed only by an earlier "hurts" on the same metric
  (an entry without `primary`, from before v8, never confirms).

### C18.C Redirecting addresses (`aeo/modules/triage.py`)
- `data/triage/<domain>.json` gains `"redirects": {"total", "in_sitemap" (exact addresses of the crawl's sitemap
  list; None without it), "bing_last_crawl_only"}` and the post one line with them. On 2026-12-08 the triage
  "redirect" class held 542 (gearuptofit.com) and 717 (affiliatemarketingforsuccess.com) addresses, all from Bing's
  crawl issues: 0 were in the live sitemaps (every listed URL answered 200), and 23 of 24 sampled now answer 404
  (gearuptofit) or 410 (affiliatemarketingforsuccess): legacy product and old-slug pages Bing still remembers.

## C20. AI-answer intelligence (`aeo/engines.py`, `aeo/answer_text.py`, `aeo/modules/answers.py`, `aeo/modules/answer_intel.py`)

Every answer and every number derived from it is an **API observation**: the provider's developer API with web search
on (`engines.VIA` names the route per provider; `engines.OBSERVATION` is the sentence reports carry), never a reading of
the consumer ChatGPT, Claude, Gemini or Perplexity apps or of Google AI Overviews. No engine key is set in production
(2026-12-09): the tracker logs one line and writes nothing, and `answer-intel` returns `{"skipped": "no fresh answers"}`
without writing a file.

### C20.A Answer rows (`data/answers/<domain>/<date>.jsonl`, written by answers.py)
Fields added beside the existing ones (`named`, `cited` are kept and mean what they meant):

| field | type | meaning |
|---|---|---|
| `mentioned` | bool | == `named` (brand name or owned domain as a whole word, `brand_exclusions` removed) |
| `cited_urls` | [str] | the site's own cited URLs, each once, as cited |
| `recommended` / `recommended_by` | bool / `"list"`, `"sentence"`, `""` | answer_text's LIST or SENTENCE rule (module docstring); conservative: a negation or doubt word in the sentence means no |
| `position` | `{rank, of, citation, citations}` | rank: 1-based place of the first top-level list item naming the site (null when none), of: list items (0 when the answer has fewer than two); citation: 1-based place of the site's first URL among the distinct cited URLs (`clean_url`; null when not cited), citations: distinct cited URLs |
| `put_forward` | [{label, host, kind}] | up to 15 top-level list items; host "" when the item names no site; kind per `answer_text.platform` (`own`, `competitor`, `reddit`, `youtube`, `forum`, `review/directory`, `marketplace`, `reference`, `social`, `other`), "competitor" with host "" for a competitor named without a domain, "" when no site |
| `searches` | [str] or null | the engine's own web searches. OpenAI: `web_search_call.action.query` and `.queries` (search actions only); Gemini: `groundingMetadata.webSearchQueries`; Anthropic: `server_tool_use` blocks named `web_search`, `input.query`; Perplexity: none documented, read from an Agent item only when it carries `queries`/`query`, null otherwise and always on the Sonar fallback. null = not reported, [] = reported none |
| `country` / `location` | str / `"applied"`, `"ignored"`, "" | the panel question's ISO 3166-1 alpha-2 `country`; OpenAI and Anthropic get it as the web search tool's `user_location: {type: approximate, country}`; Gemini and Perplexity take no location and record "ignored" |
| `via` | str | `engines.VIA[provider]` |
| `citations[].spans` | [[start, end]] | where in the stored text the API tied the citation (OpenAI annotation indices, the Claude text block holding it, the Gemini support segment found in the text, Perplexity `[n]` markers); absent when the API says nothing |

Rows stored before these fields are read again by `answers.enrich` when answer_intel loads them; the dashboard counts
`recommended` and average rank only over rows that carry the field (never as "not recommended"). A question with a
country is its own call in the same-day dedupe (`norm_question + " @CC"`). Panel questions accept an optional
`country`; no existing panel was given one.

### C20.B `data/answer-intel/<domain>.json` (answer_intel.run, daily after the alert; step `answer-intel`)
Window: the last 28 days; fresh rows only (`answers.fresh`: never a cached copy), errors and empty answers left out.
`scope` = "discovery questions only (category + buyer); brand questions are never in a discovery rate", repeated on
every discovery block. Keys:

- `updated`, `window {start, end, days}`, `observation`, `scope`, `answers {fresh, discovery, brand}`.
- `visibility {scope, overall, engines: {e: {answers, mentioned, cited, recommended, ranked, avg_rank, avg_citation}}}`
  (discovery rows).
- `share_of_voice {scope, observation, overall, engines: {e: ...}}`, each `{answers, citations, domains: [{domain,
  kind, citations, share, answers, answer_rate}] (top 25), platforms: {kind: {citations, share, answers,
  answer_rate}}}`. A citation is a distinct URL (`clean_url`) in one answer; share = citations / all citations of the
  scope; a domain's kind is the most common kind of its citations (a review/listing path makes a URL review/directory).
  Competitors: configured `competitors` plus the comparison monitor's named entities that are domains.
- `fanout {scope, answers_with_searches, searches, distinct, recurring: [{search, variants, answers, engines,
  questions, verdict, page, impressions, why}], gaps, engines_not_reporting}`. Searches are grouped by their
  key-word stems (demand.stems_of); recurring = 2+ answers. verdict: "answered" (a matching Search Console query ranks
  a page top 10, or a page's title/H1/slug hold the stems (demand.COVERS), or a post's text is close (demand.COVER_COS
  with 50+ words)), "gap" (none; `page` is the nearest), "unknown" (no audit or corpus pages to judge: never a gap).
  impressions = matching Search Console queries (both share 2+ stems and one holds the other or they share 60%),
  null without Search Console data.
- `open_questions [{qid, question, monitor, engines, why, impressions, demand_basis, matched_queries, cited, date}]`
  (top 30): discovery questions whose latest fresh answer per engine recommends nothing that is a site, or only kinds
  in `answer_text.AGGREGATORS`, and never the site itself. Ranked by impressions (Search Console match; else the
  "search: N impressions" the question joined the panel with, `demand_basis` says which), unknown last.
- `accuracy {compared, note | answers, canonical, flags: [{field, said, canonical, claim, engines, questions, date,
  sources, basis, observation}]}`: brand rows only, latest per engine and question, against `entity.canonical(site)`
  (the entity audit's record; {} without an `entity:` block: `compared` false, nothing flagged). Rules in
  `answer_text.contradictions`; `basis` of `sources`: span | inline | marker | answer | none
  (`answer_text.claim_sources`).

### C20.C Actions, panel, demand, reports
- One owner action per distinct flag (field + what was said), source `answer accuracy`, key
  `answer accuracy <domain> <field> <said>`, text "trace and correct the source: ...", link = the likeliest source,
  at most 3 new per run. Event-style: never in `current_keys`; expired by `priority.expire_events`
  (`EXPIRE_SOURCES["answer accuracy"] = "answer-intel"`); valued as site-wide AI work (`AI_SOURCES`).
- `answer_intel.panel_candidates(site)`: up to two fan-out gaps of 3+ words, source "AI fan-out search, N answers
  (engines)", inserted after buyer notes and before Search Console candidates in the Wednesday panel refresh; the
  panel changes only on the owner's approval, as before.
- `answer_intel.annotate_briefs`: a demand brief whose stems match a recurring fan-out search gets `ai_fanout` and a
  brief line; never a brief of its own (fan-out has no measured demand).
- Labels: the lost-citation tally and the weekly "Tracked AI answers" line carry "API observations, not the consumer
  apps or AI Overviews"; the weekly report adds one share-of-voice line (discovery only) when the intel file covers the
  week's end; `reports/<day>/answer-intel-<domain>.md` opens with `OBSERVATION`.

### C20.D Dashboard payload (`aeo/site.py` `_answers`, `answers[<domain>]`)
- `engines[e][d7|d28]` adds `recommended`, `recommended_rate` (over rows carrying the field; null when none) and
  `avg_rank` (null when never ranked). Matrix cells add `recommended` (null for older rows), `rank`, `of`, `searches`
  (up to 6), `country`, `location`, `via`.
- `observation` (OBSERVATION) and `intel`: the C20.B file capped (domains 20, open questions 20, fan-out gaps 20,
  accuracy flags 20) or null before the module has written one. app.js builds it with text nodes only.

## C21. No-AI mode (owner decision 2026-12-09: no Anthropic, OpenAI, Gemini or Perplexity key)

### C21.A The setting (`sites.yaml` `ai:`, `aeo/config.py`, `aeo/llm.py`)
`ai: {provider: none|auto, decision: "<who, when>"}`. Missing block = `auto` (use whichever keys are set); any other
value is a load error. `Config.ai_off` is `provider == "none"`; `Config.ai_record()` is `{"provider", "off", "decision",
"label"}` with label `"not used (owner decision)"` when off. Every `Ctx` calls `llm.set_off(...)`, so for the run:
`llm.providers() == []`, `has_search()` False, `Drafter.available` False, `ask_with_search` raises before any request,
`Engine.available` False and `Config.live_engines == []`, whatever keys the environment carries. A key added later
changes nothing until the owner sets `provider: auto`.

### C21.B Steps (`aeo/cli.py` `AI_ONLY_STEPS`, `PARTLY_AI`)
`answers`, `answer-intel` and `hunt` return `{"not_used": "owner decision"}` after one log line
`<step>: not used (owner decision: sites.yaml ai.provider none)` and do no work. `alert`, `panel`, `compare`, `reddit`,
`refresh`, `demand`, `gsc`, `seo-auto` and `answerability` log one line `<step>: <AI part> not used (...); the rest runs`
and run their keyless part: alert keeps GA4 AI referrals (`skipped: "not used (owner decision)"`); panel proposes buyer
questions from Search Console (no quota line, `engines` 0); compare writes `data/comparison/<domain>.json`
`{"mode": "no_ai", "competitors": [], "pages": [{"url", "title", "modified", "stale", "impressions", "clicks",
"competitors"}]}` (the site's comparison/alternatives/review pages from the audit, stale after 90 days) and no action;
reddit lists threads with `draft: ""` (C21.E); refresh records `drafting: "not used (owner decision)"`; demand writes
briefs with `draft.skipped: "AI drafts not used (owner decision): briefs only"`; gsc makes no title/description
drafts. None of them raises an action.

### C21.C Doctor, dashboard, setup (`aeo/modules/doctor.py`, `aeo/site.py`, `infra/setup_secrets.py`)
`data/connections.json` gains `ai` (C21.A record); `drafting` gets `{"available": false, "providers": [], "mode": "none",
"not_used": "owner decision"}`. The doctor closes every open action whose text asks for an AI provider key
(`AI_KEY_ASK`), evidence `done: AI not used (owner decision, …)`. Dashboard payload: top-level `ai` (C21.A);
`setup.ai`; each AI key in `setup.items` carries `not_used: "not used (owner decision)"` and no command, and is never in
`setup.missing`; `setup.ai_connected` false; `unlock` has no `anthropic` step; `engines[].live` false. The app hides the
AI answers and Citation targets views, leads the AI group with AI visibility (GA4 AI-assistant sessions, Bing AI
Performance, AI-eligible pages and crawler access), and shows the comparison pages table. `setup_secrets.py` never asks
for an AI key (unless named with `--only`) and `--check` lists them as not used.

### C21.D Tier A quick answer (`aeo/modules/tier_a.py` `quick_answer`, auto_fix kind `content_tier_a`)
Under the setting the answer-first summary is extractive: 1-2 consecutive sentences copied verbatim from one eligible
paragraph of the post (Tier A's `_paragraphs`: no callout, box, quote, list, table, image, affiliate link, shortcode,
results section; never under a myth, disclaimer, author, product, review, price or sources heading), 6-45 words each,
at most `QUICK_MAX_WORDS` together, no first person, question, negation, myth, disclaimer, bio, aside about the page,
address, quotation, link or markup, the first not pointing back. The title/H1 must ask or imply a question
(`asks_question`). Chosen by the share of the question's content words (at least half, and 2 when it has 2+), the
page's top Search Console queries (`page_queries`), and place: it must stand early (the intro's first 3 paragraphs or
the first 2 of a section that asks the title's question or announces the answer, `QUICK_ANSWER_HEAD`) unless it
carries every word of the question. It is checked verbatim against its paragraph and with `grounding_problem(...,
min_sentences=1)` against that paragraph (a failure is a bug: nothing is written). The checks run on the
normalized text; what is placed is the same span in the page's own characters (curly quotes, dashes; inline tags
dropped), which normalizes back to the checked text. Placement, page-builder skips,
YMYL/product owner batch, daily cap, holds, backups, live re-check, keep_modified and revert are Tier A's. The edit is
`{"type": "summary_added", "after", "method": "extractive", "copied_from": {"paragraph", "section", "score",
"overlap", "sentences", "tested"}}`; no `drafted_by`. At most `QUICK_TRIES` (12) posts are read for it per site per run;
a page that already opens with an answer, or has no safe place, is recorded in the summary failures and not read again
for `SUMMARY_RETRY_DAYS`.

### C21.E Reddit without API access or AI (`aeo/modules/reddit.py`)
With no `REDDIT_CLIENT_ID/SECRET`, one read of `https://www.reddit.com/r/<sub+sub>/new.json?limit=100` per site (the
site's subreddits plus cited ones, at most 6), `PUBLIC_GAP_S` 6.5 s apart, `PUBLIC_MAX` 12 per run, User-Agent
`python:aeo-engine:1.0 (read-only research of public threads; never posts)`, no redirects. 429 stops it for the run;
401/403 writes `data/reddit/public.json` `{"blocked": "<day>", "why"}` and it is tried again after
`PUBLIC_RETRY_DAYS` (7). Threads from the last 24 h (not NSFW, stickied, locked or a megathread) that ask for a
recommendation or match the site's terms (`terms`: the panel's buyer questions, top Search Console queries, topics)
are ranked (recommendation 4, buyer question/query 3 or topic 2, cited subreddit 1, question title 1); the top 3 are
listed with `matches`. Under the no-AI setting `draft` is `""` and the post says "write the reply yourself".

## C22. Fix step time (engine v12, `aeo/modules/fixer.py`, `aeo/http.py`, `aeo/wp.py`, `aeo/corpus.py`)
Measured on 2026-12-09 (sites one after another): affiliatemarketingforsuccess.com 1,071 s (corpus full read 119, link
checks 195, planning reads 88, 28 saves 286 of which 56 s pauses, live check 377 with 3 pages timing out 3 times),
mysticaldigits.com 480 s (32 saves 326 of which 256 s is its `fix_pause: 8`). What changed, no safety rule relaxed:
- Per site `FIX_BUDGET` 480 s (fixer time). No save starts after `FIX_BUDGET - RECHECK_RESERVE` (120 s): its records
  are `deferred`, detail "time budget: …; tried again next run", not written to data/fixes (the next run plans them
  again), counted in the run's `budget_deferred`. The cut-off is checked before each job is planned too: past it a job
  is deferred without being read. Every save made is still read again just before it, backed up, replayed, and
  live-checked; the live check always has `RECHECK_RESERVE` from its start, and `recheck_stored` may start GETs until
  `STORED_FLOOR` (30 s) after the budget, so a site that keeps overrunning still gets its earlier saves checked.
- Read-only link checks (resolution, final pages) stop starting new requests after `LINK_CHECK_BUDGET` 180 s (or the
  save cut-off): what is left is not remembered, so the next run asks it first (`links_checked.left`, `finals_left`); a
  post whose final pages were not all fetched takes no internal_redirect job that run.
- Final pages: only of posts that can take a job (not waiting, not held: a post this engine or a sibling saved lately
  takes no job and no place under `max_fixes_per_run`, `held_posts`), most fixable links first, until the cap is
  certain (the jobs kept are the ones fetching all would keep, ties by corpus order). A "cannot take links" answer
  (`fixer.FINAL_KEPT`: canonical not itself, off the site, query string, homepage) is noted on the address's `checked`
  entry as `final_seen`; when a later run gives the same answer it becomes `final_no` and stands in for the fetch while
  the 301/308 is remembered (re-resolving forgets both; an answer that allows a fix drops them). "The final address is
  not a published post or page" is never remembered: it rests on that run's post list. An answer that allows a fix is
  fetched every run (`finals_fetched`, `finals_remembered`).
- `links_checked` gains `finals_fetched`, `finals_remembered`, `finals_left`, `held_posts`; the run's fix entry gains
  `timing` {corpus, links, plan, saves, recheck, stored (s), plan_reads} and `budget_deferred`.
- Planning reads: a job's post is taken from the corpus (also for address-only jobs) and planned on its raw content
  when the corpus read it this run; others are read `link_workers(site)` at a time before the planning loop
  (`Batcher.prefetch`). `save_batch` still reads every post again just before its save.
- Saves: `max(POLITE_PAUSE, fix_pause)` between the end of one save and the start of the next (also after a save that
  raised); none after the last.
- Live check (`recheck`) and `recheck_stored`: `link_workers(site)` at a time (≤ the site's `concurrency`); every
  save is fetched once; retries stop at the deadline (`http.retry_budget`: no backoff that would end past it). Today's
  `unverified` records of earlier runs are looked at again the same day once `UNVERIFIED_AGE` (2 h) has passed since
  their `at`; one without `at` waits for the next day.
- WordPress reads ask `_fields=…,title.raw,content.raw` (WordPress then skips rendering `the_content`); a full corpus
  read takes its listing pages `read_workers` (= link_workers) at a time, one after another when that is 2 or less
  (a slow server); every listing page is asked once more after a timeout, a lost connection or a 429/5xx before the
  read fails (401/403 never). A thread other than the client's own reads through a `requests.Session` of its own
  (`WordPress._http`: same headers, auth, cookies). `corpus.load_checked` keeps the `checked`
  map across a cache format change (2026-12-09 lost it and re-asked 378 addresses).
- `http.pmap(…, until, clock, missing)` starts no item after `until` (those come back `missing`); every call runs in a
  copy of the caller's context.


## C23. Engine v13 (December 2026): slot retries, control fails closed, write outcomes, Next 5

- **Slot completion** (`aeo/wake.py` `record_done`, `slot_due`; `cli.resolve_slot` shares them): a slot is done only
  when `data/runs/<day>-<slot>.json` exists and lists no failure (`errors`, or for an older record the `failed` marks
  in `steps`, `wake.failures`). A record with failures is due again at the next wake-up while
  `data/runs/attempts/<day>-<slot>.json` `n` < `MAX_TRIES` (2); after the last attempt the slot is over for the day.
  `slot_due(…, ran)` never offers a slot twice in one job; a morning that ran (and failed) in this job lets the
  afternoon follow (publish-to-index needs the morning to have run, not to have succeeded), and the next wake-up
  retries the morning. Explicit `--slot` and `--site` runs never chain. An owner's explicit run after the day's
  attempts (`n` > `MAX_TRIES`) runs the whole slot afresh.
- **Retry** (`cli._resume_base`, `_retry_plan`, `_execute(resume=…)`): the next attempt continues from the record (or,
  when a stopped run left none, from the checkpoint `data/runs/checkpoints/<day>-<slot>.json`, written after every
  step and removed once the record is written; `housekeeping` deletes a leftover once its day has passed or its
  attempts are used up; the Run step has `timeout-minutes: 110` so the always() steps still commit it). `control` always runs first; a step that completed is not
  repeated (its result is kept); a step that failed as a whole runs again; a step that failed on some sites runs again
  for those sites only and the new site results replace theirs. The record gains `attempt`, `resumed_from`
  (`record` | `checkpoint`), `retried` (`[{step, sites}]`, `sites` empty = the whole step) and `retry_step_seconds`
  (`step_seconds` keeps the first attempt's wall times). A step an earlier attempt ran that this attempt's chain leaves
  out (a fix switched off since, `--no-fix`) keeps its earlier result, failures included, and is listed in `carried`.
  A failed site the control step has paused since becomes `{"skipped": "site paused"}`; any other missing site keeps
  its failure. After the last attempt with failures the record carries
  `stayed_failed` and `data/runlog.jsonl` gets a `module: "autopilot"`, `site: "portfolio"` line naming them; an
  earlier failed attempt logs what the next wake-up re-runs.
- **Idempotent writes on retry**: the fixer records each save in `data/fixes/<domain>.json` the moment it is sent
  (`fixer.journal`, tagged `journal: <day>-<hex>`): a `saving` entry just before the request (`journal_intent`),
  replaced by the result; the run's final write replaces its tagged copies. A step that raises or is stopped during
  or after a save holds the post (`OWN_HELD`) and plans nothing for it again. prune, consolidate,
  Tier A and seo_auto already write a `saving` record before their save.
- **Control fails closed** (`cli.LIVE_WRITES`): when `control.apply` or `control.apply_settings` raises, or
  `control/settings.json` exists but is not a JSON object (`control.SettingsUnreadable`; it never reads as "nothing
  paused" and is never written over), every step that writes to a live site or a third party is skipped for the run
  with `{"skipped": "control failed", "error": "skipped: control failed: <what to repair>", "failed": true}`: `fix`,
  `prune`, `consolidate`, `seo-auto` and `bing-submit` (Bing URL Submission). `refresh` (publishing and Tier A),
  `demand` (WordPress drafts) and `publish-index` (IndexNow) run their read-only part with writes off
  (`cli.READ_ONLY_WHEN_FAILED`) and are still marked failed. `impact` measures but records no switch-off. Read-only
  steps run. The run is failed, so the retry runs control and then the writes. With the settings unreadable,
  `control.apply` applies and marks nothing (every decision stays pending), `aeo decide` and comment decisions are
  recorded and wait (`control.RECORDED_WAITING`), and a forward `aeo helper` install refuses; the owner undo commands
  (`cli.UNDO_COMMANDS`: `unlink`, `revert-content`, `unprune`, `unmerge`) and the helper's inspect/probe/isolate/
  reactivate still run.
- **Write outcomes**: saved (sent, not seen live), live (seen on a cache-bypassing fetch: `fixer.busted`, also for the
  refresh re-check since v13; `refresh.recheck_saved` looks once a day, for 14 days, at a refresh saved but not seen
  live, from the `expect` snippets it kept, and turns the record and its `data/fixes` row `live`), failed/error, unverified/unknown (`unverified`, `unconfirmed`, `saving`,
  `interrupted`), deferred, skipped. A refresh record's `status: "published"` means saved to WordPress; only
  `result.status == "live"` is published. The refresh run summary's `published` counts live ones (`saved` counts every
  save, `unverified` those the re-check could not read); `data/fixes` keeps `unverified` as found. The dashboard's
  activity has `refreshes_published` (live) and `refreshes_saved` (saved or unverified; the tile reads "Refreshes
  live (N saved, not seen live)"); refresh badges say "saved, not seen live" / "saved, unverified". seo_auto's `written` counts saves that went
  through (`fixer.APPLIED`) and `live` the ones seen live. A Tier A undo is `live` only when the restored text shows on
  the page, else `saved`. A refresh "already in the post" (`saved: false`) is no change for impact.
- **Next 5** (dashboard Today): `openActions` minus info rows (held and done rows are never open actions), one row per
  template group, P1/P2 and valued rows (`in_focus`) first, then `priority.sort_key` order; each row shows evidence
  (`evidence`, else `basis`), est. value with confidence or "unvalued", who executes it (engine for `executor: auto`,
  the owner for `owner`) and its state (open since, or a decision sent).
- **Wording**: the suppression watch items state the observation and the hypothesis apart
  (`indexation.CAUSE_HYPOTHESIS`; the Search Console checks paragraph of C12).

## C24. Engine v14 (December 2026): the owner queue routed to the engine

The owner does not work through to-do lists: an open row the owner must read is a failure of automation unless only
a person can do it. `aeo/routing.py` decides, every standup (`priority.apply`), who does each open row and which rows
are one; every decision is written to the row's `route` with its reason. Nothing here touches the network.

- **A. Fix kinds** (`routing.kind_of`; `priority.fix_kind` calls it): publish-to-index "shorten the title" →
  `seo_title`, "add a meta description" → `seo_description`, "shorten the meta description" → `meta_trim`, "fix N
  broken internal link(s)" → `internal_404` (before v14 all four were "seo_meta", a kind no site has, so every row
  was the owner's); `index:discovery` and `index:stale_verdicts` → `internal_links`; `index:concentrate` →
  `prune_noindex` (or `consolidate`); triage's "301-merge" → `consolidate`; `seo:template` → `seo_title`. A row is
  `auto` where the kind is in the site's `auto_fix` and the fixer reached the site (`priority.fixer_ready`). It is
  `info` (owner `watch`) when the engine already did what it may: prune and consolidate both ran and their gates
  passed 0 pages (`routing.gate_watch`: the route names the gate counts, e.g. "edited within 90 days 30"; the gates
  are never loosened), or the fixer judged every page of the row and left it (`routing.fixer_verdict`: a meta
  description that already fits; one meta_trim could not cut goes to `seo_description`). A kind that needs the AEO
  helper on a site whose last fix run did not keep dates routes `owner` with route "helper: …" (see H).
- **B. Pages about the site** (`publish_index.page_type`, `applies`): the home page, listings (`/blog/`,
  `/blog-articles/`, …, and top-level hubs whose structured data is a CollectionPage or an ItemList without an article
  type), tools (the tool word ends the last segment and the structured data has no article type: `/promptgrade/`,
  calculators), trust and utility pages (`prune.TRUST`, `prune.UTILITY_TYPES`, methodology pages) are never asked
  Article schema, og:image, one H1 or the brand in the title; trust and utility pages are not asked for a meta
  description or to drop noindex (the home page and listings are asked for a description). Indexability, title length,
  broken links and GPTBot access are asked everywhere. An open row whose every page is about the site closes even
  when no check of its pages is on file (`reconcile_rows`).
- **C. Entity names** (`entity.brand_key`, `same_brand`): names compare without case, spaces and punctuation against
  `brand_names`, `name`, the domain and the domain without its suffix ("Gear Up to Fit" = "GearUpToFit",
  "MysticalDigits.com" = "Mystical Digits"). A Person publisher is a valid choice: reported with status `info`, never
  an ask. Open name/publisher rows of those kinds close (`routing.close_brand_spellings`). The entity run reports
  `unchecked` (so `priority.clean_run` judges it) and opts into the C6 sweep: `current_keys["entity audit"]` lists
  every current ask, and an open row about a surface the run could not read is reported as current (kept), so the
  sweep closes per surface.
- **D. The noindexed-post population** (`index:noindex_live`, `triage:noindex` "lift noindex",
  `bing:bing_outside_sitemap`) is one `group:noindex` row per site (H). "410 them, or keep them noindexed" on posts
  already noindexed is `info` (keeping them costs nothing; triage is report-only). Where triage found none worth
  lifting, `index:noindex_live` is `info` with triage's counts. Triage's `merge_301` pairs
  (`consolidate.triage_twins`) are scored by consolidate as candidates even when they share no top term; they pass or
  fail by exactly the same gates (`similar_pairs(extra=…)`; the run result reports `triage_twins`).
- **E. seo_title on** for the helper sites with `reasons: [missing, truncated]` (`seo_description` the same). It was
  off only by the review default of f49fe35; the owner's 2026-12-08 decision (no-new-facts edits publish without a
  fact check) covers it. Both reasons judge no traffic change, so they run during Google update holds
  (`seo_auto.HOLD_SAFE`); `no_query` and `ctr` stay off and held. A description over 160 characters that meta_trim
  left ("no hand-set description", "no sentence or clause end": `seo_auto.meta_trim_left`) counts as `truncated`.
  Caps (5 a site a day per kind), backup, live re-check and `seo_meta_revert` are unchanged.
- **F. Stale rows** (`routing.close_stale`, run by every standup): the WP_AUTH ask closes once the fixer writes to the
  site and the latest refresh run had nothing waiting; publish-to-index rows are judged by their own pages
  (`publish_index.reconcile_rows`, J); a kind publish-index no longer checks (`RETIRED_KINDS`: llms.txt, FAQ schema)
  closes; a crawler `sitemap_drop` row closes once every stored example is back in the sitemap or out of it on
  purpose (`crawler.drop_desired`: a trust or utility page, a page the engine noindexed or merged, or a stored crawl
  of it answering 404/410, a redirect or noindex). A utility URL leaving the sitemap is what
  `index:utility_in_sitemap` asks for, so the crawler no longer raises it as a regression. A dropped page with no
  stored crawl row is re-tested by the crawler's next run (`retest_open` fetches it); a live indexable page out of
  the sitemap stays a regression.
- **G. Approved SEO fields without a fact check** (`refresh.grounded_seo_meta`, in the refresh step with `--apply`,
  never at import): each field must pass `seo_meta.check` and `seo_auto.grounding_problem` against the published
  post (WordPress's rendered content read logged in, else the public REST copy), the field must still hold what it
  held when the refresh was drafted (never over a hand-set value), and it is written through the helper's seo_meta
  with the date kept, a backup (`<id>-<day>-seo_meta.json`) and a live re-check, recorded in `data/fixes` as fix
  `seo_meta` by `engine`. It waits (both fields or neither; evidence "waits: …", the row stays `auto`) while the post
  is in another engine's or its own `EDIT_HOLD_DAYS`, while a Google update hold is on for a field that is not missing
  or cut off (`seo_auto.hold_safe`), and once the day's `seo_title`/`seo_description` cap is used (the write counts
  against it). A refused field keeps the paste row, with "not written by the engine: <why>" in its evidence; a re-raise
  with nothing tried keeps the last note. Routing makes a refused row the owner's, and a paste row `auto` only when
  the latest applying refresh run found the helper's seo_meta (`helper_seo_meta: true` in its run record).
- **H. Watch rows and groups** (`routing.INFO_SOURCES`, `routing.regroup`): `bing:bing_bloat` (running totals),
  `index:utility_in_sitemap` (est. 0 clicks, protected pages), `index:sitemap_stale` and `index:sitemap_errors` are
  `info`. Groups: `monetization` (page ideas), `content` (seo:questions, striking, video, gsc:*, and refresh/update
  rows asking for first-hand evidence or a self-assessment; held members count and stay held, and the group is held
  only when all are), `helper` (rows whose kind needs the AEO helper on a site without it, `seo:template` included),
  `noindex` (D), one row per site; `bulk-dates` (quality's "stop bulk date changes") is one watch row for all sites.
  A group row has `source` "group:<name>", `members` (ids), `member_rows` (id, action, link, priority, value, …) and
  the members' list in its evidence; it takes the best member's priority and value. Each member stays open with
  `grouped_into` (the group's id) and owner `grouped`, and leaves every to-do view (`priority.doable`); nothing is
  deleted. A group with fewer than two open members dissolves: its row closes with the reason and the members return
  to the owner. The dashboard (`app.js` `membersList`, text nodes only, CSP unchanged) lists the members under the
  group row in Next 5 and the Actions table and never lists a member as its own to-do. `member_since` records the
  day each member joined: an owner decision on the group row closes the members it showed at the decision's time
  (`store.close_group(decided_at=)`), never one that joined later. Counts of open actions (dashboard summary, master
  docs) count a group once (`store.countable`). A `seo_title`/`seo_description` row is `auto` only when seo_auto's own
  gates take every page of it (`routing.seo_takes`), otherwise the owner's with the count it takes. A lost AI landing
  page the engine could not judge (bot wall, no answer) keeps the owner's row with that note, once.
- **I. The engine's own read-only checks** instead of asks: affiliate-link liveness on zero-click pages
  (`monetize.link_liveness`: GET the page, HEAD — GET when HEAD is refused — each affiliate link, at most 8 a page and
  5 pages a run, one at a time with a 1 s pause; a dead link becomes "replace the N dead affiliate link(s)"); the GA4
  Outbound clicks setting through the Admin API with the read-only service account (`outbound_clicks_setting`; when it
  cannot be read the row is a watch item with impact 0, never an ask); a lost AI landing page with nothing known wrong
  (`lost_citation.page_check`: as Googlebot and GPTBot, status, noindex, readable text; fine → watched in
  `data/alerts/<domain>-ai-landing-watch.json` and the row closes, a problem → an `Eng` fix); the update before/after
  page list (`updates.site_impact` measures it; `routing.reword_update_rows` gives older rows the engine's list and
  leaves only the self-assessment); `index:stale_verdicts` pages are link-plan targets whatever their length
  (`links.plan`), never a date change.
- **J. Rows take their source's current words** (`store.add_action`, `store.refresh_row`): a row raised again on or
  after its `last_seen` day takes the new action text, evidence, link and `urls`; the old values go to `history`
  (newest last, 10 kept). publish-index raises one row per kind (every kind, not the top 4) with its pages in `urls`,
  re-checks the pages of open rows every `RECHECK_DAYS` (3; at most 20 a run, Changelog "rechecked"), and
  `reconcile_rows` keeps on each row the pages whose latest check (or a newer crawl row) still lists its kind; none
  left → closed with the evidence. publish-to-index is no longer in `priority.EXPIRE_SOURCES`.
- **K. Fixer outcomes**: `recheck_stored` re-checks a save left `saved`/`unverified` once a day for
  `RECHECK_SAVED_DAYS` (14) days, least recently checked first (it was once, ever); when the public page is walled
  for the runner (a bot challenge or 401/403/429, `WALL_STATUS`: plantastichaven's Cloudflare answers 403), a body
  fix (`BODY_FIXES`) is confirmed in WordPress's rendered content of the post read logged in (`WordPress.rendered`,
  published posts only; `verified_by: rest_rendered`); a real error (5xx, 404, no answer) is the page's state and is
  never sent there. SEO fields are judged on the public page only. A save older than 14 days that was never
  re-checked gets one look. The run result says `plan_only` for a run without `--apply` and `held` for posts
  waiting out `EDIT_HOLD_DAYS` (`fixer.run_notes`): the 2026-12-09 14:45 "planned 133, applied 0" was a plan-only
  dispatch (no data/fixes write, no backup in its commit), not holds. A skipped internal link says why no Related line
  went in (`fixer.related_note`: posts at `RELATED_MIN` and what refused each, the best relevance); `RELATED_MIN` is
  unchanged until those numbers show a safe lower bound.

## C25. Engine v15 (December 2026): fixes from the first v12–v14 production run

The audit of data/runs/2026-12-10-morning.json (1342 s, half of 12-09's 2725 s) found seven defects. Each part below
is pinned by tests/test_v15.py; the numbers are measured on the committed data of 2026-12-10 without the network.

- **1. The engine's own Related line is copy, never chrome** (`aeo/page.py` `_chrome_kind`, `ENGINE_CLASS`,
  `RELATED_CLASS`; `Page.content_links`; `fixer.visible`). `RELATED_CLASS` used to sit inside `CHROME_CLASS` and
  matched "related" anywhere in a class, so the engine's `aeo-related` paragraph was stripped before links were
  collected and every Related-line save stayed `saved`. Classes and ids starting `aeo-` are never chrome or a
  related box. A related-posts plugin box (`related`, `relpost`, `yarpp`, `rp4wp` anywhere in a class or id) stays
  out of the copy (words, intro, answerability) and, since review R5, out of the link graph too (`related_links`);
  chrome proper (menus, sidebars, share bars, comments, `nav`/`header`/`footer`/`aside`) is unchanged.
  `fixer.visible` for `internal_links` reads `content_links` (the copy only, the engine line included): a link only in a
  menu or a related box is never "live". Rebuilt from their backups, all 66 stored Related-line records (59 `saved`,
  5 `unverified`, 2 `live`) now show the link to the parse and to the link graph; the old parse showed none.
  `recheck_stored` turns them live on its next daily pass (14-day window).
- **2. Owner fix switches are deltas** (`aeo/control.py` `settings`, `deltas`, `legacy_deltas`, `effective`,
  `apply_settings`, `_switch`; `aeo/site.py`). `control/settings.json` `fixes` holds
  `{"<domain>": {"enable": [...], "disable": [...]}}`; the effective list is sites.yaml's (or the global default)
  minus the disables plus the enables, so a kind added to sites.yaml reaches the site and an owner disable still wins
  over sites.yaml. A switch moves its kind from the other side. A pre-v15 entry (a whole list) is read as deltas:
  every kind the decision log switched for that site (an applied `fix` decision) keeps its newest decision; a kind
  in the stored list that the current sites.yaml lacks is an enable; a sites.yaml kind the stored list lacks is
  sites.yaml's (the old `_switch` wrote "sites.yaml at that moment plus the decision", so a missing kind was added to
  sites.yaml later) unless the log disabled it. A list with no logged fix decision for the site was written by hand:
  it keeps its pre-v15 meaning, every sites.yaml kind it lacks is a disable. The committed settings were migrated:
  plantastichaven.com (the only entry; the owner enabled `internal_links` on 2026-12-04) is `{"enable":
  ["internal_links"], "disable": []}` and gets back `seo_title`, `seo_description`, `content_tier_a`, `demand_draft`
  and `internal_404`. The dashboard shows the effective list.
- **3. seo-auto takes a missing or cut-off field on any page Google shows** (`seo_auto.candidates`, `_seen`,
  `waiting_reason`; `routing.seo_takes`). C24 rows `missing`/`truncated` need 1+ page-level impression in the 28-day
  window or an indexed URL Inspection verdict; `no_query`/`ctr` keep 50+ non-branded measured impressions. The
  5-per-kind-per-day cap, the 90-day re-edit guard, the owner-set guard, holds (missing/truncated allowed during a
  hold), backups and the live re-check are unchanged. "waiting" names exactly what the site lacks (the helper
  answering, its `seo_meta` or `keep_modified` feature, Yoast/Rank Math). A publish-index "shorten the title" row
  states how many pages seo_title takes and the gate that stops each of the rest. On the committed data: 32 pages
  qualify (1 before), 16 of them on sites with the kinds on; the daily cap spreads them.
- **4. Tier A remembers a post with no removable claim** (`tier_a.no_claim_memory`, `remember_no_claim`,
  `current_versions`, `claim_plan`). `data/tier_a/<domain>-no-claims.json`: norm url → date, modified, content hash,
  why, `CLAIM_RULES`. A remembered post is left out while this run's content-scan listing (`quality.fetch_posts`, now
  with `modified`) or a corpus cache synced the same day shows the same modified date (and hash), for at most
  `NO_CLAIM_DAYS` (30); otherwise it is read (review follow-up R1). `claim_plan` always says why it removes
  nothing (no first-person money claim; claims only where Tier A never cuts; cannot be cut cleanly). A summary-only
  page whose audit title and H1 ask no question is not read. The refresh record carries `timing` (its phases, Tier A included)
  and `tier_a_timing` (select, reads, plan, writes, posts_read, seconds). The 78 claim reads of 2026-12-10 (gearuptofit,
  affiliatemarketingforsuccess) happen once, not every morning.
- **5. The fix run record says why** (`fixer.outcome_notes`, `related_parked`, `link_job`). Each site's fix result
  has `outcomes` (count per result other than live/saved/unverified/unconfirmed; planned = applied + outcomes) and
  `reasons` (the 3 most common per skipped/deferred/error, addresses, dates and ids replaced). An internal-link skip
  with no anchor phrase in any post and no post at `RELATED_MIN` stores `related_verdict` (the 10 closest posts'
  paragraph hashes and the published set); the target is parked (`related_parked`, run result `related_parked`)
  until one of those posts changes, a post is published or removed, the link planner finds an anchor phrase for it
  (`how: "anchor"`), or `RELATED_PARK_DAYS` (30) pass. The 7-day `anchors_sig` back-off still covers every other
  skip. On 2026-12-10, 28 of 42 link skips were such verdicts (12 of efficientgptprompts' 15).
- **6. Routing after every run** (`cli._execute`, `routing.group_of`, `CROSS_SITE`). `priority.apply` runs once after
  all steps and the sweep of every run with steps (run record `routed`, with its seconds; a failure is logged and
  never fails the run), so rows a later step raised have an executor and a priority the same day. The entity audit's
  "canonical facts missing" rows of every site are one cross-site owner row (`group:entity-facts`, like the
  `bulk-dates` watch group but the owner's): the facts still come from the owner; members close as each site gets
  its `entity:` block. Committed data: 9 rows (executor None) → 1 owner row with 9 members.
- **7. Pages walled for the runner** (`fixer.walled`, `confirm_walled`, `recheck`, `recheck_stored`, `meta_one`;
  `seo_auto` write path). A bot challenge or 401/403/429 is never the page's state: a body fix is confirmed in
  WordPress's rendered content (`rest_rendered`, C24.K) and now also an SEO field (`meta_trim`, `seo_meta`,
  `seo_title`, `seo_description`) in the field the plugin stores, read through the helper (every field written with
  text of its own, never a template, must match; review R3 below narrows this to `stored_confirmed`). Both apply in the same run's re-check too, not
  only a day later. `meta_trim` on a walled page compares the field with the crawler audit's served description when
  that crawl is 200 and at most `SERVED_FRESH_DAYS` (14) old; otherwise it is a skip (waits 7 days), no longer a
  deferral repeated every run (plantastichaven's 4 long descriptions were deferred 7 runs each). A real error (5xx,
  no answer) still defers. Re-checks: the 25 `faq_schema` saves of 2026-11-30 and the 10 walled link saves are all
  due within the next two runs, inside their 14-day window.

### C25 review follow-ups (an independent review of v15)

- **R1. The no-claim memo trusts only current versions** (`tier_a.current_versions(domain, day, posts)`). The corpus
  cache is synced only on days with a fixer link or redirect job, so an older cache could hide an owner edit that
  added a claim for up to 30 days. Versions now come from the content scan's WordPress listing of the same run
  (modified date), then from the cache only when its `synced` date is the run's day; anything else is read.
- **R2. noindex is read where the audit stores it** (`seo_auto.noindexed`, used by `seo_auto.candidates` and
  `tier_a.candidates`). Audit rows carry noindex as the issue code `noindex` (0 of 1,894 rows had a `noindex` key, 5
  carry the code), so the old `row.get("noindex")` check never fired and the 1-impression gate would have taken
  noindexed pages. `plan_page` still refuses a page the fresh live read finds noindex. The validator's evidence now
  names each field's real reason (missing / cut off / main query / CTR) instead of always "positions 1-20".
- **R3. A walled SEO-field save is live only on what the page serves** (`fixer.confirm_walled`, `served_after_save`,
  `seo_written`). The stored field only repeats what the write already confirmed, so a match there sets
  `stored_confirmed: true` and the record stays saved/unverified for the daily re-checks (`RECHECK_SAVED_DAYS`). It
  becomes live (`verified_by: "crawl_served"`) only when the crawler's page audit row was fetched on a later day than
  the save, answered 200 and serves the written title / meta description exactly (the crawler gets 200 on
  plantastichaven). Old records keep `rest_seo_meta` in `WALLED_HOW`. seo_auto's revert now follows `fixer.walled`:
  a plain 401/403/429 without challenge markers is a wall, never a reason to restore the fields. Before a write,
  `plan_page` still refuses a hand-set field the page does not serve (template output or another plugin).
- **R4. Malformed fix switches fail closed** (`control.settings`, `_fixes`, `_kinds`, `_paused`). A string or number
  where a list of kinds belongs (`{"disable": "meta_trim"}` was read letter by letter and the disable lost; `5` raised
  TypeError), an unknown kind in enable or disable, a key other than enable/disable, an entry neither list nor object,
  `fixes` not an object or `paused` not a list of domains raise `SettingsUnreadable`. The dashboard (`site._control`)
  shows a switched site's list as unknown (`null`, `fixes_unknown`, `fix_deltas`) when sites.yaml cannot be read,
  never the enables alone; its switches render as "unknown" and cannot be pressed.
- **R5. Related-posts boxes are not the link graph** (`Page.related_links`; audit row `related_links`). v15 had put
  plugin related-box links into `internal_links`, so pages linked only from such a box stopped counting as orphans
  (links.py), posts whose box linked a target were never chosen as contextual-link sources, rotating boxes made
  C6-swept orphan rows flap, and internal_404/internal_redirect tested plugin hrefs the fixer cannot edit. Their links
  are now a separate list (at most 20 per audit row, display only): `internal_links`, `links`, `inlinks`, link sources
  and the link checker use the page's own links, as before v15. The engine's own `aeo-related` line is copy and stays
  in both.

## C26. Engine v17 (December 2026): an execution model, the engine's own research, safe v16 extras, measured outcomes

### C26.A Execution model (`aeo/execution.py`, written by `priority.apply` after `routing.route`)
- Every open row carries `execution` ∈ {AUTO_EXECUTE, AUTO_RESEARCH, AUTO_PREPARE, AUTO_VALIDATE, BLOCKED_DEPENDENCY,
  MONITOR, HUMAN_APPROVAL_REQUIRED}, `handler` (a name in `execution.registry()`, "" where nothing runs), `risk`
  (low/medium/high), `state` (proposed, validated, approved, applied, verified, measuring, succeeded, failed,
  rolled_back), `validation` (what proves it done), `rollback` (how it is undone; "nothing to undo: read-only" for
  research), and where they apply `depends_on`, `prepared` (the data file with the engine's findings) and
  `execution_since`. `priority` stays priority.py's P1–P4.
- `executor` is derived, never set apart: AUTO_* → auto, MONITOR → info, BLOCKED_DEPENDENCY and
  HUMAN_APPROVAL_REQUIRED → owner (`execution.EXECUTOR`). Dashboard, standup, weekly, Next 5 and site.py read
  `executor` as before.
- Mapping: an `auto_fix` kind (or a routing auto reason with a named function) → AUTO_EXECUTE with `fix:<kind>` /
  that function; info/watch → MONITOR (state measuring); a helper-dependent row → BLOCKED_DEPENDENCY, depending on its
  group row, the group on `helper:<domain>`; content, first-hand, monetization and other owner decisions →
  HUMAN_APPROVAL_REQUIRED. AUTO_EXECUTE state comes from the fixer's records of the row's pages (all live →
  verified; saved/unverified → applied; failed; reverted → rolled_back; none → approved by the auto_fix switch).
- A row is never AUTO_* without a registered callable handler (`target` falls back to HUMAN_APPROVAL_REQUIRED;
  `tests/test_v17.py` asserts it on the committed queue). An AUTO_RESEARCH/PREPARE/VALIDATE row whose handler produced
  a result (`data/execution/<domain>.json`, fresh for `RESULT_TTL_DAYS` 7) becomes HUMAN_APPROVAL_REQUIRED, state
  proposed, with the findings in `route`/`prepared`; with no result, or only `skipped` (walled pages, C25.7; nothing
  listed; no helper status), `STALL_DAYS` (3) after it became the engine's, it goes back to the owner saying so. A
  result past its TTL restarts the clock from the day it expired and the row says it expired. The engine never hides a
  row behind a handler that does not run.

### C26.B The `execute` step and its research (`aeo/modules/execute.py`; morning, parallel, read-only)
- GET only, at most `MAX_FETCH` (40) live fetches per handler per site per run, `SITE_BUDGET_S` per site; the rest
  waits for the next run. A walled page (bot challenge, 401/403/429) is never judged (C25.7): WordPress's own copy
  decides where `WP_AUTH_<DOMAIN>` allows a REST read. Writes only `data/execution/`, `data/prepared/<domain>/`,
  `data/helper/<domain>-status.json` and close notes through `store.close_action` (validate only).
- `research.sitemap_drops`: every URL the sitemap dropped (the crawler keeps the full list in
  `data/crawl/<domain>-drops.json`) is fetched and its WordPress status read; cause one of noindex, redirect (to
  where), 404/410, draft/private/trash, still 200 and indexable (plugin sitemap exclusion or unknown), walled; ranked by
  demand (Google clicks/impressions 16 months, Bing clicks, GA4 sessions 90 days; a missing source says missing). Only
  engine records, trust and utility pages count as on purpose (C24.F/C25); an accidental noindex or 404 stays open.
- `research.noindex` (triage `lift_noindex`, index noindex rows): noindex served or not, Yoast's robots field, who set
  it when knowable (an engine prune record, else "not the engine"); with Code Snippets not running snippets (C26.D) a
  snippet-based noindex is not served. One lift proposal per URL in `data/prepared/<domain>/`, never bulk, never live.

### C26.C Prepared patches (`data/prepared/<domain>/`, rows point at them in `prepared`)
- `prepare.og_image` (featured image via REST read), `prepare.one_h1` (H1→H2 diff), `prepare.article_schema`
  (BlogPosting JSON-LD from `generate.py`), `prepare.seo_title` (seo_auto's grounding checks; offered as a
  `seo_meta` decision the owner sends with one click), `prepare.cannibalization` (intent check of the competing
  pages and a proposed redirect map: a proposal, never a redirect), `prepare.entity_facts` (Organization JSON-LD and
  the About page, each fact marked "found on the site" for the owner to confirm; never invented).

### C26.D Helper status (`infra/install_helper.py`, `data/helper/<domain>-status.json`)
- `aeo helper inspect` and `probe` record names, counts and verdicts only (never snippet code, never secrets): REST
  namespaces, aeo/v1 present or not, snippets active/total, the engine snippet's scope, the site's own global snippets
  whose routes are missing, flagged plugins with author and description (`/wp/v2/plugins`), and whether WPCode exposes
  a REST route. `execute` runs `helper.inspect` at most weekly where the helper does not answer: never probe, never
  install. A probe result names the root cause for 14 days (`PROBE_TTL_DAYS`) and is dropped at once when the helper
  answers.
- GearUpToFit (seeded from runs 48549142799 and 48549609222): Code Snippets executes no snippets
  (`CODE_SNIPPETS_SAFE_MODE` or a `code_snippets/execute_snippets` filter), so none of its 53 active snippets runs,
  including the site's canonical redirects, prune noindex and dateModified. Upgrading the helper cannot fix it. Its
  helper rows are one BLOCKED_DEPENDENCY group row stating that cause.

### C26.E Validation
- `validate.refetch`: re-fetches rows whose fix is claimed done (HTTP 200, GPTBot full page, robots noindex) and closes
  a row only when the checked pages cover the row's page count ("on N page(s)") and every one shows the claimed state
  for every robots flag the row names, each fetched with its example's user agent; fewer pages: done "checked k of
  N", row open. A wall is not evidence either way.

### C26.F Safety fixes to v16
- Bloat (`aeo/bloat.py`, `infra/cloudflare_bloat.py`): report only. `/wp-content/`, `/wp-includes/`, `/wp-json/`,
  `/wp-admin/` and static extensions are never a pattern; only 404/410 rows are evidence; query patterns match exact
  parameter names, case-sensitive as Cloudflare does; `/feed/`, `/page/`, `/author/` and any pattern that matches a URL
  the report saw answer 2xx are never candidates; no apply path, no Cloudflare call, no copy-command button.
- WordPress cache purge removed (never ran; wrong capability check; a write no `auto_fix` kind names). Helper stays v4.
- `site._autonomy_stats` reads `executor` and `grouped_into`; unrouted rows are "unrouted", never the owner's.
- C13.A lists `cli.PARALLEL_STEPS` as the code has it.

### C26.G Coordination with sibling engines (`aeo/coord.py`, `searchdata.py`, `fixer.py`, `impact.py`)
- Canaries and sitemap leavers are not inspected when a sibling inspected them in the last 7 days.
- The overlap report says who acted first per kind (`we_duplicated_them`, `they_duplicated_us`, `same_day`).
- Before a save the fixer re-reads the post's modified date and the sibling feed; a post that moved since the plan,
  or that a sibling saved today, is deferred ("held for sibling"), never judged. The existing 3-day holds stay.
  Coord keeps no lease claims, so there is no stale claim to recover.
- Impact never measures a title/meta/H1 change a sibling saved, and flags a measured change whose span holds a
  sibling save as confounded (listed, never counted).

### C26.H Outcomes (`aeo/outcomes.py`; dashboard `outcomes`, weekly line, `data/outcomes/history.json`)
- Verification rate per kind and site: live / (live + saved + unverified); skipped/deferred/planned are not writes.
- Failures and rollbacks per writing module (fixer, prune, consolidate, refresh), from their own records.
- Autonomous completion rate: rows closed by the engine / rows closed by the engine or the owner, from the close note.
  Engine only for a known engine handler that did or verified the work (validate.refetch, crawler re-test, prune,
  refresh/fixer writes, the page check); expiry, dedupe and retired rules are "housekeeping"; the C6 sweep's "not
  re-detected" and rows with no or another note are "unknown". Housekeeping and unknown are shown, never split.
- Human intervention rate: open owner rows (not grouped) / open rows; a daily snapshot after each run's routing
  builds the history from 2026-12-10 on (earlier days are missing, never rebuilt).
- 7/28/90-day windows against the window before for Google clicks and impressions, Bing clicks, indexed pages and
  AI referrals; a window the data does not reach says missing; a window that overlaps a core or spam update says
  "not judged". Each number stands alone (never added across clicks, AI visibility and money).

## C27. Engine v18 (December 2026): leases and fail-closed saves, a private dashboard detail, stale-source holds

Built from the 2026-12-11 morning run (`data/runs/2026-12-11-morning.json`) and committed data; tests in
`tests/test_v18.py` and `tests/functions_api.test.mjs`.

### C27.A Coordination (`aeo/coord.py`, save paths through `fixer._sibling_hold`, `searchdata`, `bing`, `publish_index`)
- Leases: before a save (`fixer._sibling_hold` with a post id: fixer, seo_auto, tier_a, refresh, consolidate), a URL
  Inspection batch, a Bing submission or an IndexNow send, the engine writes `{kind, url, post_id, engine, expires}`
  (`LEASE_HOURS` 6) into `leases` of `data/coord/<domain>.json` (schema portfolio-coord/1, written atomically under
  `store.LOCK`). `record()` drops the lease of what it records; expired leases are dropped on every write.
- A sibling's unexpired lease in its own `data/coord/<domain>.json` holds the same action (`_decide`); one without a
  readable expiry is ignored. Leases are published with the run's commit: they protect after the push, not during a run.
  `python -m aeo` ends through `cli.entry`, which calls `coord.end_run()` success or not: every lease of the run is
  dropped except one whose write is still `saving`, so no finished run publishes a lease that holds a sibling.
- Fail closed: a save waits when a sibling that publishes a save record (amazon-optimization's `data/edits.csv`, any
  coord file) acts on posts but could not be read this run. A sibling that publishes nothing (404, index-engine today)
  does not hold saves. Inspections and submissions still go ahead and name the unknown sibling (quota, not content).
- Quota ownership already existed: `usage` per kind and day in the coord file; `inspect_room` subtracts the readable
  siblings' published inspection counts from 2,000 a property a day. Bing's quota is Bing's own API answer.
- Report: `overlaps.after_gates` counts overlaps whose action of this engine is on or after `GATES_SINCE`
  (2026-12-11, the first run with v17's checks), by direction. `coord` step output names, for an engine that is
  unknown, the file it would read (`would_read`: index-engine `data/coord/<domain>.json`).

### C27.B Scheduler (no change)
`wake.slot_due` already catches up: a slot is due from its hour until a record without failures exists or
`MAX_TRIES` attempts were made, so the next tick runs a missed slot; the dashboard ages an overdue slot (3 h warn,
26 h bad). Tick cancellations are the `aeo-tick` concurrency group (newest wins) by design. A per-tick heartbeat file
was not built: the tick has `contents: read` and would need about 24 commits a day.

### C27.C Outcome states and rollback (`aeo/outcomes.py`)
- `verification` keeps saved / live (verified) / unverified apart (C26.H) and adds `with_backup` per kind;
  `measured(domain)` counts impact changes measured vs still measuring vs not judged; `site()` carries it.
- `rollback(rec, domain)`: the record's backup file and the command that undoes it (`revert-content`,
  `decide seo_meta_revert`, `unlink`, `unprune`, `unmerge`; otherwise "restore the post from the backup file").

### C27.D Dashboard: public summary, private detail (`aeo/site.py`, `functions/`, `aeo/dashboard/app.js`)
- `sites.yaml dashboard: {public: summary}`: `dist/data.json` is `site.public_summary` (an allowlist: site and open
  action counts, build time, a note); the full `data.json`, `pages.json`, `index.json` go to `dist/private/`.
- `functions/private/[[path]].js` answers 404 to every direct request; `GET /api/detail?file=…` (only those three
  names) returns the file through `env.ASSETS` after the same Access JWT check as the writes, `no-store`.
- The app loads the summary, then `/api/detail`; without a login it shows the summary and how to sign in. Page
  previews are not copied into a summary build. The repository itself is public: `data/` holds the same records for
  anyone reading GitHub (docs/public-data-inventory.md).
- The portfolio's sites.yaml leaves the split **off**: nothing in the repository records Cloudflare Access as set up
  (`/data.json` answered 200 without a login on 2026-12-09; not re-checked, v18 made no network call), and without it
  a split would lock the owner out of the detail.
  Until then the build carries `privacy.note` (`site.OPEN_NOTE`) and the sidebar says the data is public.

### C27.E Stale sources (`doctor.WRITE_SOURCES`, `doctor.stale_for`, `cli.run_step`)
seo-auto, refresh and demand judge traffic from Search Console: on a site whose `gsc` freshness (doctor record, age
judged again from its end day) is past its cadence or missing, seo-auto runs as under an update hold (only a missing or
cut-off field), refresh drafts nothing new (Tier A and owner-approved refreshes judge no traffic and still run), demand
writes no WordPress draft; the step result carries `stale_hold`.
fix re-reads every page live before a save; prune and consolidate keep their own source gates (C13).

### C27.F seo_auto on a page walled for Googlebot (`seo_auto._look`)
A Googlebot user agent answered 403 on all 9 plantastichaven candidates (0 written on 12-11); a wall (`fixer.walled`)
is read again with a browser user agent (as `tier_a._look`); a wall on both stays a skip. gearuptofit.com and
efficientgptprompts.com list seo_title / seo_description (and duplicate_draft, as every own list does); nothing is
written there until `waiting_reason` sees the helper's seo_meta, keep_modified and Yoast or Rank Math.

### C27.G Indexation first (`routing.index_first`, `priority.index_evidence`)
On a site where Google indexes under 5% of 20+ inspected sitemap URLs (`data/indexation`), content asks
(`routing.content_ask`: questions, striking distance, rising queries, video, demand, first-hand refresh/update rows)
are watched (info) with the reason. Rows there whose pages have Google impressions or clicks in the 16-month history
(`gsc_page_weekly_16m.csv`) or an inlink (page audit) carry `index_evidence` and lead their priority in `sort_key`.

### C27.H AI measurement kinds (`aeo/aimeasure.py`, geo `measurement`, weekly)
Every AI figure is a sampled citation (provider call with provider/model/prompt/locale/time), a referral (GA4 AI
sessions) or a proxy (eligibility, crawler access, Bing AI export); an unknown figure is a proxy. With provider none:
"direct AI citation measurement: unavailable (owner decision 2026-12-09)". `ai.sampling` (enabled, monthly cost cap,
sample size, prompts, locale, schedule) is off by default and active only with a provider, a cap and prompts;
`benchmark_plan` is a dry run that never calls the network.

### C27.I Revenue (`aeo/modules/revenue.py`)
GA4 records 0 revenue in every channel on 8 sites (no AdSense / Ad Manager link, no purchase or ad_impression events).
`affiliate_clicks` (from meta.json `ga4_affiliate`) is a proxy labelled "affiliate clicks, not revenue", never a value
per visit. While GA4 records no revenue a site has one owner row (key `revenue ga4 no revenue tracking`, same words
everywhere) grouped into one cross-site `group:revenue-tracking` row; it closes only when GA4 measures revenue above 0 (a missing
report, a 403 or no sessions say nothing about the setup and leave it open).

### C27.J Low-value group (`routing.low_value`, `GROUP_MIN`)
Owner rows at P3/P4 with no value go into one per-site `group:low-value` row once a site has 3; members stay open,
the engine decides none of them (C24 rules: group rows never delete members).

## C28 Engine v19: findings to verified live outcomes (2026-12-11)

Evidence: the committed run records of 2026-12-10/11, `data/fixes/*.json`, `data/execution/*.json`, `data/prepared/`,
`data/actions.json`. Every rule below has a test in `tests/test_v19.py` that fails on c0fb77f.

### C28.A A fetch that ends on another page judges nothing (`fixer.served_elsewhere`, `judge`, `recheck_stored`)
When the cache-bypassing fetch of a record's address follows a redirect to a different page (`final_url`, compared with
host without `www.` and path without its trailing slash, the query kept but for the `aeo_nc` cache parameter), the saved
post is not what visitors see: the record stays `saved` (never `live`), carries `served_elsewhere: <final address>` and
its detail names the redirect instead of "change not on the page". An unwrap (`internal_404` with only `left` counts)
can no longer read live on another page. Trailing-slash and scheme/www variants are the same page; a `?lang=` copy is
another page. A later fetch served at the record's own address drops the note. A walled answer whose redirect is only the
wall's own detour (a `/cdn-cgi/` challenge path, a `__cf_chl` query, no real address) is judged as a wall: WordPress's
copy decides (C25.7). A walled answer that was redirected to another page of the site (`fixer.redirected_page`) is
`served_elsewhere` and never confirmed from WordPress's copy, in the same run's re-check and in `recheck_stored` alike
(v19 review; `tests/test_v19_review.py`).

### C28.B Re-check slots for older saves (`fixer.recheck_stored`)
The `RECHECK_STORED` (30) GETs a run go, in order, to: saves re-checked before whose window closes within
`LAST_CALL_DAYS` (3), least recently first; saves never re-checked, oldest day first (within a day the last written
first); then the other saves re-checked before, least recently first. No save starves: a day of new saves cannot take
every slot while older ones age out of their `RECHECK_SAVED_DAYS` window (plantastichaven 2026-12-10 and 12-11: 30 new
records took all 30 slots; three faq_schema saves were last looked at on 12-06), and a backlog of first looks is served
oldest first, however many saves come after it.

### C28.C The owner's unlink is an undo (`fixer.unlink`, `undone_links`, `is_undone`, `outcomes`)
- `unlink` records `live` when the cache-bypassing fetch shows no engine link to the target, else `saved`; `unlink` is in
  `RECHECKABLE` (`visible`: no engine link to the target left), so a cached copy is looked at again.
- An `internal_links` record whose (source, target) an unlink at or after its date removed is undone: never re-checked,
  never counted in `outcomes.verification`, counted as `rolled_back` in `outcomes.failures` (derived from the fixes log
  at read time; no record is rewritten). A link added again after the unlink counts as a write.
- `UNDO_FIXES` (`unlink`, `content_revert`, `seo_meta_revert`) are undos, never writes: `outcomes.verification` and
  `outcomes.rollbacks` leave them out, and the standup's "AEO fixes live" line does not count them. A write an undo took
  back (`undone`, `reverted`, or an unlinked link) is `rolled_back` and offers no rollback of its own.

### C28.D Prepared reports cover the whole row (`execute._batch`, `_merged`, `_uncovered`)
`prepare.og_image`, `prepare.one_h1`, `prepare.article_schema` and `prepare.seo_title` prepare at most
`MAX_PAGES_PER_ROW` (20) URLs a run, but no longer stop there: the URLs the row's report does not cover come first, the
report keeps the items already made (each with `checked`, the day) and drops URLs the row no longer lists; once every URL
is covered the oldest-checked are refreshed. The execution record carries `covered` and `of` (the row's URL count). A
result younger than `RESULT_TTL_DAYS` runs again the next day when `covered < of` or the row now lists another number of
URLs (gearuptofit #27: 20 of 367 titles prepared and nothing more for 7 days). A row's URLs are counted once per page
(`norm_url`: `/p0/` and `/p0` are one), so a row with two spellings of a page reaches `covered == of`. The summary says
"N of M page(s) covered so far, K next run". Still read-only; every title stays one owner decision per URL.

### C28.E A group row carries every member's findings (`routing.regroup`, `member_view`, dashboard `preparedButton`)
`member_rows[*].prepared` is each member's report; a group whose members have more than one report carries
`prepared_all` (member order) besides `prepared` (the first, as before). The dashboard shows one "Inspect <site>" button
per report (text nodes only; CSP unchanged). group:entity-facts held nine sites' reports and showed gearuptofit's alone.

### C28.F Helper-gated hygiene fixes follow the helper (`sites.yaml`)
meta_trim, internal_redirect and internal_404 wait only for the helper keeping modified dates. The helper answers on
gearuptofit.com and efficientgptprompts.com since 2026-12-10 (`data/helper/*-status.json`; the 12-11 fix step saved with
`keep_modified: true` on both), so both lists carry them: rows #30 (internal_404), #232 and #234 (meta_trim) route to
their registered `fix:` handlers (owner-visible 54 -> 51 on the committed queue). prune_noindex and consolidate are not
switched on by the engine there: the owner adds them (both sites are under 50% indexed; prune reports 22 pages it would
noindex on efficientgptprompts.com).

### C28.G Slowest site first (`cli.slowest_first`)
A parallel step (`PARALLEL_STEPS`, 4 sites at once) starts its sites in descending order of their seconds in the run
record that ran the step with others and `finished` last (of the `LAST_RUNS_READ` newest-named), then config order; a
record of one step alone (a manual `aeo fix`) is left out; results stay in config order. The 12-11
records show the slowest site starting last decided the wall time (publish-index: mysticaldigits began 39 s in and ran
153 s of the step's 193 s).

### C28.H publish-index inside the shared URL Inspection quota (`publish_index.run` `inspect_due`)
Inside a run with a coordinator, publish-index asks only for `coord.inspect_room(domain).left` URLs, leases them before
the calls (only when Google credentials are set: a lease without them is a claim on nothing) and records only Google's
answers (`publish_index.is_verdict`: never an HTTP error, an exception name or the quota) as kind `inspect`, as the pull
does; the rest stay queued and their leases end with the run (`coord.end_run`). Before, its up to 50 calls a site were
missing from the ledger the pull and the sibling engines read.

### C28.I A save nothing will look at again gets its last word (`fixer.window_ended`, `refresh`)
A save past its `RECHECK_SAVED_DAYS` window gets `final` (the last look's day and reason) and `final_on`; its result stays
what the last look saw (saved or unverified), so it still counts as a write never confirmed live, and it is not fetched
again. `outcomes` reports how many are final. Published refreshes saved before `expect` existed, or past their window,
get `final` on the refresh record and its `data/fixes` row instead of waiting forever (plantastichaven r-3426, r-3442).

### C28.J The corpus reads only what changed (`corpus` incremental sync)
The incremental sync reads, by id, 100 a request, only the posts whose modified date changed and those this engine or a
sibling saved with the date kept; a post with no known date on either side or no cached hash is read again (fail
closed). gearuptofit read 274 posts for 6 changed on 12-10 and 293 for 26 on 12-11.
Kept-date saves recorded outside `data/fixes` count too: both posts of a consolidate record with a `keeper_saves`
entry since the last sync (a merge, an `aeo unmerge` restore) are read again (`fixer._recent_saves`, v19 review 2).

### C28.K Sitemap-drop research is dated and goes on its row (`crawler`)
`research.sitemap_drops` findings are used only while fresh (7 days), labelled with their day, and lose to a newer stored
crawl; every finding goes on the site's `sitemap_drop` row as `drop_causes`, one cause per URL (#291: 63 URLs). A cause,
never proof of intent.
A URL past the run's fetch cap ("not checked yet", no day) is no finding. When no fresh finding is left, `drop_causes`
and the "researched <day>" words leave the row (v19 review 2; `tests/test_v19_review2.py`).

### C28.L Reports of closed rows are deleted (`housekeeping`)
A `data/prepared/` or `data/research/` report every row of which (the execution record's row and the report's `row`)
closed over 30 days ago is deleted; reports of open rows are kept.

## C29 Engine v20: one write lock across engines, ownership, a journal that survives a failed push (2026-12-11)

### C29.A Shared write lock (`aeo/sharedlocks.py`, `aeo/wp.py`)
The protocol of douphealth/amazon-optimization `ace/locks.py` (the owner's lock authority, 2026-12-11), as
douphealth/index-engine `engine/sharedlocks.py` @ 15c6b85 speaks it: `locks/<host>/<sha1(norm_url)[:20]>.json`, one
record per page with `fence` and `holders` (engine, scopes, token, key, revision, acquired, expires), compare-and-swap
on the record's version, tokens `fence + 1`, 30-minute expiry, a clash only on a shared scope.
- Every WordPress mutation goes through `WordPress._write`: post body save (`content`, `links`), SEO meta (`meta`),
  robots field (`indexing`, prune), helper redirect map (`redirect`, consolidate), status change (`content`, `links`,
  `status`: duplicate_draft, merge draft). It takes the page's lock, runs the copy check, checks the fencing token
  right before the request, journals the request (C29.D) and releases the lock.
- Copy check at the write boundary (`save`): the post is read again right before the save. It already holds the new
  content: nothing is sent (`skipped`). It no longer holds the copy being edited (`expect`, else the copy this client
  last read or saved): `WriteConflict`, nothing saved; fixer, Tier A, refresh, prune and consolidate treat it as
  nothing saved.
- The page a status change locks is the post's own address: callers pass it (duplicate_draft, merge draft and undo,
  demand's set-back-to-draft); a link with a query or no path (a draft's `home/?p=ID`, which `norm_url` would turn
  into the home page) is never used; then WordPress's `permalink_template` with the slug, else the slug under home.
- Restores (v20 review): a write to a post this client already sent a write for in the run (the engine's rollback of
  its own change: prune revert, Tier A, fixer, seo-auto and consolidate restores) and every owner undo command
  (`cli.UNDO_COMMANDS` and `seo_meta.revert`, decorated `sharedlocks.undo`) go ahead with observe semantics when the
  store cannot be reached, is not configured or the address is unknown (logged, journaled with `restore: true`). A
  page another engine holds is still refused (`restore_blocked`, the caller records it and the owner is asked); a
  restore never overwrites another engine's work silently. `fixer.unlink` records any failed save as `failed`.
- Cost: against a `github://` store one locked write is 5 API calls (acquire: read + write; check: read; release:
  read + write) and 2 commits on the lock branch. GitHub's secondary limits on content-creating requests (about 80 a
  minute, 500 an hour) could be hit by a large fixer run, so a run takes at most `AEO_LOCKS_MAX_WRITES` locked writes
  (default 120 on a `github://` store, no cap on `file://`): past it, enforce defers the write to the next run
  (`LockDeferred`, journal phase `deferred`, never a refusal) and observe saves without the lock (logged). Restores are
  never capped. `GitHubCAS` creates a missing lock branch on the first lock, as ACE's does.
- Configuration: `AEO_LOCKS_URL` (`github://<owner>/<repo>@<branch>` or `file:///<dir>`; `ACE_LOCKS_URL` is read too)
  and `AEO_LOCKS_TOKEN`; the store ACE's workflows use is `github://douphealth/amazon-optimization@ace-locks`. Inert
  until both are set. `AEO_SHARED_LOCKS`: `observe` (default: take, log what enforce would
  refuse, never block), `enforce` (another engine's holder or an unreachable store refuses the write: fail closed;
  read-only work continues), `off`. The workflow passes both secrets and the repository variable; enforce stays off.
- CI (`tests.yml`) checks out amazon-optimization read-only, pinned to a commit (3ec75f5, 2026-12-11), and runs `tests/test_v20_locks.py -k ace_and_this_engine`
  against ACE's own `Locker` (as index-engine's CI does). Nothing is copied into `aeo/vendor/`.

### C29.B Ownership with the Index Engine and ACE (`contracts/ownership.yaml`, `aeo/ownership.py`, `aeo/coord.py`)
- `contracts/ownership.yaml` (version 2) names each engine's work: Index Engine — URL Inspection, sitemap/indexability,
  Bing URL Submission, IndexNow, canonical/redirect index recovery; AEO — content, answerability, entity, drafts,
  internal links, SEO titles/descriptions, Tier A, refresh, prune, consolidate; ACE — affiliate links, product boxes,
  disclosures. An unknown version is refused.
- No site-wide hand-off (v20 review): a URL is left to the Index Engine only when its claims show it inspected or
  submitted that URL within the sibling window (`coord.should_inspect` / `should_submit`, per URL); every other URL,
  sitemap leavers and canaries included, stays AEO's, so `gsc_index.csv`, the indexation rate and the leavers never
  freeze. `ownership.defer(domain, kind)` only reports whether the Index Engine is doing a kind on the site
  (`Coord.fresh`): its file is readable, at most `fresh_days` (2) old AND holds its own claims or usage of that kind on
  the site within `active_days` (7). Its `covers` list and `updated` day are no evidence alone: index-engine's exporter
  (`engine/portfolio_coord.py` @ 15c6b85) writes `covers` as one constant list for every site and `updated` as the
  build day. `doctor` shows one line per site: "Index Engine claims: not published | unreadable | published (...)".
- Quota: an engine that inspects on the property but whose spend cannot be read is held back as 100 calls today
  (`coord.UNKNOWN_HOLDBACK`, index-engine's value), never 0 (`Room.held`). `Coord.reserve` counts calls in the published
  usage before they are made; `settle` gives back only calls never attempted; failed attempts and retries stay counted
  (`searchdata.inspect_urls` `stats["attempts"]`).
- Not built (BLOCKED): an all-engine quota service. index-engine's `dashboard/functions/api/engine/quota.js` (D1) is
  that engine's own runners' quota behind its own `ENGINE_TOKEN`; siblings can only report spend (`external`). AEO
  would need its own credential on it (or a portfolio quota service with per-engine identities) to reserve there.

### C29.C Prune and consolidate never take recovery or commercial pages (`prune.py`, `consolidate.py`)
- Never picked: a page the Index Engine submitted (`bing`, `indexnow`) or edited within 28 days, or holds an unexpired
  lease on (`ownership.recovering`, `Coord.touched_by`); a page with affiliate value (own crawl `affiliate_links`, or
  ACE's `data/evidence/urls.csv`, `ownership.ace_commercial`). v18's rule (C27): a sibling that publishes no file does
  not block ("Index Engine claims: not published", "ACE evidence: not published"; the engine's own crawl still counts
  affiliate links); a file it publishes that cannot be read blocks prune and consolidate for the site (never read as
  "nothing to protect"). A merge never makes a protected page the weak post.
- Partial backlink data still never proves no equity (C13 unchanged).

### C29.D Write journal (`aeo/journal.py`, `aeo-autopilot.yml`)
- `data/journal/<day>-<run>.jsonl`: one line per mutation phase (`sent` before the request, then `done`, `failed`,
  `skipped`, `conflict`, `refused` or `deferred`; `unanswered` for a demand draft with no answer), one file per run
  (never conflicts on a rebase), 30 days kept (housekeeping).
- Push failure (after the existing 4 pull-rebase-push tries): the journal and an `origin/main..HEAD` bundle go to the
  Actions cache; the next run restores the journal files of the last 7 days it lacks before it writes, and commits them
  (a warning only when files were put back). After a successful push the unpushed commit, if one was kept, goes to a
  30-day artifact and a `journal-cleanup` job of its own (`actions: write`, never the run job's token) deletes the
  `aeo-journal-*` caches, so they are never restored again.
- Re-run after a lost record, per write kind: body saves are skipped when the live post already holds the content, and
  refused when it changed (C29.A); fixer and Tier A plan from the live post, so a link or edit already there is not
  added again; robots, SEO meta and status writes set a value (idempotent); redirect add/remove change one key of the
  helper's map; a demand draft counts a journal `done`, or a `sent` with no answer (a timeout: ambiguous, the 7-day
  hold applies), as made; a request WordPress answered with an error (`failed` with `http`) made nothing; a merge
  recorded only in the journal still protects its keeper.

### C29.E Autonomy figures with their whole denominator (`aeo/outcomes.py`, `aeo/store.py`)
- `autonomous_rate` stays, labelled `autonomous_rate_label` (engine / (engine + owner) among attributed closes only),
  beside `attribution_coverage` = attributed / every non-housekeeping close.
- `funnel` (28 days and all): discovered, eligible (AUTO_*), verified_autonomous, manual, unknown, expired,
  housekeeping, monitored, blocked, human_open, retries. Expiry is never completed work.
- Every row closed from v20 on carries `closed_by` {module, how, day, evidence}: the calling module for direct closes,
  the source module and "not re-detected" evidence for `store.sweep`. Rows closed earlier are not rewritten.
- Committed data on 2026-12-11: 5 of 122 non-housekeeping closes attributed (4.1%); funnel discovered 322, eligible 27,
  verified autonomous 5, manual 0, unknown 117, expired 8.

### C29.F Optional bring-your-own-key AI endpoint (`aeo/llm.py`, `aeo/config.py`, `aeo ai-test`)
- `ai.provider: custom` with `ai.custom` {endpoint, model, key_env (default `AEO_AI_KEY`), monthly_call_budget (500),
  monthly_token_budget (200000), timeout_s (120), local_runner (false)}: one OpenAI-compatible `/chat/completions`
  endpoint. The key is only in the environment variable named; a key in sites.yaml is refused. Off by default; the
  repository stays `provider: none`, and none makes no model call whatever keys are set.
- SSRF guard (`validate_endpoint`, again right before every request): https only, no credentials in the URL, never a
  cloud metadata host, every resolved address public (no private, loopback, link-local, CGNAT, multicast, reserved or
  IPv4-mapped private); plain http only to localhost with `local_runner`. Redirects are not followed.
- Every attempt is charged to `data/ai/usage.json` before it is sent (failures included); a spent budget, a missing key
  or a refused endpoint returns no draft (no AI) for the run. Drafts still pass the existing deterministic validators.
- `python -m aeo ai-test`: what the setting allows; with custom, one 5-token call; never prints the key.

### C29.G Measurement categories (`aeo/aimeasure.py`, `geo.py`, `weekly.py`)
- `aimeasure.CATEGORY`: crawl access, index eligibility, sampled answers, referrals, revenue, third-party report and
  on-page heuristic, written in geo's `measurement.categories`; figures of two categories are never added.
- geo's `ai_visibility.eligible` adds `index_and_crawl` (indexed + open to AI crawlers) and `answer_first` (the engine's
  on-page heuristic); the weekly report prints them as two lines, the heuristic "not a Google requirement".
- `measurement.google`: llms.txt, special AI markup or schema and chunking are not Google ranking levers; llms.txt is
  still written for other engines.

### C29.H Morning run profile (data/runs, no change)
The newest morning record (2026-12-11, a v18 run; no v19 or v20 run exists yet) took 1280 s; refresh 518 s, of which
Tier A on affiliatemarketingforsuccess.com read 51 posts in 277 s with no write. That run wrote the C25.4 no-claims
memory for 41 of them (first entries for the site), so unchanged posts are not read again. No defect is measured
beyond that; nothing was changed.

## C30 Engine v21: recovery cohort, fail-closed journal, lock readiness, revenue split, privacy tools (2026-12-12)

Built against the owner's "final production completion" list; each item was checked against v20 first and only real
gaps were built. No AI call, no new dependency, no write to a live site or third party.

### C30.A Indexation recovery cohort (`aeo/recovery.py`, called by `indexation.run` under 50% indexed)
- `data/recovery/<domain>.json`: every unindexed, non-redirect URL with any recorded value, ranked by a stated
  heuristic (`rank_basis`: 10 x Google 16-month and Bing clicks + GA4 90-day sessions + 0.1 x impressions + 25 x
  inbound links from `bing_links.csv` + 5 x GA4 affiliate clicks + 50 when ACE's evidence marks it commercial). A
  missing source is listed in `missing` and its field is null, never 0. Up to 300 rows; `counts` covers all.
- Per URL `diagnosis`: HTTP status and its source, noindex, robots, canonical, sitemap membership (indexation pages),
  URL Inspection verdict, coverage, Google canonical, inspected and last crawl. `observed` holds facts only;
  `hypotheses` each end "(not proven)". Nothing calls a page or site penalized.
- A 404/410 with value gets `proposal`: `redirect_301` to the live indexable page whose title, headings (corpus cache
  when present) and address share the most terms with the old address and its queries (Jaccard >= 0.25 and 0.05
  ahead of the runner-up), else `none` with the reason. A 200 page held out by the site itself (noindex, robots,
  outside the sitemap) gets `owner_check`. Every proposal is `applied: false`, one owner decision per URL; the engine
  has no write path for it and adds no owner row.
- Only a status the engine fetched itself (`status_source` live or crawl) is current (review 2026-12-12). A Bing
  last-crawl code (or an inspection's) never skips a URL as a redirect, never counts in `http_404` and never earns a
  301: the row gets `proposal: recheck` (triage's live check decides first); `counts.rechecks` counts them.
- Measured 2026-12-12 on the 12-11 data: gearuptofit.com 668 URLs (top: /fitness/10-health-benefits-of-wearing-a-
  fitness-tracker/, 1,728 Bing clicks, Google "Crawled - currently not indexed"), affiliatemarketingforsuccess.com 134.
  None of the 100 / 82 URLs answering 404 has any recorded value, so no 301 is proposed today.

### C30.B Write journal: fail closed, op ids, lost answers (`aeo/journal.py`, `WordPress._write`)
- The "sent" line is written with `required=True`: when it cannot be stored (disk or IO error) `journal.JournalError`
  is raised and the request is never sent. Outcome lines still never raise (a missing outcome reads as unfinished).
- Every line carries `op_id`: sha1 of op, domain, kind, post id and what the write sets (the new content's hash, the
  status, the fields, and `what`: the values a meta write sets, hashed only, so noindex and its unprune, or two
  descriptions, differ), the same in every run and retry; `req` stays the per-attempt id.
- `demand.create_draft` writes its "sent" line with `required=True` and an op id (brief key + title hash); a lost or
  ambiguous answer is `unanswered` and holds the week (`draft_one`); only a non-ambiguous HTTP error answer is `failed`.
- Ambiguous (`wp.ambiguous`, review 2026-12-12): a read timeout, a dropped connection, a body cut off
  (ChunkedEncodingError), a proxy or CDN status 502/504/520/524, or an answer that could not be read (ValueError,
  KeyError, TypeError raised while reading a response: a body that is not JSON, content.raw missing). A connect
  timeout or any other HTTP error status is WordPress's own answer (`failed`). An ambiguous write is never retried
  blind: a body save re-reads the post (`reconcile`) and journals `done` with `reconciled: true` when it holds the new
  content (the save returns it), else `unknown` (a copy still without the change is no proof the save will not land a
  moment later). Other writes journal `unknown`. `journal.unfinished` keeps `unknown` lines (may have landed).
- A restore (a later write to a post the engine wrote in this run, an owner undo, or the engine undoing its own merge:
  `consolidate._undo` runs under `sharedlocks.restoring()`) whose "sent" line cannot be stored goes ahead with a printed
  warning; any other write stops (JournalError).
- Before/after content hashes were already on the save's lines (`rev_before`, `rev_after`, C29.D).

### C30.C Shared-lock enforce readiness (`sharedlocks.readiness`, `doctor`)
- Each guard keeps what it logged (`notes`); the journal's "sent" line carries them as `lock_notes`.
- `doctor` writes `connections.json` `shared_locks` and logs one line from the last 14 days of the journal: the store
  configured (`AEO_LOCKS_URL`, and `AEO_LOCKS_TOKEN` for `github://`), at least 20 writes that took a lock token, and no
  observe note that enforce would have refused for a reason other than another engine's lock ("locked by ..." is a
  conflict enforce is for; unreachable, unknown address, lost token or compare-and-swap would block the engine's own
  writes). A lock this engine itself left behind ("locked by aeo ...": a release that failed) counts as blocking, and
  under enforce each "refused" / "deferred" journal line counts (review 2026-12-12). A report only: nothing in code
  sets `AEO_SHARED_LOCKS`.
- URL identity: `sharedlocks.norm_url` equals `config.norm_url` (ACE's join key) and `ownership` uses `config.norm_url`;
  `exact_key` stays the key where http/www variants must stay apart. No URL in data/ differs only in percent-escape
  case (checked 2026-12-12), so the key is not changed (a change would break the interlock with ACE's Locker).

### C30.D Revenue (`searchdata.pull_ga4_revenue`, `revenue.split`)
- The channel report also asks for GA4 `keyEvents` (optional: a 400 drops one optional metric at a time, ad
  impressions first, then key events, then both); each channel carries `key_events`, null when not pulled.
- Each revenue record has `split`: `actual` (GA4 organic revenue, sessions, key events; null unless measured),
  `estimate` (only the owner's `value_per_visit`), `attribution_confidence` (medium when measured with nothing
  excluded, low when a lower bound, null when not measured; GA4 credits the session's default channel group) and
  `missing` (each source the figure cannot see). Blocked: direct sales (no Stripe secret, e.g. a restricted
  `STRIPE_API_KEY`), affiliate commissions (no network reporting secret or earnings export).
- Ranking: `plan.py` already ranks gaps by value x confidence / effort (C9); the owner queue ranks by P-tier, then
  value x confidence (`priority.sort_key`). Unchanged.

### C30.E Privacy tools (`aeo/privacy.py`, `.github/workflows/secret-scan.yml`)
- `python -m aeo secret-scan [--range A..B]` (also `python -m aeo.privacy`, standard library only): credential
  shapes (private keys, service-account keys, Google/GitHub/AWS/Slack/Stripe/Anthropic/OpenAI keys, bearer headers,
  logins in URLs, WordPress application passwords, long assigned secret values) in tracked files or the lines a range
  added. Review 2026-12-12: a name is matched after any non-alphanumeric (BING_API_KEY=, AEO_LOCKS_TOKEN:,
  "client_secret":); an unquoted value counts from 24 characters with letters, digits and 10+ distinct characters;
  a WordPress application password after a password or WP_AUTH name counts with or without its spaces; a line over
  20,000 characters is judged in a 400-character window around each match, never skipped. 0 findings over the
  tracked tree (measured 2026-12-12). The range scan reads "+++ " as a file header only before a file's first hunk,
  and a start commit the clone lacks (a force-push) scans nothing there: the tree scan covers it. A secret's NAME is never a finding; documented placeholders and one-line stub keys are not; a line may carry
  `secret-scan: allow`, and a known fake already in history is listed by fingerprint in `.secret-scan-allow` (a real
  credential is revoked and rotated, never listed). Printed masked with its fingerprint; exit 1 on a finding. Runs in the tests (every tracked file) and on every push
  (`secret-scan.yml`: the pushed range and the tree; no install).
- `python -m aeo retention [--days 90]`: dry run of a backups/ policy (keep young, newest per post and fix, and any
  file a data/ record names; a record may name the .html or .html.gz form). Names with .html.gz and fix names holding
  "-" or "+" are read (review 2026-12-12: before, 180 .html.gz files went unparsed). 2026-12-12: 539 files, 15.1 MB,
  0 unparsed; 0 would go at 30 or 90 days, 4 (264,165 bytes) at 7 days.
- `python -m aeo privacy-plan`: tracked data/backups/control/reports/master bytes by class and the steps to move the
  private classes to a private store through `AEO_HOME`. A plan; nothing is moved.
- `/api/detail` and `functions/private/` under hostile requests (`tests/functions_detail.test.mjs`): signed out, wrong
  audience, expired, no expiry, wrong issuer, foreign signature, unconfigured Access (a preview deployment without the
  variables), traversal and percent-encoded names, other methods and sub-paths, another host when `DASHBOARD_HOST` is
  set: all refused and no asset read. Pages runs the same Functions on preview deployments (Cloudflare's documented
  behavior, not checked live), so `/private/*` answers 404 there too and `/api/detail` needs the same Access token.

### C30.F Dashboard payload (`site.DEFER`, `more.json`, `aeo/firstpaint.py`, `app.js` `deferKeys`/`guard`)
- Keys that neither the first view (today) nor the menu counts read (measured with the dashboard harness) are written
  to `more.json` (private build: `private/more.json`, served by `/api/detail`); `data.json` `lazy.more.keys` names them.
  Until it arrives each reads as empty and starts its download; a view that read one shows "Loading more.json" instead
  of its empty stand-in and is drawn again when it is in. The app fetches it right after the first paint.
- First-paint slices (`aeo/firstpaint.py`, spec `aeo/dashboard/first-paint.json`): for the heavy keys the today view
  and the menu read (`FIRST_PAINT_KEYS`: actions, prepared_items, outcomes, intel, refreshes, sites, weekly,
  connections, google) data.json carries only the fields they read; more.json carries the whole keys and replaces the
  slices when it arrives; `lazy.more.slices` holds the spec. Action rows are cut by status (a done row keeps added,
  done, site, status). The spec is measured, never hand-written: `python -m aeo.firstpaint <dist>` runs app.js in the
  dashboard harness with every read recorded over the today view for the portfolio and each site.
- The app guards each slice with its spec: a read the spec does not list, during a render, draws the view's loading
  line (never part of a row); outside a render after boot the handler stops and runs again once the file is in (C31.F); menu counts computed from part of the data are not shown. A stale spec is never wrong,
  only slower. Regenerate the spec after changing what the today view or the menu reads.
- Measured on the 2026-12-11 data: data.json 1,543,167 -> 307,720 bytes (-80.1%; gzip -9 192,260 -> 45,892, -76.1%);
  more.json 1,459,579. All 25 views (24 menu views and a site view) draw the same text as the 9b3e581 build once
  more.json is in; the today view and the menu counts draw the same from data.json alone. A direct link to a site
  view shows the loading line until more.json arrives. A lazy file (more.json, pages.json, index.json) whose
  `generated` differs from data.json's (a deploy between the downloads) is never mixed in: the view shows "from
  another build ... reload the page" with "Try again".

### C30.G Request counts (`http.count_requests`, run records `step_requests`)
- Every request sent through `requests` is counted per host; each step records `{"total", "by_host"}` beside its
  seconds (`step_requests`, `retry_step_requests`; a resumed run keeps the first attempt's `step_requests` like its
  `step_seconds`). urllib calls are not counted. No run with counts exists yet, so
  conditional GETs and corpus-fetch dedupe are not built (no measurement shows the need).

### C30.H Learning (`impact.kind_units`)
- A sibling engine's save (`impact.sibling_edits`) is a change in "what works": a unit on that page within the span is
  mixed and the page is never a control. Windows stay 14 days (early, index) and 28 days; no 56-day window is built.
- `impact.sibling_edits` is `"unknown"` when coordination is not running or cannot be read (never `{}`): what-works
  then judges no kind ("not judged"); per-change confounders use what is known. `python -m aeo impact` starts
  coordination like the autopilot.

### C30.I Action lifecycle (`execution.classify`)
- An engine-run research/prepare/validate row carries `next_attempt` (`execution.next_attempt`, as
  `execute.plan_rows` decides): today when it has no current result; the day after a prepare that covered fewer URLs
  than the row has; else the day its result expires (RESULT_TTL_DAYS). A partial result, and a failed or skipped one
  that sent the row back to the owner, keep it (the engine still runs them); a done row and other owner rows carry none. Stalled handlers already go back to the owner
  (STALL_DAYS, C26) and fix rows whose gates pass nothing become watch rows (`routing.gate_watch`).

## C31 Engine v22: the Growth OS: missions, operations ledger, pause guarantee, owner limits, ranking (2026-12-12)

### C31.A Missions and recovery checks (`execution.mission`, `growth.py`)
- A mission is a read model of one open action: evidence, change, validation, rollback, dependencies, a 28-day window
  before and after, and an `operation_id` hashed from the site, row id, URLs, change, handler and evidence. It is never a
  permission to write. `data.json` carries no missions; `more.json` does.
- `growth.investigate` re-fetches due recovery URLs (read only, capped) and stores one line per URL under
  `growth.checks_path`: `state` is `reachable` (HTTP 200 on that fetch), `blocked` (another status) or `unknown` (no
  answer), with `scope: "HTTP only"`. A reachable page is not a verified fix and not an indexing gain: `verified` is kept
  for an engine write seen on the live page.

### C31.B The operations ledger (D1 `AEO_OPS`, `infra/growth-operations.sql`, `functions/lib/operations.js`)
- One row per decision or run asked for on the dashboard: scope, build, state, workflow run id. No notes, names or tokens.
  The schema is additive (`IF NOT EXISTS` only) and needs no change for the states below (`state` is text).
- States: `requested`, `queued`, `running`, `unknown` (active); `finished`, `failed`, `cancelled`, `expired` (over).
  `finished` means GitHub completed the run, nothing more.
- An operation's id is `<32 hex of this attempt><32 hex of what was asked>` (build, command, site, target, decision,
  note). The newest operation on the target is the same request (answered as a replay, nothing sent) when it asked the
  same; with anything else in between it is a new one, so pause, resume, pause on one build are three decisions. A
  request that never started, was cancelled or expired may be asked again by the owner. Twenty identical requests at once
  make one row and one dispatch.
- One unresolved operation per (command, site, target, decision): an unresolved pause does not hold back a resume.
- What a decision needs from the build it was made on: the manifest (`private/operations.json`) of that build, at most 48
  hours old, the target named in it, and main not behind or diverged from it. Main may have moved on: every decision and
  every engine run commits to main, so `head == revision` is not required. What was acted on is checked when the engine
  applies it: a refresh by the fingerprint of the draft shown (`control.matches_refresh`), a panel approval by the
  fingerprint of the newest proposal block's items (`growth.panel_fingerprint`; the picks are numbers into that list), a
  rollback by its record id plus the live copy, an action by its row id, the rest set a value.
- A lost dispatch answer: the operation is `unknown` after 2 minutes. Reading the ledger (or asking for the same target
  again) looks for the one workflow run with the title the dispatch gives (`run-name`: "AEO autopilot: <command> <site>"),
  created within 2 minutes of the request and not another operation's; it takes that run's state. Without one, after 30
  minutes the operation is `expired`: it leaves the active set and reads "outcome unknown". Nothing is ever sent again by
  itself. A decision whose file GitHub does not hold (404) is `failed`, "decision not recorded". GitHub's 409 to two
  commits at once is tried three times with the same file name.

### C31.C The pause guarantee
- A pause (kind site or portfolio, decision pause) is never refused because main moved, the build is old or unknown, the
  manifest is missing or unreadable, or another operation on the target is unresolved. It still needs the owner's
  login, the same origin and a known site: portfolio `*` always, a site named in the manifest, or any well-formed domain
  while the manifest cannot be read (`control.apply` refuses one that is not in sites.yaml). The same pause within 60
  seconds is the same click; later it is a new one. Resume has no such exemption.

### C31.D Owner limits, and what the journal says (`limits.py`, `wp.WordPress._write`)
- `control/growth.json`: per scope (`*` or a domain) `limit` (WordPress requests that change data, per UTC day, 0–1000 or
  null) and `exclude` (path prefixes). Both scopes apply; unreadable rules refuse. Counted: every `sent` journal line of
  the day without `restore`, answered or not, checked and written under one lock. Demand drafts count too.
- Only `with sharedlocks.restoring()` is a rollback: it passes the limits and goes ahead without its `sent` line when
  the journal cannot be written. Every rollback the engine makes is wrapped (`fixer.draft_one`, `tier_a._restore`,
  `seo_auto.write`, `prune._revert`, `consolidate._undo`, `demand.create_draft`) and so are the owner undo commands. A
  second new write to a post in a run is a write like the first; that the run already wrote the post matters to the
  shared lock only. A new rollback must be wrapped, or the limit can refuse it.
- A merge asks for all its requests (keeper save when needed, redirect, draft) and both addresses before its first one
  (`limits.refusal(..., need=n)`), else it is `deferred`: never stopped half way by the limit.
- `done` means WordPress answered below 400. `wp.answered` checks the status inside `send`: 4xx, 500 and 503 are
  `failed`; 502, 504, 520, 524 (a gateway), a timeout or a body that cannot be read re-read the post (`reconcile`) and are `done` when it holds the
  change, else `unknown`. An address that does not resolve, a refused connection or an invalid URL never left: `failed`.
- Tier A never records "nothing changed" when the answer was lost: the record stays `saving` ("outcome unknown"), counts
  as an edit, and the next run's reconcile settles it from the live copy.

### C31.E Ranking (`priority.sort_key`; `app.js` `sortKey` mirrors it)
- Order: critical rows; P1 to P4; rows with index evidence; unit (clicks, AI sessions, pages, none); valued before
  unvalued; value x confidence x risk (low 1, medium or unknown 0.7, high 0.35), highest first; then the cheaper measured
  handler, an unmeasured one last; date added; id. Cost only breaks ties: a row without a measured cost is never placed
  behind a smaller value for lacking one. One tuple per row, so the order is total.
- `critical` is an open row that reports a problem there is now: a blocker, or a source in the critical list, never a done
  row, an `info` row or a MONITOR row ("No manual action or security issue" is none).
- The dashboard uses the backend's `rank`; growth.js re-sorts by nothing else.

### C31.F Dashboard (`app.js`, `growth.js`)
- more.json is fetched right after the first paint. A button that needs it before it is in waits and then acts, with the
  whole row (a first-paint row reads what it lacks from the same place in more.json); leaving the view drops the waiting
  click. When the file cannot be used the click says why, with "reload the page".
- Websites "Indexed URLs, change": indexed URLs now minus those of the oldest snapshot in the unbroken run whose inventory
  is within 5% of the newest; "—" without one. Never a difference of shares over two inventories.
- Website → Changes shows the removed sentences and the paragraph before and after, as text.
- `site.build` serves app.js and growth.js without whole-line comments and indentation (line numbers kept). Initial
  files (HTML, JS, CSS, data.json) on the 2026-12-12 data: 671,952 -> 652,553 bytes, gzip -9 149,051 -> 147,640.

### C31.G Secret scanner: plain text is no secret (`privacy.py`)
- Not findings: the download token of a public Firebase image (a UUID after `alt=media&token=`, the & escaped or not,
  on Firebase's own hosts), values made of three or more whole words or short numbers joined by hyphens or spaces. Each
  match is judged by itself: a real value on the same line is still found.

## C32 Engine v22.1: fail-closed control, settled write outcomes, recovery loop, fresher crawl (2026-12-13)

### C32.A Control API fails closed (`functions/api/[[path]].js`, `functions/lib/operations.js`)
- Writes (and the ledger read) need the production deployment, proven positively: `DASHBOARD_HOST` set and equal to the
  request's host (a preview's `<hash>.<project>.pages.dev` never is) and, where Pages names it (`CF_PAGES_BRANCH`), the
  production branch (`PRODUCTION_BRANCH`, default main). No `DASHBOARD_HOST`: read-only. A preview given production
  secrets or the production D1 binding still cannot write. `ALLOWED_EMAILS` is required for writes.
- A write carries `Origin` equal to the request's origin, or (no Origin) `Sec-Fetch-Site: same-origin`; neither is
  refused (the pause too).
- A decision other than the pause needs GitHub's own compare answer that the build is on main (`identical` or `ahead`);
  an unreadable compare (any non-2xx, network error) or another status refuses it (503 / 409). A manifest without
  `revision`, `generated` or `sites` refuses with "Unreadable revision manifest" (503), never a 500.
- A lost dispatch answer expires to "outcome unknown" only after a run list that was read; while GitHub's run list
  cannot be read it stays `unknown` (no evidence that no run started).
- The pause: Access login, production host and same origin still required. A site pause names a site the build's
  manifest lists, else one `sites.yaml` on main configures (read through GitHub). v22 review: when that read fails
  (rate limit, outage) a domain-shaped name is accepted (the engine pauses only what it configures); "Unknown scope"
  only when a list was read and does not name it. Without `ALLOWED_EMAILS` only the pause is accepted (the brake never
  waits for a setting); every other write is refused. `infra/setup_remote.py` takes the allow list from `--emails` or
  the Access app's allow policy, saves nothing without one, and records the variable names it saved (never a value) in
  `control/remote-setup.json`; doctor flags a recorded setup without an allow list (no file: not known, no problem).
- The host check is the real guard against previews: `DASHBOARD_HOST` (trimmed in both checks) must equal the request
  host. `CF_PAGES_BRANCH` is a build-time variable on Pages and may be absent at runtime, so its branch check only adds
  to the host check, never replaces it.
- `tests/control_acceptance.test.mjs`: the real API on the production SQL in node:sqlite, signed test JWTs, a fake
  GitHub: signed out, wrong audience/team/email, expired, preview host, branch build, no DASHBOARD_HOST, no allow list,
  CSRF (cross-origin, no origin evidence), replay, 20 concurrent identical requests, lost answer, unreadable compare,
  manifest without fields, pause without manifest, pause during an open operation.

### C32.B Locks check, settled outcomes, write ownership (`aeo/lockscheck.py`, `aeo/journal.py`, `aeo/wp.py`, `contracts/ownership.yaml`)
- `python -m aeo locks-check [--no-probe]` (read-only, no config): configuration, store reachability (one read of
  `_probe/aeo-locks-check.json`; a missing record is reachable), locked writes and refusals over 14 days, this engine's
  leftover live locks (listed on a file:// store; the journal's own-lock notes on any store), open and dead-lettered
  outcomes, siblings publishing nothing, open write conflicts, and one verdict: off | not configured | store unreachable |
  not ready | ready for enforce (the owner's switch) | enforcing. Written to `data/connections.json` `locks_check`; the
  Autopilot workspace shows it. It never writes a lock, changes the mode or sets a secret.
- Before any new write to a post (not a rollback), `WordPress._write` settles every earlier run's open "sent" line for
  that post from the live copy (`journal.settle_from`): the post holds the change: done; it still holds the copy the
  write was made against: failed; anything else: superseded (changed since; whether it landed cannot be told). Nothing
  is sent again. A line the copy cannot settle (no content revision, post unreadable) is noted `unresolved` once per run
  and the new write is held (`JournalPending`, phase `held`); an unreadable journal holds too. After
  `journal.DEAD_LETTER_RUNS` (3) runs, doctor raises one owner row per lost send (source `journal`, key
  `journal dead-letter <request id>`) with the evidence. `pending` covers the whole kept journal (30 days), not 7.
- v22 review: field writes (`status`, `seo_meta`, prune's `robots`, consolidate's `redirect_add`) store on their "sent"
  line `settle_by`, `expect_keys` and `expect` (journal.expect_hash of what they set: a hash, never the text), and the
  gate settles them from the field itself (`journal.settle_field`: holds it: done; else superseded; unreadable:
  unresolved). A save the engine's own restore undid in the same run settles superseded, not failed. The owner settles
  a line with `aeo decide journal settle <request id>` (control kind `journal`, also accepted by the control API; appends
  `superseded` and closes the row), or by closing its dead-letter row (`journal.owner_settled`). Doctor closes a
  dead-letter row once its line is settled or aged out of the journal, and keeps `locks_check` in connections.json.
- v22 review 2: dead-letter rows and owner settlements are keyed by the request id (one send, `wp.py`
  `secrets.token_hex(6)`), never the op id: an op id is stable across runs for the same change, so a closed row keyed
  by it settled every later lost answer of that change unseen. Field settlement compares each value as its plugin
  stores it (`journal.field_norm`: Yoast's unset, "" and "0" robots are one setting; Rank Math's robots list in any
  order), so a landed robots revert settles done. The control API records which Access identity decided as
  `actor: access:<first 12 hex of SHA-256(login)>`, never the email (decision files are in the public repository).
- `contracts/ownership.yaml` v3: `writes` maps every engine write kind (control.FIXES, seo_meta, the undo commands, the
  helper install) to one scope, owned by exactly one engine; `conflicts` lists AEO write kinds in a scope another engine
  owns (today `affiliate_rel` in ACE's affiliate_compliance: the owner decides; nothing changed what runs); `siblings`
  records GrowthPilot (douphealth/growthpilot-ai) as publishing nothing (checked 2026-12-13 with `gh api`: no
  data/coord, edit or lock files on any of its 8 branches; it reads the siblings' coord files and submits to IndexNow
  itself). No client is built for it. `tests/test_v22_ownership.py` fails on a write kind without an entry.

### C32.C Indexation recovery loop (`aeo/recovery.py`, `links.py`, `execute.py`, `searchdata.refresh_index`)
- `recovery.cause`: one class per unindexed URL with value, with evidence and `confirmed` (an observation names it:
  Google's coverage words, the served tags, our Googlebot-UA fetch) or a hypothesis: live_404_equity, unverified_status,
  waf_challenge (runner vantage; Google's successful fetch makes it a hypothesis), robots_blocked, noindex (`set_by`: the
  engine's prune record, research.noindex's finding, else "not known"), redirect_chain (2+ hops), canonical_elsewhere,
  duplicate_twin, soft_404 (Google's word, or a crawled-not-indexed page under 1,500 characters of text: hypothesis),
  crawled_not_indexed, not_discovered (with "not in the sitemap" / "no internal links"), not_inspected.
- `recovery.repairs_for` / `REPAIRS`: each class -> repairs with handler and executor: `fix:internal_links`,
  `fix:internal_redirect`, owner proposals one per URL (`owner:sitemap`, `owner:canonical`, `owner:noindex_lift`,
  `owner:robots`, `owner:waf`, `owner:redirect_301` only where propose_redirect found a target, `owner:refresh`),
  `undo:unprune` for the engine's own prune, read-only research. `applied` is always false. A refresh candidate is held
  while `updates.evaluation_hold` is on (an unknown hold holds); internal links judge no traffic and run.
- `links.plan(priority=…)`: up to 20 cohort URLs whose repair is internal links go first, under every existing gate and
  the audit gates of the other not-indexed paths (v22 review: an article of SITEMAP_MIN_WORDS+ words with no thin,
  noindex or canonical-elsewhere finding; a thin page needs content, not links).
- v22 review: our runner's Googlebot-UA 403 is never `confirmed` and comes after Google's coverage classes (C25.7);
  Google's own refused fetch ("Blocked due to access forbidden (403)", "(401)") is the confirmed wall.
  `reinspect_urls` lists each URL once (norm_url).
- `execute` runs `recovery.track` daily: each fixer `internal_links` record with a cohort URL as target and result
  `live` is a live repair with its operation id (the write journal's `op_id` for that post and day, else
  `fix:<source>><target>@<day>`); `tracking[<url>]` holds `first_live`, the baseline (last inspection before it),
  checkpoints 7/14/28 days (`state` from the last inspection up to the checkpoint + 3 days, `changed` only when both
  states are known; no inspection: null, never "not indexed"), and `inspect_queued`. A rebuild of the cohort keeps
  `tracking`. `searchdata.refresh_index` puts `inspect_queued` URLs first in its bounded recovery slice
  (min(12, limit/4)), not twice a day, only where no sibling inspected them lately, inside the quota.

### C32.D Crawl freshness (`crawler.fresh_urls`, `build_page_set(fresh=…)`)
- A sitemap URL checked within 7 days, whose sitemap lastmod is known and equal to the one recorded at that check
  (`lastmod_checked`), and whose last Googlebot fetch was a clean 200 (no challenge, no app shell) waits for its weekly
  turn. Critical, recent, top-cited, top-demand and comparison pages stay daily; a URL without a lastmod is never
  skipped; GPTBot sampling and per-UA rows are unchanged. No conditional GET (0 of 2,686 GETs answered 304).
- Replay on the 2026-12-13 data (7 days of planning, no fetch, every lastmod assumed unchanged: an upper bound): planned
  page fetches 15,295 -> 9,326 (-39%). Not a run-time claim.
- v22 review: a URL saved since its last check is never fresh (`crawler.recent_saves`: the write journal's "sent" lines,
  the fixer, refresh and merge records, and in a real run the siblings' edit claims; small engine edits keep the
  modified date, so lastmod does not show them). With no readable journal nothing is fresh. A fresh URL whose GPTBot
  comparison is 7+ days old joins the GPTBot sample (fetched as Googlebot and GPTBot that day).
- v22 review 2: freshness counts from `verified_clean` (the last day this runner's own Googlebot fetch of the URL was
  a clean 200), not `last_checked`: a page the runner could not verify keeps yesterday's row and was counted as
  checked clean for 7 days. Stored data has no `verified_clean` yet, so the first run after deploy skips nothing; the
  replay above is the upper bound from then on.
- Pull: `searchdata.gsc_property` keeps the property list on the session (a pull read it 3 times per site: 27 calls on
  9 sites, now 1). publish-index takes the stored answer for a due URL the pull inspected on or after the day it fell
  due (`publish_index.already_inspected`) instead of asking again: 47 of 167 due inspections on the stored 12-13 queues.
  No run-time claim.

### C32.E Ranking and closure attribution (`priority.py`, `store.save_actions`)
- `priority.freshness`: 1.0 when the row was last seen within 7 days, 0.7 within 28, 0.4 older, 0.7 unknown; `apply`
  stores it on the row. `rank_value` = value x confidence x freshness x risk (risk is the penalty for irreversible or
  costly work); the unit sorts before the value, so clicks, AI sessions and page counts are never compared or added;
  cost breaks ties only. `app.js` `sortKey` mirrors it.
- `store._last_note` reads "closed <day>: …" notes (answerability, entity) as evidence; a closure saved without any note
  carries `closed_by.evidence_missing: true`. `tests/test_v22_closed_by.py` scans every close path and every
  `store.close_action` / `close_group` call for evidence.
- Since v20 merged (2026-12-11 23:47) one row closed (publish_index, with evidence): 1 of 1 attributed.

### C32.F Execution counts, empty prepares
- AUTO_RESEARCH / AUTO_PREPARE / AUTO_VALIDATE read 0 on 2026-12-13 by design (C26.A): all 39 routed rows had a current
  (within RESULT_TTL_DAYS) done or partial handler result from the 12-10..12-12 execute runs, so `classify` hands them to
  the owner with the findings. `execution.counts` adds `engine_prepared`: open owner rows whose decision carries an
  engine result.
- A partial prepare that prepared nothing (`execution.empty_prepare`: `prepared_items` 0, written by the prepare
  handlers since v22; older results read from "proposed/prepared for 0 of N") is no result: the row stays the engine's,
  `execute.plan_rows` runs it again the next day while the row is inside its stall window (`retry_empty`), then the
  stall fallback hands it back saying "prepared nothing" and it is retried at expiry. Replay on the 12-13 queue: the 3
  og:image rows ("0 of N") leave the owner's list (owner-visible 52 -> 49, engine_prepared 39 -> 36, AUTO_PREPARE 3).

### C32.G Dashboard per-site payloads (`aeo/site.py` `split_sites`, `read_more`; `app.js` `moreReady`)
- more.json's deferred keys (DEFER, not first-paint slices) whose rows each belong to one configured site go to
  `dist/sites/<domain>.json` (private builds: `dist/private/sites/`, served by `/api/detail?file=sites/<domain>.json`).
  A list keeps each row's index in the whole list; a dict keyed by domain keeps its key order; rows of no site stay in
  more.json (`split.<key>.rest`). data.json `lazy.more.sites` / `lazy.more.split` name them.
- The app: with a site chosen a view needs more.json and that site's file; any other view every site's; the today view
  none. A split key reads only once the whole scope is in (the loading line otherwise), never as a partial portfolio;
  joined, the sites give back the whole key in its order. The Actions owner filter and the Tier A list follow the chosen
  site like every other list.
- Same data (scratch AEO_HOME), data.json plus the lazy files the dashboard harness saw each view fetch: today
  1,980,627 -> 1,252,172 bytes; site/gearuptofit.com 1,980,627 -> 1,469,797; a portfolio view 1,980,627 -> 1,990,322
  (+0.5%: the row indexes).

## C34 Engine v23: owner-approved prepared repairs (`aeo/prepared.py`, control kind `prepared`) (2026-12-14)

A new class of live write: one repair on one URL that the owner approved by its exact id, from a prepared report the
engine wrote read-only. Never bulk, never scheduled on its own: only `control.apply` runs it, for a pending decision
`prepared <p-id> approve|revert` (dashboard, or `aeo decide prepared <p-id> approve|revert`).

### C34.A Kinds and what each may change
- `one-h1` (`data/prepared/<domain>/one-h1-<n>.json`): demotes the extra H1s inside the post content to H2, changing only
  those tags' names (every other byte kept). Refused when the content holds comments (block markup), script, pre, code,
  textarea or template, when the live page's H1s are not exactly `[keep, *demote]` (no theme H1 is ever touched), or
  when the page serves noindex. Saved with keep_modified. Waits while a Google update hold lasts
  (`updates.evaluation_hold`).
- `noindex-lift` (`data/prepared/<domain>/noindex-lift.json`, from `execute.research_noindex`): sets the Yoast or Rank
  Math robots field to index through the helper's robots field. Only for a URL still in triage's lift cohort, serving
  noindex from that field (never a header-set noindex), with no engine prune record (those use `aeo unprune`), and no
  Rank Math directive the helper would drop.
- `recovery-redirect` (`data/recovery/<domain>.json` proposals): adds one entry to the helper's redirect map, only for
  a source address that answers a confirmed 404 (never retires a live page) to a self-canonical, indexable published
  post; an existing entry is never overwritten (`absent=True`).

### C34.B Identity, freshness, preconditions
- The id is `p-` + 40 hex of sha256 over `[domain, kind, report path, item]`. A noindex lift binds only to its identity
  and the evidence that decides the write (`url`, `noindex_served`, `seo_plugin_field`): research rewrites demand,
  inlinks and set_by daily, and an approval must not go stale on them. A changed proposal is a new id: the old
  approval is "Proposal changed".
- The proposal's `updated` and the approval are at most 7 days old. The site is not paused, `WP_AUTH_<DOMAIN>` is set,
  shared write locks are configured and enforcing; else the decision waits (stays pending).
- A condition that may clear by itself waits, it never consumes the decision: a live page or source the runner could
  not judge (no answer, bot wall, 401/403/429, 5xx), the helper not answering, an unreadable redirect map, a read
  before the write that raised (a 5xx, a dropped connection; no receipt written yet). The 7-day approval freshness
  bounds the waiting.
- An id whose receipt is terminal with nothing of the repair live (`failed`, `reverted`, `rolled_back`) starts a new
  attempt for an approval dated after the receipt's last change: the old receipt and backup move to
  `data/prepared-applied/<domain>/archive/` and `data/backups/<domain>/archive/` (`<p-id>-<n>.json`), where
  `lift_held` still reads them. Never for `superseded`, `unverified`, `verified`, `revert_failed` or an open outcome
  (the change may be live), and never for an approval older than the receipt.

### C34.C The write
- Backup `data/backups/<domain>/<p-id>.json` (before, after, post id and kind) and receipt
  `data/prepared-applied/<domain>/<p-id>.json` with status `sending` are written before the request. Every request goes
  through `WordPress._write`: the page's shared lock, the journal gate, the owner's daily limits, the copy check, the
  journal "sent" line.
- A refusal before the request (lock held, an earlier send unsettled, the daily limit, the copy check, the "sent" line
  not stored, a redirect refusal string) sent nothing (`WordPress.last_write_sent` is False): the receipt is
  `not_sent`, the decision waits, and a later run applies it again. `begin` replaces a backup only when the receipt is
  `not_sent` or absent (a crash between the backup and the receipt: the receipt is written before any request); an
  unreadable receipt blocks it.
- A request whose answer was lost is `unknown`; a crash leaves `sending`. Before anything else on that id,
  `prepared.settle` reads the stored request id against the write journal and the field, post or map now: WordPress
  holds the repair -> `unverified`; the request is still open -> waits, never sent again blind; the journal says
  WordPress refused it -> `failed`; anything else -> `superseded`. A `sending` receipt has no request id (a run stopped
  between the request and finish()): every journal "sent" line to the post at or after the receipt's `begun_at` may be
  that request, so the receipt becomes `not_sent` only when there is no such line and no unsettled send to the post;
  one that closed in any way, with the earlier value back, is `superseded` (an owner's restore is never overwritten). Rollback states (`rollback_sending`, `rollback_unknown`, `rollback_unverified`) settle the same way
  (`rolled_back`, back to the prior status, or `superseded`).

### C34.D Live re-check and immediate undo
- After the write a cache-bypassing Googlebot fetch re-checks the page (one-h1: the kept H1 alone at its own
  canonical, no noindex; lift: no noindex at its own canonical, the field holding the value; redirect: the old
  address answers 301 to the target, `prepared.redirect_live`). Passed: `verified`. Could not judge: `unverified`
  (never undone on no evidence). Every re-check fetch uses live()'s rule (`prepared.unjudged`): no answer, 401/403/429,
  a challenge page or a 5xx cannot be judged; only a readable answer that is not the repair undoes it. A lift whose
  field read-back failed is not undone on that alone: the live check decides, and it stays `unverified` when that
  cannot judge either.
- Definitively failed: undone at once as a restore of the engine's own change (`sharedlocks.restoring`), with the
  same expect checks (the post, field or map must still hold the repair's own value; never over another edit):
  `reverted`, else `revert_failed` and one owner row (key `prepared revert_failed <p-id>`). A field write WordPress
  refused (HTTP 4xx) or that did not take is `failed`.

### C34.E Owner revert
- `prepared <p-id> revert` on a `verified`, `unverified` or `revert_failed` receipt runs as an owner undo
  (`sharedlocks.restoring`, like `cli.UNDO_COMMANDS`: past the owner's limits and the journal gate), with the expect
  checks: content, field or map changed since -> blocked, nothing sent. A refusal before the request restores the
  receipt's status and waits, so a held lock never leaves an ambiguous receipt. A revert decision waits at most 7 days
  like an approval; past that it ends `expired` ("ask again") and the receipt keeps its status.

### C34.F Around it
- Prune never noindexes a URL with a `noindex-lift` receipt in any status but `not_sent` (`prepared.lift_held`, in
  `prune.protection` and `prune.noindex_one`), archived receipts included. A receipt that cannot be read is listed as
  `unreadable` (dashboard), blocks prune and merges on its site, and is one owner row naming the file (doctor,
  `prepared.unreadable_rows`, key `prepared receipt unreadable <p-id>`, closed once it reads or is gone); it never breaks
  the dashboard build or another decision.
- A damaged journal line (`journal.damage`, "data/journal/<file>:<line>") keeps the write gate closed for every new
  write; reporters (doctor, locks-check, consolidate keepers, seo_auto candidates, demand drafts, prune protection) carry
  on, hold their own writes, and doctor raises one owner row naming the file and line (key `journal damaged …`), filed
  under the site whose writes the file holds when that is one site, else portfolio-wide (no site), closed once every
  retained file reads.

## C35 Engine v24: throughput from the production run records (2026-12-16)

### C35.A Writes in observe mode
- `sharedlocks.authority_problem` asks for the ACE authority and token only under enforce. Under observe (the default)
  another engine's page lock never blocks a new change (logged); under off no lock takes part.
- In every mode: the journal's ceilings (`limits._decision`: 3 requests per site per rolling 24 h, 8 per 7 days,
  cooldown, duplicates, batch of 2) and the evidence holds (target proof from WordPress's own link for the post id,
  before-copy check); a restore over a page another engine holds is refused (`restore_blocked`), and only an unset or
  unreachable store lets a restore go ahead without the lock.
- The shared CAS site quota (`limits.reserve_shared`) is reserved under enforce, and under observe whenever the store is
  configured and answered the guard (`guard.store_reachable`; a missing record holds the write there too); with no store
  or an unreachable one observe counts the journal's ceilings only.
- The fixer asks the budget (`limits._decision`) only for a planned save, before the pause, the journal intent, the
  fresh re-read and the backup: such a save is deferred (`write_budget_held`); a job with nothing to change still gets
  its verdict. A site-wide refusal (24 h, 7 d, unknown) is remembered for the rest of that run only.

### C35.B Corpus: rolling reconciliation (`aeo/corpus.py`)
- Entries carry `read` (day). Each incremental sync reads again by id today's slot (`bucket(key)` ==
  ordinal mod `RECONCILE_DAYS`, not read today) and every entry read `RECONCILE_DAYS` or more ago (an entry without
  `read` counts the latest day on or before the cache's `full_sync` on its own slot, `legacy_read`, so legacy entries
  stay spread). A full read only for a missing/unreadable cache, another VERSION, no listing,
  or no sync of any kind for `MAX_AGE`. Stats: `reconciled`, `drifted` (content changed with no date move).

### C35.C Link checks
- A 404/410 confirmed past page caches, in a run whose 404s passed the mass-404 check, is remembered `DEAD_DAYS` (3)
  for the resolution only (any other 404 is `untrusted`: the same day only); before an internal_404 job uses a
  remembered one it is resolved again (`fixer._reconfirm_dead`, a wave at a time before the job cap, so an emptied job
  is replaced), and a link that no longer answers 404/410 is left out. Stats: `dead_remembered`, `dead_reconfirmed`, `dead_not_confirmed`.
- The link pass stops `SAVE_WINDOW` (120 s) before the save cutoff.

### C35.D Fewer repeats
- Crawl: a sampled llms.txt link is answered from this run's own Googlebot fetch of the exact address, else from a
  C32.D-fresh sitemap URL with no query whose own stored Googlebot row is a clean 200 (`crawler.llms_known`);
  `llms_heads_spared`.
- publish-index: a page an open row is due to re-check goes to the front of both queues and takes its full check
  first; re-checks skip only queued pages that are not due.
- `fixer.recheck_stored`: one cache-bypassing GET per page for all its records.
- Tier A `sentences()` searches abbreviations in a 16-character window; `section_findings` splits once per post.

## C36 Engine v25: budget first, value-ranked slots, page state, churn, measurability (2026-12-17)

### C36.A Budget before planning (`limits.free_slots`)
- `limits.free_slots(domain)` -> `{"free", "code", "frees_at", "frees_on"}`: the requests the site may still send under
  every ceiling (3 per rolling 24 h, 8 per 7 days, the owner's daily limits for the site and `*`); `code` names the
  binding ceiling when 0 is free and `frees_on` the day its oldest request leaves the window. When a shared lock store
  is configured (`sharedlocks.settings`), the site's shared quota (`limits.quota_path`, the reservations of every AEO
  runner) counts against the same 24 h / 7 day ceilings (read memoized 60 s). An unreadable journal or rule file is 0
  (`budget_unknown`), an unreadable shared quota under `enforce` is 0 (`shared_budget_unknown`); both read "budget
  unknown", never "full" (`allocation.budget_text`). An owner limit of 0 is `owner_limit_0` with no `frees_on`
  ("nothing is sent until the owner changes it"). It only reads: every request still asks `limits._decision` at the save.
- The fixer asks it (with the allocation, C36.B) before the link pass. With 0 slots for the fixer it checks no links
  and reads no post to plan; it still runs the incremental corpus sync (the listing is read anyway: it keeps the cache
  current and feeds the churn measure, C36.E) and re-checks earlier saves (`recheck_stored`). The run result carries
  `write_budget_full` `{"code", "frees_on", "frees_at", "planned", "why"}` or, when the free slots are held for other
  steps, `write_slots_reserved`.
- With N slots the fixer plans at most N posts (`Batcher` room), `link_pass(cap=N)` keeps at most N jobs per kind and
  `_finals` fetches final pages for at most N posts.
- Tier A, seo-auto, refresh publishes and prune ask `allocation.gate` before they read a post for a write (`write_wait`
  in their result); consolidate asks `allocation.why_not` before a merge.

### C36.B Value-ranked write slots (`aeo/allocation.py`, `data/budget/<domain>.json`)
- Once per site per day, at the fixer's start: bids from stored data only (fixer plan and the crawler's broken links,
  Tier A and seo-auto candidates, approved refreshes), each valued `searchdata.page_value(url)` x
  `priority.CONF_WEIGHT[KIND_CONFIDENCE[kind]]`. A bid is kept only if its writer would write it today:
  `allocation.writable(domain, kind, url, day, reasons, claims, target)` is the one gate the bids, every writer's
  planning (the fixer's jobs, the link pass's targets and sources, Tier A, seo-auto) and `routing` share
  (churn.defer, experiment.guard, `pagestate.blocked(live_only=True)` of the page and a link's target: Google's
  verdict never refuses here, `check_before_save` decides before the save). The fixer also skips a kind that
  `churn.defer` holds for the whole site before planning (the same rule, asked once per kind). Tier A pages
  remembered as read with no claim to remove (`tier_a.no_claim_memory`) do not bid. Broken paths (`internal_404`) and
  owner-approved refreshes rank first; when 404 fixes are on, the crawl found none and 2+ slots are free, one slot is
  reserved for the broken links the link pass finds (`RESERVE_404`; released unused when the fixer ends). With one
  free slot nothing is reserved: the fixer's other planned work keeps it.
  The free slots go down the ranking, one per page, as a quota per kind.
- File: `{"day", "free", "code", "frees_on", "quota": {kind: n}, "used": {kind: n}, "done": [steps], "bids": [{"kind",
  "url", "value", "basis", "granted"}] (granted first, 40 others), "bids_total", "unbid"?: [writer (error)]}`.
- A write of kind K may go when K has quota left, or when the free slots exceed what is still held for kinds of other
  steps that have not finished (`held_for_others`). A step that ends releases its unused quota (`release`; the fixer at
  its end, and `cli.run_step` after fix, prune, consolidate, seo-auto and refresh, a failed step included), so a later
  step can take a slot the fixer did not need. No file for the day (a hand run): the ceilings alone decide, as before.
- `spend` counts only a write that was sent: a fixer record in `COUNTED` with its post id, a seo-auto/Tier A/refresh
  write the client reports sent, a merge that passed its asks (as many slots as it asked, `rec["slots"]`), a prune
  write or failed attempt. A batched save takes one slot and keeps
  each change's baseline on the page it is measured on (a link's target; `experiment.snapshot_many`, one write).
- Inside the fixer posts are planned by their most valuable job (`allocation.score`), not by `BATCH_ORDER`, which stays
  the order of changes inside one post. A batch save takes its slot as its most valuable change (`_lead_kind`).

### C36.C Pages no write, link or inspection goes to (`aeo/pagestate.py`, `data/pagestate/<domain>.json`)
- `blocked(domain, url, day)`: the newest stored evidence says the page is noindexed (meta robots or X-Robots-Tag, for
  `*` or Googlebot, by anyone) or its public address moved permanently. Evidence is keyed by `exact_key` (a `?lang=`
  copy never stands for its base page, nor the reverse). Sources: this module's probes and the crawler's Googlebot
  rows (7 days; AI-bot rows never count), a save's live check that found another page (`served_elsewhere`),
  execute's sitemap-drop research, Google's URL Inspection `BLOCKED_BY_META_TAG/HTTP_HEADER` crawled within 28 days
  ("verified by Google's fetch on <day>", `google: true`), the engine's own prune records. A walled or failed answer
  (challenge, 401/403/429) judges nothing. A redirect seen only after following (a crawl row, research, seo-auto's
  look: a 301 and a 302 look alike there, `hop: "unknown"`) does not stop planning and is never recorded as a move by
  a writer's own look; a temporary redirect (302/303/307) never blocks; a 301/308 whose target has the same
  `norm_url` (trailing slash, http->https, www) is the same page (`state: "canonical"`), never a move. Every
  stored answer names its `source` ("live look", "crawl", "seo-auto's live look", ...) for the block reason.
- `check_before_save`: today's own look (probe, crawl or a save's live check, hop known) decides. Anything else
  (nothing stored, Google's verdict, which is never live, a look older than today, a followed redirect) gets one
  cache-bypassing GET as Googlebot without following redirects (`probe`, at most 6 per site per run), recorded
  `{"url", "day", "state": ok|noindex|redirect|canonical|temporary|walled|error|unknown, "status", "source",
  "by"?: header|meta|header+meta, "meta_index"?, "final"?, "hop"?}`, and that answer decides. When no look can be taken (cap spent, walled, failed):
  Google's verdict alone defers the save ("no live look"), never judges the page; a followed redirect fails closed.
- Used by: `link_job` (no new link to such a target, no save into such a source), the fixer's planned and batch saves,
  Tier A, seo-auto, refresh publishes, merges (keeper), and `searchdata.refresh_index`: no URL Inspection of a page this
  runner's own look saw noindexed or permanently moved; Google's own verdict never skips one (an inspection is how it
  is refreshed), and canaries and recovery re-inspections (`recovery.reinspect_urls`, C32.C) always stay. Existing links to such pages are a report: `links_to_noindexed` `{"day", "links", "pages", "sources", "top"}`
  in the same file and in the dashboard's `writes`; never an automatic unlink.

### C36.D Trust pages noindexed by anyone (source `pages:trust_noindex`)
- Trust pages (`pagestate.is_trust`): whole path segments only, `prune.TRUST` (about, author, contact, privacy, terms,
  editorial, disclaimer, disclosure, cookie, accessibility, fact-check ...) plus `TRUST_EXTRA` (methodology,
  review-methodology, corrections, corrections-policy, editorial-policy, safety-disclaimer, medical-disclaimer,
  disclosure, fact-checking ...); a word inside an article slug (`/food-safety-tips/`) never makes one.
- The crawl probes them (from stored lists only; 20 a run, each at most once in 7 days, a walled answer included) and
  keeps one owner row per site (`key` `trust-noindex-<domain>`, `urls`) listing those noindexed by another writer
  with the evidence (header vs meta, and when a meta robots says index under a header noindex). Priority P1
  (`priority.FIXED_PRIORITY`), routed `owner` (`routing.route`): "noindexed by another writer; this engine does not
  change it". Read-only. Pages of a row the owner closed or dismissed are never listed again. A listed page that now
  answers 404, redirects, is walled or indexable drops out of the list with a note; the row closes (evidence
  `trust-check: ...`) when no listed page still serves noindex.

### C36.E Other writers' re-dating (`aeo/churn.py`, `data/churn/<domain>.json`)
- From the WordPress listing (corpus sync, or the listing alone when no slot is free): posts whose modified date moved
  in 7 days that no "sent" journal line of this engine explains (15 minutes) were re-dated by others.
  `{"day", "source", "window_days", "total", "redated", "by_others", "share", "threshold": 0.2, "over", "examples"}`.
  A journal that cannot be read gives `share: null` (missing, never 0).
- `churn.defer(domain, day, kind, reasons, claims)`: while `over` (measured within 2 days), internal_links,
  internal_redirect, faq_schema, meta_trim, Tier A answer-first summaries and seo_title/seo_description rewrites wait.
  Never deferred: Tier A claim removals, a missing title or description, internal_404, affiliate_rel,
  owner-approved refreshes, duplicate drafts, prune and consolidate. A Google update hold defers nothing here: the
  owner's hold split (CLAUDE.md: only CTR titles, refresh drafts and switch-offs wait) is applied where those are
  written (`seo_auto.HOLD_SAFE`, refresh, impact).
- Without the AEO helper (no keep-modified), `internal_links` waits: those saves moved modified dates.
- Shown as one line ("other writers re-dated X of Y posts in 7 days (Z%, day)") by the doctor (connections.json `writes.<d>`),
  the standup (daily and Monday, inside the line caps) and the dashboard (`writes.<d>.churn_line`).
- Dates: of the 23 engine saves on record that moved a modified date, 21 new internal links and 1 unlink (2026-12-01..10)
  were on sites without the helper; without the helper `internal_links` now waits. The 23rd (gearuptogrow.com post 5973, 2026-12-16) changed
  a Link Whisper keyword link, which the plugin re-added on save; such links (`wpil_keyword_link`) are never changed by
  the link pass and are reported once (`info`).

### C36.F Measurability (`aeo/experiment.py`)
- One kind per page: a page this engine wrote with kind X takes no other kind for 28 days, and no new link points at
  such a page; a link save counts as an `internal_links` write on its target (from the fix records' `target`) as well
  as on its source; exempt: internal_404, affiliate_rel (compliance), content_refresh, seo_meta, duplicate_draft,
  and, as in the holdout, a Tier A claim removal and a missing title or description (`other_kind(reasons, claims)`).
  When the gate refuses a Tier A page's answer-first summary, Tier A keeps only its claim removal (`summary: False`).
- Baseline before every write: `allocation.spend/take(url=...)` stores `data/baselines/<domain>.json`
  `{norm url: [{"day", "kind", "google": {"week", "clicks", "impressions"} | null, "bing": {...} | null,
  "inspection": {"verdict", "coverage", "indexing_state", "last_crawl", "inspected"} | null}]}` (last 10 per page),
  stored data only. `recovery.track` uses it (`"source": "pre-write snapshot"`) when no inspection in the log predates
  the repair, only if that inspection itself does.
- Holdout: `experiment.held_out(domain, kind, url)`, sha256 of `aeo-holdout-v1|domain|kind|norm url`, 20% of pages per
  kind. It covers only optional edits (`experiment.holdout_reason`): internal links (by target), Tier A answer-first
  summaries, seo_title and rewrites of an existing description. Never held out: Tier A claim removals, a missing
  title or description, compliance, broken-path fixes and owner-approved writes. `impact.what_works` uses the kind's
  holdout pages as matched controls when 5+ qualify (`holdout_controls`), else the whole pool.
- Bing while Google is held: a unit whose span overlaps a Google update stays `confounded` and never feeds a
  verdict. Only while the hold is active, the kind's row carries an informational `bing_read` from those units'
  Bing weekly page data (20+ pages); the verdict stays `held` and nothing is switched off. After the hold the units
  stay left out, as CLAUDE.md says.
- `routing` asks `allocation.writable` too: a seo-auto candidate the gate refuses is left out of `seo_takes`
  (`engine_gate`), and a fix row (internal_links, internal_redirect, faq_schema, meta_trim) whose every page the gate
  refuses today is routed `info` with the reason, so no row is `auto` that the writer always refuses.

### C36.G Who closed a swept row
- `outcomes.attribute_sweeps` (after each `store.sweep`) adds to `closed_by` `{"attributed": engine|other_writer, "by"}`
  from the stored saves between the row's `added` and the close: this engine with the row's own kind (an
  internal_links row matches a fix record by its `target`), else another writer's save. No save: unchanged (unknown).
  `outcomes.closures` counts `other_writer` as attributed.

### C36.H Link pass reuses the crawl
- Each link in `data/crawl/<domain>-redirects.json` carries `checked` (C11.C). `fixer.crawler_answers` takes those
  asked today (exact_key) that answered 301/308 with a location or 404/410; the link pass uses them instead of a
  resolution (a redirect still has its final page fetched; a 404 is asked again before a job changes the link). Never
  stored in the multi-day cache. Stats: `crawl_reused` includes them.

## C37 Engine v26: time and requests from the first v25 production run (2026-12-18)

The 2026-12-18 morning took 776 s and about 3,700 requests (`step_requests`). The record showed what took the time:
the 12-11 inspection cohort came due together, every execute result of 12-10 expired on the same day, small sites'
hrefs were asked again every day, and revisions were read for pages that could not be pruned. Nothing here changes a
write ceiling (`aeo/limits.py`), a prune or consolidate gate, an update hold or the C25.7 wall rule.

### C37.A URL Inspection asks again only when it can tell something new (`searchdata.interval_for`)
- A URL is due `interval(url)` days after its last inspection. The interval is `inspect_due_days(url)` (6-12), stretched
  to as many days as the page's state has held, up to `STABLE_MAX_DAYS` (28). The state is the indexation bucket plus
  `last_crawl`, read from impact's inspection log (`data/impact/inspections/<domain>.json`, first and last inspection
  of each state) and the newest row in gsc_index.csv. A state the log has not seen yet holds 0 days.
- These keep the 6-12 day schedule: pages never inspected, and pages this engine wrote within 28 days. Engine writes
  are read from `data/baselines` (C36.F), every `data/fixes` record dated in the window (its `url` and a link's
  `target`: link saves, seo_meta, duplicate_draft, whatever the result), `data/consolidate` (keeper and weak post,
  the record's date or a keeper save) and `data/prune`.
- Repairs keep their re-inspection after going live and at 7/14/28 days (recovery slice, C32.C). Verified recovery
  pages (`data/recovery/<domain>-checks.json` http 200) in the same slice keep the 6-12 day schedule too.
- `growth`'s recovery view shows the same next-inspection day.
- A canary (indexation.canary_urls) is skipped for the day when both hold: its state has been unchanged for
  `CANARY_STABLE_DAYS` (14) or more, and it was inspected yesterday. It is then asked every other day. A canary this
  engine wrote within 28 days never rests.
- Measured: the 12-18 plan on the pre-run data (`875bbe9`), replayed offline without sibling gating, falls from 364 to
  160 URLs. Production had 263 inspections with sibling gating. Est. 80-150 fewer inspections a day once settled,
  about 45-80 s of pull.

### C37.B Research and prepare reuse recent looks (`modules/execute.py`)
- `REUSE_DAYS` = 28. A live look a handler took within REUSE_DAYS answers again while its inputs are unchanged.
  The handler still runs at the result's expiry (`RESULT_TTL_DAYS`) and records a result, but sends no request for
  such pages.
- Every reuse map is keyed by the exact address (`exact_key`): a ?lang= copy is never answered by its base page's
  look, nor the reverse (C36.C).
- research.sitemap_drops: per URL, the stored record with `http` and its own `day`. A record whose WordPress REST
  read failed (`failed`) is not reused.
- research.noindex: per URL, a proposal (`checked`, legacy: the report's `updated`) is reused only while its inputs
  are unchanged: triage's `noindex` flag, whether the engine's own prune record names the page, and the helper's
  robots field. A proposal records `robots_field`; one that could not read the SEO plugin's field
  (`seo_plugin_field: not readable`) without the field is looked at again once the helper exposes it (one features
  read a run, only when such a proposal is up for reuse).
- prepare.* rows covered in full: only items older than REUSE_DAYS, or walled, are looked at again. An item keeps the
  day it was looked at (legacy items: the report's `updated`), so a rewrite never refreshes it. New URLs come first,
  as before (C28.D).
- prepare.entity_facts reuses a report that found something. prepare.cannibalization reuses each page's title and
  headings, and recomputes demand and the verdict from stored data.
- A walled look (C25.7) and a failed read are never reused (`execute.reusable` refuses `walled`, `failed` and
  `why: WALL`). prepare.og_image marks a page it could not read `walled` and a REST listing or media read that did
  not answer 200 with JSON `failed`; a listing that answered without the post is a look.
- Measured: replay of 12-18 on the pre-run data took 357 stub requests on origin/main and 156 on v26 (the rest are URLs
  never looked at yet). Est. execute on an expiry day from 125.6 s to about 40 s. The research.noindex 103 s on
  affiliatemarketingforsuccess goes to about 0.

### C37.C Revisions only where a write could follow; titles before cosines
- prune.plan's `edit_review` applies the GA4 gate (`ga4=not ga4_only`), so a page with GA4 visits is never reviewed.
  While only GA4 data is missing, the list stays as before.
- prune and consolidate ask `allocation.gate` before any revision read. With no slot: `revision_review_wait`, no
  read. This fails closed: the pages stay left by the edit rule.
- Measured: 42.1 s and about 17 requests on 12-18.
- `consolidate.similar_pairs` scores the title overlap first and skips a pair below `min(TITLE_MIN, TITLE_QUERY_MIN)`,
  which no pair can pass below. The result is the same.
- Measured on a synthetic 468-post corpus: 21.9 s to 2.8 s. Est. gearuptofit from 19 s to about 3 s.

### C37.D Crawl link checks
- `crawler.internal_links` asks an off-sitemap href again only once `LINK_RECHECK_DAYS` (3, aeo.corpus
  REDIRECT_DAYS) have passed. Never-checked hrefs come first, capped at 50 as before.
- `fixer.crawler_answers` reuses a 301/308 checked within REDIRECT_DAYS and not after the day. A 404/410 counts on its
  own day only, and is asked again before a job, as before.
- An llms.txt link whose HEAD answered 200 is remembered in the crawl state (`llms_ok`) for `LLMS_OK_DAYS` (7). Any
  other answer is asked again, and a link this run's own Googlebot GET saw answer anything but 200 loses its
  remembered 200 (`crawler.llms_ok_kept`).
- Est. about 215 paced link checks plus their redirect finals, and about 70 HEADs, saved a day: roughly 35-45 s of
  crawl wall time.

### C37.E Page-state evidence (`pagestate.py`)
- A crawl row carries the day its page was fetched, not the crawl's `updated`. A plain 200 of a sitemap page is
  dated with the crawler's `verified_clean` day (set only after the runner's own Googlebot fetch saw a clean 200; a
  skipped, walled or unverifiable fetch leaves no new day); a redirect or noindex row with `last_checked`; a page off
  the sitemap (critical pages, fetched every run) with `updated`. A row older than PROBE_DAYS is no evidence. A page
  fetched days ago is therefore no look of today: `check_before_save` probes it (PROBE_CAP).
- The crawler keeps those days per norm url (no query), so a row of a ?lang= copy is no evidence at all: the copy's
  own look decides (C36.C).
- `crawler.quick_facts` stores `noindex_by`: the probe's own reading (`pagestate.noindex_from`: X-Robots-Tag and meta
  robots for every crawler or Googlebot, `noindex` and `none`).
- Trust pages:
  - A clean Googlebot crawl row of the last PROBE_DAYS counts as looked at only when it carries `noindex_by` (read
    as the probe reads it); an older row without it does not. A row with `noindex_by` set is a noindex.
  - One page is probed once: slash, http and www spellings are one page; a ?lang= copy is its own page, probed and
    listed on its own (C36.C).
  - The probes run in parallel, each recorded under store.LOCK.
  - A last segment made of a trust word plus the site's first host label (`/editorial-policy-micegoneguide/`) is a
    trust page. This is read-only reporting.

### C37.F Reports and routing say what the writers will do
- On a day with no free slot, `fix.planned` and `write_budget_full.planned` count only jobs a free slot would let go.
  Kinds held by churn or by a missing helper go to `held: {"churn"|"no_helper": n}`.
- `links_to_noindexed` is counted from the synced corpus on such days too (`fixer.link_sources`, no request).
- `routing.route`: while `churn.defer` holds a WRITABLE_CHECKED kind site-wide, a row of that kind that names no page
  (the links-plan row) is `info` with the reason.
- `allocation.gather` bids no seo_title/seo_description while the stored seo-auto run `waiting` names what the site
  lacks and is at most `WAITING_DAYS` (3) old; an older one says nothing of today. During a Google update hold, or
  while the doctor finds the Search Console data stale (`doctor.stale_for`, C27.E, as `seo_auto.run` gets it), it
  bids only `seo_auto.HOLD_SAFE` reasons, as `seo_auto.run` writes.

## C38 Engine v27: shared-quota contention, close attribution, crawl and fix time, one owner-queue route (2026-12-18)

Measured on the 2026-12-18 morning record (engine v25; v26 merged after it and is not yet measured in production) and
main's stored data. Nothing here changes a write ceiling (`aeo/limits.py`: 3 requests a site in 24 hours, 8 in 7
days), a prune or consolidate gate, an update hold, the C25.7 wall rule, or the C6 rule for `crawler monitor:robots`.

### C38.A Shared quota and lock compare-and-swap (`sharedlocks.cas_attempts`, `limits.reserve_shared`)
- A compare-and-swap loop makes at least `CAS_TRIES` (5) attempts, then more while `CAS_BUDGET_SECONDS` (3 s) have not
  passed, at most `CAS_MAX_TRIES` (60), with jittered exponential back-off (0.02 s x 2^n, capped at 0.5 s, x 0.5-1.0)
  and no sleep after the last. `reserve_shared`, `Locker.acquire` and `Locker.release` use it (each is the same
  FileCAS `.guard` / GitHub 409 contention case).
- A GitHub 422 that is not a sha mismatch (branch protection, a bad path) is no lost race: `GitHubCAS.write` raises at
  once, so the caller fails closed without retrying (`shared_budget_unknown`; a lock "store unreachable"). A 409 or a
  422 naming the sha is a lost race and is retried.
- `reserve_shared` reads the clock after each read of the record: a reservation another process stamped after this
  call started is not "in the future".
- Fail closed as before: a CAS never confirmed raises `shared_budget_unknown`; a missing or malformed record is never
  bootstrapped. Cause of the red main CI: five tries in ~0.3 s lost to a descheduled winner holding the guard, and the
  clock read before the loop, gave `held:shared_budget_unknown` instead of `held:site_24h` (a lost write slot when two
  processes reserve on one site).

### C38.B Close attribution (`outcomes.attribute_sweeps`)
- Also judged: closer closes that name no closer (`closed_by.how` "closer", `closer()` unknown: indexation,
  publish-index), and every unattributed close of the last `ATTRIBUTE_DAYS` (7) days, each up to its own close day.
  The autopilot runs it after every run with steps, swept today or not; it reads and saves the actions file holding
  `store.LOCK`.
- "engine" for a site-level row (no page named): `index:utility_in_sitemap` when a prune noindex whose `why` is
  `utility` has result `noindexed` in the row's window; `index:concentrate` only when its verified prune noindexes and
  merges in the window account for the rate's rise (`_concentrate_explained`): the indexable total fell by at least
  the n pages written, and removing them alone (none indexed) gives at least the rate at the close (counts at the
  raise from the row's "N/M indexed" evidence or the indexation history, at the close from the history). Prune runs on
  exactly the sites under 50% indexed, so a write in the window alone proves nothing. Missing counts: unknown.
- "other_writer" when the sitemap lastmod the crawler stored for one of the row's pages (`data/crawl/<domain>.json`
  `lastmod_checked`) falls strictly between the day the row was raised and the day it closed, the page is a post or
  page in the corpus cache whose own `modified_gmt` is that lastmod to the second (the front page, the posts page and
  archives carry the newest post's date in Yoast and Rank Math sitemaps: never judged), and no save of this engine
  (coord._derived records, prune records, every retained write-journal "sent" line, not only the 30-day telemetry
  window) is within a day of it. A later lastmod hides the window: nothing is said. No request is made; anything else
  stays unknown, never guessed.
- Replay on main's data (17 non-housekeeping closes in the 7 days to 2026-12-18, writes suppressed): attribution
  coverage stays 1/17 (0.059). The corpus cache (`.cache/wp`, gitignored, kept on the runner by actions/cache) is not
  in the repository, so no page's own modified date is known offline; 5 closes (#50, #112, #134, #241, #270) have a
  lastmod in their window and become other_writer on the runner only if the cached date matches (not measured). The
  review's first replay (6/17) counted lastmods that need not be the page's own.

### C38.C Crawl: a redirect's Location is not fetched twice (`crawler.link_answers`)
- Profile of the 2,508 crawl requests of 2026-12-18 (from the run record and data/crawl, no fetch): page GETs 1,704
  (Googlebot 764, GPTBot 340, OAI-SearchBot / ClaudeBot / PerplexityBot / Bingbot 150 each on the full-crawler set of
  ~20 pages a site), internal-link checks 382 (309 first hops, 73 redirect Locations), trust probes 118, llms.txt HEADs
  plus robots.txt, sitemaps and llms files 304 (est. ~240 HEADs).
- `check_links` takes a Location's final answer from this run's own Googlebot GET of that exact address (a clean 200
  served there with no redirect, not walled or unverifiable) or from a C32.D-fresh sitemap page's clean stored row (as
  `llms_known`); a page whose fetch today failed is always asked again. Replay of `-redirects.json`: 27 of the 73
  Locations were the same GET again (measured); with fresh rows up to 60 (upper bound, lastmod assumed unchanged).
  Each saved request is also a second of the one-a-second link pacing.
- Trade-off (as C32.D): a fresh stored row up to 7 days old can show a Location as a clean 200 although a redirect
  was added there since without moving its lastmod; the link's own first hop is still asked, and a page whose fetch
  failed today is always asked again.
- Not changed (contract or detection): the full crawler set per UA (a WAF or CDN rule answers per User-Agent, which
  no other UA's fetch shows), comparison/top-demand/critical/recent pages fetched daily even when fresh (C32.D keeps
  them daily: on gearuptofit 93 "best/vs" URLs a day, est. up to ~90 GETs the owner could release), and the llms.txt
  rotation (gearuptofit's 1,391 links rotate every ~12 days, beyond LLMS_OK_DAYS: no repeat to cut).

### C38.D Fix step: corpus reads in parallel (`WordPress.posts_by_ids`, `post_index`)
- The 117 s fix step was gearuptofit's corpus sync (112 s: 692 posts by id, 100 a request, and 15 listing pages, one
  after another) while no save could be sent (write budget full on 6 sites). Both reads now take `read_workers` pages
  at a time (the fixer sets `link_workers`: at most 4, never above the site's concurrency), same order; a site that
  takes 2 at a time or fewer (mysticaldigits) is read one after another, as `all_posts`. The listing's fallback when
  WordPress sends no page count keeps the listing's 60 s timeout. Read-only GETs: no backup,
  live re-check, revert, lock or quota path changed. Est. gearuptofit's sync ~112 s -> ~35-45 s and the fix step to about the
  next-slowest site (~60 s), not measured.
- No fixed sleep was on the critical path: the run applied 0 saves (POLITE_PAUSE, RECHECK_AFTER and the unlink /
  duplicate-draft waits only run around saves).

### C38.E Owner queue (`routing.trust_listed`)
- Owner-visible rows on 2026-12-18 (executor owner, not grouped): 63. By source: publish-to-index 21 (engine-prepared
  proposals: one decision per URL, C26.A), group:monetization 8, crawler monitor 7 (6 sitemap-drop research rows: an
  unpublish or noindex by another writer is no proof of intent; 1 bytes drop), gsc:cannibalization 4 (research found
  different intents: content work), group:content 4, seo:template 3 (a plugin setting), triage:suppressed-historical 3,
  group:noindex 2, one each for index:discovery, index:concentrate, links, crawler monitor:robots, triage:noindex,
  monetization, group:entity-facts, group:revenue-tracking, gsc:ctr_opportunity, fix (a Link Whisper keyword link)
  and pages:trust_noindex. All but one are the owner's by the existing contract.
- A `triage:suppressed-historical` row whose page an open `pages:trust_noindex` row lists is info naming that row:
  the same indexing decision is asked there. The site's open trust rows are read once per routing pass (SiteData): a
  trust row raised or closed later in the same pass counts from the next pass. Replay: 63 -> 62 (#345). Est. 60 once v26's trust check lists the two
  `-micegoneguide` policy pages (#346, #347) too.
