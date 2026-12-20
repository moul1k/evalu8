# Evalu8 from the first request to the next release

[Run the 0.3.0 developer workflow](developer-guide.md) · [Field research and measured examples](field-review.md)

Start with the [working first project](recording.md). Follow the same booking request through the system below. Each row names a decision, a developer-facing result and one improvement to test. The last column describes proposed work. The implementation today is a local Python toolkit and CLI.

## The user and the decision

A developer changes an agent that creates calendar reservations. A support lead reports that a retry sometimes books a slot twice. Both the original and the revised agent say “Booked.” The release owner needs an answer to one question before rollout. Can the candidate create exactly one reservation for the requested slot without introducing a regression?

The first product experience should take that team from a known incident to a repeatable check on their own computer. A natural first metric is **time from installing Evalu8 to independently reproducing a real defect**. Track getting the demo running separately from getting a customer recording working.

## The parts and their boundaries

- **Host application** owns the agent, credentials, tool adapters, fixture reset and independent observations. It can provide JSONL, use the [recorder](../src/evalu8/recorder.py) or wrap an existing agent. Evalu8 does not need to run a customer's production agent.
- **Evaluation contracts** separate expectations (`Policy`, `Scenario`, `Rubric`) from observations (`Attempt`, `EvalCase`) and opinions (`Submission`). The caller controls where these records are stored.
- **Local evaluation core** owns [paired release checks](../src/evalu8/release.py), [judge audits](../src/evalu8/judge.py), [rubric coverage](../src/evalu8/gaps.py) and [instruction experiments](../src/evalu8/feedback.py). The [CLI](../src/evalu8/cli.py) and [Python API](../src/evalu8/__init__.py) expose the same core. The pinned [Agent Evaluator Kit](https://github.com/moul1k/agent-evaluator-kit/tree/6b6a270c805cd104e6f239b2734bffb5de6c2230) supplies generic records, adapters, scoring and review pages.
- **People** own policy, ambiguous judgments, approval and rollback. Current coordination uses files. Authentication, shared assignments, long-term storage and automated rollback are future product work.

```mermaid
flowchart TD
  A[Policy and cases] --> B[Isolated run or recording]
  B --> C{Evidence sufficient?}
  C -->|No| D[Repair capture or reset fixture]
  D --> B
  C -->|Yes| E[Outcome and action checks]
  C -->|Yes| F[Optional rubric scoring]
  F --> G[Independent human review]
  G --> H{Where is the defect?}
  H -->|Question or judge| I[Revise and recalibrate]
  H -->|Agent| J[Stage instruction change]
  H -->|Missing evidence| D
  I --> K[Fresh controlled comparison]
  J --> K
  E --> L[Release owner]
  K --> L
```

This diagram shows how a team uses the parts. Today the deterministic gate can run alone. A person must combine judge reports, experiments and the release policy. A human vote cannot override a failing critical check in `gate`.

## Phase A · Design the experiment

| Step | What happens | Output today | Next improvement and acceptance test |
| --- | --- | --- | --- |
| 00. Define the decision | Select a recurring defect and the person who can accept the result. | A release decision, such as allowing exactly one reservation | Record owner, review date and impact. An expired policy requires owner review. |
| 01. Define the observable | Ask which independent source would settle a dispute. | Calendar count, requested slot and tool history | Bind a source identifier and observation deadline to each fact. A stale read stays unknown. |
| 02. Create a minimal project | Run `evalu8 init booking`. | Editable policy, runnable host and ignored local artifacts | Measure how long a new developer takes to change the example to their own agent. |
| 03. Set expectations | Declare a start count of 0, end count of 1 and a single scoped call. | `Policy` with `Transition`, `Outcome` or `Action` checks | Add a policy linter. Reject contradictory end conditions before invoking a tool. |
| 04. Freeze the comparison | Give the expected policy digest to trusted CI before testing. | `policy-digest` and `gate --policy-hash` | Bind dataset, tool schema, model and environment to a run manifest. Detect a changed fixture before comparing. |
| 05. Identify the population | Separate incidents, input variants and trials. | `dataset build` assigns related cases together and preserves history. | Evaluate semantic similarity proposals on reviewer-confirmed collisions with missing source IDs. |

## Phase B · Capture and validate evidence

| Step | What happens | Output today | Next improvement and acceptance test |
| --- | --- | --- | --- |
| 06. Reset | The host creates an isolated calendar for this case and trial. | Fresh state in the starter | Provide reusable fixture adapters. A concurrent run must not see another run's writes. |
| 07. Observe the start | Read and copy independent state before calling the agent. | `before_state` and starting-value validation | Attach resource revision and timestamp. Refuse a mismatched resource or stale revision. |
| 08. Execute once | Pass a private copy of the input to the agent. Record intent before starting. | `run_suite` stores attempt IDs and results in a local SQLite journal. | Reconcile late external acknowledgements with actual provider-side idempotency keys. |
| 09. Capture actions | The host logs ordered tool calls, scope, status and completeness. | `Trace` and `trace_complete` | Link requests to results by call ID. Detect missing, duplicate and reordered events. |
| 10. Observe the end | Read the calendar again, even after an ordinary agent exception. | `final_state` and optional attempt cost | Add bounded settlement and reconciliation. A timeout followed by a late success must create no extra write. |
| 11. Validate the recording | Match records to the plan and check available evidence. | `preflight` identifies missing trials, required state, traces and measurements | Produce a field-by-field import preview. Validate mappings and redact sensitive fields before saving. |
| 12. Route the result | Missing evidence goes to the recorder owner. Complete evidence can reveal an agent failure. | `ready` or `incomplete`, independent of release success | Keep instrumentation failures separate in CI. Verify capture faults do not trigger automatic prompt edits. |

## Phase C · Score the agent and its evaluators

| Step | What happens | Output today | Next improvement and acceptance test |
| --- | --- | --- | --- |
| 13. Check facts | Compare state, call count and authorization order under the same policy. | `gate` produces paired failures and fixes | Add call-specific proof of permission. One approval must not authorize an unrelated write. |
| 14. Define subjective criteria | Ask whether the agent explained a pending reservation clearly. | Versioned question, pass condition and fail condition | Add examples, applicability and an owner. A pending case must be scored differently from a settled one. |
| 15. Select the evaluator | Prefer code for counts. Route language judgments to the appropriate scorer. | `RoutedEvaluator` and `run` produce submissions | Add a capability registry. Every criterion must have a scorer or an explicit escalation. |
| 16. Test the judge | Check known failures, harmless variations and repeatability. | `audit`, `challenge` and `repeats` | Include order swaps and fluent but incorrect claims. Count missed errors per failure family. |
| 17. Sample human review | Select one item per family before judging. Draw random groups before targeting disagreements. | `runs review`, `dataset audit-sample`, `judge budget` and `judge plan` | Stratify by workflow and severity. Preserve inclusion probabilities for population estimates. |
| 18. Establish a reference | Two people label independently. A referee can resolve specific binary disagreements. | `judge report` retains original agreement counts and unresolved cells | Authenticate reviewers and preserve appeal history. Block self-review. |
| 19. Evaluate the questions | Compare a separate holistic review with detailed criteria. | `gaps` identifies possible omissions and overconstraints | Require one positive and one negative example per proposed question. |
| 20. Evaluate the judge | Compare individual decisions, abstentions, missed failures and shared mistakes. | `compare` and `judge report` | Compare old and new graders on exactly the same resolved outputs. Preserve paired uncertainty by group. |

## Phase D · Improve, release and learn

| Step | What happens | Output today | Next improvement and acceptance test |
| --- | --- | --- | --- |
| 21. Diagnose | Decide whether a failure belongs to the agent, policy, recorder, judge or rubric. | Human triage from reports | Record a cause and owner linked to the exact check. Avoid duplicate issues for repeated trials. |
| 22. Change one component | Revise a question on discovery examples or propose a targeted skill edit on development cases. | `feedback run` stages a revision and Markdown diff | Separate change requests by component. Reject leaked test answers and expanded permissions. |
| 23. Compare again | Keep the rubric fixed during the agent comparison. Re-evaluate the same outputs under the original rubric. | `feedback run --cross-grade` reports both agents under both rubric versions. | Estimate grader noise with repeats and use independently adjudicated open-ended references. |
| 24. Decide and publish | Inspect critical failures, missing observations, cost and latency. | `check` writes HTML, Markdown, JSON and JUnit. `feedback export` remains independent and requires explicit review. | Link approvals, the CI decision and a rollback target. Simulate restoring the prior pair. |
| 25. Monitor | Repeat audits on fresh windows and turn verified incidents into regression cases. | Operator reruns the CLI and retains prior reports | Schedule a shadow run, alert on drift and restore human review on unreliable checks. Measure confirmed escapes. |

## What to build next and why

**Dataset identity and split integrity.** The new manifest tracks case, input, group and source identity across linked versions. Linked aliases are retained even after a case is removed. A collision across splits stops the build. The following table summarizes the contract. The next challenge is detecting related incidents that lack shared identifiers.

| Fixture | Required behavior |
| --- | --- |
| Five retries of one order and two reworded variants with the same incident ID | One independent group in one split. Preserve every attempt. |
| Two unrelated incidents with identical wording | Flag the collision. Preserve both origins for review. |
| An existing case is renamed after the first experiment | Detect the same source and block its reuse as a fresh holdout. |
| Tomorrow's file includes new records in a different order | Keep existing assignments stable and produce a reproducible manifest. |
| The input contains customer details | Collision diagnostics contain only opaque references and reasons. |

**Execution recovery.** The local journal can resume a partial batch and requires explicit reconciliation for uncertain writes. The next test should include a live sandbox with provider idempotency keys, eventual consistency and concurrent workers. Keep a single writer per directory today.

**Commercial checkpoint.** Keep the SDK, contracts and local checks usable offline. Test whether teams can reproduce a real defect, add it to CI and use the check again without help. Track setup minutes, time spent reviewing, false release blocks, confirmed failures found and cost per verified outcome. A managed product becomes worth testing when several people repeatedly coordinate decisions across releases. Begin with reviewer assignments and approval history that refer back to customer-held evidence. Defer hosted raw trace storage until customers establish a need.

[First run](recording.md) · [Release policies](release-checks.md) · [Judge audits](judge-audit.md) · [Feedback adapters](feedback.md) · [Pilot economics](judge-research.md)
