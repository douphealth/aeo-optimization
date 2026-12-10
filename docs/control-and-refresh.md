# Content refreshes and remote control

How the dashboard, the control API and the engine fit together. Shapes here are the contract; the code
in `aeo/modules/refresh.py`, `aeo/control.py`, `functions/api/` and `aeo/dashboard/` follows them.

## Content refreshes (`data/refresh/<domain>.json`)

A refresh is a list of exact edits ("ops") to one post, applied to its raw WordPress content at publish
time. The op format and its rules are in `aeo/modules/refresh.py` (module docstring).

```json
{"items": [{
  "id": "r-plantastichaven-3426-20261130",
  "site": "plantastichaven.com",
  "url": "https://plantastichaven.com/philodendron-light-requirements/",
  "post_id": 3426,
  "status": "drafted | approved | published | failed | stale | rejected",
  "created": "2026-11-30",
  "source": "owner request | engine draft | tier a summary",
  "preview_file": "reports/2026-12-08/previews/r-plantastichaven-3426-20261208.html (before/after, text only)",
  "why": "evidence: what dropped and what the refresh changes",
  "target_queries": ["..."],
  "seo_title": "...", "meta_description": "...",
  "seo_current": {"title": "...", "meta_description": "..."},
  "ops": [{"op": "replace_paragraph", "match": "...", "html": "...", "required": true, "allow_drop": []}],
  "sources": [{"url": "...", "supports": "..."}],
  "evidence_needed": [{"id": "e1", "ask": "Which window does your philodendron sit in, and how many hours of light?",
                       "kind": "experience | measurement | photo | source", "anchor": "<heading text the answer goes under>"}],
  "requires": {"fact_check": true, "evidence": ["e1"]},
  "blocked": "why the last approval could not apply (absent once approved)",
  "growth_warning": "the page grows 2096 → 3827 words (+83%, over 60%): ...",
  "numbers_to_check": ["40", "1,000"], "screened": ["edit 4 dropped: adds 'we tested', which only the owner can state"],
  "approved": {"by": "owner", "on": "2026-11-30", "via": "chat | dashboard | cli", "note": "...",
               "fact_checked": true, "evidence": {"e1": "owner's own words"}, "waived": "",
               "batch": 41, "fact_check_evidence": "owner batch approval #41", "content_hash": "…"},
  "paced": {"date": "...", "reason": "1 refresh already published on this site today (limit 1 a day)"},
  "preview": {"date": "...", "ok": true, "applied": 7, "skipped": [{"op": 3, "reason": "..."}],
              "words_before": 2557, "words_after": 2900, "added_headings": ["..."], "removed_headings": ["..."]},
  "result": {"date": "...", "status": "live | saved | unverified | failed | stale", "http_status": 403, "kind": "posts",
             "detail": "...", "backup": "backups/..."},
  "manual": ["Yoast SEO title → ...", "Yoast meta description → ..."],
  "seo_meta": {"date": "...", "title": "...", "description": "...", "previous": {"title": "...", "meta_description": "..."}}
              | {"date": "...", "by": "owner"},
  "evidence_followup": "r-… (on a published refresh that had no first-hand material)",
  "history": [{"date": "...", "event": "drafted | approved | approval blocked | previewed | published | failed | seo meta written | evidence asked", "detail": "..."}]
}]}
```

Lifecycle: `drafted` (engine or Claude wrote it) → `approved` (owner: chat, dashboard or CLI) →
`published` (saved with a backup, then re-checked on the live page) → measured by `impact.py`. A refresh
whose anchors no longer match the live post becomes `stale` and is redrafted, never forced.

**Approval (engine-contracts C3).** Every draft is AI output, and Google asks for a manual fact-check of all of
it, titles and meta descriptions included (https://developers.google.com/search/docs/fundamentals/using-gen-ai-content).
An approval applies only when its note (a JSON string, at most 4000 characters) has `"fact_checked": true` and every
id in `requires.evidence` has text in `evidence`, or a `waived` reason is given:

```json
{"fact_checked": true, "evidence": {"e1": "owner's own words"}, "waived": "reason, when evidence is skipped"}
```

Otherwise the refresh keeps its status (`drafted`, `stale` or `failed`: still awaiting approval) and gets
`blocked: "<reason>"`; the decision's result reads `<id> awaiting: blocked: <reason>`. The same check runs again
before publishing, so a refresh approved another way (chat, an old record) without it goes back to `drafted`.
There is no auto-publish of refreshes: `refresh` in `auto_fix` no longer publishes engine drafts. The one exception
is Tier A (below): edits that add no new facts, under their own switch `content_tier_a`, never a refresh record.
CLI: `python -m aeo decide refresh <id> approve --note '{"fact_checked": true, "evidence": {"e1": "..."}}'`.
Approving a published, approved or rejected refresh changes nothing; a published one with an open evidence
follow-up names it (`… is published; its evidence goes to the follow-up r-…: approve that one`).

**From an issue comment** (`aeo/comment_control.py`, owner comments only): `/approve <id>`, then a `fact-checked`
line, `eN: …` lines and/or a `waive: reason` line. An `eN:` text runs on over the following lines until the next
`eN:`, `waive:`, `fact-checked` or command line; a blank line in it starts a new paragraph. The approval is checked
before it is recorded (`refresh.approve_check`, the same rules as `decide`) and refused, with the reason in the
reply, when the refresh is unknown or no longer open, the fact check or evidence is missing, an id is given twice
or is not one the refresh asks for, a line inside it is not understood, or the note is over 4000 characters
(non-ASCII text counts once per character). Nothing is cut. A recorded approval's reply shows, in a code block,
exactly what will be inserted under each anchor heading. Lines outside an approval that are not understood are
listed as ignored.

**Evidence.** Each engine draft carries 1-4 `evidence_needed` asks, each anchored to an h2-h4 heading that is on
the page or added by the draft. At publish time each answer goes in verbatim (HTML-escaped, blank lines start a new
paragraph) as its own paragraph right under its anchor heading. It is a required edit: the same guards and the same
all-or-nothing rule apply, and a missing anchor marks the refresh `stale`. The live re-check looks for it too.
Before saving, a refresh counts as already in the post (published before, status not saved) only when every insert
that can be checked is found: owner evidence as its own paragraphs right under its anchor heading, where the refresh
inserts it (the same words inside another paragraph of the section do not count), other new text by its first 8
words when it has at least 5. A refresh with nothing checkable is never taken as published.

**Drafting.** The prompt asks for what only the site can say, never invents first-hand claims, tests, numbers or
prices, answers the page's long, specific questions inside existing sections, and never adds a section or page per
query variation. Ops that add a first-hand claim or a price the page does not already carry are dropped
(`screened`); other new numbers are listed in `numbers_to_check` for the fact check.

**Pacing and holds.** At most 1 refresh is published per site per day and 3 per rolling 7 days; the rest stay
approved with `paced`. Drafting runs in every morning chain when a drafting provider is set (no key: nothing is
drafted and nothing fails): at most `drafting.drafts_per_site_per_day` engine drafts per site per day (sites.yaml,
default 2; a redraft of an open refresh counts), flagged pages and ranking drops in turn, a rejected page not
redrafted for 60 days, and none while
`aeo.modules.updates.evaluation_hold(day)` is true (a core or spam update rolling out, and after it ends until Search
Console data reaches end + 7, C1): the run records the reason as `held`. Owner-approved publishing is not held. A
preview that grows the page by more than 60% of its words sets `growth_warning`, shown with the refresh and in the
approval result.

**Live re-check.** After saving, the page is fetched as Googlebot, then as a browser. A non-200 answer or a bot
challenge is recorded as `result.status: "unverified"` with `http_status`, never as edits visible (the record is
`published`: the post was saved, with a backup). The fix log calls it `saved` with `verified: false`.

**SEO fields.** When the WordPress helper is installed (`WordPress.helper_features()` has `seo_meta`) and the approval
carries the fact check, the engine reads the live fields (`WordPress.get_seo_meta`) and writes the approved SEO title
and meta description with `WordPress.set_seo_meta` only into a field that is empty or still holds its `seo_current`
value; `seo_meta` records what was written and, under `previous`, what it replaced, and the paste action closes. A
field that already holds the approved value is not written again (`seo_meta: {"date", "by": "owner"}`). A field
that holds anything else was set by hand: nothing is written and the paste action stays, as it does when the
fields cannot be read. Otherwise one owner action per refresh (`refresh-seo:<id>`) asks to paste them by hand.
Once the owner closes or dismisses that action (from the dashboard, an issue comment or `aeo done <id>`), the engine
never writes them: the record gets `seo_meta: {"date", "by": "owner"}` and `manual` empties. An engine close is not
the owner's decision: one by the sweep or by the standup's audit check leaves the record as it is, and the next run
tries the helper again or asks again.

**Evidence follow-ups.** The two refreshes published on plantastichaven on 2026-11-30 (`r-3426-20261130`,
`r-3442-20261130`) were Claude-written expansions with no first-hand material. They are not reverted: each gets an
evidence-only follow-up refresh (no edits, 3 asks) and the site gets one owner action (`refresh-evidence:<domain>`)
naming what to add and under which heading. Approving a follow-up (`r-plantastichaven-<post id>-<date>`, named in
the action) with evidence inserts it; the published refreshes themselves cannot be approved again. The action
closes when every follow-up is published or rejected.

**Before/after previews.** Every engine draft whose preview applies gets `preview_file`:
`reports/<day>/previews/<id>.html` (`aeo/modules/previews.py`), the page's visible text before and after with the
words that go struck and the words that come underlined, plus the why, the numbers to check and the evidence asks.
Text only, every character escaped, no script or style. The dashboard build copies the last 14 days to
`dist/previews/<day>/` and shows a "Before/after" link on each waiting draft (`preview_url` in `data.json`).

**The drafts issue and batch approval** (`aeo/drafts_issue.py`, owner decision 2026-12-08). Once per morning run
(autopilot, morning slot, in Actions), when drafts wait (status `drafted`, edits of their own, a preview that applies),
the engine opens that day's issue `AEO drafts <date>` (label `aeo-drafts`, the workflow's own `GITHUB_TOKEN`) or
updates its body: one numbered line per draft with the page, the kind (Tier B new-fact refresh, a Tier A summary on
a health, safety, money or product page, or claim removals Tier A could not make cleanly), what changes, the numbers to check, the evidence asks and the preview link. A number never changes
within an issue; a draft redrafted after it was listed gets a new number and the old one shows `changed`. Older open
drafts issues are closed when a new day's opens (their lists still answer a comment). `data/drafts/batches.json`
keeps each issue's numbers, ids, sites and the `content_hash` each number stands for. The owner answers with one
comment on that issue (owner only, `aeo/comment_control.py`; the issue number comes from GitHub's event data, never
from the comment):

- `/approve-all`: every open draft of the list. It is the owner's fact check for that batch: each approval is
  recorded with `fact_checked: true`, `batch: <issue>`, `fact_check_evidence: "owner batch approval #<issue>"` and a
  `waived` reason for its evidence asks (to answer them instead, approve that draft alone with `eN:` lines).
- `/approve 1,3`: only those numbers. `/reject 2`: reject one or more.

Each number approves exactly the content it was listed with: a draft whose `content_hash` changed since is refused
(in the reply and again before publishing). Every approval still goes through `refresh.approve_check`, publishing
pace and holds.

**Tier A: edits that add no new facts** (`aeo/modules/tier_a.py`, auto_fix kind `content_tier_a`, owner decision
2026-12-08). On WordPress sites with the switch on and a `WP_AUTH_<DOMAIN>` secret, every morning (and `aeo refresh
--apply`), the engine publishes without the fact check:

- *Claim removal* (deterministic, no AI): a sentence of running text that `aeo.quality.claims` flags as a first-person
  money claim and that names the author's own earning or spending with an amount ("I've personally spent $12,450",
  "my site made $847,000 in revenue") is removed with its cluster (`tier_a.claim_plan`): the other sentences of the
  same paragraph that state the author's own money, income, traffic or growth figure ("Generated $47 in
  commissions.", "The site was making $2,300/month when I got the letter", "charged me $450"), every sentence whose
  subject points back at a removed one ("That's…", "It's the same one…", "Then I…", "So it…", "Same content.", "You
  can skip that expense.", "The consultant…" after "consultations"; not advice such as "It is important to compare
  plans", "Then compare the plans" or "These tools are free"), a short question about it right after ("Was it worth
  it?") and a sentence that only announces it right before ("Let me be honest about what this cost me."), all in one
  edit; a line break left between two kept lines stays one. A paragraph left under 12 words, or left with only verbless
  scraps, goes whole. Never a question, a quotation, a hypothetical, a negation, a third party's figure, a disclosure
  (any sentence saying disclosure, transparency or affiliate link/commission, amount or not), a first-hand product
  purchase told as experience ("We spent $1,200 on the espresso machine and it still works"), anything inside a quote,
  callout, table, list, product box or styled box, a section headed like "Case study" or "Results", a page about its
  own results ("income report", "how I made"), or more than 4 claim sentences on one page (then the page is built on
  them: the owner decides).
- *Claims for the owner*: when a cluster is not clean, nothing on the page publishes on its own and the proposed
  removals become a refresh draft (`source: "tier a claims"`, one op `remove_sentences` per paragraph:
  `paragraph_before`, `sentences`, `paragraph_after`, `paragraph_removed`, `match` = the whole removed text, the reasons
  in `why`) for the drafts batch: a money result with no clear owner stays beside the claim ("The .net was making
  $47K/month"), the story runs on into the paragraph before or after (an own-figure sentence there, the next paragraph
  opening with a back reference, the previous one ending with a colon), a cluster sentence holds a link or other
  markup, or a paragraph to drop holds a link (its links go with it: `allow_drop`). Publishing re-runs Tier A's own
  cut on the fresh paragraph (`tier_a.remove_sentences`), so it changes exactly what the preview showed: a paragraph
  whose text changed since the draft makes the refresh `stale` (never forced, never reverting a newer edit). An
  approved draft counts as already published only when its paragraph no longer reads as before, the paragraph it
  leaves is there and the removed sentences are gone (`refresh.already_in`; a replaced or removed paragraph likewise
  only when its old text is gone, a Tier A summary only with its `aeo-summary` mark).
- *Answer-first summary* (AI, standard tier, only with a provider): 2-3 sentences, at most 60 words, with the class
  `aeo-summary`, right after the content's first H1 when it has one (else at the top, under the theme's H1), when the
  audit says the page does not answer its question first and the post does not open with an answer (an existing
  `aeo-summary` counts: never a second one). Never on a page laid out by a page builder (`[vc_row]`, Divi, Elementor…)
  or whose H1 sits inside a layout block. Every content word must be on the page (lemmatised; function words aside),
  every number too (number words read as digits) and in one page sentence with the word beside it ("5 mice" is
  refused when the page only has "Step 5"); every quantity, date, proper noun, brand and URL in the page's own text;
  no negation the page does not make about the same things; no comparative, superlative or claim word the page does not
  use; no first person. And every summary sentence restates one page sentence, or two adjacent ones
  (`tier_a._aligned`): all its content words are in that span (the page title's may frame it), at least 80% of them in
  the span's own order (so "toxic to dogs, not cats" never restates "toxic to cats, not dogs"), every number sits
  between the same words as there, a word the span binds to a number ("2 years") comes only with that number (no added
  "a year"), the same negations bear on the same words, and must, should, never, always, only, if, unless,
  comparatives and superlatives appear only when the span has them. Otherwise rejected, and that page gets no new
  attempt for 30 days (`data/tier_a/<domain>-summaries.json`); so does a summary that would go to the owner when
  today's drafts leave no room for it.
- *Broken or contradictory sections*: detection only (an empty section, a heading repeated, a table value the text
  contradicts), listed in `data/tier_a/<domain>.json`. The right value is not knowable without the owner, so nothing is
  changed.

YMYL pages get claim removals only; their summary becomes a refresh draft (`source: "tier a summary"`, op
`insert_at_start`) for the batch. `tier_a.is_ymyl` is deterministic and wide: the title, H1, address, WordPress
categories (unreadable ones count as YMYL), the H2s or the drafted summary name health, medical topics, safety,
toxicity or poison, side effects, remedies, hormones, sleep, supplements, weight loss or diet, pests and disease, legal
topics, finance, investing, money, earnings or income; or the body names a strong one of those (toxic, symptoms,
dosage, income…) 3 times or more. Product claims wait the same way (`tier_a.is_product`): review, best-of,
comparison, price and spec pages (title, H1, address), pages with affiliate links, and any summary that states a
price, a rating or a spec. These owner drafts count in `drafting.drafts_per_site_per_day` with the refresh drafts,
which come first: Tier A's owner drafts are written after the refresh drafting, in what it leaves (an AI summary for
the owner is asked only with room beside what the refresh drafting is expected to take), and never over a draft the
refresh drafting just wrote for the page; a draft the owner rejected is not drafted again within the refresh cooldown (`refresh._busy`), and an older stale or
failed draft of the page is never overwritten.

AI calls: each site gets its share of the run's budget (`drafting.max_drafts_per_run` over the WordPress sites;
Tier A summaries take what the site's refresh drafts leave, at most 6), the refresh step turns the site order daily,
and no new AI work starts once the run has gone 60 minutes (the workflow stops at 120).

Every Tier A write: the post read fresh (`WordPress.find`), all its edits in one save, a backup
(`backups/<domain>/<id>-<day>-content_tier_a.html.gz`), links, images, shortcodes and non-paragraph blocks checked
unchanged and at most 10% of the words gone, the record written as `saving` before the save, a cache-busted live
re-check, and a restore from the backup at once when WordPress saves different content or the page stops answering
200 (a page behind a bot challenge before the save counts as answering). These are small engine edits
(docs/google-2026.md): with the AEO helper they are saved with keep_modified (`kept_modified` in the record);
without it (or when the helper's save moved the date anyway: `kept_modified: false`, after which the helper is not
trusted for the rest of the run) each counts against `non_substantive_daily_cap` with the fixer's date-moving saves (`fixer.NON_SUBSTANTIVE`
lists `content_tier_a` and `content_revert`), and never a date set. Holds: the switch, the site not paused, no
Google update hold (`updates.evaluation_hold`), no save of the post by this engine (any fix, records `live`, `saved`,
`unverified`, `unconfirmed` or `saving`; the fixer settles Tier A's `saving` records first) or a sibling engine
within 3 days, nothing the refresh drafting leaves alone on the page, no Tier A edit on the post in 30 days (an
error with nothing changed does not count) or ever undone, and at most `content_tier_a.daily_cap` pages per site per
day (sites.yaml, default 3). The switch is in sites.yaml `auto_fix`; the dashboard's switches in
`control/settings.json` are the owner's changes on top of it (v15, engine-contracts C25.2), so a kind added to
sites.yaml reaches every site the owner did not switch it off for. One
record per page in `data/fixes/<domain>.json`:

```json
{"id": "ta-plantastichaven-3426-20261208", "fix": "content_tier_a", "date": "2026-12-08", "url": "...", "post_id": 3426,
 "kind": "posts", "ymyl": false, "result": "live | saved | unverified | unconfirmed | reverted | revert_failed | error | skipped",
 "edits": [{"type": "claim_removed", "sentences": ["..."], "paragraph_before": "...", "paragraph_after": "...",
            "paragraph_removed": false},
           {"type": "summary_added", "after": "...", "drafted_by": {"provider": "...", "model": "...", "tier": "standard"}}],
 "words_before": 2100, "words_after": 2080, "backup": "backups/...html.gz", "before_sha": "...", "new_sha": "...",
 "after_sha": "...", "verified": true, "detail": "...", "undone": {"date": "...", "by": "owner", "result": "live"}}
```

`prune.ENGINE_FIXES` counts these as engine saves. Undo: `python -m aeo revert-content <ta-id> --site <domain>`
(workflow `command: revert-content`) puts the backup back while the post is still exactly what the engine saved
(otherwise it refuses: restore by hand from the backup or WordPress revisions), writes a `content_revert` record and
marks the edit `undone`; an undone page is never edited by Tier A again. When WordPress saves something other than
the backup, the edit is not marked undone: the answer is `error` with `retryable`, the owner gets an action to check
the post, and the command may be run again (`revert_attempt` on the record lets it recognise its own last attempt). The dashboard lists Tier A edits with their
undo command (`content_edits` in `data.json`).

## Acting through GitHub (the default: no Cloudflare Access, no extra secret)

The control API below is optional. Without a signed-in session (`/api/session` answers `write: false`, for example
"Cloudflare Access is not configured", or there is no API at the address), the dashboard's header says
**Acts through GitHub** and:

- **A decision button** opens `https://github.com/<repository>/issues/new?title=…&body=…` in a new tab, the body
  being the exact command the comment parser reads (`aeo/comment_control.py`): `/done 12`, `/dismiss 12`,
  `/reject r-…`, `/pause <domain>`, `/resume <domain>`, `/enable <domain>:<fix>`, `/disable <domain>:<fix>`,
  `/approve-panel <domain>:1,3`, `/approve-weekly <domain>`, and for a refresh approval `/approve r-…` followed by
  `fact-checked`, `e1: …` lines and an optional `waive: …` line. The repository comes from `repository` in
  `sites.yaml` (`data.json` `repository`). An approval whose text the parser would read differently (a line in it
  shaped like a command, an `eN:`/`waive:` line or a fact check), or whose address would be too long for GitHub,
  shows the Run workflow route below instead.
- **Submitting the issue** starts `.github/workflows/aeo-comment-control.yml` (`issues: opened`). Only an issue
  whose author is the repository OWNER is read (GitHub's `author_association`, checked by the workflow and again by
  `aeo comment`); the decision files are committed exactly as for a comment, the control run is started, the
  issue gets one reply saying what was recorded (or why not). It is closed once its decision is saved; when nothing
  was saved it stays open with the reply, and a comment there with the corrected command works.
- **Run now** opens `https://github.com/<repository>/actions/workflows/aeo-autopilot.yml`, where GitHub shows
  Run workflow.

A comment with the same commands on any issue works as before.

### Owner inbox (no delivery secret)

When no owner DM channel is set (`aeo/notify.py` `configured()["owner"]` is false), a run in GitHub Actions holds
each owner DM and, at the end of the run slot, adds them as **one** comment to the open issue titled `AEO inbox`
with the label `aeo-inbox` (created when missing), using the workflow's own `GITHUB_TOKEN` (the autopilot's run
job has `issues: write`). A slot with nothing for the owner adds nothing; outside Actions nothing happens. The
repository is public, so the comment repeats only what the engine already commits to `reports/<date>/<module>-dm.md`,
scrubbed again: no e-mail address, no URL query string, no value of a secret from the run's environment, no
@-mention, references to other issues or pull requests shown as code, and a line carrying a credential (a password,
a key or token with its value) replaced by a pointer to the report file (prose such as "needs your login" stays). The run
record (`data/runs/<day>-<slot>.json`) carries `inbox: {"issue", "status"}`. The doctor records `inbox: true` in
`data/connections.json` when the run could write the inbox, and the dashboard's "Unlock next" then counts the
delivery step as done.

## Remote control (Cloudflare Pages Functions, `functions/api/`)

Optional. The dashboard is static. With a signed-in session its buttons call same-origin endpoints that commit a
decision file to the repository and start a GitHub Actions run. They write nothing unless the request came through
Cloudflare Access (verified JWT) and the Pages project has its secrets; otherwise the dashboard acts through GitHub
(above).

| Endpoint | Body | Effect |
|---|---|---|
| `GET /api/session` | | `{"write": bool, "user": "email or null", "reason": "why read-only"}` |
| `POST /api/decide` | `{"kind", "target", "decision", "note"}` (note at most 4000 characters; a refresh approval's note is the JSON above) | writes `control/decisions/<id>.json`, then starts the `control` run |
| `POST /api/run` | `{"command", "site"}` | starts a workflow run (allow-listed commands) |
| `GET /api/runs` | | the last 10 workflow runs: status, conclusion, started, url (signed-in users only) |

`kind` / `decision` pairs and targets: `refresh` approve|reject (target: the refresh id), `action`
done|dismiss (the action id), `panel` approve (`<domain>:1,3` or `<domain>:all`), `weekly` approve
(`<domain>`), `site` pause|resume (`<domain>`), `fix` enable|disable (`<domain>:<fix>`, fix one of
faq_schema, answer_box, internal_links, refresh).

Without the API, the same decision works from anywhere GitHub does (the mobile app included): a new issue or a
comment with the command (above), or Actions → AEO autopilot → Run workflow, command `decide`, args `refresh r-plantastichaven-3426-<date> approve`
(a refresh approval also needs its `--note`, above). Locally: `python -m aeo decide refresh r-plantastichaven-3426-<date> approve --note '…'`.

Pages project settings (Settings → Variables and Secrets): `GITHUB_TOKEN` (fine-grained, this repository
only: Actions read/write, Contents read/write), `GITHUB_REPO` (`douphealth/aeo-optimization`),
`CF_ACCESS_TEAM_DOMAIN` (`<team>.cloudflareaccess.com`), `CF_ACCESS_AUD` (the Access application's
audience tag), optional `ALLOWED_EMAILS` (comma-separated) and `DASHBOARD_HOST` (requests to any other host,
such as a preview deployment's address, are refused). `infra/setup_remote.py` sets all of them and puts the
Access login on the dashboard and every `*.<project>.pages.dev` preview address.

Refresh ids are `r-<site>-<post id>-<date>` (the first two refreshes, from before that format, are
`r-3426-20261130` and `r-3442-20261130`); `<domain>:<id>` picks one site when an id is ambiguous. Edit numbers
in previews and errors are 1-based, like the dashboard's "Edit N".

## Decisions (`control/decisions/<id>.json`)

```json
{"id": "d-…", "at": "2026-11-30T15:00:00.123Z", "by": "owner",
 "kind": "refresh", "target": "r-plantastichaven-3426-20261201", "decision": "approve", "note": "{\"fact_checked\": true, …}"}
```

One file per decision, so the dashboard and the autopilot never edit the same file. `by` is "owner", never a
login email, and notes are public: the repository is public (owner evidence in an approval note is text that will be
published on the site anyway). `aeo decide` refuses a note that starts with `{` but is not a JSON object, or is over
4000 characters, rather than cutting it. `control/decisions.json` (a list under
"decisions") is still read for older decisions. Written by the control API, an owner's issue or comment, `aeo decide`, or by hand. The engine applies new decisions at the start of
every run (and in the `control` run the API starts), records each one, with the outcome, in
`data/control/applied.json` as soon as it is applied, and honours new pauses and fix switches in that same run.
A weekly-report approval waits for a run that delivers posts. Applying a `site` or `fix` decision updates `control/settings.json`
(`{"paused": [...], "fixes": {"<domain>": {"enable": [...], "disable": [...]}}}`): the owner's per-site changes on top
of `sites.yaml`, applied on every run (a disable wins over sites.yaml; a pre-v15 whole list is read as deltas, C25.2). Any
malformed part (a string or number where a list belongs, an unknown fix kind, a key other than enable/disable, an
entry neither list nor object, `paused` not a list) makes the whole file unreadable: nothing writes to a live site
until it is repaired (fail closed, v13; review R4).

### Owner-typed SEO title and description (`seo_meta`, `aeo/modules/seo_meta.py`)

`{"kind": "seo_meta", "target": "<page url>", "decision": "set", "note": "{\"title\": \"…\", \"description\": \"…\"}"}`
or `"decision": "revert"` (no note). CLI: `aeo decide seo_meta <url> title=… description=…` and
`aeo decide seo_meta_revert <url>`. The engine never composes the text. It refuses a title over 60 characters, a description
over 155 or any `<`, stores the previous values, writes through the helper without saving post content (the modified date
stays), checks `<title>` and the meta description on a cache-bypassing fetch, appends a `fix: "seo_meta"` record
(before/after) to `data/fixes/<domain>.json` for impact tracking, and closes the open `gsc:ctr_opportunity` action for
that URL. A `set` stays pending while a Google update hold applies, and any seo_meta decision while its site is paused.
For 28 days after a write, gsc does not reopen a CTR action for that page.

## Dashboard data (`data.json`, built by `aeo/site.py`)

Adds to the existing payload: `refreshes` (all records, newest first), `decisions` (pending and the
last 50 applied), `control` (`{"paused": [...], "fixes": {"site": [...]}}`), `setup` (missing secrets
and what each unlocks, from `doctor.py`), `schedule` (the cron slots and what runs in each). Each refresh with a
copied before/after preview carries `preview_url` (`previews/<day>/<id>.html`). `content_edits`: Tier A records of
the last 60 days (newest first, at most 300) with `undo` (the `revert-content` command) while the edit stands;
`drafts_issue`: `{"issue", "date", "updated", "url", "open"}` of the newest drafts issue.
