# Validation, Measurement, and Learning Gate

## Goal

Prove that the intended change exists, works, is safe, and can be evaluated. Publication is not completion.

## Four validation layers

### 1. Implementation validation

Verify the exact approved change was applied to the correct target with no unintended scope expansion.

### 2. Technical validation

Check status, canonical, robots, sitemap, rendering, schema, links, tracking, performance-sensitive elements, and device behavior.

### 3. Content and trust validation

Check intent, factual accuracy, sources, dates, disclosures, author claims, specialist safety, and absence of fabricated evidence.

### 4. Outcome validation

Compare measured leading and lagging indicators with the baseline and decision thresholds.

## Measurement design

For each initiative define:

- Primary outcome metric
- Guardrail metrics
- Baseline period
- Implementation date
- Leading indicators
- Lagging indicators
- Expected observation window
- Success threshold
- Failure threshold
- Rollback or revision trigger
- Confounders

## Metric examples

### Indexation

- Eligible URLs indexed
- Exclusion reasons
- Crawl requests and response health
- Impressions on restored URLs
- Broken links and orphan counts

### Content refresh

- Query coverage
- Impressions and clicks
- Position distribution
- CTR by query group
- Engagement or task completion
- Assisted commercial actions

### Monetization

- Qualified affiliate clicks
- Click-through by CTA placement
- Earnings per qualified visit when available
- Conversion by page role
- Refund or complaint rate for owned products

### AI citability

Use proxies carefully:

- Branded/entity mentions
- Referral traffic from AI products when identifiable
- Search feature visibility
- Indexation and extractability of answer pages
- Growth in cited or linked original assets found through monitored checks

Do not claim causal impact from noisy AI visibility signals without evidence.

## Change isolation

- Prefer one material hypothesis per URL at a time.
- Batch only highly similar changes with common measurement.
- Record external events, algorithm updates, seasonality, tracking changes, and sitewide releases.
- Avoid judging SEO changes prematurely.

## Decision outcomes

At the observation point choose:

- Keep
- Expand
- Iterate
- Roll back
- Inconclusive; extend measurement

Document the reason.

## QA deliverable

Return:

- Passed checks
- Failed checks
- Warnings
- Evidence or screenshots/data references
- Required corrections
- Measurement state
- Next observation date
- Final status: blocked, draft-ready, staging-ready, production-ready, measuring, or complete
