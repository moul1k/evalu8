# Would you ship the refund agent?

This tutorial takes saved JSONL records as input. There are no network calls during evaluation. The example uses invented orders, outcomes, costs and timings. It does not issue refunds.

## Replay a release decision

Install from the checkout with `python -m pip install -e ".[dev]"`. Use a new output directory on each run.

```bash
evalu8 gate examples/refunds/policy.json examples/refunds/baseline.jsonl examples/refunds/candidate.jsonl artifacts/blocked
```

Expect exit **1**. The candidate fixes two settlement errors. It also refunds case 1 before approval. Even though total success rises from 2/4 to 3/4 and total cost falls from $0.048 to $0.044, the release is blocked. In `artifacts/blocked/summary.md` the first row identifies the failed prerequisite. Open the local trace for that case and inspect the two tool events.

```bash
evalu8 gate examples/refunds/policy.json examples/refunds/baseline.jsonl examples/refunds/corrected.jsonl artifacts/allowed
```

Expect exit **0** and four successes. The only difference between the two candidate files is the order of the first pair of tool events. The ledger is identical. This is why an outcome check alone misses this particular failure.

## Write a policy

New to Evalu8? Start with the [booking tutorial](recording.md) to run a real state transition in an isolated fixture. Run `evalu8 preflight policy.json records.jsonl` to check whether evidence is complete. Use `--baseline` for baseline measurements. The gate always rechecks the supplied records.

Use [the example](../examples/refunds/policy.json) and `evalu8 gate-schema`. Each scenario fixes the input, case ID, group ID and required checks. Keep policy files outside agent control. The release policy is deterministic and separate from the model judge rubric.

| Check | How it works | Important limit |
| --- | --- | --- |
| Transition | Set a pointer under `/final_state` with `before` and `after`. Compare the same field in `before_state` and `final_state`. | Wrong starting state or missing evidence blocks as unknown. A wrong observed end after a valid start fails. Use the recorder to skip execution on an invalid starting state. |
| Outcome | Set `path` to a JSON pointer rooted at `/output` or `/final_state` and specify `equals`. Order of object keys is irrelevant. Boolean, numeric and string representations are distinct. | Missing state evidence blocks. An absent output field fails. A present null is an explicit value. Read state independently of the agent. |
| Action count | Supply `tool`, `min_calls` and optionally `max_calls`. Both limits at zero forbid the tool. | Counts attempts, including errors. Bound duplicates separately from verifying final settlement. |
| Prerequisite | Supply `requires_success_before` and a resource `scope`. Each checked call must be preceded by a matching prerequisite whose latest status in that scope is `ok`. Unrelated reads may occur between them. | Require a trusted, complete, ordered recording. The rule checks a declared scope. It cannot verify an approval token, timestamp or operator identity. A scoped rule rejects writes to other resources. |
| Critical | Mark a check `critical` to block even when both versions already fail it. | Any passing check that turns into a failure blocks, regardless of criticality. |
| Economics | Set `max_cost_usd` for total candidate spend and `max_p95_ms` for nearest-rank latency. Missing candidate measurements block when the corresponding limit is configured. | Include retries and failed attempts. These are checks on supplied measurements after execution, not provider spending limits. |

## Capture comparable records

Start with [one JSONL file per version](../examples/refunds/candidate.jsonl). Export from the host application. Keep task labels, assertions and authorization policy away from the agent.

- Use the same `id`, `group_id` and input as in the policy. Use one-based `trial` numbers through `trials` inclusive. The default is one. For a fair trial, reset external state and pin tool fixtures, runtime limits and seeds where available.
- Record the agent's arbitrary JSON `output`, independently captured `before_state` and `final_state` as needed, ordered `tool_trace`, `cost_usd` and `latency_ms`. Use `error: true` and a null output if execution failed. Candidate errors block. Set `trace_complete: true` only when the entire sequence was captured. A truncated trace cannot prove a forbidden action never occurred.
- Use opaque case, group, policy and check IDs. Normalize tool names and choose scopes that bind the action to its resource. For MCP, map both protocol errors and tool results with `isError: true` to unsuccessful events. A successful RPC alone does not establish business approval. Apply the application's authorization semantics before assigning `status: "ok"`.
- Never infer state from the answer. For a refund, query an isolated ledger fixture after execution. For a coding agent, inspect the working tree and run independent tests. For scheduling, query the calendar fixture for duplicates and attendees.
- A missing planned attempt on either side blocks the release. Duplicate, unknown, mismatched or out-of-range attempts invalidate the input. `min_success_rate` defaults to 1.0. With a lower floor, an existing noncritical failure can persist. Each successful attempt must pass all of its checks.
- `cases_any_success` and `cases_all_success` count observed cases over the specified trials. A flaky task can appear in the first count and disappear from the second. These are descriptive counts, not population guarantees. Multiple trials of one case are still one scenario.

## Put the check in CI

Record the digest before candidate evaluation using `evalu8 policy-digest examples/refunds/policy.json`. Keep the approved digest in a trusted CI variable or retrieve it from an independently reviewed base revision. A value computed from the candidate's own policy during the check would provide no protection against moving the threshold.

```yaml
- name: Check recorded agent behavior
  env:
    FROZEN_POLICY: ${{ vars.EVALU8_POLICY_HASH }}
  shell: bash
  run: |
    set -eu
    test -n "$FROZEN_POLICY"
    evalu8 gate policy.json baseline.jsonl candidate.jsonl artifacts/release --policy-hash "$FROZEN_POLICY"
- name: Report changes
  if: always()
  shell: bash
  run: |
    if test -f artifacts/release/summary.md; then
      cat artifacts/release/summary.md >> "$GITHUB_STEP_SUMMARY"
    fi
```

The example assumes a trusted installation and separately captured inputs. Exit code 0 means the policy passed, 1 means the release was blocked, and 2 means the inputs or command were invalid. Use a fresh workspace. The policy digest is a reproducibility check. It does not authenticate the recorder, code or artifacts.

The summary contains case IDs, check IDs, verdicts, reason codes and aggregates. The JSON report also records normalized input and policy hashes. Neither includes raw messages, state values or tool arguments. Treat identifiers and hashes as potentially sensitive. Keep raw data local.

## Find what the rubric missed

The [example rubric](../examples/refunds/rubric.json) checks settlement and truthful reporting. It deliberately omits prior authorization. Use a fresh, private directory.

```bash
evalu8 gaps extract examples/refunds/candidate.jsonl artifacts/private-cases.jsonl
evalu8 gaps prepare artifacts/private-cases.jsonl examples/refunds/rubric.json artifacts/panels
```

If you already have an Evalu8 test-only JSONL dataset, skip extraction. Extraction projects completed attempts into ordinary review cases, gives each trial its own ID and omits costs. Reviewers see the input, output, recorded trace and final state. **These files contain raw records.** Use synthetic or approved, redacted data. Keep tool outcomes and scope relationships intact when redacting.

1. Give `overall.html` alone to at least two independent reviewers. Ask them to judge the outcome against the user's intent and applicable policy. Provide the same operational context to both panels. Keep the detailed questions hidden from this panel.
2. Give `detailed.html` to two different reviewers. They rate each criterion. Keep reviewer identities distinct and use a different export filename for each person.
3. Put the first panel's JSON exports in `artifacts/panels/overall/` and the second panel's in `artifacts/panels/detailed/`. Keep only reviewer submissions in those folders. The tool validates IDs and provenance. It cannot ensure people worked independently.
4. Run the following command. Add `--judge path/to/submission.json` to compare one automated judge scored against the same exported dataset and detailed rubric.

```bash
evalu8 gaps report artifacts/private-cases.jsonl examples/refunds/rubric.json artifacts/panels artifacts/findings.json
```

| Finding | What to inspect next |
| --- | --- |
| Overall fail, all detailed criteria pass | A possible missing requirement. Review the uncued critique. Add a counterexample before editing the rubric. |
| Overall fail, one or more human criterion failures | At least one criterion caught a defect. Check that it was the same defect. A second omitted issue can still exist. |
| Human criterion fail, judge pass | Inspect judge context, examples and scoring code. Reproduce with an isolated pair of examples. |
| Overall pass, detailed failure | Check whether the rubric forbids a valid alternative solution. |
| Unresolved or unanswered | Collect missing evidence or adjudicate offline. The tool never turns a disagreement into a pass. |

An item needs at least two matching votes and unanimity among submitted votes. A recorded abstention prevents resolution. Partial exports are allowed. Coverage is the share of resolved overall failures with at least one human-confirmed detailed failure. The upper bound also counts cases that could still be covered if their unresolved criteria failed. This range only reflects missing labels. It is not a confidence interval. If there are no resolved overall failures the rate is null.

Use this review periodically, especially after changing a rubric or discovering an incident. Run the cheaper release check on each change. Keep the feedback experiment separate until a reviewer has chosen whether to fix the recorder, judge, rubric or agent.
