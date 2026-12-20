# Audit a judge before reducing human review

**Decision** — Which judge, on which question, has enough evidence to justify discussing fewer manual checks of its passes? Continue sending failures and unanswered checks to people. The audit never changes a live routing rule, edits a skill or approves a release.

[Research, alternatives and economics](judge-research.md) · [Existing release gate](release-checks.md) · [Implementation](../src/evalu8/judge.py)

## Reproduce a shared blind spot

From an [installed checkout](../README.md#start-locally) use a fresh directory. No network or model credentials are required.

```bash
evalu8 judge demo artifacts/refund-audit
```

The example uses nine synthetic orders, two simulated judges and simulated reviewer exports. Five randomly selected orders and two targeted cases go to each reviewer, mixed together. Open `review-1.html` for the reviewer experience. Compare `initial/report.json` and `resolved/report.json`.

| Observation | Result after adjudication |
| --- | --- |
| Both judges passed order 7 despite a zero credit | `panel.settled.random.all_judges_wrongly_passed` is 1. Both missed it. |
| Reviewers disagreed about order 2 | One dispute goes to the referee. The referee records a failure. Four initial agreements and one disagreement remain visible. |
| Judge B failed order 3 and skipped order 4 | One wrong failure and one missing judgment appear in diagnostics. Neither changes the random counts. |
| Both judges passed four random orders each | One of four approvals per judge was wrong. Keep human review. This tiny fixture demonstrates mechanics only. |

Replay the final decision from the original exports. An exit code of 1 is expected.

```bash
evalu8 judge report artifacts/refund-audit/audit.json artifacts/refund-audit/first.json artifacts/refund-audit/second.json artifacts/replayed --referee artifacts/refund-audit/referee.json
```

## Plan the review before looking at scores

Define what a pass means, the cost of a missed failure and who may resolve a disagreement. Choose an applicable binary question. Separate workflows where the question does not apply. In the example below the team wants to investigate a 5% ceiling on bad approvals across two checks. These are demonstration settings. Real limits require a business owner.

```bash
evalu8 judge budget --checks 2 --max-bad-pass-rate 0.05 --pass-fraction 0.8 --minutes-per-case 1.5 --diagnostic-limit 10
```

The result is 72 random passes per check, about 90 random groups at an expected 80% pass fraction, and up to ten diagnostic groups. At 90 seconds per reviewer per case, two reviewers spend five hours if the queue fills, plus disputes and setup. The group estimate is an expectation. Use pilot data for the least frequent check, allow a margin and commit to a fixed sample size in advance. Do not keep inspecting successive results until one qualifies.

1. Collect a fresh, representative test window with the [case format](../README.md#evaluate-your-own-runs). Include the independent outcome or tool evidence the human needs. Keep repeated attempts under one group with identical input. Exact duplicate inputs across groups are rejected. Related users, threads or incidents can still violate independence.
2. Create `judges/` containing only judge submission JSON files, one per evaluator, from `evalu8 run` or compatible adapters. Use the same test-only cases and rubric for all. Include a distinct ID per configuration. Archive model version, prompt, tool schema and capture version with the run. Evalu8 hashes supplied data but cannot reconstruct omitted configuration.
3. Commit to the eligible population, random seed chosen independently, reviewer aliases, rubric, thresholds and judge set before inspecting predictions. Keep the hash printed below in protected CI configuration. Use a different seed and new cases for the next independent audit.

```bash
evalu8 judge plan cases.jsonl rubric.json judges artifacts/check-01 --first alex --second sam --referee lee --seed 42 --random-groups 100 --diagnostic-limit 10 --max-bad-pass-rate 0.05 --min-coverage 0.9
```

The planner ranks groups by a seeded digest, selects one variant per group by a separate ranking, and takes the requested random groups **before** consulting predictions. In remaining groups it prioritizes pass/fail disagreements, then missing or nonbinary votes, up to the limit. It may return fewer cases. A single judge with no missing or nonbinary votes produces no diagnostics. This design weights groups equally and variants equally within a group. It does not estimate a volume-weighted transaction rate.

## Run an independent review

1. Send Alex only `review-1.html` and Sam only `review-2.html` through an approved channel. Reviewers work separately. Each records an initial observation, reveals the criteria, selects a verdict with a reason and exports JSON. Rename the returned files `alex.json` and `sam.json`. To finish a partial review, resume each person's own export in their assigned page.
2. Keep `audit.json` and `key.json` private. The plan contains full input data, judgments and reviewer aliases. The key maps masked items to actual cases and sample type. Pages omit judge labels, reasons, lanes and original case/group IDs but include the sampled evidence. Remove identifying metadata and model names from the payload upstream. The critique prompt is a UI aid. The rubric is embedded in the page. Aliases and content hashes do not authenticate people or guarantee independent work.
3. Run the report. Add `--expected-hash` followed by the original plan hash to pin it externally.

```bash
evalu8 judge report artifacts/check-01/audit.json alex.json sam.json artifacts/first-pass
```

Inspect `actions.json` privately. Keep machine results away from reviewers until they have decided.

| Action | Next step |
| --- | --- |
| `missing_vote` | Resume the original assignment. A referee cannot supply a missing second vote. |
| `check_scope_or_evidence` | Check applicability or absent context. If evidence or rule changes, create a new plan. Do not coerce an unknown into a pass. |
| `dispute` | Give Lee only `referee.html` and `disputes.json`. Record a fresh critique and reason for **only** the listed criteria. The page shows all criteria for disputed cases. Other votes are rejected. If the decision is genuinely subjective, leave it unresolved. |
| `wrong_pass` or `wrong_fail` | Use the key to inspect the evidence with the domain lead. Check the question and the labels before changing the judge. |
| `unanswered` | Diagnose missing predictions, missing context or applicability. Preserve these in the coverage denominator. |

For a dispute, save the third export as `lee.json` and rerun with all three files. Use a complete referee export each time. Each report is computed afresh. Preserve earlier exports for audit history.

```bash
evalu8 judge report artifacts/check-01/audit.json alex.json sam.json artifacts/final-pass --referee lee.json
```

`judge report` exits 0 when every check qualifies for consideration, 1 when any needs human review, and 2 for invalid inputs. `judge demo` exits 0 on successful simulation. The private action list and masked case key support follow-up. The summary omits case payloads and free text but includes evaluator and criterion IDs.

## Interpret the decision

For each judge and criterion, `random` and `diagnostic` report counts separately. A wrong pass is an approval on a human failure. A wrong fail is a rejection on a human pass. Coverage is the fraction of all sampled cells answered with pass or fail. Missing and abstained counts describe predictions. Unresolved counts describe people and can overlap those counts. `unanswered_pass` and `unanswered_fail` split unanswered predictions by the human reference. The `panel` section preserves human agreement before adjudication. Frequent disputes warrant a rubric review even after resolution.

- **Risk among approvals** is wrong passes divided by all resolved judge passes. This is the quantity used here. It answers how many approved results might still be bad.
- **Miss rate among failures** is wrong passes divided by all human failures. Include unanswered failures separately when reporting detection. A rare defect can have low approval risk and very poor detection. Check known failures with `audit` and `challenge`, and use `compare` for full class-specific metrics. Keep irreversible decisions independently gated.
- **Evidence rule**. Let m be judges times criteria. Allocate a one-sided error probability a = 0.05 / m per check (Bonferroni). If all random labels resolve and zero out of n random approvals are wrong, the exact binomial upper endpoint is 1 − a^(1/n), obtained by solving (1 − p)^n = a. For target t the minimum n is ceil(log(a) / log(1 − t)). See [Hanley and Lippman-Hand](https://jhanley.biostat.mcgill.ca/c607/ch08/zero_numerator.pdf) and [NIST](https://itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbino.htm). With one check and t = 5%, 58 clean passes fall short and 59 suffice. With two checks the threshold is 72 each.
- **Conservative screen**. Any wrong pass in either sample vetoes reduced review for that check. So do any unresolved human cells, low random coverage or too few clean random passes. Targeted evidence can veto but never improves the bound. A null endpoint means the zero-event calculation is unavailable. A wrong failure remains a work item because the proposal only concerns approvals.
- **Limits**. The calculation assumes independent, identically distributed group draws from a stable population, a fixed evaluation and a dependable human reference. It describes agreement with that reference. A historical convenience sample, shared blind spots, repeated tuning on the audit set, many sequential looks, or traffic shifts can invalidate extrapolation. Multiple-comparison adjustment applies only within this audit. There is no time-uniform guarantee, correction for label error or joint guarantee across an entire agent trajectory.

Archive decisions by audit hash. Reopen review on model, rubric, trace schema or material traffic changes. Use the [feedback workflow](feedback.md) with separate discovery examples and new held-out controls. Keep the audit questions, answers and referee notes out of candidate instructions.
