# Public data inventory (design note, no migration)

What the public repository `douphealth/aeo-optimization` holds in the folders the autopilot commits
(`data reports master generated backups control`, `.github/workflows/aeo-autopilot.yml` "Commit results"), who reads
it, and what moving it to private storage would break. Measured 2026-12-09 on `main` at `cef7bc9`.

**Result of the secret scan: no credential and no private person's data in the six folders.** One item outside them:
the git commit metadata (not a folder) carries two personal-domain author addresses on 186 of 264 commits; they are
public on every commit page today. Values are not repeated here.

## 1. Size and file count

Measured with `du -sh`, `find -type f | wc -l`, `git ls-files <dir> | wc -l`, `git ls-files -oi --exclude-standard`.

| Folder | du | Bytes (apparent) | Files | Tracked by git | Gitignored / untracked |
|---|---|---|---|---|---|
| `data/` | 36M | 33.5 MB | 889 | 889 | 0 / 0 |
| `backups/` | 15M | 13.2 MB | 439 | 439 | 0 / 0 |
| `reports/` | 1.8M | 1.37 MB | 157 | 157 | 0 / 0 |
| `generated/` | 1.5M | 1.40 MB | 27 | 27 | 0 / 0 |
| `master/` | 280K | 0.25 MB | 10 | 10 | 0 / 0 |
| `control/` | 2.0K | <0.01 MB | 2 | 2 | 0 / 0 |

Every file in these folders is tracked. The only gitignored engine state is `.cache/wp` (the fixer's WordPress corpus,
restored by `actions/cache`), never committed. GitHub reports the repository at 29,426 KB; the local object store
(shared with other branches) is 47.4 MiB packed. 86 commits touch these folders; 0 forks, 0 stars on 2026-12-09.

Largest `data/` subfolders (apparent bytes, files):

| Subfolder | MB | Files | | Subfolder | MB | Files |
|---|---|---|---|---|---|---|
| `audit/` | 11.13 | 9 | | `fixes/` | 1.11 | 77 |
| `search/` | 9.56 | 342 | | `coord/` | 0.76 | 27 |
| `crawl/` | 4.44 | 28 | | `sections/` | 0.45 | 77 |
| `impact/` | 1.20 | 27 | | `runs/` | 0.35 | 62 |
| `indexation/` | 1.18 | 26 | | `actions.json` | 0.21 | 1 |
| `triage/` | 1.17 | 18 | | 26 other subfolders | <0.45 each | |

`data/search/` by source: `gsc_*` 117 files 5.3 MB, `bing_*` 81 files 2.4 MB, `ga4_*` 40 files 0.3 MB,
`ai_referrals*` 16 files <0.1 MB. Biggest files: `data/audit/gearuptofit.com.json` 3.52 MB,
`data/audit/efficientgptprompts.com.json` 2.62 MB, `data/audit/mysticaldigits.com.json` 2.59 MB,
`data/search/plantastichaven.com/gsc_page_daily.csv` 0.95 MB, `data/audit/frenchyfab.com.json` 0.86 MB.

`backups/`: 439 files over 8 sites (affiliatemarketingforsuccess 114 / 5.8M, mysticaldigits 93 / 3.0M, plantastichaven
59, frenchyfab 58, efficientgptprompts 56, gearuptogrow 25, gearuptofit 22, micegoneguide 12), dated 2026-11-30 to
12-09. By kind: 135 untyped full-post `.html` (2026-11-30), 98 `faq_schema`, 79 `internal_redirect`, 71
`internal_links`, 23 `internal_404`, 3 combined (`internal_404+internal_links` …), 26 `meta_trim` (`.json`, SEO
fields), 2 `unlink`, 2 `refresh`; 83 are `.gz`.
`fixer.prune_backups` deletes backups older than 90 days unless a record names them.

## 2. Content scan and classification

ripgrep over the six folders, `.gz` included (`rg -z`); git history of the same folders with `git log -G`.

| Pattern | Hits | Verdict |
|---|---|---|
| `sk-…`, `AKIA…`, `AIza…`, `ghp_/gho_/ghs_…`, `github_pat_`, `xox?-` | 0 (`\bsk-` 0; unanchored `sk-` matched 26 slug fragments such as `…task-…`) | none |
| `Authorization:`, `Bearer <20+ chars>`, `Basic <base64>` | 0 | none |
| WordPress application-password shape (6 groups of 4) | 202 lines / 107 files, all English word runs; 0 with mixed case and digits | false positive |
| `app_password` | 0 | none |
| `WP_AUTH` | 26 lines / 5 files: secret *names* in `data/connections.json` (9), `data/actions.json`, `master/plantastichaven.com.md`, reports | names only, no values |
| `api_key` | 25 lines / 21 files: `"BING_API_KEY": true` in `data/runs/*.json`, `false` flags in `data/connections.json` | presence flags only |
| `token` | 67 lines / 40 files: article text about LLM tokens, a competitor named "Token Rock" | false positive |
| `password` | 17 lines / 11 files: article text, URL slugs, one JS `url.password` check | false positive |
| Slack / Discord / Telegram webhook URLs | 0 URLs; `SLACK_OWNER_WEBHOOK_URL: false`, `DISCORD_OWNER_WEBHOOK_URL: false` in `data/connections.json` | flags only |
| `"private_key"`, `BEGIN … PRIVATE KEY` | 0 | none |
| Cookies (`Set-Cookie`, `wordpress_logged_in`, `wp-settings-`) | 0; "cookie" hits are `/cookie-policy` URLs | none |
| IPv4 | 88 lines / 2 backup sites, all SVG path data (`.2.2-.3.4…`) | false positive |
| Email addresses | 19 lines: role addresses `admin@` / `info@` on the site's own domain (frenchyfab 6 in one backup post, gearuptofit 5, plantastichaven 4, mysticaldigits 4), all from published pages | public business contact |
| Reddit usernames (`u/…`) | 0 | none |
| Git history of the six folders, all strong patterns above | 0 commits | none |
| Whole-repo history, strong patterns | 2 commits, both code that *detects* keys (`aeo/notify.py` redaction regex, `infra/setup_secrets.py`) | false positive |

Search Console, Bing and GA4 data are aggregates per page, query, country or device: no user-level rows.

| Folder | Holds | Class |
|---|---|---|
| `generated/` | `llms.txt`, `llms-full.txt`, JSON-LD built from the live pages | public-already |
| `backups/` | WordPress `content.raw` (`context=edit`) of published posts before an engine save; SEO fields | public-already (raw source form; unrendered markup and editor comments). Caveat: `duplicate_draft`, consolidate and prune backups would hold posts the engine later unpublished; 0 such files today |
| `data/audit`, `crawl`, `entity`, `panel`, `links`, `publish`, `google` (feeds), `coord` | crawls of public pages, tracking questions, own action claims | public-already or low |
| `data/search`, `gsc`, `bing`, `indexation`, `impact`, `triage`, `opportunities`, `plan`, `sections`, `quality`, `geo`, `demand`, `monetize`, `revenue`, `google/impact`, `tier_a`, `consolidate`, `prune`, `fixes`, `refresh` | Search Console queries/clicks/impressions, Bing queries and crawl stats, GA4 aggregates and property ids, URL Inspection verdicts, affiliate clicks, plans and estimates (`revenue/` is `not_tracked` on 8 sites, `no_ga4` on 1) | business-confidential |
| `data/actions.json`, `runlog.jsonl`, `runs/`, `connections.json`, `helper/`, `control/` | action queue, run records, secret presence flags, snippet ids | business-confidential, low |
| `reports/` | daily module reports, Search Console reports, weekly drafts with numbers, Reddit target lists (public thread links) | business-confidential |
| `master/` | per-site docs generated from `data/` | business-confidential |
| `control/` | 1 decision (`by` = owner handle, empty note), `settings.json` (pause, fix switches) | low |

No folder is class *personal* or *credential*.

**The same business-confidential data is also served by the dashboard:** on 2026-12-09
`https://aeo-optimization.pages.dev/` and `/data.json` (1,119,202 bytes, keys include `gsc`, `gsc_items`,
`opportunities`, `monetize`) answered 200 without a login; `/api/runs` answered 403. The repository issues are public
too (1 `aeo-inbox`, 1 unlabelled).

**v18 (2026-12-11, docs/engine-contracts.md C27.D):** with `sites.yaml dashboard: {public: summary}` the public
`/data.json` holds counts only (sites, open actions, build time); the full files are in `dist/private/`, answer 404 to
direct requests and are served by `GET /api/detail` only after the Cloudflare Access JWT check. This hides nothing from
anyone reading the GitHub repository: `data/` is committed and public while the repository is. **The portfolio's
sites.yaml leaves the split off for now:** nothing here records Cloudflare Access as set up on the Pages project
(not re-checked on 2026-12-11), and without it the detail could not be served to anyone; the dashboard says so in its sidebar. After `infra/setup_remote.py`, add
`dashboard: {public: summary}`. Making the repository
private stays the owner's decision (Actions minutes: section 4).

## 3. Who reads these paths

| Path | Reader | How |
|---|---|---|
| `data/coord/<domain>.json` | designed for amazon-optimization and index-engine (`docs/coordination.md`, "sibling change") | raw.githubusercontent.com, unauthenticated. **No sibling reads it today**: 667 code and doc files of amazon-optimization, index-engine and backlink-command-center at HEAD on 2026-12-09 contain 0 reads of this repository (index-engine names it twice, in comments about the helper and `keep_modified`) |
| `generated/<host>/llms*.txt` | `infra/llms-worker.js` (optional Cloudflare Worker) | raw.githubusercontent.com, unauthenticated; falls through to the origin on any non-200. Not deployed on the 5 sites checked (no `x-generated-by` header on `/llms.txt`) |
| `data/`, `reports/`, `master/`, `control/`, `sites.yaml` | dashboard build (`npm run build` → `python -m aeo site`) | Cloudflare Pages Git integration, build on every push |
| `reports/…`, `master/<d>.md` | dashboard links (`aeo/site.py` `_gh`) | github.com blob URLs opened in the viewer's browser |
| `control/decisions/<id>.json` | control API (`functions/api/[[path]].js`) writes; autopilot reads | GitHub contents API with the Pages `GITHUB_TOKEN` (fine-grained) |
| `data/runs/` | `aeo-tick.yml` → `aeo/wake.py` | sparse checkout of this repository with `github.token` |
| everything | `aeo-autopilot.yml`, `aeo-comment-control.yml`, `tests.yml` | `actions/checkout` of this repository; push with `github.token` |
| amazon-optimization `data/…` (the other direction) | this engine: `aeo/searchdata.py:1028,1047` (`pull_sibling`), `aeo/coord.py:42` | raw.githubusercontent.com, unauthenticated; unaffected by this repository's visibility |

## 4. What a move to private storage would break

| Consumer | Private repo (same repo) | Separate private data repo | R2 / KV |
|---|---|---|---|
| Rollbacks: `revert-content` (`tier_a.revert` reads `backups/` via `fixer.read_backup`); `unprune` (`data/prune`), `unmerge` (`data/consolidate`), `unlink` and `seo_meta_revert` (`data/fixes`); `fixer.prune_backups` scans `data/` for `backups/…` paths | works (runs in the checkout) | works only once the workflow checks out the data repo where `store.path` expects it | breaks until a sync step downloads before and uploads after every run; a failed upload loses the run's records |
| Sibling raw reads of `data/coord/` | 404 (none live today; planned design needs a read token in each sibling and an `Authorization` header) | same if `coord/` moves; none if it stays | same |
| `infra/llms-worker.js` on `generated/` | 404 → falls through to origin (not deployed today) | none if `generated/` stays | needs a rewrite |
| Dashboard build (Pages Git integration) | works if Cloudflare's GitHub app has access to the private repo | breaks: the build sees one repo; needs a token on Pages to clone the data repo, or a build in Actions plus `wrangler pages deploy` | needs an R2 read in the build |
| Dashboard links to github.com | 404 for anyone but repo members | same for moved files | same |
| `aeo-tick.yml` sparse checkout of `data/runs` | works | breaks if `data/runs` moves (keep it) | breaks if moved |
| Issue and comment control, owner inbox, drafts issue | work (owner only) | work | work |
| Offline tests (`tests/`) | work | work | work |
| Git history | old commits stay in any existing clone | files stay in the 86 public commits unless history is rewritten and force-pushed | same |

**Actions minutes.** Public repositories run standard runners free. Measured from the Actions API, 319 runs from
2026-12-02 to 12-09 used 1,686 job-minutes rounded up per job: `AEO tick` 1,249 (182 runs), `AEO autopilot` 200,
`AEO autopilot wake-up` 173, `Tests` 63, `AEO comment control` 1. That is est. 6,300–7,200 a month (medium
confidence: one window of 7–8 calendar days). GitHub's included minutes for private repositories are 2,000 (Free) and 3,000 (Pro) a
month; the overage rate is not checked here. The tick chain is 74% of the minutes; `infra/wake-worker.js` (Cloudflare
cron) already dispatches the autopilot hourly.

## 5. Recommendation and costs

1. **Put the dashboard behind Cloudflare Access first** (`infra/setup_remote.py`, already written). Without it every
   other step leaves the Search Console data public at `/data.json`. Cost: owner runs the script; est. 0.5 h, high
   confidence.
2. **Then make the whole repository private** rather than splitting it. Nothing live reads it unauthenticated (0
   sibling reads; llms-worker not deployed), rollbacks and workflows keep working, and the data never leaves git.
   Before the switch: move the tick to the Cloudflare cron or lengthen its interval (est. 6,300–7,200 → est.
   1,600–1,900 minutes a month without the tick's 1,249 in the window, medium confidence); confirm Cloudflare's GitHub app covers the
   repo. Changes: update `README.md:553` and the "repository is public" notes in `docs/control-and-refresh.md`,
   `aeo/notify.py`, `aeo/drafts_issue.py` (they stay safe either way). Effort: est. 2–4 h, medium confidence.
3. **Keep `generated/` and `data/coord/` readable for siblings** only when a sibling actually starts reading
   `data/coord/`: either give that sibling a fine-grained read-only token on this repo (one secret per sibling, plus an
   `Authorization` header in its reader), or publish those two paths to a small public repo or R2 bucket from the
   workflow. Effort: est. 0.5 day per sibling, low confidence (sibling code not written).
4. **History:** a private switch hides all 86 data commits at once; a split (option B) or R2 (option C) does not, unless
   history is rewritten (`git filter-repo`, force push, every clone re-cloned). Not recommended for data classed
   business-confidential with no credential or personal data in it.
5. Not recommended now: a separate private data repo (est. 1–2 days, medium confidence: two checkouts and two pushes per
   run, a Pages build token) or R2/KV (est. 3–5 days, low confidence: every module reads the local filesystem through
   `aeo/store.py`, rollbacks need a sync step).

Not measured here: the GitHub plan of the `douphealth` account, and whether the Cloudflare GitHub app is installed
for all repositories or selected ones.
