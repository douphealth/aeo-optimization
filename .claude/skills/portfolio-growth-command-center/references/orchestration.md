# Orchestration and Evidence Control

## Constraint-first decision model

Determine which constraint currently dominates:

1. **Access:** search engines or users cannot reliably access, render, or navigate the content.
2. **Indexation:** eligible pages are absent from the index or historical URLs are broken.
3. **Relevance:** pages do not satisfy target intent or entities.
4. **Authority:** the site lacks topical depth, trust, internal support, or external proof.
5. **Presentation:** titles, snippets, page structure, UX, or answer extraction suppress performance.
6. **Conversion:** qualified visitors do not reach or act on relevant offers.
7. **Retention:** the site lacks owned audience, repeat use, tools, or products.

Work on the earliest material constraint in this chain. Do not optimize a downstream metric while an upstream blocker dominates.

## Evidence hierarchy

Prefer evidence in this order:

1. Current first-party data: GSC, GA4, WordPress, server logs, affiliate dashboards, product sales.
2. Current direct observation: rendered HTML, status codes, sitemaps, robots, schema, live page behavior.
3. Current official external sources: product documentation, scientific bodies, repositories, platform policies.
4. Reputable independent evidence: research, recognized publications, industry datasets.
5. Historical first-party snapshots and project notes.
6. Inference based on patterns.

Never upgrade an inference to a fact merely because it is plausible.

## Evidence ledger schema

For every material claim, record:

- Claim
- Status: Confirmed, Likely, Hypothesis, Unknown
- Source
- Source date or collection date
- Scope: URL, cluster, site, portfolio
- Confidence reason
- Decision affected
- Refresh requirement

## Opportunity portfolio

Maintain three queues:

- **Now:** maximum three active initiatives; blockers and high-confidence near wins.
- **Next:** validated opportunities waiting on capacity or dependencies.
- **Later:** hypotheses and low-confidence experiments.

Stop starting work when three initiatives are active. Finish, validate, or explicitly stop one first.

## Prioritization inputs

Score each candidate from 1 to 5:

- Impact
- Confidence
- Urgency
- Revenue or strategic value
- Reversibility
- Effort
- Risk

Add `blocker: true` only when the action enables multiple downstream actions or prevents material loss.

## Planning horizons

### Seven-day plan

Include only tasks that can be implemented and validated quickly. Favor diagnostics, restores, near-win refreshes, broken monetization fixes, and measurement setup.

### Thirty-day plan

Include one strategic workstream plus supporting execution. Avoid a list of unrelated articles.

### Ninety-day plan

Define outcome targets, not an inflexible content calendar. Use monthly review gates to revise priorities from evidence.

## Stop rules

Stop or pause when:

- The evidence contradicts the original hypothesis.
- A safety or permission requirement is unresolved.
- The target URL has stronger historical value than expected and the proposed action risks it.
- A task depends on missing tracking, access, or data.
- The expected value falls below a better queued action.
- The work cannot be measured meaningfully.

## Learning record

For every completed initiative, store:

- Site and URLs
- Problem and hypothesis
- Evidence used
- Change made
- Date implemented
- Expected leading indicator
- Expected lagging indicator
- Observation window
- Actual result
- Confounders
- Keep, revise, roll back, or expand decision
- Reusable lesson
