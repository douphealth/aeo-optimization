# WordPress Safe Implementation Workflow

## Goal

Turn approved strategy into reversible, validated WordPress changes without breaking URLs, templates, analytics, affiliate tracking, schema, or mobile UX.

## Preflight

Record:

- Target site and environment
- Permission level
- Backup state and restore method
- Theme and child theme
- Relevant plugins
- Cache/CDN/security layers
- Current page status, canonical, schema, tracking, and screenshots
- Dependencies and stakeholders
- Acceptance criteria

Assume draft-only permission unless explicit implementation permission is granted.

## Change risk classes

### Low risk

- Text corrections
- Metadata proposals
- New draft content
- Isolated internal links
- Nonfunctional image alt text

### Medium risk

- Published content replacement
- Schema changes
- CTA and affiliate-link changes
- Navigation changes
- Cache or optimization settings
- New landing pages

### High risk

- Redirects
- Noindex/canonical changes
- Plugin installation or removal
- Theme/template changes
- Database edits
- Permalink changes
- Bulk operations
- Cloudflare or security-rule changes

Medium and high-risk changes require a defined rollback. High-risk changes require staging or explicit justification when staging is impossible.

## Implementation package

For each change provide:

- Exact target
- Current state
- Proposed state
- Reason and evidence
- Files, fields, plugin area, or editor location
- Permission required
- Backup/rollback method
- Validation steps
- Analytics impact

## Classic Editor output

When the project requires Classic Editor:

- Produce clean semantic HTML.
- Use inline CSS only when necessary and permitted.
- Avoid fixed/sticky components and fragile grid layouts.
- Keep tables horizontally safe or transform them for mobile.
- Preserve shortcodes, IDs, scripts, embeds, and tracking.
- Do not insert fake image URLs or placeholders in final output.
- Reuse verified WordPress media when available.

## Redirect and indexation safety

- Review historical value before changing status, canonical, redirect, or indexability.
- Use one-hop redirects.
- Update internal links and sitemap references.
- Do not redirect unrelated pages to the homepage or category.
- Validate headers and rendered canonicals after caches clear.

## Plugin and schema safety

- Inspect current plugin responsibilities before adding another plugin.
- Avoid duplicate title, canonical, sitemap, Open Graph, analytics, and schema output.
- Review security, maintenance, compatibility, and rollback before installation.
- Validate schema against visible content and rendered source.

## Deployment validation

Check:

- Correct page and environment
- HTTP status
- Canonical and robots
- Desktop and mobile rendering
- Navigation, forms, calculators, embeds, and copy buttons
- Internal/external links
- Affiliate tracking and disclosure
- Analytics events
- Schema
- Cache/CDN propagation
- No unintended changes to nearby templates or pages

## Rollback triggers

Roll back or pause when:

- Status, canonical, or robots differs from the approved state.
- Main content or functionality fails to render.
- Tracking stops.
- Material mobile breakage appears.
- Redirect chains or unrelated destinations are created.
- Search visibility or conversions fall beyond the predefined failure threshold without a plausible external cause.
