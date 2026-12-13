# AEO Growth OS • release and verification

This upgrade includes the v21 branch at 8e0a655 and main at 2db1d8e. Use one integration PR. Do not apply the v21 changes a second time. No production settings, provider subscriptions, redirects or WordPress content were changed during validation.

## Daily workflow

1. Open Command Center. Read the source dates before comparing traffic. Select either priority recovery link to see the inspection date, hypothesis, recorded value, proposed action, ownership, previous HTTP result and next check. A successful HTTP fetch only checks availability. A redirect proposal never authorizes a redirect.
2. Open a mission with Enter and select Inspect mission for its evidence. One mission key describes a proposal. A separate operation id identifies each request (docs/engine-contracts.md C31.B). The site selector persists across workspaces. All websites clears it.
3. Review owner decisions. In Autopilot & Results, inspect the candidate list and request limits before running a safe batch. The live handler revalidates the content and ownership. Only already enabled internal links and description trims are eligible. Anchor matches can come from other eligible published paragraphs. Housekeeping and HTTP checks do not count as executed growth fixes.
4. Check operation history, then site Results after fresh data arrives. A workflow marked finished confirms only that GitHub completed it. Check the linked run and explicit fixer receipts for saved, verified, measured, failed or reversed items. A partially successful batch can have several counts. An operation whose GitHub answer was lost reads `unknown` until the workflow run it started is found, or `outcome unknown` after 30 minutes without one; it is never sent again by itself. Check the run list before asking again.
5. Pause works at all times: on an old page, after main moved, with an operation still open, and without the build manifest. Other decisions work as long as the page is from a main build of the last 48 hours; a draft or proposal list that changed since is refused when the engine applies the decision.

## Read-only validation on 12 December 2026

Compared builds from the same nine-site repository snapshot. Gzip sizes sum independently compressed files with Python gzip at level 9, excluding headers, API responses and browser caching. Hashes and timestamps can move counts slightly.

| Measure | Merged v21 baseline | Growth OS staging |
| --- | ---: | ---: |
| Primary destinations | 23 configured | 5 |
| Initial data.json | 320,735 B | 289,859 B |
| Initial data.json gzip | 47,178 B | 41,867 B |
| HTML, JS, CSS and initial JSON | 690,419 B | 671,952 B |
| Same files gzip | 149,720 B | 149,050 B |
| Deferred more.json | 1,515,222 B | 1,728,631 B |
| Concurrent identical requests | No D1 baseline | 20 requests, one dispatch in the API test |
| Daily review / common task | No operator timing | Recovery in one selection, mission evidence in two. Allow three for Results → safe batch → confirm. Authenticated path needs staging verification. |
| Manual work | No comparable task log | 80% reduction unproven |
| Attribution | 5/122 attributable non-housekeeping closes in the 28-day snapshot | No new production outcomes. Measure new closures separately from old ones. |
| Morning runtime | 1,146 seconds on Dec 12 | Seven-minute target untested on a comparable production run |
| All controls, security and accessibility | Production used GitHub fallback | Partial browser coverage and isolated API tests. Full live acceptance pending. |

The initial data reduction against the historical 1,543,167-byte pre-v21 reference is 81.2% on this snapshot. Only the two builds in the table are matched. The secondary document grows because it carries the mission contract. Cold rendering of Command Center, Websites, Decisions, Results and GearUpToFit Overview was checked with the secondary file absent. It is fetched right after the first paint; a button that needs it waits for it.

After the review fixes (C31), on the same data snapshot: HTML, JS, CSS and initial JSON 652,553 B (gzip 147,640 B), data.json 289,843 B, more.json 1,728,615 B.

### Chrome observations

- The production app exposed the historical menu and GitHub fallback. The isolated local app served production-derived data, refused mutations and denied protected details without Access.
- Desktop at 1440 × 940 and 1366 × 840 and mobile at 390 × 844. Checked light and dark themes, menu navigation, portfolio sorting, GearUpToFit Overview, Recovery, Opportunities, Changes and Results, and the Access refusal. Mobile Results document width was 375 CSS pixels within the 390-pixel viewport.
- Checked grouped Decisions, Growth Engine and Autopilot & Results. After the payload optimization, Enter expanded the first mission and Inspect mission opened its individual evidence, validation and rollback. All websites reset scope from GearUpToFit to nine sites.
- In one warm automated run, the headings rendered after 171 ms for Websites, 449 ms cumulative for Decisions, 770 ms for Autopilot & Results, and 2,033 ms for the return to Command Center. This is navigation time only. It excludes human review.
- The Chrome log included an asynchronous listener/channel warning on the Websites route. No failed navigation was observed. No full accessibility certification, approved mutation, authenticated production session or timed human review was performed.

### Measurement rules

The snapshot showed 105 Google clicks through Dec 9, 852 Bing clicks through Dec 10, 74 AI sessions across eight sites through Dec 11, and 434/2,114 indexed URLs in the index summary. Different source windows cannot be summed. Zero of nine sites supplied measured organic revenue. The protected build included 671 GearUpToFit and 157 Affiliate Marketing for Success candidate URLs. Candidate inventories include historical URLs outside the current sitemap. The safe planner identified nine candidates before live gates.

For index movement compare recorded URL observations in adjacent 28-day windows. For intervention effects inspect matched comparisons after the full windows and source lag. The existing impact engine requires at least 20 pages and three change weeks for its grouped verdicts. Treat sibling conflicts, inadequate samples and unavailable sources as unjudged. Report confidence intervals as observational evidence. Never scale from raw traffic deltas alone. The handler cost is elapsed seconds divided by returned rows in a complete batch. It is not a financial cost or time saved. The original snapshot had no measured per-mission costs.

For launch acceptance, compare the same nine sites, same enabled steps and similar URL volume. Record elapsed time, operator interactions and interventions per eligible job for at least one full pre/post weekly cycle. Divide linked new non-housekeeping closures by all new non-housekeeping closures, counting unknowns in the denominator. Require over 95% coverage before interpreting the autonomous rate. Verify the morning slot wall clock independently of site build time.

## Installation gates

1. Deploy only to an authorized isolated environment for the first authenticated rehearsal. Use a separate test repository with its own main branch, no production WordPress credentials or paid providers, a separate Access application and D1. Never attach write credentials to arbitrary PR previews. A preview build whose commit is not in main's history is refused for everything but a pause; since v22 (C32.A) only GitHub's answer "identical" or "ahead" lets a decision through, and a build that cannot be compared is refused. Writes need DASHBOARD_HOST equal to the request host, ALLOWED_EMAILS set and a same-origin Origin header.
2. Apply [the additive schema](../infra/growth-operations.sql) to the selected D1 database and bind it as `AEO_OPS`. For example, with Wrangler configured and the database name in the environment, run `npx wrangler d1 execute "$AEO_DB" --remote --file=infra/growth-operations.sql`. Verify the operations table and both indexes. Keep the Pages ASSETS binding.
3. Configure the Pages Functions environment with `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD`, `ALLOWED_EMAILS`, `DASHBOARD_HOST`, `GITHUB_REPO` and the secret `GITHUB_TOKEN` scoped to repository Contents and Actions write. Use the production repository only after acceptance. Verify authorized identity, Access audience and hostname. Confirm anonymous /api/detail and /api/operations denial, direct /private/* denial and private no-store headers. Never serve dist as an unrestricted static directory.
4. Keep No-AI policy, existing WordPress gates, update holds and sibling ownership. Confirm shared lock service connectivity and sibling publication before relying on cross-engine exclusion. Set `AEO_GROWTHPILOT_COORD=1` only after GrowthPilot publishes portfolio-coord/1 edit claims at data/coord/{domain}.json. The ACE cross-lock test uses the real ACE locks and config modules against a temporary shared store.
5. The existing dashboard and repository visibility are unchanged. Existing public records and decisions remain public. Never enter confidential content in notes, paths or issue fallbacks. A separately approved migration must secure both repository history and hosted assets. Setting dashboard.public to summary alone cannot hide Git history.
6. Rehearse a duplicate request, a decision from a build older than 48 hours, a pause from such a build, two decisions in a row, a paused site, a zero budget, an excluded path, a failed dispatch, recovery inspection and an eligible backup restore on isolated content. Verify receipt IDs against the workflow and resulting page. D1 records requests, not provider spend. Verify revenue and citation feeds before interpreting missing values.

## Reproduce

Run from the repository root with Python requirements installed, Git Bash ahead of WSL on Windows, and Node with node:sqlite. Set ACE_REPO to the sibling checkout for the optional cross-engine test.

```sh
python -m pytest -q -rs
node --test tests/*.test.mjs
python -m aeo secret-scan
python -m aeo site --site-out dist
python -m aeo recovery --help
```

The API replay test uses signed test JWTs, the production SQL in SQLite and an isolated dispatch adapter. It verifies a single dispatch under contention, lost responses (reconciled or expired), old builds, the pause guarantee, back-to-back decisions and replay. It cannot certify network-level exactly-once delivery or every WordPress mutation.

## Rollback

Before merge, close the integration PR to abandon it. After merge, pause writes and let active work settle. Reconcile unresolved IDs against workflow logs, repository decisions, WordPress revisions and the write journal. Preserve the ledger and backups. Use GitHub Revert on the integration merge and review the resulting PR, or restore the previously verified Pages build with writes disabled. Verify the earlier control API before re-enabling it. Code rollback does not undo content. For an eligible Tier A edit, use Website → Changes → Restore backup, check the exact URL and backup, then verify the restored live page. For other fixes use that intervention's recorded rollback and stop on revision drift. Do not delete the D1 table or replay an ambiguous operation.
