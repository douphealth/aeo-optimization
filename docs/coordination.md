# Coordination with the sibling engines

Four engines act on the same nine sites. `aeo/coord.py` keeps this one from spending a shared API quota on a URL a
sibling already handled, and from saving a post a sibling saved days earlier. It reads the siblings' public
repositories read-only and never writes to them. It publishes this engine's own actions in `data/coord/<domain>.json`
so the siblings can read them too.

Investigated 2026-12-03 from the siblings' code, workflows and published state (GitHub API, read-only). Measurements
below are from this repository's `data/` and the siblings' published files on that day.

## The siblings

| Engine | Runs | Acts on the nine sites | Publishes about its own actions |
|---|---|---|---|
| **douphealth/amazon-optimization** (`ace`) | GitHub Actions: `daily-boxes.yml` 03:41 UTC daily; `weekly-audit.yml` Mondays 05:17 UTC; `control.yml` on dispatch | IndexNow (`ace/indexnow.py`, `INDEXNOW_KEY`, changed pages by fingerprint); URL Inspection up to 1,900 per property per run (`ace/gsc.py` `INSPECT_DAILY_CAP`, re-checks pages older than 7 days, part of `ace pull`); Search Analytics, Bing and GA4 pulls; WordPress saves on 8 sites (product boxes, affiliate links, disclosures, rel: `WP_AUTH_<DOMAIN>`) | `data/indexnow/<domain>.json` (URL → fingerprint, one `last_submission` day); `data/gsc/<domain>/index.csv` (one dated inspection per URL); `data/edits.csv` (every save: date, site, url, post_id, change); `data/purge-queue.json`; `data/last-run.json` |
| **douphealth/index-engine** | The owner's Windows PC: Task Scheduler `tick` every 10 minutes, daily run at 10:30 local (`engine/config.py` `DAILY_RUN_TIME`) | URL Inspection up to 1,950 per property per day (`INSPECT_DAILY_LIMIT` 2,000 − margin 50, own counter only, `engine/google.py`); IndexNow, else Bing URL Submission within Bing's daily allowance (`engine/submit.py`); sitemap and feed submissions to Google and Bing (`engine/sitemaps.py`); approved internal links into WordPress (`engine/links.py`, ≤5–10 per site per day), approved cleanups, noindex and 301s (`engine/cleanup.py`, `engine/prune.py`); same Search Console service account and Bing key (`GSC-Bing.txt`) | Nothing readable: state is `out/index_engine.db` (SQLite) on the PC and a login-protected dashboard (`/api/state` answers 401) |
| **douphealth/backlink-command-center** | GitHub Actions `autopilot.yml`: cron 3× an hour, a cycle when one is due | Outreach email to third-party sites (`outreach_mode: send`, cap 12 a day); Bing URL Submission up to 100 per site per day (`scripts/autopilot/bing.mjs`) and a small rotating URL Inspection share (`searchconsole.mjs`), both **off** on 2026-12-03 (`BING_WEBMASTER_API_KEY` and `GSC_SERVICE_ACCOUNT_JSON` not set there); internal-link *suggestions* only (no WordPress login in its workflow) | `public/data/autopilot.json` (stage status, 200 internal-link suggestions); its per-URL Bing and inspection records are sealed in `public/data/vault.json` |
| **douphealth/aeo-optimization** (this engine) | GitHub Actions `aeo-autopilot.yml` hourly; morning and afternoon slots | Bing URL Submission ≤100 per site per day (`aeo/modules/bing.py`); IndexNow for newly published pages that pass the checks (`publish_index.py`, only if `INDEXNOW_KEY` is set; it is not, and is not needed: Bing URL Submission covers Bing, run records say "not used"); URL Inspection `inspect_per_day` (300) per site (`searchdata.refresh_index`); WordPress saves: `internal_links`, `affiliate_rel`, opt-in `faq_schema`/`answer_box`, approved refreshes | `data/coord/<domain>.json` (this document) |

Bing's URL Submission allowance is per site and Bing reports what is left (`GetUrlSubmissionQuota`), so engines that
read it before sending already share it. Google's URL Inspection quota (2,000 a day and 600 a minute per property,
<https://developers.google.com/webmaster-tools/limits>) is not reported: each engine counts only its own calls.
IndexNow has no allowance; one IndexNow call reaches Bing, Yandex, Seznam, Naver and Yep.

## Overlaps found (evidence)

| # | Overlap | Engines | Evidence | Measured |
|---|---|---|---|---|
| 1 | The same URLs sent to Bing twice: by IndexNow and by Bing's URL Submission API | amazon-optimization (IndexNow), aeo (Bing API); index-engine too (unreadable) | amazon `data/indexnow/<d>.json` at commit `12fb58e6` ("Submit all nine sites via IndexNow", 2026-11-26); aeo `data/bing/submitted/<d>.csv` | aeo sent 1,818 URLs to Bing's API on 2026-11-30 to 12-03 (732, 452, 324, 310 a day). 1,817 of them were in amazon's 2026-11-26 IndexNow batch; **546 had not changed since**, so Bing already held their content. Of today's 315 Bing candidates, the first version of coord held 291 (92%) by the newest batch day; that day proves nothing for a given URL (see "How the decisions work"), so coord now holds only pages that last changed before amazon's 2026-11-26 full batch. Not re-measured under that rule |
| 2 | The same URLs inspected by two engines within a week, on one 2,000-a-day property quota | amazon-optimization (weekly, ≤1,900), aeo (daily, ≤300 per site), index-engine (daily, ≤1,950, unreadable) | amazon `data/gsc/<d>/index.csv` (2,405 URLs inspected 2026-11-27); aeo `data/search/<d>/gsc_index.csv` | aeo already merges amazon's file before inspecting (`searchdata.pull_sibling` → `merge_index`): 0 of the 2,405 re-inspected within 7 days. The reverse is open: aeo's due rule (6–12 days) reaches 1,398 of them before amazon's next weekly pull on Monday 2026-12-07, which re-inspects every row older than 7 days without reading aeo: **est. up to 1,398 duplicate calls that day** (medium confidence). On a Monday the three engines can ask for 1,900 + 1,950 + 300 on one property; each stops at HTTP 429, so the cost is calls lost to whichever engine runs last, not errors |
| 3 | The same posts saved by two engines days apart | amazon-optimization (1,116 posts saved 2026-11-26 to 12-03, 820 on 11-28 alone), aeo (fixer and refreshes, 260 saves) | amazon `data/edits.csv`; aeo `data/fixes/<d>.json`, `data/refresh/<d>.json` | 125 posts saved by both in 30 days, 122 within 3 days of each other. **124 of aeo's 260 saves (48%) came 0–3 days after amazon saved the same post** (112 `faq_schema`, 11 `internal_links`, 1 refresh). Each save can move the modified date and sitemap lastmod; two engines that read a post, then save, can also overwrite each other |
| 4 | Two internal-link engines on the same sites | aeo (`auto_fix: internal_links`), index-engine (link autopilot, owner-approved); backlink-command-center lists 200 suggestions | aeo `sites.yaml` `auto_fix`; index-engine `engine/links.py`; backlink `autopilot.json` `internal_links` (gearuptofit 30, plantastichaven 46) | Not measurable from here: index-engine's `link_ops` table is private |
| 5 | Affiliate link markup managed twice | amazon-optimization (`affiliate_link_added` 26, `affiliate_rel_added` 1 in `edits.csv`), aeo (`auto_fix: affiliate_rel`) | as above | Covered by row 3's check |
| 6 | Outreach to the same third-party sites | backlink-command-center sends; aeo's citation hunt drafts an owner-review queue | backlink `autopilot.json` (`outreach.sent` 12 on 2026-12-03); aeo `citation_hunt.py` | Not measurable: backlink's prospect list is in its sealed vault. aeo never sends (CLAUDE.md) |
| 7 | Search data pulled twice | all four pull Search Console and Bing | each engine's pull code | Read quotas (Search Analytics 1,200 a minute per site) are not near their limits: no action |

## Recommended ownership

Per site, one engine owns each action; the others read its record before acting. Nothing below is enforced in a
sibling repository by this change: rows marked *sibling change* need a change there.

| Action | Owner | Others |
|---|---|---|
| IndexNow | amazon-optimization (holds `INDEXNOW_KEY` and the key files; resends only pages whose text changed) | aeo: `should_submit(kind="indexnow")` before its publish-time IndexNow call. index-engine: read `data/indexnow/<d>.json` (*sibling change*) |
| Bing URL Submission API | aeo-optimization (daily, quota-aware, recrawl asks for URLs Bing failed to fetch) | aeo skips URLs a sibling sent to IndexNow after their last change (`should_submit(kind="bing", changed=…)`). index-engine: prefer this engine's record over a second send (*sibling change*). backlink-command-center: keep `BING_WEBMASTER_API_KEY` unset there |
| URL Inspection | amazon-optimization's weekly sweep (Monday) for the full set; aeo for pages due mid-week and pages it just published or changed | aeo: `should_inspect` and `inspect_room`. amazon and index-engine: read `data/coord/<d>.json` and skip URLs inspected within 7 days, subtracting its `usage.inspect` from their daily cap (*sibling change*). backlink-command-center: keep `GSC_SERVICE_ACCOUNT_JSON` unset there |
| Sitemap submissions | index-engine | aeo and amazon do not submit sitemaps |
| WordPress: product boxes, affiliate links, disclosures | amazon-optimization | aeo holds any save on a post amazon saved within 3 days (`post_recently_edited`) |
| WordPress: internal links | one engine per site, chosen by the owner (today both aeo and index-engine add them; gearuptofit is in index-engine's `STRICT_SITES`) | the other proposes only |
| WordPress: noindex, 301, cleanups | index-engine (owner-approved) | aeo reports, never applies |
| Content refreshes, answer-first intros | aeo-optimization (owner-approved, fact-checked) | — |
| Outreach | backlink-command-center sends; aeo drafts for the owner | the owner checks the queue against backlink's dashboard before sending anything by hand |

## How the decisions work

`aeo/coord.py`, all offline-testable (the network is an injectable `fetch(url) -> (status, text)`):

- `should_submit(domain, url, kind, days=30, changed=None)`: held when an engine sent the URL within `days` and on or
  after `changed` (the page's last modified day). For `kind="bing"` an IndexNow send counts (IndexNow reaches Bing);
  for `kind="indexnow"` only an IndexNow send does (IndexNow also reaches Yandex, Seznam, Naver, Yep). Recrawl asks
  for URLs Bing failed to fetch should not ask. An undated send (below) holds only with `changed`.
- `should_inspect(domain, url, days=7, changed=None)`: held when an engine inspected the URL within `days`.
- `post_recently_edited(domain, url_or_post_id, days=3)`: `go` is False when another engine saved the post (matched
  by WordPress post id, or by URL with http/https/www merged) within `days`. This engine's own saves count only with
  `include_self=True`.
- `inspect_room(domain)`: URL Inspection calls left today on the property, 2,000 − 50 − what readable engines spent
  today. Google counts the day in Pacific time and the engines date rows in their own zones: est.
- Every `Decision` has `go`, `reason` (who, what, which day), `repo`, `day` and `unknown`: the engines that also do
  this but whose record could not be read. index-engine is always in `unknown` until it publishes a coord file.
- Addresses match with `exact_key` for submissions and inspections (Google and Bing treat `/a` and `/a/` as two
  URLs) and with `norm_url` for posts.
- amazon's IndexNow file dates only its newest batch (`last_submission`), and that day proves nothing about a given
  URL: its fingerprint misses small, link and schema edits, a control `resubmit-page` rewrites `last_submission` for
  the whole site, and several batches can run between two reads. So none of its claims is dated (`exact: false`):
  each carries the latest possible day of the URL's last send and the earliest (`since`), and holds a send only
  when the page last changed before that earliest day, inside the window.
  - First read: the earliest day is amazon's first full batch for the site, 2026-11-26 (commit `12fb58e6`, "Submit
    all nine sites via IndexNow": every URL in the file was sent then or later; `coord.FULL_BATCH`). A page changed
    on or after it is not held, whatever `last_submission` says. Without a known full batch nothing is held.
  - `sync` remembers per repository and site the fingerprints, that full-batch day (`#full_batch`) and the file's
    `last_submission` (`#last_submission`) in `data/coord/seen/<domain>.json`. A URL new or changed in a later read
    was sent after the previous read's file: its earliest day is that file's `last_submission`, its latest the new
    one. An unchanged URL keeps its days.

Failures never block a run: a sibling that does not answer, answers 5xx or 429, sends a file over 8 MB or a file that
does not parse is `unknown` for the rest of the run (one failed request opens the circuit for that repository);
reads share a 60-second budget per run (5 s connect, 20 s read per file). Files are cached per run, so
`data/edits.csv` and `autopilot.json` are read once for all sites.

## `data/coord/<domain>.json` (schema `portfolio-coord/1`)

Written by `coord.sync` (the daily `coord` step) and `coord.record` (right after an action). One header field and one
claim per line, so git diffs stay small. Served at
`https://raw.githubusercontent.com/douphealth/aeo-optimization/main/data/coord/<domain>.json`.

```json
{
 "schema": "portfolio-coord/1",
 "repo": "douphealth/aeo-optimization",
 "domain": "micegoneguide.com",
 "updated": "2026-12-03",
 "keep_days": 30,
 "acts": ["bing","indexnow","inspect","edit"],
 "covers": ["bing","edit","inspect"],
 "usage": {"bing":{"2026-12-03":12},"inspect":{"2026-12-03":120}},
 "claims": [
  {"kind":"bing","url":"https://micegoneguide.com/best-bait-for-mouse-traps/","day":"2026-12-03","detail":"Bing URL Submission API"},
  {"kind":"edit","url":"https://micegoneguide.com/x/","day":"2026-12-02","post_id":"123","detail":"internal_links"},
  {"kind":"inspect","url":"https://micegoneguide.com/y/","day":"2026-12-03","detail":"PASS"}
 ]
}
```

| Field | Meaning |
|---|---|
| `kind` | `bing` (Bing URL Submission API), `indexnow`, `inspect` (URL Inspection call), `edit` (a WordPress save) |
| `url` | the exact address acted on; an `edit` may carry only `post_id` |
| `day` | `YYYY-MM-DD` of the action, in the writer's time zone; `exact: false` (sibling files only) marks it as the latest possible day, and such a claim holds nothing here |
| `post_id`, `detail` | the WordPress id; the fix, change or verdict |
| `covers` | kinds this file lists every time the engine acts. A kind in `acts` but not in `covers` may be done without a claim: treat it as unknown |
| `usage` | calls per kind per day (at least the claims of that day; repeated calls on one URL count each time) |

One claim per kind and address, the newest; nothing older than 30 days. `bing` and `edit` claims come from this
engine's own records (`data/bing/submitted/<d>.csv`, `data/fixes/<d>.json`, published refreshes in
`data/refresh/<d>.json`); `indexnow` and `inspect` appear once the modules call `coord.record` (integration below).
A sibling that publishes the same schema at `data/coord/<domain>.json` in its own repository is read without a code
change here.

`data/coord/report/<domain>.json` (for the dashboard): `siblings` (per repository: `state` ok|none|unknown,
`claims`, `covers`, `acts`, `note`), `overlaps` (`submitted_by_both`, `inspected_by_both_7d`,
`posts_edited_by_both`, `posts_edited_by_both_3d`, `by_repo`, over `window_days` 30), `inspect_today`
(`left`, `used` per repository, `unknown`) and `unknown` per kind. This engine's side of the overlaps is every dated
action its records hold, not only the newest claim per address: every save in `data/fixes` and `data/refresh`, every
Bing submission's latest day, and every inspection recorded in the run (earlier runs' inspections only by their newest
claim, the one dated per-URL record kept). A URL or post shared with two siblings counts once in the totals; `by_repo`
counts it per sibling. The dashboard shows it in Growth intelligence, card "Sibling engines" (`intel.coord`).

## Integration (not wired in this change)

| Where | Hook |
|---|---|
| `aeo/cli.py` `PER_SITE` | `"coord": coord.run`; in `due()` add `"coord"` right after `"pull"` in the morning steps |
| `aeo/modules/bing.py` `submit_run`, after `todo = candidates(...)` | keep recrawl URLs as they are; filter fresh and changed ones with `coord.should_submit(site.domain, u, "bing", changed=<audit modified day>, today=ctx.day).go`; after `sent = bingapi.submit(...)`: `coord.record(site.domain, "bing", batch[:sent], ctx.day)` |
| `aeo/modules/publish_index.py` `run`, before `submit = indexnow_submit(site, passing, ctx.log)` | `passing = [u for u in passing if coord.should_submit(site.domain, u, "indexnow", changed=<published or modified day>, today=ctx.day).go]`; after a 200/202: `coord.record(site.domain, "indexnow", passing, ctx.day)`. In `inspect`: skip URLs where `should_inspect(..., days=1)` is held; record the inspected ones |
| `aeo/searchdata.py` `refresh_index` | `limit = min(limit, coord.inspect_room(site.domain, today).left)` before `todo = …`; after `rows = inspect_urls(...)`: `coord.record(site.domain, "inspect", [{"url": r["url"], "detail": r["verdict"]} for r in rows], today)` |
| `aeo/modules/fixer.py` job loop (next to the "already edited this run" branch) and `link_one` source choice | `d = coord.post_recently_edited(site.domain, job["url"], today=ctx.day)`; when `not d.go`: `result "deferred"`, `detail d.reason` (deferred is not recorded, so the next run tries again). In `link_one`, skip a source post the same way |
| `aeo/modules/refresh.py` `publish`, before `wp.save` | the same check; a held refresh stays approved and is tried the next day |
| `aeo/site.py` / dashboard | done: `_intel_coord` reads `data/coord/report/<domain>.json` into `intel.coord` (sibling status, the four overlap counts, URL Inspection room, unknown per kind; a missing file stays missing); Growth intelligence shows it in the "Sibling engines" card |

## Limits

- index-engine and backlink-command-center publish nothing per URL; while they act, decisions name them in
  `unknown` and do not account for them.
- The siblings must read `data/coord/<domain>.json` for the overlaps in rows 2 and 3 to close from their side.
- amazon's IndexNow claims are ranges between two batch days, never one URL's day; holds based on them say "est.".
  Once 2026-11-26 is past the 30-day window, a URL unchanged since the first read is held only after amazon sends it
  again with a new fingerprint.
