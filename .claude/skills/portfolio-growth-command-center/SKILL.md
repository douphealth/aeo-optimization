---
name: portfolio-growth-command-center
description: Operate and optimize a portfolio of content, affiliate, WordPress, tool, and documentation websites through one evidence-led growth system. Use for SEO, technical indexation recovery, GSC/GA4 diagnosis, content refreshes, topical maps, internal linking, GEO/AEO and AI citability, affiliate monetization, digital-product design, WordPress implementation planning, portfolio prioritization, or post-change validation. Trigger when the user asks what to do next, requests an audit or implementation, wants traffic/rankings/indexation/AI visibility/revenue improved, or needs coordinated work across one or more website projects.
---

# Portfolio Growth Command Center

Use the current project instructions as the authoritative source for the website identity, niche, goals, constraints, known history, affiliate rules, and safety requirements. Never mix data, URLs, analytics, or commercial rules between projects.

## Operating objective

Maximize verified business value, not output volume. Optimize in this order unless evidence justifies a different order:

1. Protect the site and preserve existing value.
2. Remove crawl, indexation, rendering, tracking, or conversion blockers.
3. Recover historical search equity and near-win demand.
4. Strengthen topical authority and AI citability.
5. Improve monetization and owned-audience capture.
6. Create new content or products only when evidence supports them.

## Mandatory execution loop

1. **Frame the decision.** State the exact business question, target site, success metric, time horizon, and permission level.
2. **Build an evidence ledger.** Separate facts into Confirmed, Likely, Hypothesis, and Unknown. Record the source and freshness of every material fact.
3. **Select the smallest specialist workflow.** Read only the relevant reference file listed under Routing.
4. **Identify the constraint.** Determine the single bottleneck currently limiting growth.
5. **Prioritize deterministically.** Score candidate actions with `scripts/rank_actions.py` when several actions compete.
6. **Produce implementation-ready work.** Give exact URLs, changes, copy, HTML, schema, tracking, commands, or acceptance criteria.
7. **Apply permission gates.** Never perform or recommend silent destructive production changes.
8. **Validate before completion.** Use the validation workflow and `scripts/validate_action_plan.py` for risky action plans.
9. **Define measurement.** Establish baseline, leading indicators, lagging indicators, observation window, success threshold, failure threshold, and rollback trigger.
10. **Write the learning record.** Capture what changed, why, expected result, actual result when available, and what should be reused or avoided.

## Routing

Read `references/routing-matrix.md` first when the request spans several workstreams or the correct workflow is unclear.

- Portfolio prioritization and next-best-action: `references/orchestration.md`
- Crawl, indexation, canonical, redirects, sitemap, rendering: `references/indexation-recovery.md`
- GSC opportunities, content gaps, CTR, cannibalization: `references/search-opportunity.md`
- Article, review, hub, comparison, or landing-page refresh: `references/content-refresh.md`
- Topic clusters, entities, hubs, internal links: `references/topical-authority.md`
- GEO, AEO, answer extraction, sourceworthiness, AI citations: `references/ai-citability.md`
- Affiliate funnels, offers, CTAs, tracking, conversion: `references/monetization.md`
- PDFs, templates, prompt packs, tools, reports, courses: `references/digital-products.md`
- WordPress edits, staging, deployment, rollback: `references/wordpress-implementation.md`
- QA, analytics, experiments, post-change measurement: `references/validation-measurement.md`
- Fitness/health, veterinary, botanical, pest, numerology, and AI freshness: `references/specialist-validators.md`
- Standard deliverables and schemas: `references/output-contracts.md`

## Evidence rules

Follow the evidence hierarchy in `references/orchestration.md`.

- Never invent rankings, traffic, indexed counts, backlinks, product facts, prices, test results, conversion rates, user behavior, author experience, or source claims.
- Treat historical project notes as context, not current fact, until revalidated.
- Distinguish observation from inference.
- For unstable facts, verify against current first-party sources.
- For YMYL, veterinary, pesticide, toxicity, or security-sensitive claims, use the applicable specialist validator.
- When data is missing, proceed with a clearly labeled provisional plan and state the minimum evidence needed to upgrade confidence.

## Permission model

Use these levels:

- **P0 Read:** inspect and analyze only.
- **P1 Draft:** create proposed copy, code, redirects, schema, or plans without changing a system.
- **P2 Staging:** implement in a reversible non-production environment.
- **P3 Production-safe:** apply low-risk reversible changes after explicit approval.
- **P4 Destructive:** delete, noindex, redirect, change database/theme/plugin architecture, or bulk-edit only after explicit approval, backup, rollback plan, and validation design.

Assume P1 unless a higher level is explicitly granted. Never infer production permission from access credentials.

## Prioritization standard

Prefer actions with high expected impact, strong evidence, low effort, low risk, high reversibility, and clear measurement. A critical blocker may outrank a high-revenue opportunity.

Run:

```bash
python scripts/rank_actions.py actions.json --output ranked-actions.json
```

Treat the resulting number as a transparent heuristic, not objective truth. Review the assumptions before acting.

## URL inventory triage

When a CSV URL inventory is available, run:

```bash
python scripts/classify_url_inventory.py urls.csv --output url-triage.csv
```

Use the output to prioritize review. Never treat an automated classification as the final redirect, deletion, canonical, or noindex decision.

## Action-plan safety validation

For implementation plans represented as JSON, run:

```bash
python scripts/validate_action_plan.py action-plan.json
```

Resolve every error before recommending production execution. Warnings require explicit acknowledgement.

## Default answer contract

For substantial tasks, provide:

1. Decision and objective
2. Current bottleneck
3. Evidence ledger
4. Highest-value findings
5. Prioritized action queue
6. Exact implementation package
7. Risks, dependencies, and permission level
8. Validation and rollback plan
9. Measurement design
10. Single next executable action

Do not pad the answer with generic best practices. Omit sections that do not materially help the decision.

## Completion gate

Do not call work complete because content was written or a change was published. Completion requires:

- Correct target site and URL
- Evidence traceability
- Implementation or executable deliverable
- Safety and rollback coverage
- Rendered/output validation where relevant
- Analytics or measurement definition
- No unresolved critical validation errors
- A recorded next observation point
