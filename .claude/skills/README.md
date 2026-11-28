# Answer Engine Optimization (AEO)

This download contains ordinary Agent Skills folders. Installing them does not run them.

[Collection guide](_collection-guide/GUIDE.md)

## Install

For Claude Code, place the skill folders together in your project's .claude/skills/ directory.
For Codex, place them together in your project's .agents/skills/ directory.
For another skill-capable agent, follow its documented installation process or ask it to read the chosen SKILL.md.
Keep the folders as siblings so relative requirement links resolve. No Type.com account or runtime is required.

## Included skills (requirements first)

- [aeo-crawler-visibility-monitor](aeo-crawler-visibility-monitor/SKILL.md) — published snapshot 2026-10-22T20:32:33.231Z
- [aeo-lost-citation-alert](aeo-lost-citation-alert/SKILL.md) — published snapshot 2026-10-22T20:32:44.402Z
- [aeo-daily-standup](aeo-daily-standup/SKILL.md) — published snapshot 2026-10-22T20:32:55.777Z
- [aeo-publish-to-index-pipeline](aeo-publish-to-index-pipeline/SKILL.md) — published snapshot 2026-10-22T20:33:08.346Z
- [reddit-aeo-engagement-tracker](reddit-aeo-engagement-tracker/SKILL.md) — published snapshot 2026-10-22T20:33:19.794Z
- [weekly-aeo-seo-report](weekly-aeo-seo-report/SKILL.md) — published snapshot 2026-10-22T20:33:32.825Z
- [ai-citation-target-hunt](ai-citation-target-hunt/SKILL.md) — published snapshot 2026-10-22T20:33:43.841Z
- [aeo-question-panel-refresh](aeo-question-panel-refresh/SKILL.md) — published snapshot 2026-10-22T20:33:56.277Z
- [aeo-comparison-page-monitor](aeo-comparison-page-monitor/SKILL.md) — published snapshot 2026-10-22T20:34:09.394Z
- [aeo-entity-consistency-audit](aeo-entity-consistency-audit/SKILL.md) — published snapshot 2026-10-22T20:34:21.567Z
- [docs-answerability-pass](docs-answerability-pass/SKILL.md) — published snapshot 2026-10-22T20:34:33.190Z

## Configure once

Read the required skills before running a workflow. Establish the business's definitions using their setup instructions, then reuse those same business files across reports.
Choose an explicit location per business/client; do not overwrite existing definitions when installing another skill.
Connect data sources through your agent or use supported exports. A downloaded skill does not grant access to any account.

## Snapshot

SOURCE-MANIFEST.json records source package hashes and publication timestamps for reference. Exported SKILL.md files with requirements have an added instruction section, so their exported hashes differ.
These are downloaded copies and do not update automatically.
