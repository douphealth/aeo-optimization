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
  "source": "owner request | engine draft",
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
               "fact_checked": true, "evidence": {"e1": "owner's own words"}, "waived": ""},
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
There is no auto-publish: `refresh` in `auto_fix` no longer publishes engine drafts.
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
approved with `paced`. At most 2 engine drafts per site per 7 days, and none while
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
(`{"paused": [...], "fixes": {"<domain>": [...]}}`), which overrides `sites.yaml` on every run.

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
and what each unlocks, from `doctor.py`), `schedule` (the cron slots and what runs in each).
