# AEO Engine

Answer Engine Optimization for a portfolio of websites, run as a loop every day:

- **Measure** whether ChatGPT, Perplexity, Gemini and Claude name and cite each site for the questions its readers ask, whether every AI crawler can read every page, and how each page scores for answerability.
- **Alert** the morning anything moves (lost names and citations, competitor takeovers, crawler regressions), with the cause.
- **Act** on a short list of owned fixes: edit this page, publish that answer, pitch this listicle, fix this profile. Two safe fixes are applied to WordPress automatically.

It implements the eleven **Answer Engine Optimization** skills, plus **search-console-seo** and **new-business-pitch-builder**, from [`.claude/skills/`](.claude/skills/) as code that GitHub Actions runs on schedule. On top it adds indexation, internal links, a value-ranked 90-day plan, impact measurement and monetization. One scheduler, one config file ([`sites.yaml`](sites.yaml)), nine sites.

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
  - Claude drafts titles and descriptions for the top CTR fixes.
- **Indexation** ([`indexation.py`](aeo/modules/indexation.py), Monday): joins Google's verdict per URL with the crawl of that page and says why each page is out.
  - The reasons it names: technical rejections, never discovered, discovered but not crawled, or crawled and judged thin, duplicate, low-scoring or orphaned.
  - It says what moves each page in, and flags utility pages and noindexed URLs that sit in sitemaps.
  - When most URLs are out, it recommends concentrating quality: merge or noindex the weakest pages. Pruning is never automatic.
  - With the API secret, it re-inspects up to 300 URLs per site per day.
- **Internal links** ([`links.py`](aeo/modules/links.py), Monday; fixer `internal_links`, daily): targets pages that are not indexed, page-1 pushes and orphans.
  - The sources are indexed pages on the same subject, matched on distinctive words and strongest first.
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

The biggest single unlock is the `GSC_SERVICE_ACCOUNT_JSON` secret. It gives period-over-period page and query analysis, which would explain PlantasticHaven's −43%, plus daily URL Inspection to track indexation week by week.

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
7. **No AI answers measured yet.** The tracker starts as soon as one engine key is added (see Secrets). Every site already has a 16-question panel built from its real search queries in `data/panel/`.

## What runs when

`python -m aeo autopilot` works out what is due in `Europe/Athens` time. [`.github/workflows/aeo-autopilot.yml`](.github/workflows/aeo-autopilot.yml) calls it at 06:10 and 17:30.

| When | Step | Skill | Output |
|---|---|---|---|
| Daily, morning | search data | — | Search Console, Bing and GA4 data, from the APIs or from `douphealth/amazon-optimization`; URL Inspection with the API secret; 28-day windows archived (one every 3+ days, kept 150 days) for later comparisons |
| Daily, morning | crawler monitor + page audit | aeo-crawler-visibility-monitor | Fetches the page set as GPTBot, OAI-SearchBot, ClaudeBot, PerplexityBot, Googlebot and Bingbot, then compares with the baseline. Posts only regressions (all-clear on Mondays) and scores every page |
| Daily, morning | AI answers | (the tracker) | Asks each site's question panel to every engine, within the daily budget |
| Daily, morning | lost-citation alert | aeo-lost-citation-alert | Posts LOST NAME, LOST CITE, TAKEOVER, WIN and NEW SOURCE, each with one concrete fix |
| Daily, morning | fixer | — | FAQPage schema and internal links (and, if enabled, answer boxes) saved to WordPress |
| Daily, morning | standup | aeo-daily-standup | Top 3 actions; closes tracker rows that the latest evidence proves done. On Mondays: the weekly priorities thread |
| Weekdays | Reddit | reddit-aeo-engagement-tracker | Reddit threads engines cite, plus up to 3 fresh threads with reply drafts. It never posts |
| Monday | Search Console analysis | search-console-seo | CTR gaps (titles drafted), page-1 pushes, split queries, declining pages, rising queries |
| Monday | SEO opportunities | — | Striking-distance queries and content gaps the analysis does not already cover |
| Monday | indexation | — | Why each page is out of Google's index and what moves it in |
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
| Friday | generate | — | `generated/<domain>/llms.txt`, `llms-full.txt` and FAQPage / Organization JSON-LD |
| Daily, afternoon | publish-to-index | aeo-publish-to-index-pipeline | New and changed URLs checked for crawlers, schema, sitemap and llms.txt. Optional IndexNow submission |

The first Tuesday of the month is decided in code. Cron cannot express "Tuesday and day 1-7".

## How a page is scored

Each page gets one score out of 100 ([`aeo/score.py`](aeo/score.py)) for how likely an answer engine is to read it, trust it and quote it. Every point lost maps to one fix, and each fix has an owner (agent, Eng or owner).

- **Crawl** (gate): HTTP 200, no noindex, self canonical, no empty app shell for AI crawlers, AI tokens allowed in robots.txt, listed in a sitemap. A page that cannot be indexed scores 0.
- **Answer**: the first 70 words answer the page's question (taken from its top Search Console query, else the H1) without filler. Also checks for question-shaped H2s, a real FAQ, a list or table, and short paragraphs.
- **Structure**: JSON-LD that parses, Article schema on posts, FAQPage where an FAQ is shown, BreadcrumbList, Organization/WebSite on the homepage, one H1, title and description lengths, og:image.
- **Authority** (E-E-A-T and GEO): a named author, dates, freshness, citations of outside sources, and specific numbers engines can quote.
- **Discover**: listed in llms.txt, internal links pointing in, image alt text.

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
```

You can also add them by hand under Settings > Secrets and variables > Actions. Every source is optional: each step skips cleanly while its secret is missing.

| Secret | Unlocks |
|---|---|
| `OPENAI_API_KEY`, `PERPLEXITY_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY` | The AI-answer tracker, one engine per key. `ANTHROPIC_API_KEY` also enables drafting: intros, FAQs, outlines, titles and Reddit replies |
| `GSC_SERVICE_ACCOUNT_JSON`, `BING_API_KEY` | Live Search Console, GA4 and Bing data, the same secrets as the Amazon engine. With the Google secret, the Search Console analysis compares the two windows page by page and URL Inspection runs daily. Without it, data is read from `douphealth/amazon-optimization` |
| `WP_AUTH_<DOMAIN>` (e.g. `WP_AUTH_PLANTASTICHAVEN_COM` = `user:application password`) | The WordPress fixer for that site |
| `INDEXNOW_KEY` | Same-day IndexNow submission when `submit_to_index: true` |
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

Unverifiable pages are skipped for the day. The baseline keeps yesterday's values, and one action asks you to let the runner through. A plain refusal that a browser does not get is a real crawler block and is reported.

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
python -m aeo weekly [--publish]          # --publish only after the owner approved the draft
python -m aeo hunt | compare | entity | answerability | opportunities | monetize | generate
python -m aeo gsc | indexation | links | plan | impact
python -m aeo pitch --paid p.csv --seo s.csv --funnel f.csv --benchmarks b.csv --prospect "Name" --aov 85 --gross-margin 55 --as-of 2026-12-01
python -m aeo pitch-seo --site plantastichaven.com   # seo_pages.csv for the pitch builder
python -m aeo panel --approve 1,3         # or all | skip
python -m aeo fix [--apply]               # dry run without --apply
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
| `data/answers/<domain>/<date>.jsonl` | Every AI answer with its citations, kept for 100 days |
| `data/panel/<domain>.yaml` | The tracking registry: questions, changes (baseline breaks) and proposals |
| `data/actions.json`, `data/alerts/` | The Action tracker and the Alert log |
| `data/opportunities/`, `data/monetize/`, `data/targets/`, `data/comparison/`, `data/entity/` | Each weekly module's full results |
| `data/gsc/`, `data/indexation/`, `data/links/`, `data/plan/`, `data/impact/` | Search Console findings, index coverage per URL, the link plan, the 90-day plan (and `portfolio.json`), measured results |
| `data/search/<domain>/windows/` | 28-day query x page windows (one every 3+ days, kept 150 days), for period-over-period comparisons and impact |
| `reports/<date>/search-console/<domain>.md`, `reports/pitches/` | The skill's full Search Console report (with a prior window) and pitches |
| `generated/<domain>/` | llms.txt, llms-full.txt and JSON-LD drafts |
| `backups/<domain>/` | Post content before every fixer save |

## Dashboard

`python -m aeo site` builds a static dashboard into `dist/`. It has ten views: Overview, Plan, Actions, Indexation, Pages, AI answers, Opportunities (with the Search Console analysis), Citations, Crawlers and Reports. It is plain HTML, CSS and JS with no outside requests, works in light and dark mode and on a phone, and sends `noindex`. `package.json` lets Cloudflare Pages build it: the build command is `npm run build` and the output folder is `dist`. Put it behind Cloudflare Access, as with the Amazon engine's dashboard. The data in this repository is public while the repository is public.

## Safety

The rules from the skills, enforced in code:

- Read-only on every third party. The engine never posts, comments, votes, emails, submits forms or signs up anywhere. Reddit replies and outreach are drafts for the owner.
- It never changes the question panel without the owner's approval.
- The weekly report is published only after explicit approval. Silence is never approval.
- DMs go only to the owner destination, and no message @-mentions anyone.
- Live sites change only through the fixes listed in `auto_fix`, and only on sites whose `WP_AUTH_<DOMAIN>` secret is set. Each save:
  - keeps a backup and a WordPress revision;
  - is idempotent, because of the markers it adds;
  - is checked on the live page afterwards.
- Answer boxes use only facts from the page itself. Every number must already appear in the page, or the box is not saved.
- Internal links go only on a phrase that already sits in a paragraph of the source page: never in headings, existing links or the answer box. At most 3 engine links per post, 10 per site per run, one per source per run, two per target.
- Estimates are labelled: est. on every projection, confidence and effort stated per gap type, overlapping findings counted once, clicks, AI visibility and money never added together.
- The vendored skill scripts are never edited; a test checks their hashes.
- No secret is ever written to a file, post or log.

## Costs

The tracker makes at most `answers.daily_budget` engine calls a day (120 by default) across all sites. Questions rotate, so a 16-question panel × 4 engines is covered every few days. At late-2026 list prices that is roughly $2-4 a day, most of it the Claude engine on Opus (set `engines.claude.model` to change it). Drafting is capped at `drafting.max_drafts_per_run` calls per run.
