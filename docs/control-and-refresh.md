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
  "approved": {"by": "owner", "on": "2026-11-30", "via": "chat | dashboard | cli", "note": "..."},
  "preview": {"date": "...", "ok": true, "applied": 7, "skipped": [{"op": 3, "reason": "..."}],
              "words_before": 2557, "words_after": 2900, "added_headings": ["..."], "removed_headings": ["..."]},
  "result": {"date": "...", "status": "live | saved | failed | stale", "detail": "...", "backup": "backups/..."},
  "manual": ["Yoast SEO title → ...", "Yoast meta description → ..."],
  "history": [{"date": "...", "event": "drafted | approved | previewed | published | failed", "detail": "..."}]
}]}
```

Lifecycle: `drafted` (engine or Claude wrote it) → `approved` (owner: chat, dashboard or CLI) →
`published` (saved with a backup and confirmed on the live page) → measured by `impact.py`. A refresh
whose anchors no longer match the live post becomes `stale` and is redrafted, never forced.
With `refresh` in a site's `auto_fix`, engine drafts publish without approval; the default is approval.

## Remote control (Cloudflare Pages Functions, `functions/api/`)

The dashboard is static. Its buttons call same-origin endpoints that commit a decision file to the
repository and start a GitHub Actions run. They write nothing unless the request came through
Cloudflare Access (verified JWT) and the Pages project has its secrets; otherwise the dashboard shows
the equivalent command and a link to the Actions page.

| Endpoint | Body | Effect |
|---|---|---|
| `GET /api/session` | | `{"write": bool, "user": "email or null", "reason": "why read-only"}` |
| `POST /api/decide` | `{"kind", "target", "decision", "note"}` | writes `control/decisions/<id>.json`, then starts the `control` run |
| `POST /api/run` | `{"command", "site"}` | starts a workflow run (allow-listed commands) |
| `GET /api/runs` | | the last 10 workflow runs: status, conclusion, started, url (signed-in users only) |

`kind` / `decision` pairs and targets: `refresh` approve|reject (target: the refresh id), `action`
done|dismiss (the action id), `panel` approve (`<domain>:1,3` or `<domain>:all`), `weekly` approve
(`<domain>`), `site` pause|resume (`<domain>`), `fix` enable|disable (`<domain>:<fix>`, fix one of
faq_schema, answer_box, internal_links, refresh).

Without the API, the same decision works from anywhere GitHub does (the mobile app included):
Actions → AEO autopilot → Run workflow, command `decide`, args `refresh r-3426-20261130 approve`.
Locally: `python -m aeo decide refresh r-3426-20261130 approve`.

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
 "kind": "refresh", "target": "r-3426-20261130", "decision": "approve", "note": ""}
```

One file per decision, so the dashboard and the autopilot never edit the same file. `by` is "owner", never a
login email, and notes are public: the repository is public. `control/decisions.json` (a list under
"decisions") is still read for older decisions. Written by the control API, `aeo decide`, or by hand. The engine applies new decisions at the start of
every run (and in the `control` run the API starts), records each one, with the outcome, in
`data/control/applied.json` as soon as it is applied, and honours new pauses and fix switches in that same run.
A weekly-report approval waits for a run that delivers posts. Applying a `site` or `fix` decision updates `control/settings.json`
(`{"paused": [...], "fixes": {"<domain>": [...]}}`), which overrides `sites.yaml` on every run.

## Dashboard data (`data.json`, built by `aeo/site.py`)

Adds to the existing payload: `refreshes` (all records, newest first), `decisions` (pending and the
last 50 applied), `control` (`{"paused": [...], "fixes": {"site": [...]}}`), `setup` (missing secrets
and what each unlocks, from `doctor.py`), `schedule` (the cron slots and what runs in each).
