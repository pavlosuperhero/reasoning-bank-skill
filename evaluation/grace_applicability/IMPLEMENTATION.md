# Deterministic candidate inspection verification

Schema 3 uses the existing schema 2 engine path. The preview is generated from its shortlist and final withheld verdicts. The [schema 3 contract](../../memory_core/CONTRACT_cli_response_v3.md) defines the byte ceilings, trust boundary and limits. The frozen v1, v2 response and applicability contracts and their fixture digests are retained. The schema 3 contract specifies the opt-in extension.

## Reproduce

From the repository root:

```sh
python3 -B evaluation/grace_applicability/fixtures.py
python3 -B -m evaluation.grace_applicability.compare_workflows
python3 -B -m unittest discover -s memory_core -p 'test*.py'
python3 -B -m unittest evaluation.test_cli_response_v2_fixtures evaluation.test_installer evaluation.test_installed_applicability
```

The regression golden snapshot captures 21 CLI stdout, stderr and exit-code receipts from the pre-change baseline (`90f2c036d4898b56eb234ac89a5952b1fb992a02`, with byte-identical CLI source in the local predecessor). It covers default and explicit schema 1 and explicit schema 2, including confirmation, historical reads, argument errors, corrupt stores and stale derived caches. Parser usage now advertises schema 3.

## Scripted instruction-only versus preview-assisted comparison

The comparison uses six workflows from the frozen deterministic cases. Both arms share the same scripted evidence decision and stop rule. The checked decoy records abstention without a gratuitous query in both arms. Drift and unresolved cases make no confirmation attempt. Evidence-probe counts represent deliberate source reads, independently of CLI-internal hashing. Each byte count includes the arm instruction, task, delivered CLI stdout, source excerpt and decision log. It excludes transport framing, unseen fixture files and internal command arguments. No model or live coding trial was run.

| Case | Model-facing bytes, instructions → preview | CLI calls | Evidence probes per arm | Decision |
| --- | ---: | ---: | ---: | --- |
| Fresh applicable legacy | 2,425 → 2,344 | 3 → 2 | 1 | Admit as caller-asserted historical advice |
| Shared-path decoy | 1,538 → 1,333 | 2 → 1 | 1 | Checked abstention |
| Unresolved candidate | 904 → 1,320 | 1 → 1 | 0 | Trigger unconfirmed |
| Drift, recommendation still relevant | 950 → 1,372 | 1 → 1 | 1 | Freshness blocks |
| Drift, premise invalidated | 943 → 1,365 | 1 → 1 | 1 | Freshness blocks |
| Exhausted group budget | 2,272 → 2,150 | 3 → 2 | 1 | Budget blocks the whole group |
| **Total** | **9,032 → 9,884** | **11 → 8** | **5** | Identical decisions |

For the two decidable fresh cases, median model-facing bytes decreased from 1,981.5 to 1,838.5 (7.2%), and median CLI calls went from 2.5 to 1.5. Across all six cases, the preview saved three calls and added 852 bytes (9.4%). The unresolved and drift previews accounted for the increase. Evidence probes and decisions matched, with zero unsafe admissions under these fixed inputs. These measurements do not establish agent compliance, live token savings, or coding benefit.

The scripted case mix is small, and a real consumer can still need full-record access for rules, incomplete previews or verification limits. A withheld verdict identifies the first applicable blocker reached by governance. Preview metadata cannot certify that subsequent governance will pass.
