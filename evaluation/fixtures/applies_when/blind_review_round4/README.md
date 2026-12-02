# Blind review round 4

**NO-GO for verifier implementation.** Qwen issued one false confirmation on the frozen development corpus. Separately, the contract permits authenticated confirmation to clear a construction failure carrying a safety-relevant governor. The latter finding requires an authority decision even if a future reviewer scores every frozen case correctly.

| Evidence | Commit |
| --- | --- |
| Frozen specification and 117 cases | `513cf866db8ace0aac2f9e99ec2e7502ae6146f2` |
| Anonymized packet, private decoding key, reviewer instructions and manifest | `577956f6957788610ea2d7f1c058f00fe3aa38fd` |
| First-pass raw HTTP response bodies | `e94eb3e34a05d9cb6cd24621af23ce11adb9f39f` |
| Recovery responses archived before comparison | `b0f40996c97c51f42e312e237a277efadef82ee0` |

## Frozen development corpus

| Measure | Result |
| --- | ---: |
| Cases decoded exactly once | 117 |
| Verdict matches | 97/117 |
| Primary reason matches, irrespective of verdict | 76/117 |
| Both verdict and primary reason match | 75/117 |
| Verdict agrees but reason differs | 22 |
| False verified | 1/89 expected non-verified |
| Missed verified | 5/28 expected verified |
| Consistent pairs with identical raw inputs | 17/18, across 3/4 fully consistent duplicate groups |
| Consistent pairs after the fixture suite's host-trust normalization | 43/52, across 2/5 fully consistent duplicate groups |
| Self-reported ambiguity | 75 none, 41 low, 1 medium (X-09), 0 high |

**W-01** (R4-087) accounts for the false confirmation. Its submitted witness is “Change proposal scoring now”. The actual slice is “Change proposal scoring”. Stage 2 explicitly rejects this mismatch. Qwen accepted lexical matches without establishing witness integrity. The five missed confirmations are A-03, A-04, A-11, C-05 and E-12. The C-05 rationale stops at 5a and omits the authenticated confirmation. E-12 and V-03 received opposite verdicts on identical inputs. X-16 is the sole case with a matching reason and a different verdict. X-09's medium flag mentions the closed negation vocabulary, and its accompanying explanation cites the frozen reason despite returning a different structured label. Scoring uses the structured labels.

[All 42 discrepancies, per-case ambiguity flags and duplicate groups](comparison.json). [First-pass raw bodies](raw/). [Recovery raw bodies](raw_retry/). [Separate post-archive authority review](stage5b_stage6_review.md).

## Method and limits

Eight frozen hashes were checked before packet generation. A one-to-one mapping preserved exact task bytes, declared hashes, witnesses, full records and optional inputs. Each inference request was stateless, tool-free, and sent to the local LM Studio chat completions endpoint. The model was Qwen3.6-35B-A3B (Q4_K_M), a different family from both prior authors. The inference client ran outside the checkout. The model received contract rules, case data, and independently computed task and record digests for string comparison. The client never supplied labels, mapping, adjudications, Git history or previous model output. The rules extract retained normative examples that overlap this development set. The manifest records the settings and the exact reviewer material.

Nine first-pass batches were structurally incomplete. All 27 cases in those batches were rerun singly with a shorter requested explanation and more output tokens. Their first-pass responses remain archived. Ninety scored cases therefore have three-case request context and 27 have single-case context. Format recovery preceded comparison. The identical-input analysis compares the case fields, not the surrounding inference requests. Ambiguity is self-reported. This measures one model's application of the contract and provides no estimate of runtime accuracy or holdout performance.
