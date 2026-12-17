# AEO engine — working notes for Claude

This repository runs Answer Engine Optimization for the portfolio in `sites.yaml`. The eleven AEO
skills in `.claude/skills/`, plus search-console-seo, new-business-pitch-builder and portfolio-growth-command-center, are the specifications; `aeo/modules/` implements each one as code that
GitHub Actions runs on schedule (`.github/workflows/aeo-autopilot.yml`).

| Skill (`.claude/skills/…`) | Module | Command |
|---|---|---|
| aeo-crawler-visibility-monitor | `aeo/modules/crawler.py` (+ page audit) | `python -m aeo crawl` |
| aeo-lost-citation-alert | `aeo/modules/lost_citation.py` | `python -m aeo alert` |
| aeo-daily-standup | `aeo/modules/standup.py` | `python -m aeo standup` |
| aeo-publish-to-index-pipeline | `aeo/modules/publish_index.py` | `python -m aeo publish-index` |
| reddit-aeo-engagement-tracker | `aeo/modules/reddit.py` | `python -m aeo reddit` |
| weekly-aeo-seo-report | `aeo/modules/weekly.py` | `python -m aeo weekly [--publish]` |
| ai-citation-target-hunt | `aeo/modules/citation_hunt.py` | `python -m aeo hunt` |
| aeo-question-panel-refresh | `aeo/modules/panel.py` | `python -m aeo panel [--approve 1,3]` |
| aeo-comparison-page-monitor | `aeo/modules/comparison.py` | `python -m aeo compare` |
| aeo-entity-consistency-audit | `aeo/modules/entity.py` | `python -m aeo entity` |
| docs-answerability-pass | `aeo/modules/answerability.py` | `python -m aeo answerability` |
| search-console-seo | `aeo/modules/gsc.py` (runs `aeo/vendor/search_console_seo/gsc_analyze.py`) | `python -m aeo gsc` |
| new-business-pitch-builder | `aeo/modules/pitch.py` (runs `aeo/vendor/pitch_builder/build_pitch.py`); its method drives `plan.py` | `python -m aeo pitch …`, `python -m aeo plan` |
| portfolio-growth-command-center | `aeo/modules/triage.py` (runs `aeo/vendor/portfolio_growth/classify_url_inventory.py`); `fixer.py` gates writes with its `validate_action_plan.py` | `python -m aeo triage` |
| (owner decision 2026-12-08: pages from real demand) | `aeo/modules/demand.py` (briefs; WordPress drafts with `demand_draft`) | `python -m aeo demand [--apply]` |
| (owner decision 2026-12-08: keep only what works) | `aeo/modules/impact.py` (`what_works`, `switch_off`) | `python -m aeo impact` |
| none: revenue per organic visit, measured in GA4 (morning cadence, after `alert`; no API calls) | `aeo/modules/revenue.py` (reads `data/search/<domain>/ga4_revenue.json`, writes `data/revenue/<domain>.json` and `portfolio.json`; `plan.py` reads its value per visit; shapes in `docs/engine-contracts.md` C9) | `python -m aeo revenue` |
| none: GEO/AEO evidence per site (morning cadence, after `revenue`; no API calls) | `aeo/modules/geo.py` (reads only files other modules wrote; writes `data/geo/<domain>.json`) | `python -m aeo geo` |

Beyond the skills: `answers.py` (the AI-answer tracker), `opportunities.py` (SEO), `monetize.py`,
`generate.py` (llms.txt + JSON-LD), `fixer.py` (WordPress fixes, opt-in), `indexation.py` (Google index
coverage per URL), `links.py` (internal-link plan), `impact.py` (before/after results), `bing.py` (Bing index and
crawl health, URL submission; API client in `aeo/bingapi.py`), `doctor.py` (data sources and freshness).
`refresh.py` (content refreshes: exact edits to a post, drafted by Claude or written by hand, published after
approval) and `aeo/control.py` (owner decisions from the dashboard's control API in `functions/api/`, or
`aeo decide`). The contract between them and the dashboard is `docs/control-and-refresh.md`.
`aeo/scchecks.py` (owner-verified Search Console UI checks in `data/google/search-console-checks.json`: a
recent "no manual action" turns the suppression ask into a watch item). `aeo/llm.py` (drafting providers: Anthropic, OpenAI, Gemini; tiers cheap/standard/flagship with fallback on 429/5xx and
a per-run "limit reached" stop; web search stays Anthropic only; GitHub Models was retired 2026-07-30 and is not used).
`answer_intel.py` (`python -m aeo answer-intel`: share of voice on discovery questions only, fan-out gaps, open
questions, brand-answer accuracy against `entity.canonical`; per-answer reading in `aeo/answer_text.py`; every answer
and report line is an API observation, not the consumer apps or AI Overviews; contract C20).
`updates.py` (Google update awareness: Search Status Dashboard and Search Central feeds, update holds, per-site
update impact), `aeo/quality.py` (site trust signals, edit velocity, pages exposed to the 2026 core updates, and the stale-year and
unverifiable-claim content checks whose pages refresh drafting takes first),
`aeo/comment_control.py` (owner decisions from GitHub issue comments), `consolidate.py` (merges thin, overlapping
posts into the strongest one on sites under 50% indexed: sections moved, old post drafted, 301 via helper v4; `aeo unmerge`), the WordPress helper
`infra/wordpress/aeo-engine-helper.php` (installed by `infra/install_helper.py`; version 3 adds the Yoast / Rank Math
noindex fields). `prune.py` (pruning: noindex pages with no traffic over the stored history, `prune_noindex`) and
`aeo/housekeeping.py` (per-run artefacts nobody reads). Engine v4: `aeo/priority.py` (P1–P4,
value/unit/basis/confidence and executor on every open action; archive of old done actions), `aeo/aivis.py` and
`aeo/bing_ai.py` (AI visibility without LLM keys: GA4 AI referrals, index and crawler eligibility, Bing AI Performance
CSV drop-ins), `aeo/modules/seo_meta.py` (owner-typed titles and descriptions), `aeo/modules/seo_auto.py` (engine
titles and descriptions from the page's own words, `aeo seo-auto`), `aeo/wake.py` with
`.github/workflows/aeo-tick.yml` (the engine's own hourly clock). Engine v14: `aeo/routing.py` (who does each open
row: fix kinds, watch rows, per-site group rows, stale closes; contract C24). Engine v17: `aeo/execution.py` (the
execution model on every open row, the handler registry; `executor` derives from `execution`),
`aeo/modules/execute.py` (`python -m aeo execute`: read-only research, prepared patches in `data/prepared/`,
re-fetch validation), `aeo/outcomes.py` (verification, failures, autonomous and owner rates, 7/28/90-day windows),
`aeo/bloat.py` (index-bloat report, report only); contract C26. Engine v18 (C27): coord leases and fail-closed saves,
`aeo/aimeasure.py` (sampled citation / referral / proxy), the private dashboard detail (`/api/detail`), stale-source
write holds (`doctor.stale_for`), indexation-first routing, the low-value and revenue-tracking groups. Engine v19 (C28):
redirect-aware re-checks, re-check slots for older saves, unlink as an undo, prepared reports that continue across runs,
group rows with every member's report, slowest-site-first scheduling, publish-index in the quota ledger, final states
for saves past their re-check window, a corpus sync that reads only changed posts. Data shapes between modules and the
dashboard: `docs/engine-contracts.md`. Google's rules and how the engine follows them: `docs/google-2026.md`.

Engine v20 (C29): `aeo/sharedlocks.py` (the portfolio's shared write lock, ACE's `ace/locks.py` protocol; every
mutation in `aeo/wp.py` goes through `WordPress._write`), `aeo/journal.py` (write journal, kept on a failed push),
`aeo/ownership.py` with `contracts/ownership.yaml` (who owns which work; URLs the Index Engine claimed are skipped one
by one, never a site-wide hand-off; prune/consolidate protections), `llm.validate_endpoint` and `aeo ai-test` (optional own-key endpoint, off).
Engine v21 (C30): `aeo/recovery.py` (per-URL indexation recovery cohort, report and proposals only), `aeo/privacy.py`
(`aeo secret-scan`, `retention`, `privacy-plan`; read-only), `sharedlocks.readiness` (doctor's enforce-readiness
line), `revenue.split`, `site.DEFER` with `more.json` and `aeo/firstpaint.py` (first-paint slices; regenerate
`aeo/dashboard/first-paint.json` with `python -m aeo.firstpaint <dist>` after changing what the today view reads),
`http.count_requests` (`step_requests` in run records).
Engine v22.1 (C32): `aeo/lockscheck.py` (`python -m aeo locks-check`, read-only lock readiness into connections.json),
`journal.pending/settle_from/dead_letters` (earlier runs' open write outcomes settled from the live post before any new
write to it; never resent; unsettled ones hold new writes and after 3 runs become one owner row), ownership.yaml v3
`writes`/`conflicts`/`siblings` (GrowthPilot publishes nothing), `recovery.cause/repairs_for/track` (root cause per URL,
repair and handler, 7/14/28-day index state after a live repair), `crawler.fresh_urls` (weekly turn for unchanged clean
URLs; never a URL saved since its last check, `recent_saves`), `priority.freshness`, `journal.settle_field` and
`aeo decide journal settle <request id>` (field writes settle from the field), `execution.empty_prepare` (a prepare with
0 items is no result), `site.split_sites`/`read_more` (more.json per site, dist/sites/<domain>.json, C32.G).
Engine v25 (C36): `aeo/allocation.py` (a site's free write slots, `limits.free_slots`, read before any read for a write
and given to the highest-value writes across steps; `allocation.writable` is the one gate bids, writers and routing
share), `aeo/pagestate.py` (never save into, link to or inspect a noindexed or permanently moved page; trust pages
noindexed by others are one P1 owner row), `aeo/churn.py` (other writers' re-dating), `aeo/experiment.py` (one kind
per page for 28 days, a baseline before every write, a seeded 20% holdout).

## The owner queue (engine v14, C24)
- An open row the owner must read is a failure of automation unless only a person can do it. Route new kinds of rows
  in `routing.py` (auto where an `auto_fix` kind does it, info where the engine already did what it may or there is
  no action, else owner) and give the reason in `route`. Never loosen prune/consolidate gates to empty the queue.
- Group rows (`group:<name>`) never delete members: members stay open with `grouped_into`; a group under two open
  members dissolves with the reason. Where the engine can look something up read-only, it does, instead of asking.
- Execution model (v17, C26.A): never mark a row AUTO_* without a handler in `execution.registry()`; a research,
  prepare or validate handler is read-only (GET, capped, walls never judged) and hands the decision back to the owner
  with its findings; a proposal (noindex lift, redirect map, title) is one decision per URL, never bulk, never live.

## No-AI mode (owner decision 2026-12-09)
- `sites.yaml` `ai: {provider: none}`: no AI provider is used, whatever keys are set, until the owner sets `auto`.
  Never present an AI key as a step, gap or to-do (doctor, dashboard, standup, weekly, inbox, setup_secrets); AI
  features read "not used (owner decision)". AI-only steps (answers, answer-intel, hunt) are one line; the AI part of
  alert, panel, compare, reddit, refresh, demand, gsc, seo-auto and answerability is one line and the rest runs.
- AI visibility is measured from GA4 AI-assistant sessions, Bing's AI Performance export and the crawler's AI-bot
  checks. Never add a provider call. Tier A's answer-first summary is the extractive quick answer
  (`tier_a.quick_answer`): sentences copied verbatim from the page, never rewritten. Contract C21.

## Rules that carry over from the skills
- Follow `docs/google-2026.md` (verified 2026-12-01). Never recommend FAQPage markup for Google (rich results ended
  2026-05-07), llms.txt as a Google signal, one page per query variant, or self-promotional outreach. Content work asks
  for first-hand evidence, not volume. Tier A edits that add no new facts (removing unverifiable first-person money
  claims, an answer-first summary built only from the page's own text; `aeo/modules/tier_a.py`, C15) publish on their
  own; everything else, summaries on health, safety, money, review or product pages included, needs the owner's fact
  check, which a batch approval on the "AEO drafts" issue provides (C3). Tier A edits are small engine edits: they
  keep the modified date (helper) or count against `non_substantive_daily_cap`.
- While a core or spam update rolls out, and until the site's Search Console data covers its end + 7 days
  (`updates.evaluation_hold(day, domain)`), do not judge or act on traffic changes. Edits that judge no traffic
  change still run then (2026-12-09): Tier A (claim removal, page-grounded summaries) and a meta description where
  none exists; CTR titles, refresh drafts and the switch-offs stay held, and impact leaves rollout edits out.
- Never change a year on a page to make it look current: a stale year is fixed by a refresh that updates the content,
  published only after the owner's fact check (C3). `refresh.screen` drops edits that only set a year.
- Small engine edits are non-substantive: they keep the modified date (helper) or are capped per day; never move dates
  to look fresh.
- `store.sweep` closes an action only when its module reported, for that site and that run, the keys of every
  current finding (`current_keys`, C6) and the action's key is not among them. Opt in only a module that recomputes
  all its findings (today gsc, bing, monetize, links, opportunities, triage, and the crawler's robots.txt actions
  `crawler monitor:robots`, only on runs that read robots.txt and the whole sitemap), never an event-style one.
  Event-style owner asks expire only through `priority.expire_events` (C17.C): sources in `EXPIRE_SOURCES`, never
  P1/P2, valued or a blocker (`EXPIRE_NEVER`), not raised for 7+ days and over 3 clean runs of their step (a skipped,
  capped or bot-walled run is not clean). Never add a C6 source to it.
- The owner queue (C17.C): same source + same words is one row; a cross-site template is one row (`group`) that one
  decision closes everywhere (`store.close_group`) only when it points at one third-party link (`store.site_free`);
  asks that depend on each site's data stay per site. Rows closed with another site's decision say "closed with
  #id", never a change of their own. The default dashboard view and the Monday post show only P1/P2 and valued rows
  (`priority.in_focus`), the rest behind "show all"; a template is led by its best row (`priority.group_lead`).
- Read-only on every third party. Never post, comment, vote, email, submit forms or sign up anywhere.
  Drafts (Reddit replies, outreach) are for the owner to review and send by hand.
- Posts lead with "Do next", use numbers not adjectives, and respect the line caps (12; DM 4;
  weekly report under 40). DMs go only to the configured owner. Never @-mention anyone.
- Never invent baselines, history or canonical facts. Missing data is reported as missing.
- Engine SEO titles and descriptions (`seo_title`, `seo_description`; `aeo/modules/seo_auto.py`, C19) use only the
  page's own words and pass Tier A's no-new-facts checks (no number, claim, superlative, first person or year the page
  or field lacks; never a year to look fresh). Each description sentence and title part restates a page sentence,
  heading or part of the current title with the same polarity: never a negation dropped, a myth or a question stated
  as fact, a disclaimer, disclosure or author line. No query-led title on YMYL or product pages; the current title
  always stays. Never on pages about the site, utility pages or pages being pruned or merged; no two pages with the
  same text. Only through the helper with keep_modified, at most 5 pages a site a day per kind, never over a title or
  description the owner set (`aeo decide seo_meta`, pending or done), never again on a page whose engine write was
  reverted; a revert restores only fields still holding the engine's text. `seo_title` stays off unless the owner
  switches it on. A written description is replaced only by an AI proposal that passes the checks.
- Merges (`consolidate`): thin weak posts only, prose and lists only, never images, boxes, shortcodes or affiliate links;
  the weak post goes to draft, never trash; the redirect serves only while its address 404s; any failed live check
  undoes all, keeper first and by the merge's own class (never by matching text); a keeper that cannot be cleaned
  keeps the post drafted and the redirect. Never auto-undo a post the owner published again (`owner_restored`).
- The only writes to live sites are the fixes named in `auto_fix` (consolidate and prune_noindex included), on sites whose
  `WP_AUTH_<DOMAIN>` secret is set, with a backup and a live re-check, plus owner `seo_meta` decisions (text the owner
  typed), plus owner-approved prepared repairs (`aeo/prepared.py`, C34: one decision per URL bound to the proposal's
  fingerprint, at most 7 days old: an in-content H1 demotion, a noindex lift, a recovery redirect for a confirmed 404;
  backup, receipt, journal and shared lock first, the owner's limits respected, the H1 demotion waiting out update
  holds, a live re-check that undoes the write at once when it definitively fails, an owner revert with expect checks),
  plus the helper install (`aeo helper`, dispatched by the owner, never scheduled; one site first, switched off again if the site stops answering).
  Switching Code Snippets on starts every snippet stored there as active: the installer switches those off at once
  and lists them in `data/helper/` (`aeo helper reactivate=ID,…` restores them). Never re-enable them unasked.

- Google's fetch (URL Inspection) may classify pages the runner cannot see as Googlebot, always labelled "verified by
  Google's fetch on <last_crawl>", never as live: it never raises or closes a crawler regression, and never stands in
  for a challenge on AI crawlers alone.
- `duplicate_draft` only ever sets an unserved duplicate copy to draft (never trash or delete), after a cache-bypassing
  fetch shows the kept post served, with a JSON backup, a live re-check and an immediate restore if the check fails;
  copies at another exact address (`?lang=`) are never duplicates.
- A missing `INDEXNOW_KEY` is "not used", never a problem or an ask: Bing URL Submission covers Bing.
- Bing crawl-issue codes are Bing's last crawl, not the current state: re-check before reporting a URL as broken.
  Bing's crawl stats code_* columns (and in_index) are running counts of URLs, not events per day: compare, never sum.
  Google's URL Inspection verdict is only as new as its last_crawl: today's crawl overrules an older one.
  Compare addresses with `exact_key` when http/https/www variants matter; `norm_url` deliberately merges them.
- Internal links: the fixer finds sources by searching every published post's text, but edits a fresh copy (`wp.get`), never
  the copy read at the start of the run; one engine edit per post per run, one backup per fix (`<id>-<day>-<fix>.html`).
  Never in a callout, quote, table, product box or reference list. A failed post listing defers, it never parks a target.
- A content refresh never replaces or removes anything holding an image, an affiliate link, a shortcode or a
  plugin block; required edits all apply or none; a stale anchor marks the refresh stale, never forced.
  WordPress posts can have custom permalinks: find them with `WordPress.find(url)` (falls back to the post id
  the live page carries), never by guessing the slug.
- The control API writes only behind a verified Cloudflare Access login, and only appends decisions or starts runs.
- `control/settings.json` fix switches are the owner's deltas on sites.yaml (`enable`/`disable`); never store a copy
  of a site's whole list there (C25.2). A page walled for the runner (bot challenge, 401/403/429) is never judged
  as broken or unchanged: WordPress's own copy decides (C25.7).
- Estimates say est., state their confidence and effort, count overlapping findings once, and never add
  clicks, AI visibility and money together. A value the data cannot support is left unvalued.
- Engine v6 (docs/engine-contracts.md C13): `aeo/modules/prune.py` (auto_fix `prune_noindex`, cli step `prune` after
  triage; `aeo unprune <url> --site D` restores) noindexes, through the helper v3 robots field, pages with no Google
  click over the whole stored 16-month history and under 20 impressions in the last 90 days (the whole history when the daily rows do not reach back 90 days), no Bing click, no GA4 visit in 90 days
  (`ga4_pages_90d.csv`), no AI referral, thin, older than 180 days and unedited for 90, outside the navigation, on sites
  under 50% indexed; utility pages (cart, checkout, account, login, thank-you, search) of the open
  `index-utility_in_sitemap` ask too, never legal, contact or archive pages. A missing source blocks the site, never
  reads as 0. Backup + record before the write, live re-check, revert on failure, 10 writes a site a day, pause and
  update holds respected, validator-gated. Backlinks: Bing's inbound-link report (`bing_links.csv`, GetLinkCounts,
  read at most weekly; partial evidence) — a page with a known inbound link is never pruned, and a merge never goes
  into a keeper with fewer inbound links than the weak page. A stale or missing source blocks the
  site (Bing API pull with every weekly bucket, Bing link report complete and at most 14 days old, daily Search Console rows joining the 16-month file, GA4 not 403 or
  thresholded). A run stopped mid-save leaves `saving`: the next run settles it before any new write; `unprune` never
  overwrites a value someone else set and never frees a slot of the day's cap.
- Owner edits (prune, consolidate) are judged by what a WordPress revision did (`aeo/revisions.py`, C17.A): every
  visible word counts wherever it stands (callouts, tables, quotes, a changed number counts 3 words); only product boxes
  (BOX_MARK), shortcodes, short affiliate CTA lines, links, markup and written dates do not. Saves and revisions match
  one to one, quiet revisions first; only a save that writes words (or one stamped at the revision's time) explains
  a revision that changed words; 25+ unexplained words is an owner edit. Unreadable, unkept, trimmed (oldest kept
  revision inside the window) or unmeasurable revisions, and a moved date with no revision whose text differs from
  the newest, stay owner edits (fail closed); every write judges the post again; stored reviews only steer planning.
- Only the GA4 properties sites.yaml configures now count: read GA4 fields of meta.json through
  `searchdata.read_meta` / `current_meta`, never the raw file (C17.B); a removed property never blocks or asks.
- Growth OS (v22, C31): a pause is never refused (stale page, moved main, open operation, no manifest); other
  decisions need a main build of the last 48 hours and are bound to what was shown when applied. Nothing in the
  operations ledger is ever sent again by itself; a lost answer ends as found or "outcome unknown". Every rollback the
  engine makes sits in `with sharedlocks.restoring()`: only that passes the owner's daily limit (`control/growth.json`)
  and a missing journal line, and an edit of several requests asks `limits.refusal(need=n)` before its first one. Check
  the HTTP status inside `send` (`wp.answered`): "done" means WordPress said so. Ranking: value before handler cost.
- Control API (v22.1, C32.A): fail closed. Writes need DASHBOARD_HOST equal to the host (never a preview), the
  production branch, ALLOWED_EMAILS and Origin (or Sec-Fetch-Site same-origin); decisions other than the pause need
  GitHub's compare to say the build is on main. Never add a path that accepts a write when evidence is unreadable.
  The pause is the exception: an unreadable sites.yaml or a missing allow list never refuses it (login, host and
  origin still do).
- A field write passes `check` (settle_by, expect hash) to `WordPress._write`/`mutate` so a lost answer can be settled
  from the field; a write without it holds the post's later writes until the owner settles it.
- Write ownership (C32.B): a new write kind needs an entry in contracts/ownership.yaml `writes`
  (tests/test_v22_ownership.py). A recovery 301 is a proposal only; never apply it without an approved control kind.
- Parallel steps (`cli.PARALLEL_STEPS`: crawl, publish-index, indexation, triage, bing, fix, links, seo-auto, execute; 4 sites at a time, pull too): a module may join only if it touches its own
  site's files and remote properties and writes shared files only through `store` helpers (store.LOCK). Never
  `refresh` (except two lanes while AI is off, C13.A: keep its writes per site or behind a locked helper), `prune`, `consolidate`, or a module that reads `store.actions()`, edits rows and saves them itself (entity,
  answerability). `aeo/housekeeping.py` deletes only per-run artefacts no code reads; keep history files plain text
  (gzip defeats git's delta compression: measured 2x the packed growth).
- Demand briefs cluster query variants into one topic: one page or one section per topic, never per variant; a new
  page is asked at most once per site per 30 days, and an engine draft (`demand_draft`) is a WordPress draft only,
  with first-hand placeholders, never published by the engine.
- "What works" switches a fixer kind off only on a 99% loss of 5%+ over 20+ pages in 3+ change weeks (interval
  clustered by change week) against a matched control, confirmed 6+ days later with new evidence, outside update holds,
  not on a paused site or a `--no-fix` run, never a hygiene kind, consolidation or refresh, and never again after the
  owner switched it back on.
- Demand folds misspelt searches onto the site's spelling and never titles a page or H2 with a typo; a topic Google
  already maps to one page is an expand brief for that page. A demand draft that WordPress does not keep as a draft
  is recorded and goes to the owner at once.
- A slot is done only when its run record has no failed step; a retry re-runs only failed steps and sites (C23). Write
  steps stay idempotent across retries: record a save before or as it is sent, never only at the end of the step.
- v25 (C36): a site with no free write slot plans nothing (the corpus sync and re-checks still run). Over 20% of posts
  re-dated by other writers in 7 days, internal links, redirect hygiene, FAQ markup, meta trims, answer-first summaries
  and SEO rewrites wait; claim removals, missing titles or descriptions and broken-path fixes never wait; an update hold
  adds nothing to the hold split above. Without the helper, internal links wait. The holdout covers internal links,
  answer-first summaries, seo_title and rewrites of an existing description only. Google's verdict never decides a save
  or skips an inspection; a temporary redirect never blocks. Rollout units never feed an impact verdict (a Bing read is
  information only, during the hold).
- Control fails closed: when control or `control/settings.json` cannot be applied, no step in `cli.LIVE_WRITES` writes
  (those in `READ_ONLY_WHEN_FAILED` run with writes off); owner undo commands (`cli.UNDO_COMMANDS`) still run.
- A save waits when a sibling's published save record cannot be read this run (C27.A, fail closed); a lease is taken
  in `data/coord/<domain>.json` before every save, inspection and submission. seo-auto, refresh and demand never write
  from Search Console data the doctor finds stale (C27.E). An AI figure is labelled sampled citation, referral or
  proxy; a proxy is never presented as a citation (C27.H). Affiliate clicks are never revenue (C27.I).
- A re-check that followed a redirect to another page judges nothing (`served_elsewhere`, C28.A); an owner's unlink is an
  undo, never a write, and the link it removed is rolled back (C28.C; so are `content_revert` and `seo_meta_revert`).
  No save starves of re-check slots (C28.B). A prepare handler covers its row over runs, never stopping at its first
  20 URLs (C28.D). A save past its re-check window gets `final` and still counts as not live, never as live (C28.I).
- Every WordPress mutation goes through `WordPress._write` (C29.A): the page's shared lock, the copy check, the fencing
  token checked right before the request, the journal. Never add a write path around it; never switch the lock to
  enforce or drop observe as the default. A `WriteConflict` (or `LockRefused`, `LockDeferred`) means nothing was saved.
  A restore of the engine's own write of the run and every owner undo (`sharedlocks.undo`) go ahead when the lock
  store is down or unset, never over another engine's lock (recorded, reported). Status changes lock the post's own
  address, never a draft's `home/?p=ID`.
- Leave a URL's inspection or submission to the Index Engine only when its claims name that URL (`coord.should_inspect`
  / `should_submit`); never skip URLs site-wide. A sibling counts as doing a kind only with its own claims or usage of
  that kind on the site within 7 days, never from its `covers` list (`Coord.fresh`). A sibling that publishes no file
  never blocks; a published file that cannot be read blocks prune/consolidate. An unknown sibling's quota spend is held
  back, never counted as 0; calls are reserved before they are made (C29.B). No all-engine quota service exists: never
  fake one.
- `ai.provider: custom` is the only way an AI endpoint is called besides auto; its key only in the env variable named,
  the endpoint checked by `llm.validate_endpoint` before every request (C29.F). The repository stays `none`.
- Saved is not published: count a write as live or published only when a cache-bypassing fetch showed it. State causes
  you cannot see (e.g. why Google crawls a site little) as hypotheses, apart from the observation.
- The journal's "sent" line is required (C30.B), the demand draft's too: a write whose record cannot be stored is not
  sent (only a restore of the engine's own change or an owner undo goes ahead, with a warning); a lost or ambiguous
  answer (`wp.ambiguous`: timeouts, dropped or cut-off bodies, 502/504/520/524, an unreadable 2xx) is settled by
  re-reading the post, never by sending again, and is "unknown" unless the re-read shows the change. Enforce readiness
  is a report: never set `AEO_SHARED_LOCKS` from code. Recovery proposals (C30.A) are never applied by the engine and
  never come from a Bing last-crawl status (a re-check first). A credential value never goes into a tracked
  file (`aeo secret-scan` runs in the tests and on every push); a secret's name is fine.
- `aeo/vendor/` holds byte-for-byte copies of the skill scripts. Never edit them; `tests/test_growth.py`
  checks their hashes against `aeo/vendor/MANIFEST.json`.

## Working here
- `python -m pytest -q` before committing. Tests never touch the network.
- `master/*.md` is generated from `data/`; change data or code, never the master docs.
- Add `--no-post` to any command to write reports without delivering them.
