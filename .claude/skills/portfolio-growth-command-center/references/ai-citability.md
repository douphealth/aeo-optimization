# GEO, AEO, and AI Citability Workflow

## Goal

Make a page understandable, extractable, attributable, trustworthy, and worth citing. Do not promise AI citations.

## Six citability dimensions

Evaluate:

1. **Accessibility:** crawlable, renderable, canonical, stable, and indexable where intended.
2. **Answer clarity:** direct, scoped, concise answers with explicit entities.
3. **Evidence:** sources, dates, methods, definitions, and qualification.
4. **Original value:** data, framework, comparison, calculation, example, or expert contribution.
5. **Entity trust:** author, organization, editorial standards, disclosures, and consistency.
6. **Structure:** headings, tables, lists, schema, internal relationships, and stable fragments.

## Sourceworthiness test

Before optimizing formatting, ask whether the page contains something an AI system should cite instead of merely paraphrasing common knowledge.

Strengthen sourceworthiness through:

- Original data or transparent synthesis
- Clearly attributed expertise
- Useful calculations
- Repeatable methodology
- Decision criteria
- Distinct comparison tables
- Current, accurately sourced facts
- Explicit limitations and uncertainty

## Answer block design

A strong answer block states:

- The direct answer
- The scope or conditions
- The main reason or evidence
- The important exception

Do not add a generic summary to every section.

## Fact architecture

For important claims:

- Use a precise subject and predicate.
- Keep the source near the claim.
- Include the relevant date or version for unstable facts.
- Distinguish measured data, sourced fact, expert recommendation, and interpretation.
- Avoid unsupported superlatives.

## Technical checks

Review:

- HTTP status and canonical
- Robots and bot-management behavior
- Main content in rendered HTML
- Stable heading hierarchy
- Structured data appropriate to visible content
- Author and organization markup
- Publication and update dates
- Internal hub relationships
- Intentional `robots.txt` and `llms.txt`; never blindly allow or block every crawler

## Schema rules

- Recommend schema only when it truthfully represents visible content.
- Avoid duplicate schema from multiple plugins or templates.
- Do not use FAQ schema as a substitute for useful FAQs.
- Do not fabricate ratings, authors, reviews, products, or organizations.

## Deliverable

Provide:

- Citability diagnosis by dimension
- Highest-impact missing evidence
- Exact answer blocks or structural edits
- Entity and source improvements
- Technical extraction fixes
- Schema recommendation
- Validation method
- Measurement proxies such as branded mentions, referral patterns, indexed answer pages, and search feature visibility
