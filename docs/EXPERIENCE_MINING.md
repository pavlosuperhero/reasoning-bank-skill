# Git experience mining

This is an authoring and research protocol, not a runtime change or permission to import a historical archive. GRACE consumes memory after source, applicability, and compatibility checks; mining evidence is upstream of that decision.

1. Freeze the question, source repositories, available refs, base SHAs and evidence cutoff. Inventory reachable commits, PRs, issues and reviews that are in scope. Record missing or inaccessible sources and separate inventory, automated screening and semantic review counts. Screen broadly; keywords are leads, not findings.
2. Work from an immutable intake queue. Deduplicate Git objects across forks, then link cherry-picks, equivalent patches, reverts and follow-up fixes by ancestry and evidence. Separate a duplicate from a new consumer of the same mechanism. Keep one anchor for each duplicate.
3. Trace **why**, not only what changed. Compare the parent and introducing feature, its working condition, later reuse through actual callers, altered input or assumptions, observed symptom, fix and its tests. Inspect both producer and consumer. Do not conflate time from introduction to fix with when the defect was observed or how often it occurred.
4. Try to disprove the chain with a nearby negative case and alternative explanation. Identify the exact behavior the test can distinguish, whether a patch restores or hides the lost contract, and any residual or new regression. Separate historical source support, runtime reproduction, observed recurrence and present-day applicability.
5. Keep a raw evidence journal separate from interpreted records. Each receipt records queue item, source pins and locations, lineage, finding, evidence level, limits, next action and disposition: cause supported, no distinct case, unresolved, or duplicate with anchor. Stage a scoped atomic Fact and a linked Episode only when supported. The Episode records trigger, mechanism, action, validation and exclusions.
6. Every 100–200 newly dispositioned leads, reconcile denominators, lineages, source/record joins and unresolved cases. Independently reread sampled negatives and positives, check scope drift, and record next queue slice. Report coverage and unresolved work separately; never call incomplete semantic review exhaustive.
7. Maintain a navigable index from issue → evidence → Fact/Episode, and from records back to the tracker. For a DAEDAL issue, independently inspect current DAEDAL, search for duplicates, state the broken contract, and require an acceptance test at the consumer boundary. Do not write to upstream source repos unless authorized.
8. Keep the research archive separate from GRACE canonical memory. During admission, verify current source bindings and digest where relevant, explicit applicable and near-miss controls, compatibility and task-time cutoff. Split evaluation by causal lineage; exclude the target fix, same-lineage equivalents and future evidence. Run the pinned verifier in an isolated derived store and inspect actual selected/advised/withheld outcomes before proposing an owner-reviewed canonical change.

**Worked pattern:** Empty output can be a valid result. When an older helper returns an empty value on success and a later caller treats falsiness as failure, the caller can take an unintended fallback. Preserve “valid empty” and “no result” as distinct cases and assert which target actually changed.

## Tracking and handoff

- **Intake:** repository, pinned base/ref, cutoff, candidate SHA, detection signal, and source links.
- **Receipt:** disposition, introducing change, later consumer, symptom/fix, evidence strength, duplicate anchor, conflicting evidence, and next action.
- **Candidate Fact/Episode:** stable paired IDs, state, target/version scope, immutable evidence, action, verification limits, and exclusions. Never elevate a candidate because syntax validates.
- **Checkpoint:** inventory and review denominators separately; count new dispositions, unresolved cases, duplicate anchors, QA sample and corrections, and record the exact next unreviewed slice.
- **Follow-up issue:** check today's target code, record the failure condition and consumer impact, specify a discriminating control, and link both ways. Keep upstream history read-only by default.

The [initial Aider/Cecli research tracker](https://github.com/pavlosuperhero/aider/issues/31) is an example of archive-to-issue navigation. Use the [GRACE skill](../reasoning-bank/SKILL.md) and [structured applicability contract](../memory_core/CONTRACT_v2_applies_when.md) for downstream admission, not this mining guide alone.
