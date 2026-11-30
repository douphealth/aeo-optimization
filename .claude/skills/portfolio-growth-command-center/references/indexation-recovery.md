# Indexation Recovery Workflow

## Goal

Recover legitimate search equity and make every indexation decision intentional. Do not maximize raw indexed-page count.

## Required evidence

Collect as available:

- XML sitemap URLs and last-modified values
- GSC Page indexing exports and URL Inspection samples
- GSC page/query performance for at least 16 months when available
- Crawl export with status, canonical, robots, headings, word count, inlinks, outlinks, renderability
- Server logs or crawl statistics
- Redirect rules
- Backlink or referring-domain evidence
- WordPress post status, taxonomy, author, and template data

## URL classification

Classify every URL into one primary state:

- Healthy 200 indexable
- 200 indexable but not indexed
- Crawled currently not indexed
- Discovered currently not indexed
- Duplicate/canonicalized
- Noindex
- Robots blocked
- Redirect
- Redirect chain or loop
- 404
- Soft 404
- 410
- Server error
- Render or content extraction failure
- Parameter, feed, archive, search, attachment, or other low-value variant

Add historical value labels:

- Active value
- Historical value
- Link equity only
- No known value
- Unknown, requires review

## Decision tree

### 200 but not indexed

1. Confirm canonical, robots, status, renderability, and sitemap presence.
2. Check internal links and orphan status.
3. Evaluate intent uniqueness, content quality, duplication, and site-level quality patterns.
4. Check whether the URL belongs in the index.
5. Improve or consolidate only after identifying the cause; do not request indexing repeatedly as the main fix.

### Historical 404 or soft 404

1. Check historical impressions, clicks, queries, backlinks, and topical fit.
2. Restore at the original URL when the topic remains valid and unique.
3. Redirect only to a genuinely equivalent destination satisfying the same intent.
4. Use 410 only when intentionally removed with no equivalent and no strategic reason to restore.
5. Never redirect unrelated URLs to the homepage or a broad category.

### Canonical or noindex conflict

1. Determine whether the directive is intentional.
2. Compare declared canonical with rendered canonical and sitemap membership.
3. Check internal links pointing to noncanonical or noindex URLs.
4. Protect historical high-value pages from accidental suppression.
5. Remove conflicting signals as one controlled change.

### Duplicate or overlapping content

1. Map query intent and historical visibility for every candidate.
2. Select the strongest destination based on relevance, signals, content, links, and maintainability.
3. Merge unique value before redirecting.
4. Update internal links, sitemap, canonical, and navigation.
5. Validate the redirect and monitor query transfer.

## Site-level diagnosis

Look for systemic causes:

- Template-level noindex or canonical bugs
- Sitemap inclusion of nonindexable URLs
- Thin tag, date, author, media, feed, and search archives
- Cloudflare, cache, security, or bot-management interference
- JavaScript-only main content
- Plugin conflicts
- Changed permalink structure
- Mass content quality problems
- Internal-link collapse
- Server instability or crawl-budget waste

## Deliverable

Produce a URL decision table with:

- URL
- Current state
- Historical evidence
- Intended state
- Exact action
- Destination if applicable
- Risk
- Approval level
- Rollback
- Validation
- Priority

Use `scripts/classify_url_inventory.py` for initial triage, then review decisions manually.

## Success metrics

Use a balanced set:

- Reduction in unintended nonindexable and error URLs
- Growth in indexed high-value URLs
- Recovery of impressions and queries on restored URLs
- Improved crawl allocation
- Reduced orphan and broken-link count
- No loss of valuable indexed URLs caused by the intervention
