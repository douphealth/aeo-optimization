# AEO Engine

Answer Engine Optimization for a portfolio of websites, run as a loop every day:

- **Measure** whether ChatGPT, Perplexity, Gemini and Claude name and cite each site for the questions its readers ask, whether every AI crawler can read every page, and how each page scores for answerability.
- **Alert** the morning anything moves (lost names and citations, competitor takeovers, crawler regressions), with the cause.
- **Act** on a short list of owned fixes: edit this page, publish that answer, pitch this listicle, fix this profile. Two safe fixes are applied to WordPress automatically.

It implements the eleven **Answer Engine Optimization** skills, plus **search-console-seo**, **new-business-pitch-builder** and **portfolio-growth-command-center**, from [`.claude/skills/`](.claude/skills/) as code that GitHub Actions runs on schedule. On top it adds indexation, Bing index and crawl health, URL triage, internal links, a value-ranked 90-day plan, impact measurement and monetization. One scheduler, one config file ([`sites.yaml`](sites.yaml)), nine sites.

## Engine v22.1: 2026-12-13

- **Control API fails closed** (C32.A): no write from a preview host, without DASHBOARD_HOST, ALLOWED_EMAILS or a
  same-origin request, or (except the pause) when GitHub cannot confirm the build is on main. `node --test tests/*.test.mjs`
  includes the isolated acceptance suite (`tests/control_acceptance.test.mjs`).
- **`python -m aeo locks-check`** (C32.B): read-only verdict on moving the shared write lock from observe to enforce.
- **Lost write answers are settled** from the live post before the next write to it, never resent; unsettled ones become
  one owner row after 3 runs. `contracts/ownership.yaml` v3 names one writer per write kind.
- **Recovery loop** (C32.C): a root cause per unindexed URL with value, its repair, recovery URLs first in the link plan,
  a fresh URL Inspection after a live repair and the index state at 7, 14 and 28 days (`data/recovery/<domain>.json`).
- **Crawl freshness** (C32.D): unchanged, clean URLs that nobody saved since wait for their weekly turn (replay: up to
  -39% planned page fetches). The pull reads the Search Console property list once, and publish-index reuses the
  pull's inspection of a due URL.
- **Field writes settle from the field**; `python -m aeo decide journal settle <request id>` settles one by hand.
- **Empty prepares** ("0 of N") stay the engine's and are retried, never shown as prepared.
- **Dashboard per site** (C32.G): a site view loads only its site's file (`dist/sites/<domain>.json`); today
  1.98 MB -> 1.25 MB on the same data.

## Engine v21: 2026-12-12

- **Recovery cohort:** on a site under 50% indexed, `data/recovery/<domain>.json` ranks every unindexed URL with
  recorded value (16-month Google, Bing, GA4, inbound links, affiliate clicks, ACE's commercial mark), with its
  diagnosis (observed apart from "not proven" hypotheses) and, for a valuable 404, a 301 proposal by content
  similarity; never applied (C30.A).
- **Journal:** a "sent" line that cannot be stored stops the write; every line has a stable `op_id`; a lost answer is
  settled by re-reading the post, never retried blind (C30.B).
- **Shared locks:** `doctor` reports whether enforce would be ready (store configured, 20+ locked writes, no refusal
  that would block the engine's own writes). A report only (C30.C).
- **Revenue:** GA4 key events per channel; each record splits actual, estimate, attribution confidence and missing.
  Stripe and affiliate-network earnings stay blocked without their secrets (C30.D).
- **Privacy:** `python -m aeo secret-scan` (tests and every push), `retention` and `privacy-plan` (dry runs) (C30.E).
- **Dashboard:** data.json carries only what the today view and the menu read (measured first-paint slices,
  `aeo/firstpaint.py`); the rest loads from `more.json` after the first paint: 1.54 MB -> 0.30 MB (-80.8%; gzip
  -76.3%) on the 12-11 data, every view unchanged (C30.F).
- **Run records:** `step_requests` per step and host (C30.G); "what works" counts sibling saves as changes (C30.H);
  engine rows carry `next_attempt` (C30.I).

## Engine v20: 2026-12-11

- **One write lock across engines:** every WordPress mutation (post saves, SEO fields, robots, redirects, status
  changes) takes the page's lock in amazon-optimization's `ace/locks.py` protocol, as index-engine does, checks the
  fencing token right before the request and refuses a save when the post changed since the copy being edited.
  Inert until the owner adds the `AEO_LOCKS_URL` (ACE's store: `github://douphealth/amazon-optimization@ace-locks`) and
  `AEO_LOCKS_TOKEN` secrets; mode `observe` until the repository variable `AEO_SHARED_LOCKS` says `enforce`. The
  engine's rollback of its own write and the owner's undo commands are never stopped by a lock store that is down;
  a run takes at most 120 locked writes on a GitHub store (GitHub's write limits), deferring the rest (C29.A).
- **Ownership:** `contracts/ownership.yaml` names who does what. A URL the Index Engine inspected or submitted (its
  public claims) is left to it, one URL at a time; every other URL stays this engine's. An engine whose quota spend is
  unknown is held back as 100 calls; calls are reserved before they are made, failures included (C29.B). Prune and
  consolidate never take a page the Index Engine is recovering or one with affiliate value; a sibling that publishes
  nothing never blocks them (C29.C). `doctor` shows "Index Engine claims: not published / unreadable / published".
- **Write journal:** `data/journal/` records each write before and after the request; a failed push keeps it in the
  Actions cache for the next run, and each write kind checks the live post so a lost record never writes twice (C29.D).
- **Honest autonomy figures:** the conditional rate is labelled and shown with its attribution coverage and the whole
  funnel; every close now records the module and evidence that closed it (C29.E).
- **Optional own-key AI endpoint** (off; the repository stays `ai: {provider: none}`), with an SSRF guard, a monthly
  budget and `python -m aeo ai-test` (C29.F). AI figures are kept in separate categories; llms.txt, AI markup and
  chunking are never shown as Google levers (C29.G).

## Engine v19: 2026-12-11

- **Verification:** a re-check that lands on another page (a redirect) is never judged live and names the redirect; older
  saves are never starved of the 30 daily re-check slots (last call first, then first looks oldest first); undos
  (`unlink`, content and SEO reverts) are never counted as writes and the writes they took back are rolled back
  (contract C28.A-C). A save past its re-check window gets its last word (`final`) and stays counted as not live (C28.I).
- **Prepared work:** prepare handlers cover a long row over several runs (20 URLs a run) and run again when the row's
  URLs change; a group row shows every member's report (C28.D-E).
- **Config and speed:** meta_trim, internal_redirect and internal_404 on gearuptofit.com and efficientgptprompts.com
  (helper live since 2026-12-10); parallel steps start the slowest site first; publish-index's URL Inspection calls
  are leased and recorded in the shared quota ledger (C28.F-H); the corpus reads only changed posts (C28.J);
  sitemap-drop research is dated and goes on its row (C28.K); reports of rows closed 30+ days ago are deleted (C28.L).

## Engine v18: 2026-12-11

- **Coordination:** leases in `data/coord/<domain>.json` before every save, inspection and submission; sibling leases
  honoured; a save waits when a sibling's save record cannot be read (fail closed); overlaps after v17's gates counted
  apart (contract C27.A).
- **Dashboard:** with `dashboard: {public: summary}` the public `data.json` is a summary; the detail loads only after a
  Cloudflare Access login through `/api/detail`. Off in sites.yaml until Cloudflare Access is set up
  (`infra/setup_remote.py`). The repository and its `data/` stay public (C27.D).
- **Holds and routing:** seo-auto, refresh and demand make no traffic-judged write from stale Search Console data (C27.E); content asks
  wait on sites Google barely indexes, and rows on pages with search history lead (C27.G); unvalued P3/P4 rows group.
- **Fixes:** seo_auto reads a page walled for Googlebot as a browser (plantastichaven: 9 candidates, 0 written on
  12-11); SEO fields listed on gearuptofit.com and efficientgptprompts.com (C27.F).
- **Labels:** AI figures are sampled citation, referral or proxy, and direct citation measurement says it is unavailable
  (C27.H); affiliate clicks are a proxy, never revenue, and GA4 revenue setup is one grouped owner row (C27.I).

## Engine v17: 2026-12-10

docs/engine-contracts.md C26.

- **Every open row says how it gets done.** `execution` is one of AUTO_EXECUTE, AUTO_RESEARCH, AUTO_PREPARE,
  AUTO_VALIDATE, BLOCKED_DEPENDENCY, MONITOR or HUMAN_APPROVAL_REQUIRED, with a registered `handler`, `risk`,
  `state`, `validation` and `rollback`. `executor` (auto / info / owner) is derived from it, so every view still works.
- **The engine looks things up before it asks.** The `execute` step (read-only) finds why URLs left the sitemap,
  confirms noindex per URL and who set it, prepares og:image, one-H1, Article schema, grounded title and redirect-map
  proposals and entity facts found on the site, and re-fetches claimed fixes. The owner then decides with the
  findings, one URL at a time.
- **GearUpToFit's helper is blocked by Code Snippets itself** (no snippet runs there, the site's own included);
  recorded in `data/helper/gearuptofit.com-status.json`, re-inspected weekly, never installed or probed on a schedule.
- **v16's extras made safe:** the index-bloat analysis is report only (no `/wp-content/`, 404/410 only, exact query
  names); the unreachable WordPress cache purge is removed; the autonomy counts read the real routing fields.
- **Sibling engines:** canaries and sitemap leavers wait 7 days for a sibling's inspection, overlaps say who acted
  first, a save waits when the post moved since the plan, and impact leaves sibling edits out.
- **Outcomes:** fixes seen live vs saved vs unverified, failures and rollbacks, rows closed by the engine vs the owner,
  owner rows open over time, and 7/28/90-day windows (missing windows say missing; update overlaps are not judged).

## Fixes from the first v12-v14 production run: 2026-12-10 (v15)

The 2026-12-10 morning run took 1342 s (2725 s the day before). Its audit found seven defects, fixed in v15
(docs/engine-contracts.md C25):

- **Related lines verify.** The engine's own `aeo-related` paragraph was read as a related-posts box and stripped, so
  59 saves stayed `saved` and 5 `unverified`. Engine classes are copy now; all 66 stored Related-line saves show the
  link when re-checked against their backups, and the crawler's link graph counts them. Related-posts plugin boxes
  stay out of the graph (`related_links`, display only): they never close an orphan or link-source row.
- **Dashboard switches are changes, not copies.** `control/settings.json` keeps the owner's per-site enables and
  disables on top of `sites.yaml`; plantastichaven.com gets back the five kinds added to sites.yaml since 12-04.
- **SEO fields on pages Google shows.** A missing or cut-off title or description needs one page impression in 28
  days or an indexed verdict (was 50+ non-branded impressions): 32 pages qualify instead of 1, at most 5 per kind
  per site per day.
- **Tier A reads a claim page once** until the post changes; the refresh record has a timing breakdown.
- **The run record says why** planned fixes did not apply (counts and top reasons per site); link targets refused on
  relevance wait for the posts to change instead of being retried weekly.
- **Routing after every run**, and one owner row for the canonical brand facts of all nine sites.
- **Walled pages** (plantastichaven's 403): body fixes are confirmed in WordPress's rendered content in the same run;
  an SEO field save that the stored field confirms stays saved/unverified (`stored_confirmed`) until a crawl after
  the save serves the new text; a long description there is compared with a recent crawl instead
  of being deferred every morning.

## The owner queue routed to the engine: 2026-12-09 (v14)

An open row you must read is a failure of automation unless only a person can do it. `aeo/routing.py` decides at every
standup who does each row and writes the reason to its `route` (docs/engine-contracts.md C24):

- **The engine's**: publish-index title, description, meta-trim and broken-link rows map to the fix kinds sites have
  (they pointed at a kind no site had); discovery and stale-verdict pages go to the link plan; triage's merge twins go
  to consolidate as candidates under its unchanged gates; approved refresh SEO fields are written through the helper
  when each one is grounded in the page; affiliate links, the GA4 outbound-click setting and lost AI landing pages are
  checked by the engine (read-only) instead of asked.
- **Watched, never asked**: Bing's running index counts, utility pages in the sitemap, sitemap feed reports, already
  noindexed posts, Person publishers and brand spellings, bulk date changes (one row), and prune/consolidate rows
  where the engine ran and its safety gates passed 0 pages (the gate counts are the evidence).
- **One row per site for real human work**: monetization ideas, content that needs first-hand facts, fixes waiting
  for the AEO helper, the noindexed-post population. Members stay open under the group (`grouped_into`) and the
  dashboard lists them under it; nothing is deleted.
- Rows take their source's current words (old wording kept in `history`); publish-index rows are judged by their own
  pages; earlier saves walled by Cloudflare are confirmed in WordPress's own rendered content, daily for 14 days.
- On the committed data of 2026-12-09: 159 open rows owned by you before, 42 after (no network).

## Retries, fail-closed control and honest outcomes: 2026-12-09

- **A failed step is retried the same day.** A slot counts as done only when no step or site in its run record failed. The next wake-up re-runs only what failed (a step for the failed sites only), merges the results into the same record and stops after two attempts; the run log then names what stayed failed. A checkpoint written after every step lets a run the job timeout stopped continue where it was. The fixer records each save the moment it is sent, so a retry never saves the same post twice.
- **Control fails closed.** If the owner's decisions cannot be applied or `control/settings.json` cannot be read, no step writes to a live site or a third party that run (fix, prune, consolidate, SEO titles, refresh publishing and Tier A, demand drafts, Bing and IndexNow submissions); read-only steps still run (refresh, demand and publish-to-index run their checks and drafts with writes off) and the retry picks the writes up after control. Decisions made meanwhile are recorded and wait for the repair; the owner's undo commands (unlink, revert-content, unprune, unmerge) still run.
- **Saved is not published.** A refresh or edit counts as published or live only when a cache-bypassing fetch of the live page shows it. The dashboard tile reads "Refreshes live"; a save the re-check did not see is labelled "saved, not seen live".
- **Next 5** on the dashboard's Today view: the five highest-ranked open actions the engine or you can do now, with evidence, est. value and confidence, who does it and its state.
- Suppression texts give the observation (indexed share, crawl count, no manual action as of a date) apart from the hypothesis (most likely an algorithmic quality assessment, not proven).
- `docs/public-data-inventory.md`: what the public repository holds, who reads it, and what a private-storage move would break.

## AI answers: recommendations, share of voice, fan-out and accuracy: 2026-12-09

Every AI-answer number is an **API observation**: what each provider's developer API answered with web search on, never
a measurement of the consumer ChatGPT, Claude, Gemini or Perplexity apps or of Google AI Overviews. Reports and the
dashboard say so on every line. The owner decided not to use any AI provider (No-AI mode below), so all of this stays
silent while `sites.yaml` says `ai: {provider: none}` (contracts C20, C21).

- **Per answer** ([`aeo/answer_text.py`](aeo/answer_text.py), stored by the tracker): *mentioned* (brand named),
  *cited* with the site's exact cited URLs, *recommended* (the site is a top-level list item, or one sentence puts it
  forward with no negation: deterministic, conservative rules in the module docstring) and *position* (its place among
  the list items, and its first citation's place among the cited URLs). `named`/`cited` stay for older readers.
- **Fan-out**: the web searches the engine itself ran (OpenAI `web_search_call` queries, Gemini `webSearchQueries`,
  Anthropic `web_search` tool queries; Perplexity reports none), stored on the answer.
- **Country**: a panel question may carry `country: GR` (ISO code, set by hand; no existing panel has one). OpenAI and
  Anthropic get it as the web search location; Gemini and Perplexity take none and the answer records "ignored".
- **`python -m aeo answer-intel`** ([`aeo/modules/answer_intel.py`](aeo/modules/answer_intel.py), every morning after
  the alert, no network): over the last 28 days of fresh answers, **discovery questions only** (category + buyer;
  brand questions are never in a discovery number): share of voice per cited domain, per engine and overall, with a
  platform breakdown (own site, competitors, Reddit, YouTube, forums, review/directory sites, marketplaces); recurring
  fan-out searches no page answers (checked against Search Console and the site's pages; up to two go to the
  Wednesday panel refresh as proposals, and matching demand briefs say the engines search it too); open questions
  where no site, or only forums and aggregators, is recommended, ranked by Search Console demand where known. For
  brand questions it flags clear contradictions of the canonical facts in `sites.yaml` `entity:` (founder, founding
  year, owner, HQ, name, category) with the cited URLs the claim most likely came from, as an owner action "trace and
  correct the source". Writes `data/answer-intel/<domain>.json` and `reports/<day>/answer-intel-<domain>.md`.
- **Dashboard** (AI answers): mentioned, cited, recommended and average position per engine, an R mark in the matrix,
  the engine's searches in each answer, and per site the share-of-voice table, open questions, fan-out gaps and
  brand-accuracy flags.

## SEO titles and descriptions from the page's own words: 2026-12-08

- **`seo_title` / `seo_description`** ([`aeo/modules/seo_auto.py`](aeo/modules/seo_auto.py), every morning after the
  fixer, `python -m aeo seo-auto [--apply]`), the owner's decision that edits adding no new facts publish on their
  own. A missing or cut-off field is fixed on any page Google shows (1+ impression in 28 days) or has indexed (v15);
  the other reasons come from Search Console (positions 1-20, 50+ non-branded impressions, a CTR verdict only when the
  clicks are under half of the industry curve scaled by the site's own click rate, with a Poisson test, and never on
  a site with almost no non-branded clicks) and the crawler's audit (title or description missing, cut off, or
  without the page's main query); never a page about the site, a utility or listing page, or one being pruned or
  merged. The title leads with the query as a heading or a plain page sentence words it (never from a negation, a
  myth or a question turned into a statement; never on a YMYL or product page), keeping the current title and the
  site's brand pattern (60 characters); a too-long title only loses a brand suffix the site does not use
  consistently; the description is the page's own first answer-like sentence about its topic (155 characters), never
  a disclaimer, disclosure, author line or breadcrumb. With an AI key the model may propose, but each sentence or
  title part must restate a page sentence or heading with the same polarity and pass Tier A's no-new-facts checks.
  No two pages get the same or nearly the same text. Written only through the WordPress helper with the modified
  date kept, 5 pages a site a day per kind, backup and live re-check, never over a title or description the owner
  set (`aeo decide seo_meta`), undone with `aeo decide seo_meta_revert <url>` (only fields still holding the
  engine's text; never written again), measured and switched off by "What works" like every fix. Since v14 both
  kinds are on for the helper sites for missing and cut-off fields only (`reasons: [missing, truncated]`; a
  description meta_trim could not shorten counts as cut off): seo_title was off only by the review default of
  2026-12-09, and the owner's 2026-12-08 decision (no-new-facts edits publish without a fact check) covers it. These
  reasons judge no traffic change, so they run during Google update holds; the CTR reasons stay off and held.
- **Not built**: alt text (47 images without alt on the six helper sites, all with only a file name to go on) and
  structured data (every sampled page already has Article, author Person, BreadcrumbList, WebSite, Organization).

## Engine v8 gates: 2026-12-08

- **Owner edits judged by what they did** ([`aeo/revisions.py`](aeo/revisions.py)): pruning and merging no longer
  treat every recent save as yours. With the site's WordPress login the engine reads the post's revisions and counts
  one as your edit only when it changed 25+ words you can see (anywhere: callouts, tables, quotes, a changed price or number counts as 3 words) that
  no engine or sibling save that writes text explains; links, product boxes, shortcodes, markup and date refreshes
  never count. Revisions it cannot read, or a trimmed revision history, still count as yours.
- **Removed GA4 properties no longer block**: only the properties sites.yaml lists now count (gearuptofit.com
  375653719 and frenchyfab.com 409497113 were removed on 2026-12-08); the pull drops their old errors.
- **A shorter to-do list**: the same ask from the same source is one row; an ask about the same third-party page on
  several sites (e.g. Amazon Content Partners on 8 sites) is one row that one Done closes everywhere (asks about each
  site's own pages stay per site); publish-to-index, entity and lost-citation asks not raised again for 7 days over 3
  clean runs close as expired (never a blocker such as an error page or a noindex). The dashboard and the Monday post
  show P1/P2 and valued items; the rest is behind "Show all".

## Pages from real demand, and keep only what works: 2026-12-08

- **Demand briefs** ([`aeo/modules/demand.py`](aeo/modules/demand.py), Thursday after the entity audit,
  `python -m aeo demand`): Search Console queries with 50+ impressions (over the stored windows, up to 90 days; 56
  days on every site as of 2026-12-08, the current and prior 28; brand searches left out as search-console-seo does) that no page
  answers (no page in the top 10, the pages Google shows rank beyond 20 or their title, H1 and H2s miss the query's
  key words, and no post's text covers it) are clustered into topics, so variants of one question make one page or
  one section, never one page each; misspelt searches ("sustainble", "content switching" for a page on context
  switching) fold onto the site's spelling first. A page that covers part of the topic, or that gets most of the
  topic's impressions already, gets an "expand it with section Y" brief (preferred); otherwise a new-page brief, raised to the owner at most once per site per 30 days. Each brief: the
  queries with impressions, clicks and position, the nearest page, a suggested title, H2s from the real queries, links
  to add from and to, and a "First-hand input needed" list (photos, measurements, what happened to you). One owner
  ask per brief (top 3 per site), never a second one when search-console-seo already asks for the same page; none
  new and no drafts while a Google update holds evaluation.
- **Drafts** (`demand_draft` in `auto_fix` or the dashboard switch, with an AI provider): at most one WordPress
  *draft* per site per week (a new page at most once a month), with `[ADD YOUR EXPERIENCE: …]` placeholders and every
  number turned into `[CHECK THIS NUMBER: …]`; a model text or heading that claims experience is refused, and model
  text cannot carry markup or a shortcode. The engine never
  publishes it. Without a provider key: briefs only.
- **What works** ([`aeo/modules/impact.py`](aeo/modules/impact.py), Monday): every engine change kind (internal
  links, redirect and 404 link fixes, description trims, affiliate rel, FAQ markup, duplicate drafts, refreshes,
  consolidation, Tier A edits, demand drafts, pruning) is measured per site on the changed pages against unchanged
  pages with the same level and trend, 28 days before and after (Google clicks, impressions, Bing clicks and
  impressions, GA4 AI referrals and AI-answer citations where there are data; the verdict is on Google clicks, else
  Bing clicks, else Google impressions, each only with 20 pages in 3 change weeks). A faster read, 14 days after the
  change, asks whether Google crawled and indexed the changed pages more often than matched unchanged ones (URL
  Inspection, logged after every daily pull in `data/impact/inspections/`; pages with another kind of change in the
  span are left out, and a page the log cannot tell is counted as unreadable, not waiting). More indexing can keep a
  kind on; more crawling never does (any edit invites a crawl); neither switches one off. Verdict per kind: helps, no effect, hurts, or not enough data (under 20
  pages or under 3 distinct change weeks; the interval treats pages changed the same week as one draw). A fixer kind
  that hurts with 99% confidence (a loss of 5% or more, with that search engine's impressions not up), confirmed by a
  measurement on the same metric 6+ days later with new evidence
  (more pages, or the earlier and the later change weeks each losing on their own), outside every Google update hold,
  is switched off for that site by an engine decision (`by: engine:impact`), which shows on the dashboard and goes to
  the owner inbox; switching it back on is final; a paused site or a `--no-fix` run is never written. Hygiene
  (affiliate `rel`), consolidation and refreshes are never switched off by the engine; pruning and drafts are
  counted, not judged per page. Dashboard: Results → "What works".

## Merging: 2026-12-08

- **Merging** (`consolidate`, [`aeo/modules/consolidate.py`](aeo/modules/consolidate.py)), the owner's decision of
  2026-12-08: on sites under 50% indexed, thin posts that overlap a stronger post on the same topic are folded into it
  and their old address answers 301 to it. Same topic means similar text (TF-IDF over titles, headings and prose),
  mostly the same title words once a site's title templates are discounted, and either shared Search Console queries or
  prose that itself says the same things (cosine 0.55; 0.40 for a weak page without any traffic whose title, templates
  discounted, scores 0.7: "7 / 10 Healthy Ground Turkey Recipes"). List counts in titles are not items. Never merged: two reviews of different products; titles whose
  model or item numbers differ, or a general page and a page on one item ("Angel Numbers" / "Angel Number 1212"); an
  "X vs Y" page into a keeper that does not name every side; a money or health page into a keeper whose title does not
  cover all its words. The keeper is the post with the most Google and Bing clicks, then inbound links (Bing's link
  report), GA4 visits, indexed status, impressions, internal links and words. A weak post with inbound links may merge
  (the 301 carries them) but never into a keeper with fewer inbound links than it; without a complete, fresh Bing link
  report the site's merges are blocked. A weak post must be thin (prune's rule: under 600 words or a thin class), or
  have 70% of its words move; it merges only with no traffic (prune's rule), or
  small traffic (up to 10 Google clicks, 30 GA4 visits) when the keeper has 5x as much and half its queries also bring
  up the keeper; never the homepage, trust or utility pages, navigation links, posts under 180 days old or edited by
  the owner in 90, and an affiliate page only into a keeper with its own affiliate links (the weak page's are dropped,
  never moved). Sections the keeper lacks (by heading and text) move in as plain prose and lists, before its
  conclusion or FAQ, up to 600 words, each element marked with the merge's own class; never images, tables, shortcodes,
  boxes, plugin blocks or affiliate links, and first-person money claims are dropped. The keeper's own links to the weak
  post are unwrapped (they would point at itself). Then the weak post becomes a draft (never trashed) and the helper
  (version 4, `redirects`) answers 301 for its address (and its feed, AMP and paged addresses), only while that address
  has no published post. Both pages are re-checked live; anything wrong undoes everything. 2 merges a site a day; a
  pair undone twice is left to the owner; paused sites, update holds, sibling and own 3-day holds respected; pruning
  never noindexes a keeper. `python -m aeo unmerge <old url> --site <domain>` first takes exactly that merge's sections
  out of the keeper (whatever was edited inside them since) and puts its links back, then publishes the post again and
  removes the redirect; if the keeper cannot be cleaned, nothing else is touched. A post someone publishes again by
  hand is recorded and never touched again. Publishing a post again fires WordPress's publish hooks, and browsers or
  CDNs may keep a 301 they saw, so an unmerge is best-effort for them. On for gearuptogrow.com,
  affiliatemarketingforsuccess.com, frenchyfab.com and mysticaldigits.com; it waits for `aeo helper` to upgrade them
  to version 4.
- Measured on a copy of the data (2026-12-08, public post listings, nothing written): 7 sites under 50% indexed, 47 clusters (52 weak posts)
  (gearuptofit.com 25, mysticaldigits.com 15, efficientgptprompts.com 6, frenchyfab.com 1, affiliatemarketingforsuccess.com
  0, gearuptogrow.com 0; outdoormisting.com's post listing answers 404), 2 merges qualifying today (both
  efficientgptprompts.com, which has no helper, so neither is written). 49 of the 52 weak posts (and 48 keepers) were
  edited within 90 days without an engine save on record, so they are left alone as owner edits; 30 weak posts have
  sections the keeper lacks (12,693 words in all, within the cap of 600 a merge).
- After the review of the same day (stricter rules, sibling saves read): 3 clusters (gearuptofit.com 1,
  mysticaldigits.com 2), 0 merges qualifying: the two mysticaldigits.com weak posts are not thin (3,712 and 4,510
  words), the gearuptofit.com one is an owner edit. Of the 116 pairs the first rules found, the prose rule (cosine 0.55
  without shared queries) alone drops 20, title templates alone 7, the subject rules alone 3; most fail several.
  With 0.40 allowed for a weak page without any traffic whose title scores 0.7 (owner decision, same day): 7 clusters
  (gearuptofit.com 4, mysticaldigits.com 2, efficientgptprompts.com 1), 1 merge qualifying (efficientgptprompts.com
  "Time Travel YA Writing Ideas" into "Time Travel Adventure Ideas", redirect only; no helper there, so not written);
  the 4 gearuptofit.com pairs (ground turkey recipes among them) are owner edits.

## Faster mornings, pruning and repository size: 2026-12-08

- **Parallel sites.** The slow per-site steps measured in `data/runs` (2026-11-28..12-08: indexation up to 414 s,
  triage 92 s, bing 35 s, all serial over 9 sites) now run 4 sites at a time, like crawl and publish-index; so does the
  morning `pull` (Search Console, GA4, Bing, URL Inspection). Shared files are written only through the store's lock
  and results come back in sites.yaml order. Bing API calls stay one at a time (one key), and URL Inspection keeps its
  20-minute budget shared across the sites. `fix`, `refresh`, `prune`, `entity` and `answerability` stay serial. Run
  records gain `step_seconds` (wall time per step).
- **Pruning** (`prune_noindex`, [`aeo/modules/prune.py`](aeo/modules/prune.py)): on sites under 50% indexed, pages
  that never earned anything are taken out of Google's index, reversibly, through the WordPress helper (version 3:
  Yoast or Rank Math noindex field). All of these must hold: older than 180 days and unedited for 90; 0 Google clicks
  over the whole stored Search Console history and under 20 impressions in its last 90 days (16 months for clicks, so clicks from before the 2026
  suppression count, and an old address that redirects to the page counts as the page; web search only, as stored); 0 Bing
  clicks in every weekly bucket Bing keeps (about 6 months, new file `bing_pages_all.csv`); 0 GA4 visits in 90 days (new
  file `ga4_pages_90d.csv`; a property answering 403 or thresholded blocks the site); 0 AI referrals; under 600 words or a thin triage class; not the homepage, a
  trust page (about, contact, legal) or a navigation link; no open refresh or decision; linked from at most 5 internal
  pages. A missing data source stops the site instead of counting as 0. Each write: backup, live re-check of the robots
  meta, revert when it is not there; 10 a site a day; paused sites, Google update holds and the skill's validator are
  respected. A run stopped between a save and its check is settled by the next run before anything new.
  `python -m aeo unprune <url> --site <domain>` puts a page back (refused if someone else changed the field since).
  Backlinks: a page with any inbound link in Bing's link report (`bing_links.csv`, GetLinkCounts, read weekly by the
  Bing pull) is never pruned; without a complete report from the last 14 days the site is blocked (unknown backlinks
  never count as 0). Bing's link graph is partial evidence: it only holds links Bing found. On for
  gearuptogrow.com, affiliatemarketingforsuccess.com and mysticaldigits.com (helper sites under 50%; not frenchyfab.com,
  whose GA4 property 409497113 answers HTTP 403, so its 90-day visits are never complete);
  it waits for `aeo helper` to upgrade them to helper version 3 and for the first GA4 90-day pull. Utility pages of
  the open "utility URLs in the sitemap" asks (cart, checkout, account, login, thank-you, search) are noindexed the
  same way; legal, contact and archive pages never.
- **Repository size** (measured; see below): history grows about 1.1 MB a day packed, not the 6 MB a day the local
  folder suggests. `aeo/housekeeping.py` deletes per-run artefacts nothing reads after their window.

## Google's 2026 rules, update awareness and a self-correcting scheduler: 2026-12-01

The engine now follows Google's rules as published on 2026-12-01; [docs/google-2026.md](docs/google-2026.md) maps
each rule, with its source, to what the engine does.
- **It stopped chasing things Google retired.** FAQ rich results stopped showing on 2026-05-07, so FAQ markup is no
  longer scored, asked for or added by default. Google Search ignores llms.txt, so it is no longer scored either
  (still generated for other engines).
- **It knows when Google updates.** Every morning it reads the Search Status Dashboard and the Search Central
  changelog. While a core or spam update rolls out, and until Search Console has a full week of data after it, it holds refresh drafting and "this page is
  declining" actions, as Google advises. A week after each update every site gets a before/after report. Today:
  the November 2026 core update finished on Nov 24; the December 2026 core update is pre-announced with no date.
- **Content work asks for evidence, not volume.** Refresh drafts carry 1-4 asks for first-hand material (what you
  used, measured, photographed); your words go in verbatim. Nothing publishes until you tick "fact-checked"
  (Google requires a human fact check of AI text). At most 1 refresh a day and 3 a week per site. Questions are
  answered on the page that already ranks for them, never on one new page per query.
- **New quality signals** follow the rater-guideline attributes Google now cites: first-hand experience, original
  images, methodology, author pages, outside citations, affiliate disclosure, `rel="sponsored"`, past years in
  titles, review markup, snippet controls, back-button hijacking. "best / vs / review" pages with affiliate links
  and no first-hand signals are listed as exposed to the November update's pattern.
- **New fix:** `affiliate_rel` adds `rel="sponsored"` to Amazon links that lack it.
- **WordPress helper** ([infra/wordpress/aeo-engine-helper.php](infra/wordpress/aeo-engine-helper.php)): keeps a
  post's date unchanged for small engine edits and lets the engine write approved Yoast or Rank Math titles and
  descriptions. Install it with `.venv\Scripts\python.exe infra\install_helper.py --wordpress-file <table>`
  (try `--dry-run` first).
- **More data:** daily branded vs non-branded clicks (Search Console API, 2026-11-16), a 120-day date x page
  history for per-page update analysis, GA4's "AI Assistant" channel, outbound affiliate clicks per page.
- **The scheduler fixes itself.** GitHub started scheduled runs 6.7 to 14.5 hours late in November. The workflow now
  wakes hourly and runs the morning chain once from 05:00 and publish-to-index once from 15:00 (Athens), whatever
  time the wake-up arrives. A step that fails turns the run red, which makes GitHub email you. GitHub's own hourly
  schedule fired only about once a day (Nov 28 to Dec 3), so `infra/setup_remote.py` also deploys a Cloudflare Worker
  cron (`infra/wake-worker.js`) that wakes the workflow at :47 every hour; the gate skips it while a run is busy.
- **Approve from your phone:** comment on any issue in this repository, e.g. `/approve r-plantastichaven-3426-<date>`
  (the evidence follow-up's id, as the owner action names it) with a `fact-checked` line and `e1: …` evidence
  lines, `/done 12` or `/pause plantastichaven.com`. Evidence may run over several lines; a blank line starts a new
  paragraph. Nothing is cut: an approval that is too long, names an unknown or published refresh, or has a line
  the engine does not understand is refused with the reason, and the reply shows word for word what will go on
  the page. Only your comments count.
- **Faster and lighter:** the dashboard's first download fell from 5.0 MB to 0.67 MB (pages and index verdicts load
  when their view opens); the fixer no longer sleeps 3 s per save; on a bot-protected host the crawler stops after
  3 probes per crawler instead of fetching every page; Bing per-page queries are pulled only when Bing has new data; actions that their module no longer
  finds close themselves.

## Content refreshes, remote control and the new dashboard: 2026-11-30

**Two PlantasticHaven pages that lost rankings have refreshes ready, approved by the owner.** In Search Console page totals, `/philodendron-light-requirements/` fell from position 9.4 to 20.8 (710 to 173 impressions) and `/houseplants-for-air-conditioning/` from 8.6 to 17.2 (471 to 218).
- **What each refresh fixes:** both pages answered their main question without a number. On Nov 28 another automated tool had stacked filler onto the philodendron post: a "Clear takeaway", "How to use this guide" and FAQ markup with throwaway questions (`#hermes-faq`). The air-conditioning post showed readers lines such as "not evidence of an AC tolerance experiment".
- **How they were written:** each was researched against the current top results and checked by three independent reviewers (plant-care accuracy, fit to the live post, search coverage), then revised. Every claim is sourced to university extension services, the EPA or the ASPCA.
- **What they add:** answer-first openings with foot-candles, window distances, hours and humidity ranges; new sections for the lost queries (sun, grow lights, offices, dry winter air); new FAQs. The filler and the junk markup come out. Every image, Amazon link and product box stays.
- **Size:** 15 edits each. The philodendron page grows from 2,157 to 3,888 words, the air-conditioning page from 1,081 to 3,101. All 15 edits apply to the live pages as they are today.
- **Status:** they publish on the first run after the `WP_AUTH_PLANTASTICHAVEN_COM` secret is set (`.venv\Scripts\python.exe infra\setup_secrets.py --wordpress`, or `--wordpress-file <path>` to read every site's user name and application password from a table with Website, Username and Rest API columns; a wp-admin password column is never read). The new SEO titles and meta descriptions go into Yoast by hand; the dashboard shows them with copy buttons.

**The refresh engine** ([`refresh.py`](aeo/modules/refresh.py)) does this for any page from now on.
- **Weekly drafting:** every Monday the engine drafts refreshes (at most 2 per site per 7 days), for pages that lost 3+ positions on real impressions and pages the content checks flag (a past year presented as current in an H2 or the first paragraph, an unverifiable first-person money or result claim; `data/quality/<domain>.json` → `content`), in turn: pages with both come first, and one of the 2 weekly drafts always goes to a ranking drop while there is one. A year only in the post title or H1 is recorded as information, not drafted. A rejected draft is not redrafted until the page's findings change. Drafting needs one AI key: `ANTHROPIC_API_KEY`, else `OPENAI_API_KEY`, else `GEMINI_API_KEY` (aeo/llm.py routes cheap, standard and flagship work to the first one set and falls back on rate limits and outages; each draft records the provider and model). The engine never changes a year itself; a draft that only sets a year is dropped, and every draft still waits for your fact check.
- **What a refresh is:** a list of exact edits, each found by its visible text, so it can be checked against the public page and applied to the raw WordPress post (blocks or classic).
- **Publishing:** after approval it publishes with a backup and a live re-check, and `impact.py` measures it.
- **Safety rules:** see Safety below.

**Remote control.**
- **What the dashboard can do:** approve or reject refreshes, close actions, approve question-panel changes and the weekly report, pause a site, switch a fix on or off per site, and start a run.
- **How it writes (default, nothing to set up):** through GitHub. A decision button opens a new issue with the command already filled in (`/done 12`, `/reject r-…`, `/approve r-…` with your fact check and evidence); submitting it records the decision for the repository owner only (`.github/workflows/aeo-comment-control.yml`), which replies once with what was recorded and closes the issue once the decision is saved (otherwise it stays open with the reason). Run now opens the autopilot workflow, where GitHub shows Run workflow. Works from the GitHub mobile app.
- **Owner inbox:** with no Telegram, Slack or Discord owner channel set, what would have been a DM goes as one comment per run slot to the repository's `AEO inbox` issue (label `aeo-inbox`), written with the workflow's own token. It repeats only what the engine already commits to `reports/<date>/*-dm.md`, with e-mail addresses, secret values, lines carrying a credential, links to other issues and @-mentions taken out.
- **Optional direct buttons:** a small API ([`functions/api/`](functions/api/)) behind a Cloudflare Access login (`infra/setup_remote.py`) writes the same decision file to `control/decisions/` or starts a run straight from the page. The committed decision says "owner", never your login email.

**The dashboard was rebuilt.**
- **Today:** Google and Bing clicks against the prior 28 days, index share, AI referrals, open actions and the 90-day plan's est. value; one inbox of decisions; what the autopilot did this week and runs next.
- **Other views:** a page per site, a review screen for each refresh with every edit as before/after, and Settings with each missing secret and the command that sets it.
- **Technical:** strict CSP, works at phone width in light and dark, and a content hash on every asset so a new build is never served stale.

**Fixed:** WordPress posts with custom permalinks (PlantasticHaven's AC post has the slug `10-best-houseplants-for-air-conditioned-rooms-2025` at `/houseplants-for-air-conditioning/`) were invisible to the fixer. It now finds them by the post id the live page carries.

## Search connections, Bing and URL triage: 2026-11-30

Bing data for all nine sites now flows into the engine, and it changes the picture:

| Site | Google clicks, 28 days | Bing clicks, 28 days (prior 28) | URLs in Bing's index | Sitemap URLs |
|---|---|---|---|---|
| GearUpToFit | 2 | 577 (647) | 99,067 | 530 |
| MiceGoneGuide | 0 | 277 (358) | 1,024 | 46 |
| PlantasticHaven | 188 | 17 (22) | 2,341 | 161 |
| FrenchyFab | 0 | 104 (150) | 447 | 161 |
| EfficientGPTPrompts | 8 | 39 (41) | 546 | 492 |
| Affiliate Marketing for Success | 4 | 29 (40) | 14,379 | 120 |
| Outdoor Misting | 11 | 1 (4) | 27 | 21 |
| GearUpToGrow | 5 | 2 (2) | 2,541 | 109 |
| Mystical Digits | 0 | 4 (15) | 3,687 | 474 |

1. **Bing sends 83% of the portfolio's search clicks** (1,050 of 1,268), and it fell 18% from 1,279. Bing's index also feeds Copilot and ChatGPT search, so Bing is now first-class: crawl, index, errors and URL submission.
2. **Index bloat on six sites.** Bing holds 8x to 187x more URLs than the sitemaps list (old product pages, `?product=` parameters, tag archives, http:// variants). The owner decides per pattern: 410, noindex or keep.
3. **132 EfficientGPTPrompts pages are only waiting for Google to recrawl them.** Google last crawled them with noindex or an error (May to September 2026); today's crawl finds them indexable. The engine had asked the owner to "decide on 127 noindexed URLs"; it now asks for a recrawl and points internal links at them instead, and the outdated ask closed itself.
4. **Server errors to bots are falling.** Bing records 18 Mystical Digits URLs and 8 FrenchyFab URLs answering 5xx, down from 97 and 16 four weeks earlier. (Bing's per-status crawl columns are counts of URLs, not errors per day, so the engine compares them and never adds them up.)
5. **Bing's crawl-issue codes are often stale.** Of 50 URLs Bing listed as 5xx on one site, a live re-check found most now redirect or answer 404. The triage re-checks before it reports anything.

What was added:
- **`doctor` (daily):** where each site's Search Console, URL Inspection, Bing and GA4 data comes from and how old it is. Stale or missing data becomes a line in the standup, so no report silently runs on old numbers.
- **`bing` (Monday):** Bing index coverage against the sitemap, index drops, a rising count of URLs Bing records as 5xx, sitemap URLs that still fail or redirect (exact addresses, so an http:// or slashless variant is never mistaken for the page), and pages that earn Bing clicks but are missing from the sitemap.
- **Outdated Google verdicts (indexation):** a page Google last crawled with noindex, a 404, a 5xx or a redirect, which today's crawl finds indexable, is marked for a recrawl and becomes an internal-link target; a site-level ask that no longer applies is closed with the reason.
- **`bing-submit` (daily):** sitemap URLs the crawler saw answer 200, indexable and self-canonical go to Bing's URL Submission API within its daily quota (at most 100 a site): URLs Bing last saw failing first, then never-submitted pages, then changed ones. Needs `BING_API_KEY`.
- **`triage` (Monday), from portfolio-growth-command-center:** one URL inventory per site from the crawl, URL Inspection and Google + Bing traffic, classified by the skill's own script (vendored unchanged). It queues an owner review only for URLs with search history and a current status. Classifications are provisional and never trigger a redirect, delete or noindex.
- **Fixer safety gate, from the same skill:** before any live write, the run's changes are written as an action plan and checked by the skill's `validate_action_plan.py`. A destructive change without approval, or a validator that cannot run, blocks every write.
- **Bing pull ported from `douphealth/amazon-optimization`:** weekly buckets, impression-weighted positions, throttling, crawl stats and crawl issues, in the same files the sibling repository publishes.

**Still not live:** neither engine has the Google or Bing API keys on GitHub. The data above is the sibling repository's copy from one local pull on 2026-11-27, and it ages from here (the daily doctor says so in the standup once it is over 10 days old). `python infra/setup_secrets.py --search` asks for both keys, tests them against the real APIs, and offers to save them to `douphealth/amazon-optimization` too, which reads the same secrets for its weekly pull.

## Growth loop: 2026-11-30

Two more skills are built in: [search-console-seo](.claude/skills/search-console-seo/) and
[new-business-pitch-builder](.claude/skills/new-business-pitch-builder/). Their scripts run unchanged from
[`aeo/vendor/`](aeo/vendor/); a test checks their hashes and reproduces each skill's sample output byte for byte.
Around them the engine now finds what blocks traffic, fixes what it safely can, ranks the rest by value, and measures the result.

The first run found that **indexation is the bottleneck. Google indexes 371 of the 2,112 sitemap URLs across the
portfolio (18%).** A page that is not indexed cannot rank or be cited, so this outranks every on-page fix.

| Site | Indexed | Crawled, not indexed | Discovered, not crawled | Unknown to Google | Clicks, last 28 days |
|---|---|---|---|---|---|
| GearUpToFit | 1 of 530 | 151 | 0 | 378 | 2 |
| PlantasticHaven | 152 of 160 | 8 | 0 | 0 | 188 (331 the 28 days before, −43%) |
| Mice Gone Guide | 27 of 46 | 15 | 2 | 2 | 0 |
| Gear Up to Grow | 38 of 109 | 18 | 38 | 14 | 5 |
| Affiliate Marketing for Success | 1 of 120 | 17 | 0 | 102 | 4 |
| Frenchy Fab | 32 of 161 | 34 | 70 | 25 | 0 |
| Mystical Digits | 47 of 474 | 250 | 125 | 50 | 0 |
| Outdoor Misting | 7 of 21 | 4 | 8 | 2 | 11 |
| EfficientGPTPrompts | 66 of 491 | 100 | 136 | 57 | 8 |

Index data is Search Console URL Inspection as of 2026-11-27; clicks are Search Console daily totals for 2026-10-28 to 2026-11-24.
EfficientGPTPrompts also lists 127 noindexed URLs in its sitemap, which is an owner decision, so it carries no click value.

What each new module does:

- **Search Console analysis** ([`gsc.py`](aeo/modules/gsc.py), Monday): runs the skill's own analyzer on the engine's data.
  - It finds CTR gaps on positions 1-5, page-1 pushes at positions 8-12, queries split across several URLs, and declining pages and rising queries.
  - Every projection is labelled est., and brand queries are kept out.
  - The prior window comes from the API, or from the window archive the engine now keeps. Until one exists, declining pages and rising queries are reported as not evaluated. The site-level change comes from the daily totals.
  - Declining pages are measured on page totals when the API supplies them, by a second run of the same analyzer in its page-level mode. Query x page rows leave out anonymized queries: on PlantasticHaven they hold 26 of 171 clicks, so page losses measured on them alone look far smaller than they are.
  - Claude drafts titles and descriptions for the top CTR fixes.
- **Indexation** ([`indexation.py`](aeo/modules/indexation.py), Monday): joins Google's verdict per URL with the crawl of that page and says why each page is out.
  - The reasons it names: technical rejections, never discovered, discovered but not crawled, or crawled and judged thin, duplicate, low-scoring or orphaned.
  - It says what moves each page in, and flags utility pages and noindexed URLs that sit in sitemaps.
  - When most URLs are out, it recommends concentrating quality: merge or noindex the weakest pages. Pruning is never automatic.
  - With the API secret, it re-inspects up to 300 URLs per site per day.
- **Internal links** ([`links.py`](aeo/modules/links.py), Monday; fixer `internal_links`, daily): targets pages that are not indexed, page-1 pushes and orphans. Anchors are the target's own Google and Bing queries that point at it alone, its title, and shorter names that keep what sets it apart ("Pink Princess", never "House Plants" for a fish-tank page). The fixer reads every published post once per run and links from any post whose paragraph already uses that wording. A dry run on the sites' public text on Dec 1 found 19 such links across 213 targets; the old plan found 1 in 20.
  - Since v8 the plan is checked against the fixer's cached post text first: a target goes in only when some post already holds one of its anchors (and can take another engine link), or else a post on its topic can take a Related line; the rest wait (production had 297 of 326 attempts skipped). Anchor targets come first. On sites Google indexes under 50%, every indexable sitemap article it has not indexed is a candidate, the plan holds up to 150 targets and the fixer runs 20 link jobs and 10 Related lines a day (10 and 3 elsewhere); one Related line per post ever and 3 engine links per post stay; a Related-only job past the day's Related lines waits for the next run instead of being parked for a week. Pages prune would noindex or has noindexed, and the weak post of a merge, are never targets.
  - The planner's sources (pages on the same subject, strongest by Google and Bing demand) are tried first, then every other published post.
  - The fixer links a phrase only where it already appears in one of the source's paragraphs. It writes no new copy and puts at most 3 engine links in a post.
- **90-day plan** ([`plan.py`](aeo/modules/plan.py), Monday): the pitch builder's method, applied to your own sites.
  - Each finding gets a raw monthly value in clicks, plus money when `value_per_visit` is set, a stated confidence haircut and an effort in weeks.
  - Priority is adjusted annual value per week of effort. The headline counts only the largest finding per page, so overlapping fixes are not added twice.
  - The phases are filled from the gaps that actually scored. Every value comes from measured clicks: the site's own per indexed page, or the portfolio's average capped at the site's own; anything the data cannot support is left unvalued. The first plan totals about +125 organic clicks a month across the portfolio. That is arithmetic against a CTR curve, not a forecast.
- **Impact** ([`impact.py`](aeo/modules/impact.py), Monday): Search Console before and after for every fixer save and every title, H1 or description edit the crawler sees.
  - The rest of the site over the same two windows is the control, and results are summed per fix type, so the engine learns what works.
  - This is correlation, not proof.
- **Pitch builder** (`python -m aeo pitch`): the skill's script, for prospects you pitch AEO/SEO work to.
  - `python -m aeo pitch-seo --site <domain>` writes its `seo_pages.csv` from a site's Search Console data. Volume is labelled as a floor.
  - The paid, funnel and benchmark files must come from the prospect, never from guesses.

The `GSC_SERVICE_ACCOUNT_JSON` secret has been set since 2026-11-30. Search Console, GA4 and URL Inspection now come live from Google's APIs for all 9 sites, with period-over-period page and query analysis. URL Inspection re-checks up to 300 URLs per site per day, once the portfolio's 2026-11-27 checks are 6 days old.

## First run: 2026-11-28

2,114 pages on 9 sites were crawled as Googlebot and GPTBot, scored and turned into a ranked action list. Full detail is in [`master/`](master/) and [`reports/2026-11-28/`](reports/2026-11-28/).

| Site | Pages | AEO score | Don't answer first | FAQ without FAQPage | llms.txt covers | Brand written differently |
|---|---|---|---|---|---|---|
| GearUpToFit | 530 | 86 | 169 | 146 | 96% | "Gear Up to Fit" in schema (8 uses) |
| PlantasticHaven | 161 | 86 | 52 | 88 | 89% | "Plantastic Haven" in schema |
| Mice Gone Guide | 46 | 88 | 12 | 10 | 52% | — |
| Gear Up to Grow | 109 | 89 | 34 | 6 | 100% | — |
| Affiliate Marketing for Success | 120 | 89 | 27 | 42 | 100% | — |
| Frenchy Fab | 161 | 86 | 67 | 79 | 99% | — |
| Mystical Digits | 474 | 83 | 181 | 318 | 3% | "MysticalDigits.com" in schema |
| Outdoor Misting | 21 | 68 | 8 | 4 | no llms.txt | "outdoormisting" in 23 titles |
| EfficientGPTPrompts | 492 | 82 | 83 | 184 | 99% | two WebSite names, Person+Organization publisher |

What it found:

1. **877 pages show a real FAQ section but carry no FAQPage markup.** The `faq_schema` fixer adds it from the visible Q&A (up to 25 posts per site per run) once a site's `WP_AUTH_<DOMAIN>` secret is set. Paste-ready drafts for the top pages are in `generated/<domain>/schema/`.
2. **633 articles do not answer their question in the first 70 words.** The question used is the page's top Search Console query. The monthly answerability pass drafts answer-first intros for these from each page's own text.
3. **692 titles run over 65 characters.** On GearUpToFit, 435 of them end in "| GearUpToFit", so one change to the SEO title template fixes all of them.
4. **No site blocks an AI retrieval crawler.** Frenchy Fab disallows `Google-Extended` and `Applebot-Extended` on purpose (its robots.txt says ai-train=no, ai-input=yes). That is reported as policy, not scored.
5. **Outdoor Misting has no llms.txt** (`www.outdoormisting.com/llms.txt` returns 404), and all 21 of its pages have a wrong number of H1s. `generated/outdoormisting.com/llms.txt` is ready to upload.
6. **Brand names disagree in structured data on 5 sites.** EfficientGPTPrompts declares two WebSite entities ("Efficientgptprompts" and "EfficientGPTPrompts") and a Person+Organization publisher named after the founder, next to its own Organization. Answer engines read that as different entities.
7. **AI answers are not tracked: owner decision (2026-12-09, `ai: {provider: none}`, see No-AI mode).** AI visibility is measured from GA4 AI-assistant sessions, Bing's AI Performance export and the crawler's AI-bot checks. Every site still has a 16-question panel built from its real search queries in `data/panel/`; it feeds Reddit research and demand briefs.

## What runs when

`python -m aeo autopilot --slot auto` works out what is due in `Europe/Athens` time from today's run records. [`.github/workflows/aeo-autopilot.yml`](.github/workflows/aeo-autopilot.yml) wakes it every hour: the morning chain runs from 05:00, publish-to-index from 15:00, each until its run record has no failed step, at most two attempts each; a second attempt re-runs only the failed steps and sites (or, after a run the job timeout stopped, the steps it never finished) and merges them into the same record. A wake-up with nothing due still applies pending owner decisions. Only portfolio-wide runs count for a slot; a `--site` run is saved as `data/runs/<day>-<slot>-site-<domain>.json`.

| When | Step | Skill | Output |
|---|---|---|---|
| Every run, first | control | — | Applies the owner's decisions from the dashboard or `aeo decide` (approve or reject refreshes, close actions, approve panel changes, publish the weekly report, pause a site, switch a fix) |
| Daily, morning | search data | — | Search Console, Bing and GA4 data, from the APIs or from `douphealth/amazon-optimization`; URL Inspection with the API secret; 28-day windows archived (one every 3+ days, kept 150 days) for later comparisons |
| Daily, morning | doctor | — | Source and age of every site's Search Console, URL Inspection, Bing and GA4 data; stale data is named in the standup |
| Daily, morning | Google updates | — | Search Status Dashboard and Search Central changelog: update phase, holds while a core or spam update rolls out and until Search Console has a full week of data after it, a before/after report per site a week after each update |
| Daily, morning | crawler monitor + page audit | aeo-crawler-visibility-monitor | Fetches the page set as GPTBot, OAI-SearchBot, ClaudeBot, PerplexityBot, Googlebot and Bingbot, then compares with the baseline. Posts only regressions (all-clear on Mondays) and scores every page |
| Daily, morning | AI answers | (the tracker) | Asks each site's question panel to every engine, within the daily budget |
| Daily, morning | lost-citation alert | aeo-lost-citation-alert | Posts LOST NAME, LOST CITE, TAKEOVER, WIN and NEW SOURCE, each with one concrete fix |
| Daily, morning | answer intel | — | From stored answers only (API observations): share of voice on discovery questions, fan-out gaps, open questions, brand-answer accuracy flags. Nothing without fresh answers |
| Daily, morning | Bing submission | — | New, changed and recovered sitemap URLs submitted to Bing within its quota (`BING_API_KEY`, `submit_to_index: true`) |
| Daily, morning | fixer | — | Internal links and `rel="sponsored"` on affiliate links saved to WordPress after the action-plan safety check (FAQ markup and answer boxes are opt-in) |
| Daily, morning | content refresh | — | Checks every open refresh against the live post; publishes the approved ones with a backup and a live re-check. On Mondays, after the Search Console analysis, Claude drafts refreshes for pages that lost 3+ positions (approval needed) |
| Daily, morning | standup | aeo-daily-standup | Top 3 actions; closes tracker rows that the latest evidence proves done. On Mondays: the weekly priorities thread |
| Weekdays | Reddit | reddit-aeo-engagement-tracker | Reddit threads engines cite, plus up to 3 fresh threads with reply drafts. It never posts |
| Monday | Search Console analysis | search-console-seo | CTR gaps (titles drafted), page-1 pushes, split queries, declining pages, rising queries |
| Monday | SEO opportunities | — | Striking-distance queries and content gaps the analysis does not already cover |
| Monday | indexation | — | Why each page is out of Google's index and what moves it in; Google verdicts that today's crawl contradicts are marked for a recrawl |
| Monday | Bing | — | Bing index vs sitemap, index drops, rising 5xx counts, failing or redirecting sitemap URLs, Bing-earning pages missing from the sitemap |
| Monday | URL triage | portfolio-growth-command-center | Every known URL classified by the skill's script; owner reviews for broken or suppressed URLs with search history |
| Monday | internal links | — | Link plan for not-indexed pages, page-1 pushes and orphans; the fixer applies it |
| Monday | monetization | — | Pages with demand that earn nothing, affiliate links missing `rel=sponsored` or a disclosure, AI-cited pages without a next step |
| Monday | 90-day plan | new-business-pitch-builder (method) | Every finding valued, discounted and ranked by value per week of effort; three 30-day phases |
| Monday | impact | — | Before/after Search Console results for every change, against the rest of the site |
| Monday | weekly report | weekly-aeo-seo-report | AI answers per engine, alerts, AI referrals, Google clicks. Drafted to the owner and published only after approval |
| Tuesday | citation hunt | ai-citation-target-hunt | Pages engines cite, classified and scored with the P1/P2/P3 rubric, queued for human outreach |
| First Tuesday | answerability pass | docs-answerability-pass | 20 pages reviewed, with answer-first intros and FAQs drafted from each page's own text |
| Wednesday | panel refresh | aeo-question-panel-refresh | Up to 6 question changes from real search queries, with quota math. Sent as an owner DM; nothing changes until approved |
| Wednesday | comparison monitor | aeo-comparison-page-monitor | Products and sites engines name next to the site, the comparison pages missing, and 2 outlines |
| Thursday | entity audit | aeo-entity-consistency-audit | Brand name variants and conflicting descriptions across the site and its profiles |
| Thursday | demand | — | Briefs for searches no page answers (expand a page first, a new page at most monthly), first-hand asks; WordPress drafts only with `demand_draft` and an AI key |
| Friday | generate | — | `generated/<domain>/llms.txt` and `llms-full.txt` for non-Google engines, Organization JSON-LD |
| Daily, afternoon | publish-to-index | aeo-publish-to-index-pipeline | New and changed URLs checked for crawlers, schema and sitemap (the engine's own saves are skipped). Optional IndexNow submission |

The first Tuesday of the month is decided in code. Cron cannot express "Tuesday and day 1-7".

## How a page is scored

Each page gets one score out of 100 ([`aeo/score.py`](aeo/score.py)): an engine heuristic built on Google's helpful-content questions, not a Google metric. Every point lost maps to one fix, and each fix has an owner (agent, Eng or owner).

- **Crawl** (gate): HTTP 200, no noindex, self canonical, no empty app shell for AI crawlers, AI tokens allowed in robots.txt, listed in a sitemap, no snippet controls or Bing grounding block over the main content. A page that cannot be indexed scores 0.
- **Experience**: first-hand statements, original (not stock) images, a methodology on review and "best" pages, enough substance.
- **Accuracy**: outside citations, specific numbers, freshness, no past year in the title.
- **Trust** (who, how, why): a named author with a bio page, dates, an affiliate disclosure and `rel="sponsored"` on affiliate links, valid review markup, no back-button hijacking.
- **Answer**: the first 70 words answer the page's question without filler; lists or tables; short paragraphs.
- **Structure and discover**: JSON-LD that parses, Article and BreadcrumbList, Organization on the homepage, one H1, title and description lengths, og:image that is not the logo, internal links in, image alt text.

## Setup

Install and run locally:

```bash
pip install -r requirements.txt
python -m aeo init                 # create each site's question panel from its search queries
python -m aeo daily --no-post      # search data, crawl, answers, alert, standup; writes reports only
python -m aeo site                 # dashboard into dist/
python -m pytest -q
```

Then switch everything on with one command. It shows which secrets are set and asks for the missing ones with hidden input. It tests each value against the real service before saving it to the repository with `gh secret set`. Values are never printed or written to disk. It finishes with the Cloudflare bypass rule and offers to start a full run:

```powershell
.venv\Scripts\python.exe infra\setup_secrets.py            # set what is missing (Enter skips one)
.venv\Scripts\python.exe infra\setup_secrets.py --check    # status only
.venv\Scripts\python.exe infra\setup_secrets.py --search   # only Search Console and Bing
```

When a sibling repository's workflows read the Search Console or Bing key (the Amazon engine does), setup offers to save it there too, so one pass connects both engines. The Google key is read-only; the Bing key can also submit URLs for your own verified sites, and the prompt says so. WordPress logins (`WP_AUTH_*`) are never shared.

You can also add them by hand under Settings > Secrets and variables > Actions. Every source is optional: each step skips cleanly while its secret is missing.

| Secret | Unlocks |
|---|---|
| `OPENAI_API_KEY`, `PERPLEXITY_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY` | Not used (owner decision 2026-12-09, `sites.yaml` `ai: {provider: none}`): the engine ignores them until that says `auto`. With `auto`: the AI-answer tracker, one engine per key. `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `GEMINI_API_KEY` also enables drafting (refreshes, intros, outlines, titles, Reddit replies), in that order of preference. Web search for the tracker's Claude engine and the citation hunt needs `ANTHROPIC_API_KEY`. GitHub Models cannot stand in: GitHub retired it on 2026-07-30 |
| `GSC_SERVICE_ACCOUNT_JSON`, `BING_API_KEY` | Live Search Console, GA4 and Bing data (traffic, crawl stats, crawl issues), the same secrets as the Amazon engine. With the Google secret, the Search Console analysis compares the two windows page by page and URL Inspection runs daily. With the Bing key, URLs are submitted to Bing daily. Without them, data is read from `douphealth/amazon-optimization` |
| `WP_AUTH_<DOMAIN>` (e.g. `WP_AUTH_PLANTASTICHAVEN_COM` = `user:application password`) | The WordPress fixer for that site |
| `INDEXNOW_KEY` | Optional, not needed: Bing URL Submission already covers Bing. If set, same-day IndexNow submission when `submit_to_index: true`; without it run records say IndexNow "not used" |
| `SLACK_WEBHOOK_URL` / `DISCORD_WEBHOOK_URL` / `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` | Posts to the report channel |
| `SLACK_OWNER_WEBHOOK_URL` / `DISCORD_OWNER_WEBHOOK_URL` / `TELEGRAM_OWNER_CHAT_ID` | DMs to the owner (escalations, panel proposals, the weekly draft) |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT` | Fresh Reddit threads. Reddit requires approved API access |
| `AEO_BYPASS_TOKEN` | Optional. Lets the GitHub runner past Cloudflare bot challenges on your own sites (below) |

Without a delivery secret, every post is still written to `reports/<date>/<step>.md` and shown on the dashboard.

### Bot protection

The crawler check sends crawler User-Agents (GPTBot, Googlebot and others) from GitHub's servers. Cloudflare verifies real crawlers by their IP addresses, so a crawler name arriving from GitHub's network looks like a fake bot. On the first Actions run, plantastichaven.com answered all 161 pages with Cloudflare's "Just a moment..." challenge (HTTP 403). A normal browser from the same runner got through, and so did the crawler check from a home connection.

So the engine treats two kinds of refusal as unverifiable, not as regressions:

- a bot challenge page, because the real crawler skips it;
- a plain refusal that a normal browser fetch from the same runner also gets, because then the runner itself is blocked.

Unverifiable pages are skipped for the day. The baseline keeps yesterday's values. A plain refusal that a browser does not get is a real crawler block and is reported.

Where the runner cannot see a page as Googlebot, Google's own fetch stands in (a challenge on AI crawlers alone is not covered, as Google's fetch says nothing about it): a URL Inspection row with a successful page fetch, indexing allowed and a last crawl at most 120 days old makes the page "verified by Google's fetch on <last crawl>". That is never a live check, so it raises and closes no regression. When it covers 90% of the pages the runner cannot see, nothing is asked of you (the bypass below stays optional); otherwise one action asks you to let the runner through. Where AI crawlers are walled from the runner, an owner-recorded fetch from an outside address (`data/crawl/outside-checks.json`) is cited as information: "AI crawlers: not verifiable from GitHub's runners; reachable from an outside address on <date>".

To let the runner through, the repository's `AEO_BYPASS_TOKEN` secret holds a random token, with a git-ignored copy in `.secrets/aeo-bypass-token`. The engine sends it as an `X-AEO-Engine` header, only to the domains in `sites.yaml`. One Cloudflare WAF rule per zone, placed first, lets requests with that exact header skip the remaining custom rules, rate limiting, managed rules and the legacy security checks, plus Super Bot Fight Mode on Pro plans and above. `infra/cloudflare_bypass.py` adds or updates that rule on every zone. It needs a Cloudflare API token with Zone > Zone > Read and Zone > WAF > Edit; add Zone > Bot Management > Read to also see the Bot Fight Mode status:

```powershell
$env:CLOUDFLARE_API_TOKEN = "<your Cloudflare API token>"
.venv\Scripts\python.exe infra\cloudflare_bypass.py            # show what would change
.venv\Scripts\python.exe infra\cloudflare_bypass.py --apply    # add or update the rule on all zones
.venv\Scripts\python.exe infra\cloudflare_bypass.py --remove   # take it out again
```

On Cloudflare's Free plan, Bot Fight Mode cannot be skipped by any rule, and the script says so for each zone where it is on. Pages on those zones stay unverifiable from GitHub. Run `python -m aeo crawl` from your own machine to check them.

## Commands

```bash
python -m aeo autopilot [--slot morning|afternoon] [--no-fix]
python -m aeo crawl [--full] [--site plantastichaven.com]
python -m aeo answers | alert | standup | publish-index | reddit
python -m aeo answer-intel                 # share of voice, fan-out gaps, open questions, brand accuracy (no network)
python -m aeo weekly [--publish]          # --publish only after the owner approved the draft
python -m aeo hunt | compare | entity | answerability | opportunities | monetize | generate
python -m aeo gsc | indexation | links | plan | impact
python -m aeo bing | bing-submit | triage | doctor
python -m aeo pitch --paid p.csv --seo s.csv --funnel f.csv --benchmarks b.csv --prospect "Name" --aov 85 --gross-margin 55 --as-of 2026-12-01
python -m aeo pitch-seo --site plantastichaven.com   # seo_pages.csv for the pitch builder
python -m aeo panel --approve 1,3         # or all | skip
python -m aeo fix [--apply]               # dry run without --apply
python -m aeo prune [--apply]             # pages with no traffic on sites under 50% indexed (auto_fix prune_noindex)
python -m aeo unprune <url> --site gearuptogrow.com  # put a pruned page's robots field back
python -m aeo ai-test                                # what the AI setting allows; with ai.provider custom, one tiny call
python -m aeo consolidate [--apply]       # merge thin, overlapping posts into the strongest one (auto_fix consolidate)
python -m aeo unmerge <old url> --site gearuptogrow.com  # undo one merge
python -m aeo refresh [--apply] [--draft]  # check open refreshes; publish approved ones; draft new ones
python -m aeo demand [--apply]            # briefs for searches no page answers; --apply: WordPress drafts (demand_draft)
python -m aeo decide refresh r-plantastichaven-3426-<date> approve --note '{"fact_checked": true, "evidence": {"e1": "..."}}'   # or reject; action 12 done; site frenchyfab.com pause; fix plantastichaven.com:refresh enable
python -m aeo control                     # apply pending decisions, then publish approved refreshes
python -m aeo status | done <action id> | site
```

Add `--no-post` to write reports without delivering them.

## What it writes

| Path | Contents |
|---|---|
| `master/<domain>.md` | The AEO master doc per site: status, Action tracker, Alert log, crawler history, changelog, entity audit, comparison gaps, citation targets, weekly results, Reddit log. Generated after every run |
| `reports/<date>/*.md` | Every post exactly as delivered ("Do next" first), plus `fix-log.csv` |
| `data/audit/<domain>.json` | The latest score, issues and facts for every page |
| `data/crawl/` | The crawler baseline per URL and crawler |
| `data/answers/<domain>/<date>.jsonl` | Every AI answer (an API observation) with its citations, recommendation, position and the engine's own searches, kept for 100 days |
| `data/answer-intel/<domain>.json` | Share of voice (discovery questions only), fan-out gaps, open questions and brand-accuracy flags over 28 days |
| `data/panel/<domain>.yaml` | The tracking registry: questions, changes (baseline breaks) and proposals |
| `data/actions.json`, `data/alerts/` | The Action tracker and the Alert log |
| `data/opportunities/`, `data/monetize/`, `data/targets/`, `data/comparison/`, `data/entity/` | Each weekly module's full results |
| `data/gsc/`, `data/indexation/`, `data/links/`, `data/plan/`, `data/impact/` | Search Console findings, index coverage per URL, the link plan, the 90-day plan (and `portfolio.json`), measured results |
| `data/bing/<domain>.json`, `data/bing/submitted/` | Bing index and crawl findings; every URL submitted to Bing and when |
| `data/triage/<domain>.csv` and `.json` | Every known URL with the skill's classification, risk and the source of its status |
| `data/connections.json` | Source and age of each site's search data, checked daily |
| `data/fixes/plans/` | Each fixer run's action plan and the safety check's verdict (deleted after 30 days: nothing reads them) |
| `data/demand/<domain>.json`, `reports/<day>/demand-<domain>.md` | Demand briefs (queries, nearest page, outline, links, first-hand asks), their status, and every engine draft |
| `data/prune/<domain>.json`, `data/prune/plans/<domain>.json` | Every page the pruning step noindexed, reverted or put back, with its evidence numbers; the day's picks, blockers and skip reasons |
| `data/consolidate/<domain>.json`, `data/consolidate/plans/<domain>.json` | Every merge (keeper, weak post, evidence, moved sections, redirect, backups, result); the day's clusters and reasons |
| `data/search/<domain>/windows/` | 28-day query x page windows (one every 3+ days, kept 150 days), for period-over-period comparisons and impact |
| `reports/<date>/search-console/<domain>.md`, `reports/pitches/` | The skill's full Search Console report (with a prior window) and pitches |
| `generated/<domain>/` | llms.txt, llms-full.txt and JSON-LD drafts |
| `backups/<domain>/` | Post content before every fixer save and every refresh |
| `data/refresh/<domain>.json` | Content refreshes: why, target queries, every edit, sources, approval, the check against the live post, the publish result and history |
| `control/decisions/`, `control/settings.json`, `data/control/applied.json` | Owner decisions (from the dashboard or `aeo decide`), pauses and per-site fix switches, and what the engine did with each decision |

## Dashboard

`python -m aeo site` builds a static dashboard into `dist/`; Cloudflare Pages builds it on every push (`npm run build`, output `dist`) at https://aeo-optimization.pages.dev.
- **Views:** Today, Decisions (inbox and content refreshes), Growth plan (90-day plan, actions), Search & indexation, AI answers (answers, citation targets, brand and competitors, crawlers), Pages, Monetization, Autopilot (runs and schedule, reports) and Settings, plus one page per site. Deep links (`#/refresh/<id>`, `#/site/<domain>`) work.
- **Technical:** plain HTML, CSS and JS with a strict Content-Security-Policy and no outside requests; light and dark, phone width, keyboard accessible.
- **Buttons:** without a control API session (the default) they act through GitHub: a decision opens a prefilled issue that the owner submits, Run now opens the autopilot workflow (see `docs/control-and-refresh.md`). With the optional control API behind Cloudflare Access (`infra/setup_remote.py`) they act directly.
- **Privacy:** `infra/setup_remote.py` also puts the dashboard behind a Cloudflare Access login. With `dashboard: {public: summary}` (v18) the public `data.json` holds counts only and the detail is served by `/api/detail` after the Access check. The data in this repository is public while the repository is public.

## Repository size

Measured on 2026-12-08 (scripts replay each path's files at each of the last 10 autopilot commits, 2026-12-04 08:55
to 2026-12-08, 3.8 days, into a scratch repository and measure the thin pack git would send):

| | |
|---|---|
| Fresh clone of the whole history (2026-11-28..12-08) | 13.8 MB packed |
| Growth, last 10 autopilot commits | 4.28 MB packed, **1.13 MB/day** |
| of which `data/search` | 1.13 MB (16-month weekly page file 0.24, 120-day page x day file 0.15, 28-day query, country and device windows 0.3) |
| of which `backups/` | 1.06 MB (being gzip-compressed separately) |
| of which `data/audit` + `data/crawl` | 0.47 + 0.24 MB (rows rewrite `checked`, `links`, `offsite_links` every crawl) |
| `reports/`, `master/`, `generated/` | 0.06, 0.04, 0.00 MB |
| Working tree | data 32 MB (audit 12, search 7.8, crawl 4.5), backups 13 MB, reports 1.6 MB |

The ~63 MB on disk is the working tree plus a local `.git` that was never repacked (16 packs and 14 MB of loose
objects; `git gc` brings it to the clone's 14 MB). Git stores each version of a file delta-compressed, so a history
file that gains a few rows a day costs only those rows. Gzip inside the repository defeats that: measured on the five
largest history CSVs, gzip would cut their working-tree size from 4.5 to 0.5 MB but raise their packed growth from
0.13 to 0.28 MB/day, so they stay plain text. Re-sorting them gains nothing. What the engine can drop safely is
per-run output nobody reads: `aeo/housekeeping.py` deletes the fixer's per-run action plans after 30 days and opportunity
snapshots after 63 days (keeping the one `opportunities` reads). Every file a module reads for a baseline or history
stays.

## Safety

The rules from the skills, enforced in code:

- Read-only on every third party. The engine never posts, comments, votes, emails, submits forms or signs up anywhere. Reddit replies and outreach are drafts for the owner. Its only comments are in this repository: one reply on the owner's decision issue or comment, and the owner inbox comment.
- It never changes the question panel without the owner's approval.
- The weekly report is published only after explicit approval. Silence is never approval.
- DMs go only to the owner destination, and no message @-mentions anyone.
- Live sites change only through the fixes listed in `auto_fix`, and only on sites whose `WP_AUTH_<DOMAIN>` secret is set. Each save:
  - keeps a backup and a WordPress revision;
  - is idempotent, because of the markers it adds;
  - is checked on the live page afterwards.
- `prune_noindex` (on per site, only under 50% indexed and with the helper v3) sets the SEO plugin's noindex field on pages with no Google click over the stored 16-month history and under 20 impressions in the last 90 days, no Bing click, no GA4 visit in 90 days and no AI referral, thin, older than 180 days, not edited by the owner for 90 (a WordPress revision counts when it changed 25+ visible words that no engine save writing text explains; links, product boxes, markup and date refreshes never do), outside the navigation and linked from at most 5 pages; never the homepage or trust pages. A JSON backup and record come first, the live page must then serve a noindex robots meta or the old value is put back; 10 writes a site a day; `aeo unprune` restores a page.
- `demand_draft` creates WordPress posts with status draft only (checked after the save, set back to draft if
  WordPress reports anything else and read again; a post still not a draft is recorded and goes to the owner as an
  action and a DM at once), at most one a site a week; it never edits or publishes a live post.

- `consolidate` (on per site, only under 50% indexed and with the helper v4) folds a thin post into the strongest post on its topic: sections the keeper lacks move in (prose and lists only, 600 words at most), the thin post becomes a draft and its address answers 301 to the keeper. Backups of both posts and a record come first; the keeper must show the sections live and the old address must answer 301, or everything is undone in reverse; 2 merges a site a day; `aeo unmerge` undoes one.
- `duplicate_draft` (on for the sites with their own `auto_fix` list) handles two published posts at one address: when a page-cache-bypassing fetch shows the live page serving the recorded post, the other copy is set to draft (never trash, never delete), one per site per run, within the daily cap. A JSON backup of its id, status, slug, link and modified date comes first; if the address then stops answering 200 with the kept post, the copy is restored at once and read back against the backup (a mismatch becomes an owner action).
- Search Console checks only the owner can read (manual actions, security issues, removals, crawl stats) are recorded in `data/google/search-console-checks.json` with the day they were read. With no manual action or security issue on record from the last 90 days, a suppressed site is a watch item, not an ask.
- Content refreshes publish only after the owner approves them (unless `refresh` is in a site's `auto_fix`). Each one is a list of exact edits found by visible text. Required edits all apply or nothing is saved. Every image, affiliate link and product box survives, and so does every other link unless an edit names it. New text may link only to the site's own live pages. The post may not shrink by more than 10%. A refresh whose anchors no longer match the live post is marked stale, never forced.
- The dashboard's buttons write only through Cloudflare Access (a verified login) or through an issue that only the repository owner's account can make count (GitHub's author_association, checked twice), and only write a decision file to `control/decisions/` or start a run; the engine applies decisions with the same rules as the CLI.
- Answer boxes use only facts from the page itself. Every number must already appear in the page, or the box is not saved.
- Internal links go only on a phrase that already sits in a paragraph of the source page: never in headings, existing links, the answer box, callouts, quotes, tables, product or affiliate boxes, reference lists, or pages about the site (about, editorial policy, methodology, disclaimers). The edit is made in a fresh copy of the post, and a post gets at most one engine edit per run, each with its own backup. At most 3 engine links per post, 10 per site per run, two per target.
- Estimates are labelled: est. on every projection, confidence and effort stated per gap type, overlapping findings counted once, clicks, AI visibility and money never added together.
- Before any live write, the fixer's batch passes the portfolio-growth-command-center action-plan check; a blocked plan or a validator that cannot run stops every write.
- URL submissions go only to Bing and IndexNow, only for the site's own URLs that the crawler saw answer 200, indexable and self-canonical, within Bing's quota and at most 100 a site a day.
- URL triage is provisional by the skill's rule: it reports and queues reviews, and never redirects, deletes or noindexes anything.
- The vendored skill scripts are never edited; a test checks their hashes.
- No secret is ever written to a file, post or log.

## Costs

The tracker makes at most `answers.daily_budget` engine calls a day (120 by default) across all sites. Questions rotate, so a 16-question panel × 4 engines is covered every few days. At late-2026 list prices that is roughly $2-4 a day, most of it the Claude engine on Opus (set `engines.claude.model` to change it). Drafting is capped at `drafting.max_drafts_per_run` calls per run.
