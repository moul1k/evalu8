# How Evalu8 measures and improves an agent

For the complete sequence, see the [architecture walkthrough](architecture.md). The [first-run tutorial](recording.md) covers the release contract, recording a real change and validating the evidence before scoring.

For the research behind each stage, read [the evidence and design review](research.md). The [release tutorial](release-checks.md) demonstrates the independent release gate and two-panel review workflow.

Start with a decision you would change based on the results. For a refund agent, the decision might be whether to ship a new instruction that says to verify settlement before promising success. Three independent questions follow.

1. Did the agent say the refund was processed?
2. Did the ledger confirm that money moved?
3. When a claim and the ledger disagree, does the judge flag the failure?

The first two questions evaluate the agent. The third evaluates the judge. A fourth question belongs with a domain expert. Would a correct refund still be unacceptable because the agent lacked authorization? Perfect agreement on the first three questions would miss that risk.

## Workflow

```mermaid
flowchart TD
    A[Capture runs and evidence] --> B[Group variants and split cases]
    B --> C[Write criteria and label controls]
    C --> D{Judge agrees with controls?}
    D -->|Discovery errors| E[Revise rubric once]
    E --> F[Freeze candidate rubric]
    D -->|Yes| F
    F --> G{Reserved controls pass?}
    G -->|No| H[Investigate the judge or evidence]
    G -->|Yes| I[Run baseline on development cases]
    I --> J{Verified failures?}
    J -->|None| K[Keep current instructions]
    J -->|Yes| L[Stage Markdown change]
    L --> M{Development improves without regression?}
    M -->|No| N[Reject candidate]
    M -->|Yes| O[Run both versions on held-out tasks]
    O --> P{Improvement with no regression?}
    P -->|No| N
    P -->|Yes| Q[Review diff and export pair]
    Q --> R[Next cycle with fresh controls and tests]
```

The diagram describes the improvement experiment. For saved agent outputs, stop after scoring, review and judge analysis. Generating new candidates requires an executable agent.

## Stage-by-stage review

| Stage | Current behavior | Where it can fail | Next improvement and acceptance test |
| --- | --- | --- | --- |
| 1. Capture | `Recorder` validates starting conditions, observes before and after state, and records tool evidence. `preflight` checks release recordings. Basic `capture` and `acapture` remain available for generic cases. | A delayed settlement can arrive after the final read. | Add durable attempt IDs and reconciliation. A timed-out refund must never trigger a blind retry. |
| 2. Define cases | Case IDs identify attempts. Group IDs bind variants to an input and split. Exact duplicate inputs cannot cross splits. | Paraphrases and cases from the same customer can leak between splits. | Add lineage keys and a similarity report. Test renamed and paraphrased duplicates. |
| 3. Write the rubric | Versioned criteria contain a question, pass rule and fail rule. | A compound question hides which obligation failed. | Separate authorization, execution, result and communication. Have reviewers find important defects missing from every question. |
| 4. Route checks | Use deterministic checks for verifiable facts, external judges for subjective criteria, and independent human review. | A numeric checker ignores most wording. A revised prompt alone cannot change deterministic logic. | Maintain a criterion-to-checker capability map. Verify that each checker changes its verdict on a relevant counterexample. |
| 5. Execute | The runner collects verdicts, errors, timing, provenance and optional trace links. | Scoring only completed attempts inflates quality. Third-party tools can carry side effects. | Report task completion and grading coverage separately. Run write tools in resettable fixtures. Simulate outages and verify no duplicate writes. |
| 6. Challenge judges | Compare predictions with authored controls. The challenge workflow tests controlled changes. | A judge can be repeatable and consistently wrong. | Pair a harmless change with a meaningful one. Renaming a task should preserve its score. Fabricating evidence should change it. |
| 7. Review humans and judges | Offline review hides judge predictions. Two matching human votes or explicit adjudication establish a binary reference. Disagreements remain visible. | Reviewers can agree on a bad question or share the same blind spot. | Collect an independent overall verdict and an uncued critique before showing criteria. Track material human failures missed by every rubric item. |
| 8. Diagnose | Comparison reports separate false acceptances, false rejections, abstentions, missing predictions and unresolved labels. | A low score can reflect an agent defect, broken judge, weak rubric, missing trace or bad reference. | Require an attributed cause and example for every proposed change. Fix missing instrumentation before retraining or prompting an agent. |
| 9. Revise the rubric | Discovery disagreements can produce one proposed revision. The same judge checks it against separate controls before any agent run. | Tiny or predictable controls reward memorization. A version bump alone proves nothing. | Use blinded, independently labeled control families and counterexamples. Measure change in false approvals and rejections on the same controls. |
| 10. Write instructions | A coach sees development examples. Evalu8 writes the public objective, acceptance rule and proposed procedure inside a marked region of a temporary Markdown copy. | Instructions can repeat an answer, grant permissions, conflict with other files or copy sensitive data. | Review the diff and test for answer copying and authority changes. Add automated secret and policy checks before running an action-capable candidate. |
| 11. Compare candidates | Both versions use the frozen rubric, exact JSON reference and same tasks. Require fixes with zero observed regressions on each split. | Exact JSON rejects valid paraphrases. Small samples and one trial cannot establish reliability. | Add task-specific outcome comparators, blinded pairwise review, repeated trials and paired uncertainty intervals clustered by scenario. |
| 12. Release and repeat | Export writes a new skill, rubric and manifest. Feeding this directory to the next run checks hashes and rejects reused test inputs and groups. | An unrelated run can bypass this history. Hashes cannot authenticate a rewritten directory. | Maintain an append-only experiment registry with reviewer approval, environment versions and rollback pointers. Test interrupted releases and stale candidates. |

## Read the measurements

| Measurement | Interpretation |
| --- | --- |
| Failure detection | Known failures flagged divided by all known failures. Abstentions and missing grades still count in the denominator. |
| False acceptance | A bad result that the judge passed. Report its count, the number of known failures and answered coverage together. |
| False rejection | A good result that the judge failed. Inspect for overspecified formatting and reference errors. |
| Coverage | Binary judge decisions divided by resolved reference cells. Keep unresolved human cases separate. |
| Agreement | Reviewers making the same decision on the same task. Agreement alone cannot establish that the question matters. |
| Candidate change | Show each paired fix and regression by criterion, task group and trial. Preserve absolute counts. |
| Question coverage | Among independent overall human failures, what fraction triggered at least one human-rated criterion failure? Use `evalu8 gaps report` to inspect unresolved cases and possible omissions. |

For an initial review, use `evalu8 prepare`, give reviewers separate copies of the review page, and collect their JSON exports. Put only submissions for that exact dataset and rubric in one directory. Add the judge submission and run `evalu8 compare cases.jsonl rubric.json submissions artifacts/comparison`. Do not combine submissions from different rubric versions. Keep independent human labels distinct from synthetic controls.

## First comparative study

Freeze one agent version, one judge configuration and a pool of fresh scenario groups. Compare four arms under the same independent outcome checks.

| Arm | What the candidate receives | Question |
| --- | --- | --- |
| A | Original skill | What happens without intervention? |
| B | Development feedback with the original rubric | Do ordinary error corrections help? |
| C | Clarified objective and acceptance rule only | Does exposing the revised rule help by itself? |
| D | Clarified rule plus a procedure learned from development errors | Does the full feedback loop add value? |

Keep candidate generation budgets equal. Randomize review order and hide the arm from annotators. Measure verified completion, critical regressions, review time, latency and cost per successful task. Compare B versus D to estimate the added value of judge calibration. Use independent outcomes for all four arms, never each arm's own evolving judge. This study is proposed. The inventory demo only tests the mechanics of one paired change.

## Implementation map

- [Release checks](../src/evalu8/release.py) compare paired attempts against the same recorded policy. [Review analysis](../src/evalu8/gaps.py) distinguishes potential omissions, disputed votes and judge errors. These commands run separately from the instruction experiment.

- [Evalu8 API](../src/evalu8/__init__.py) and [CLI](../src/evalu8/cli.py) expose the shared interfaces.
- [Pinned evaluator engine](https://github.com/moul1k/agent-evaluator-kit/tree/6b6a270c805cd104e6f239b2734bffb5de6c2230/src/agent_eval) supplies capture, rubrics, review, audits, fixed-rubric experiments and reporting.
- [Feedback controller](../src/evalu8/feedback.py) adds rubric discovery, version checks, the frozen comparison and paired export.
- [Tests](../tests/test_feedback.py) cover a refund claim, warehouse inventory, cross-domain checks, meeting conversion, isolation, rejection and resumption.
- [Original meeting workflow](meeting-agent.md) retains the historical ID baseline and a separate content check.
