# AEO Engine

Answer Engine Optimization for a portfolio of websites, run as a loop every day:

- **Measure** whether ChatGPT, Perplexity, Gemini and Claude name and cite each site for the questions its readers ask, whether every AI crawler can read every page, and how each page scores for answerability.
- **Alert** the morning anything moves (lost names and citations, competitor takeovers, crawler regressions), with the cause.
- **Act** on a short list of owned fixes: edit this page, publish that answer, pitch this listicle, fix this profile. Two safe fixes are applied to WordPress automatically.

It implements the eleven **Answer Engine Optimization** skills in [`.claude/skills/`](.claude/skills/) as code that GitHub Actions runs on schedule, and adds SEO traffic and monetization work on top. One scheduler, one config file ([`sites.yaml`](sites.yaml)), nine sites.

<!-- LIVE-RESULTS -->

## What runs when

`python -m aeo autopilot` works out what is due in `Europe/Athens` time. [`.github/workflows/aeo-autopilot.yml`](.github/workflows/aeo-autopilot.yml) calls it at 06:10 and 17:30.

| When | Step | Skill | Output |
|---|---|---|---|
| Daily, morning | search data | — | Search Console, Bing and GA4 data, from the APIs or from `douphealth/amazon-optimization` |
| Daily, morning | crawler monitor + page audit | aeo-crawler-visibility-monitor | Fetches the page set as GPTBot, OAI-SearchBot, ClaudeBot, PerplexityBot, Googlebot and Bingbot, then compares with the baseline. Posts only regressions (all-clear on Mondays) and scores every page |
| Daily, morning | AI answers | (the tracker) | Asks each site's question panel to every engine, within the daily budget |
| Daily, morning | lost-citation alert | aeo-lost-citation-alert | Posts LOST NAME, LOST CITE, TAKEOVER, WIN and NEW SOURCE, each with one concrete fix |
| Daily, morning | fixer | — | FAQPage schema (and, if enabled, answer boxes) saved to WordPress |
| Daily, morning | standup | aeo-daily-standup | Top 3 actions; closes tracker rows that the latest evidence proves done. On Mondays: the weekly priorities thread |
| Weekdays | Reddit | reddit-aeo-engagement-tracker | Reddit threads engines cite, plus up to 3 fresh threads with reply drafts. It never posts |
| Monday | weekly report | weekly-aeo-seo-report | AI answers per engine, alerts, AI referrals, Google clicks. Drafted to the owner and published only after approval |
| Monday | SEO opportunities | — | Striking-distance queries, low-CTR results (titles drafted), content gaps, decaying pages |
| Monday | monetization | — | Pages with demand that earn nothing, affiliate links missing `rel=sponsored` or a disclosure, AI-cited pages without a next step |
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

Then add the secrets below to the repository (Settings > Secrets and variables > Actions). Every source is optional: each step skips cleanly while its secret is missing.

| Secret | Unlocks |
|---|---|
| `OPENAI_API_KEY`, `PERPLEXITY_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY` | The AI-answer tracker, one engine per key. `ANTHROPIC_API_KEY` also enables drafting: intros, FAQs, outlines, titles and Reddit replies |
| `GSC_SERVICE_ACCOUNT_JSON`, `BING_API_KEY` | Live Search Console, GA4 and Bing data, the same secrets as the Amazon engine. Without them, data is read from `douphealth/amazon-optimization` |
| `WP_AUTH_<DOMAIN>` (e.g. `WP_AUTH_PLANTASTICHAVEN_COM` = `user:application password`) | The WordPress fixer for that site |
| `INDEXNOW_KEY` | Same-day IndexNow submission when `submit_to_index: true` |
| `SLACK_WEBHOOK_URL` / `DISCORD_WEBHOOK_URL` / `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` | Posts to the report channel |
| `SLACK_OWNER_WEBHOOK_URL` / `DISCORD_OWNER_WEBHOOK_URL` / `TELEGRAM_OWNER_CHAT_ID` | DMs to the owner (escalations, panel proposals, the weekly draft) |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT` | Fresh Reddit threads. Reddit requires approved API access |

Without a delivery secret, every post is still written to `reports/<date>/<step>.md` and shown on the dashboard.

## Commands

```bash
python -m aeo autopilot [--slot morning|afternoon] [--no-fix]
python -m aeo crawl [--full] [--site plantastichaven.com]
python -m aeo answers | alert | standup | publish-index | reddit
python -m aeo weekly [--publish]          # --publish only after the owner approved the draft
python -m aeo hunt | compare | entity | answerability | opportunities | monetize | generate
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
| `generated/<domain>/` | llms.txt, llms-full.txt and JSON-LD drafts |
| `backups/<domain>/` | Post content before every fixer save |

## Dashboard

`python -m aeo site` builds a static dashboard into `dist/`. It has eight views: Overview, Actions, Pages, AI answers, Opportunities, Citations, Crawlers and Reports. It is plain HTML, CSS and JS with no outside requests, works in light and dark mode and on a phone, and sends `noindex`. `package.json` lets Cloudflare Pages build it: the build command is `npm run build` and the output folder is `dist`. Put it behind Cloudflare Access, as with the Amazon engine's dashboard. The data in this repository is public while the repository is public.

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
- No secret is ever written to a file, post or log.

## Costs

The tracker makes at most `answers.daily_budget` engine calls a day (120 by default) across all sites. Questions rotate, so a 16-question panel × 4 engines is covered every few days. At late-2026 list prices that is roughly $2-4 a day, most of it the Claude engine on Opus (set `engines.claude.model` to change it). Drafting is capped at `drafting.max_drafts_per_run` calls per run.
