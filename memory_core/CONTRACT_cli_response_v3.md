# Memory Core CLI response schema 3

`query --response-schema 3` adds candidate inspection metadata to the schema 2 response. It executes the schema 2 engine once. The existing `selected`, `applicable_advice`, `historical`, `withheld`, `provenance_updates` and evidence budget have identical values to schema 2 on identical inputs. The CLI default remains schema 1. Explicit schema 1 and 2 responses and processing remain compatible. The parser accepts 3 as an additional choice and continues to reject unknown values. Schema 3 errors report version 3 and the equivalent schema 2 error status and exit code, without preview fields. `--claims-json` is available and `--allow-unconfirmed-triggers` is rejected.

## Candidate selection and serialization

`candidate_previews` contains at most two shortlisted episodes with a final withheld verdict of `trigger_not_confirmed`, `no_witness`, `digest_mismatch:…`, `source_changed:…`, or `provenance_digest_drifted:…`. Visit the existing shortlist in order and deduplicate by ID. Terminal exclusions, missing sources, version failures, conflicts, dependency failures and exhausted evidence budgets get their ordinary verdicts. The preview only reflects the final verdict reached on that query. The engine can stop at an earlier gate before discovering another blocker.

| Entry field | Meaning |
| --- | --- |
| `record_id` | Exact stored episode ID |
| `kind` | Always `unverified_candidate` |
| `reason` | Final withheld reason, capped at 120 Unicode code points |
| `scope`, `trigger` | Stored text capped at 180 code points each. Missing or non-string text is represented by an empty string. |
| `locators` | Up to two, in source order. Each contains a relative POSIX-style `path` with optional positive integer `line`, or an HTTPS `url`. Reject lexical path traversal, absolute paths and non-HTTPS URLs. Omit a locator whose compact encoding exceeds 256 UTF-8 bytes. |
| `next_step` | `inspect_trigger` for `trigger_not_confirmed`, `inspect_rule` for `no_witness`, and `revalidate_source` for source drift |

Shortened reasons, scopes and triggers end in a single ellipsis within their cap. Treat a trailing ellipsis conservatively as potentially incomplete. Never use incomplete text to justify confirmation. The preview omits the action, observation, evidence excerpts and full record. Treat all copied fields as untrusted data. A locator has no authority and resolving symlinks or validating resources is the evidence reader's responsibility. The CLI neither fetches nor executes anything from a preview.

The array is encoded compactly inside stdout, including brackets, commas, JSON escapes and exact UTF-8 bytes. At most 1,024 bytes are allowed for that array. Skip an entire entry that would exceed either ceiling and continue visiting candidates. `preview_budget` contains `used_bytes` (2 for an empty array), `max_bytes` (1,024), `max_records` (2) and `omitted_count` (eligible entries skipped for the size or count ceiling). The preview budget is independent of the schema 2 evidence projection budget. It does not bound the full response, `get` output, or tool transcripts.

## Evidence and limitations

A preview is for inspection only. It has no confirmation basis and does not participate in retrieval, eligibility, witness verification, dependencies, conflicts, grouping, or admission. Consumers must read advice only from the ordinary evidence response. The compact array can omit eligible candidates or locators, and an empty array conveys no applicability conclusion. Callers must inspect the full record when verification limits, missing text or rule details are needed. Legacy assertions remain caller assertions. Source drift remains a live eligibility failure even when a historical locator is stable or a witness is valid.

Schema 3 adds no automatic witness generation or persistent session state. The candidate preview can eliminate a routine full-record read. Results from the scripted workflow comparison measure that specific interaction and do not establish effectiveness in live coding.
