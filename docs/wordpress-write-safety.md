# AEO WordPress write safety

Scheduled and manually dispatched autopilot runs use the same engine and existing GitHub concurrency queue. Analysis, recommendations and measurement can continue with no write access. Every public WordPress mutation must prove its target. Under `AEO_SHARED_LOCKS=enforce` it is not dispatched unless AEO holds a valid fence on the established ACE lock and has reserved the shared site quota. Under `observe` (the default), a new change is never blocked by another engine's page lock: with a store configured the lock is taken and what enforce would refuse is logged. With a store configured and answering, observe also reserves the shared site quota below, and a missing, malformed or exhausted quota record holds the write as under enforce; with no store (the production default today) or one that cannot be reached, only the journal's ceilings count. Under `off` no lock or shared quota takes part. In every mode the journal's ceilings and the evidence holds below apply, and a rollback is refused (restore_blocked) when another engine holds the page; only a store that is unset or cannot be reached lets a rollback go ahead without the lock. (v24: observe briefly refused every write, including rollbacks.) For a content change it must have an authenticated before-copy and recheck the revision under the fence. A missing copy, an unreadable recheck, or a revision change is a hold, not permission to act. Known approved repairs still require their own dated approval and exact live evidence.

## Operating limits

- No more than 3 new requests per site per rolling 24 hours or 8 per rolling seven days. A planned batch of more than 2 requests does not start. Existing owner limits and exclusions can tighten this. An AEO content save cannot be repeated on the same post within 24 hours; an exact operation already attempted within seven days waits for review. These latter checks use the AEO journal.
- The AEO quota is shared across separate AEO workers using the same ACE store, including different posts on one site (under enforce, and under observe whenever that store is configured and answers). Every reservation uses compare-and-swap before a request can be sent. A preflight refusal does not consume quota; once a reservation is made the slot is retained even if the request later fails, has an uncertain outcome, or loses its fence before send. The ledger contains only UTC timestamps and random reservation IDs. ACE and Index Engine volume policies are not changed.
- A rollback does not use a new-change budget slot. Under enforce it needs a current fence: if the lock service cannot confirm one, AEO reports the unresolved rollback instead of overwriting another engine's work. Under observe a rollback goes ahead without the lock only when the store is unset or cannot be reached; a page another engine holds is refused in every mode.

## Enabling live changes

Enforced writes require AEO_SHARED_LOCKS=enforce and the established github://douphealth/amazon-optimization@ace-locks authority with its existing write-scoped token. The owner must confirm that ACE and Index Engine use the same authority and are enforcing their shared scopes; AEO cannot prove an outside writer participates merely by taking a fence. Do not copy tokens into Git.

The namespace aeo-write-quota/<site-domain>.json is separate from the ACE and Index Engine per-URL lease keys, which are <host>/<hash>.json. A missing, malformed, inaccessible or conflicting quota record holds writes. It is not automatically recreated or cleared. Before a first activation, the owner verifies no prior AEO activity falls inside the rolling seven-day window (or carries the reservations forward) and initializes the reviewed site's record once with the following content:

    {"schema":"aeo-write-quota/1","reservations":[]}

It must not be reset to recover capacity or reinitialized after a cleanup. If another tool manages the locks branch, exclude this namespace from deletion. No activation or branch cleanup is part of the safety change.

## Interpreting results

The Outcomes view separates sent requests from reasons held and shows a missing/unreadable journal as unmeasured or unavailable, not zero. A sent request is not a verified save. Search Console clicks and inspected indexation, AI referrals, and measured citations are different metrics; a hold, save or before/after comparison does not prove a ranking effect. No part of this policy promises a Google penalty cannot occur.

The added before-copy check is in memory; the write journal records revision hashes rather than post bodies. This does not migrate or make private the older backup/data paths already used by the autopilot workflow.
