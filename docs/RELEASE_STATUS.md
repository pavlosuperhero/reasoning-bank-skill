# Release status and roadmap

Updated 2026-12-08. **Release 1 stabilization is merged** at [bdb70ae](https://github.com/pavlosuperhero/reasoning-bank-skill/commit/bdb70ae655dde5d7d5ee43d561685d6ecbf0a0f3) via [PR #21](https://github.com/pavlosuperhero/reasoning-bank-skill/pull/21). [v0.2.0 release notes](../CHANGELOG.md) are prepared; consult [GitHub Releases](https://github.com/pavlosuperhero/reasoning-bank-skill/releases) for actual publication status.

GRACE is a portable stdlib-only engineering memory skill. It remains an integration prototype, not a production-proven coding-effectiveness system. Historical benchmark results apply to their pinned fixtures and versions.

| Milestone | Status | Scope |
|---|---|---|
| Release 1 | Stabilization merged | #20 reliability and calibration; #14 experimental bootstrap with follow-ups |
| Release 2 | Next | [#13 lifecycle](https://github.com/pavlosuperhero/reasoning-bank-skill/issues/13), [#15 principles](https://github.com/pavlosuperhero/reasoning-bank-skill/issues/15), [#22 decision-time activation](https://github.com/pavlosuperhero/reasoning-bank-skill/issues/22) |
| Release 3 | Deferred | [#17 semantic organization and training datasets](https://github.com/pavlosuperhero/reasoning-bank-skill/issues/17) |

Product milestones are independent of SemVer. The previous published version was v0.1.0. DAEDAL integration remains separate.

## Verification and limitations

See [stabilization report](release_1/RELEASE_1_STABILIZATION_REPORT.md), [trial history](TRIALS_HISTORY.md) and [release notes](../CHANGELOG.md). The small controlled calibration met the predefined thresholds; it used oracle-supplied applicability claims and cannot establish universal safety or coding benefit. Final regression verification is implementation-reported, not an independently rerun merged-HEAD suite.

Bootstrap is experimental; #14 retains recovery, replanning and optional historical backfill follow-ups. Do not force admission, weaken freshness or compatibility, modify spent holdouts, rewrite historical metrics or require local Qwen.

## Branch maintenance

The stabilization PR is merged. Before deleting old branches, recheck ancestry and open PRs. Retain diverged `trigger-confirmation-adapter` and any unmerged work. Pin evidence by commit, not mutable branch names. No destructive history rewrite.
