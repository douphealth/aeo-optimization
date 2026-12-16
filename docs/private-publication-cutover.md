# Stage a private AEO publication

The current production workflow and historical public commits are unchanged by this option. Do not remove the old tree or enable a new mode until you have a verified private state copy, tested recovery, and owner approval.

## Build a cutover package offline

1. Stop or quiesce the writer before copying its runtime. Use its explicit AEO_HOME location as the input. The staging command reads a stable copy and refuses unstable or linked files.
2. Run:

       python -m aeo.publication stage --runtime <quiesced-runtime> --destination <new-private-folder-outside-Git>
       python -m aeo.publication verify-public --bundle <new-private-folder-outside-Git>

   The destination must be new and locally access-restricted. Only the exact public/ file allowlist is deployable or safe to stage in Git. It contains the generic dashboard assets, robots/security headers, and validated dates and counts. No page URLs, owner decisions, backups, prompts, draft content or operational detail are included. Never commit or deploy the parent folder, private/, or the source runtime. A package without a matching READY marker and manifest is incomplete.
3. Keep private/runtime/ and private/manifest.json together in restricted storage. Test recovery into a *new* directory first:

       python -m aeo.publication restore --private <bundle>/private --destination <new-recovery-directory> --release <release-id>

   Restore checks the manifest, exact file set, sizes and hashes before copying. It never writes over production. The offline integration test proves an exact approved heading change, reads back the new body, moves the receipt and backup through this package, and restores the original body without replaying the approval.

## Bind the read-only dashboard in staging

Use a nonpublic Cloudflare R2 bucket with access limited to the deployment identity. Bind it to the Pages Function as AEO_PRIVATE. Do not enable the bucket public URL or a public custom domain. Upload the reviewed private manifest and dashboard JSON to this layout; set each dashboard object's R2 custom metadata sha256 to the value in the manifest, and do not reuse a release ID:

       aeo-snapshots/<release-id>/manifest.json
       aeo-snapshots/<release-id>/dashboard/data.json
       aeo-snapshots/<release-id>/dashboard/pages.json
       aeo-snapshots/<release-id>/dashboard/index.json
       aeo-snapshots/<release-id>/dashboard/more.json
       aeo-snapshots/<release-id>/dashboard/sites/<domain>.json
       aeo-snapshots/<release-id>/dashboard/growth-<domain>.json

Keep backups and runtime state separately restricted; they are not read by the dashboard Function. Supply AEO_PUBLICATION_MODE=private-bound, AEO_PRIVATE_RELEASE=<release-id>, DASHBOARD_HOST=<exact-approved-host>, the existing Cloudflare Access team/audience settings, and a nonempty ALLOWED_EMAILS owner allowlist. On an unmatched host, preview branch, missing binding, invalid release, wrong metadata or unauthorized login, detail is not served. The private-bound mode has no fallback to static private files.

This mode is deliberately read-only. It does not enqueue public GitHub decisions or start runs. Before enabling remote writes, move the operation queue and its worker to a private, approved boundary and stage one authorized decision, readback and rollback. Continue to require the incumbent shared write policy; a successful private read does not authorize WordPress writes.

## Before replacing the old publication

Verify the unsigned dashboard returns only the summary, the signed owner can load all detail, and nonowners cannot use operational endpoints. Reverify the package before every approved upload. Route scheduled operational state to the restricted runtime instead of staging backups/data/control in the public Git workflow. The legacy workflow's staging and past public history are not changed here. Retire that path only after the private runner and retention procedure have been verified and separately approved.