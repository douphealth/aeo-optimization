# Search Opportunity Workflow

## Goal

Select opportunities with demonstrated demand, realistic win probability, strategic fit, and a clear conversion or authority role.

## Opportunity sources

Prioritize:

1. Existing pages with impressions and positions 4-20.
2. High-impression pages with weak CTR after accounting for intent and SERP layout.
3. Queries mapped to the wrong URL.
4. Pages losing visibility that can be refreshed or restored.
5. Missing support content required by proven pages.
6. Commercial gaps adjacent to existing informational demand.
7. Competitor coverage only when it fills a real audience or entity gap.

## Query-page mapping

For each query cluster, assign:

- Primary intent
- Preferred primary URL
- Current ranking URLs
- Intent match score
- Cannibalization status
- Required action: retain, refresh, merge, split, create, or ignore

Never assign two primary URLs to the same intent without a clear differentiation.

## CTR diagnosis

Do not assume low CTR means a poor title. Examine:

- Average position distribution
- Branded versus non-branded queries
- SERP features and ads
- Query intent
- Title/snippet alignment
- Publication freshness
- Rich result eligibility
- Whether the current page actually deserves the click

## Content gap standard

A gap is valid only when at least one is true:

- Existing users need the topic to complete a decision.
- Current high-potential pages require it for topical support.
- GSC already shows relevant unmatched demand.
- It creates a necessary hub, comparison, alternative, tool, or commercial bridge.
- It uniquely improves the site’s entity coverage.

Competitor presence alone is insufficient.

## Opportunity scoring

Score:

- Demonstrated demand
- Current proximity to winning
- Intent and topical fit
- Business value
- Differentiation potential
- Evidence confidence
- Effort
- risk of cannibalization

Use `scripts/rank_actions.py` for transparent ranking.

## Required deliverable

Create a table containing:

- Query or topic cluster
- Evidence
- Existing target URL
- Recommended action
- Search intent
- Current problem
- Proposed angle
- Supporting pages needed
- Commercial or product role
- Confidence
- Priority
- Success metric

## Rejection rules

Reject or defer topics that are:

- Outside the site’s credible topical scope
- YMYL without adequate expertise and sourcing
- Indistinguishable from existing pages
- Dependent on fabricated firsthand experience
- Too volatile to maintain
- Valuable only by unsupported keyword-volume claims
- Unlikely to produce traffic, authority, retention, or revenue commensurate with effort
