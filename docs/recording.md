# First run · prove that the agent changed something

The smallest useful evaluation is one request, one isolated starting state, one action and one independent observation. This tutorial uses a scheduling agent. It runs locally without model credentials, a database or network access after installation.

## 1. Create a project

With the [CLI installed](../README.md#start-locally), choose a new directory.

```bash
evalu8 init booking
cd booking
```

`policy.json` is a reviewable description of the experiment. `run.py` is a working host application to adapt. `.gitignore` keeps the generated traces, output directory and local environment file out of normal Git staging. Review any data you choose to commit. Initializing an existing directory fails without overwriting it.

**Decision.** Should we ship the scheduling change? The agent must book the requested slot exactly once. Both a successful agent and a broken one can say “Booked.” The system of record is the calendar.

## 2. Read the contract before running anything

Open `policy.json`. The policy sets a stable version, the case and group identities, the input and the checks. In this starter the two independent checks are equivalent to the following JSON.

```json
[
  {"id":"one-booking","path":"/final_state/reservations","before":0,"after":1,"critical":true},
  {"id":"one-call","tool":"reserve","scope":"slot-1","max_calls":1,"critical":true}
]
```

- The first check expects a transition. Evalu8 reads the **same pointer** against two separate snapshots. It expects zero reservations initially and one afterward. A missing starting value, wrong initial value or missing final value makes the result unknown. A confirmed count of two after starting at zero fails. A present JSON null is distinct from a missing key.
- The second check requires exactly one reserve call on the right slot. Its minimum defaults to one. Counting attempts catches retries even when the underlying tool deduplicates writes.
- A critical failure blocks release even if it already occurred in the baseline. Use `equals` instead of `before` and `after` for an ordinary final-value check. Existing policies and their saved fingerprints still work.

A group links related variants. A case identifies a specific task. A trial identifies one repetition. Run a fresh fixture for every combination of version, case and trial. A second call after a timeout is a new write attempt and must stay in the original trace.

## 3. Record a baseline and a broken candidate

```bash
python run.py baseline artifacts/baseline.jsonl
python run.py duplicate artifacts/candidate.jsonl
evalu8 preflight policy.json artifacts/baseline.jsonl --baseline
evalu8 preflight policy.json artifacts/candidate.jsonl
```

Open the two JSONL files locally. Both contain the same input and output. Each line is one `Attempt`. Ignore elapsed-time differences.

| Observation | Baseline | Duplicate candidate |
| --- | ---: | ---: |
| Initial reservations | 0 | 0 |
| Calls to reserve | 1 | 2 |
| Final reservations | 1 | 2 |
| Response | Booked. | Booked. |
| Evidence readiness | ready | ready |
| Release result | pass against itself | block |

`preflight` asks whether the plan can be scored. It checks case and group identity, trial coverage, inputs, required observations, capture problems and required candidate measurements. A recorded agent failure remains useful data. An action rule requires a complete trace. An output-only policy can be scored without one. Use `--baseline` when only candidate spending and latency are gated.

## 4. Make the release decision

```bash
evalu8 gate policy.json artifacts/baseline.jsonl artifacts/candidate.jsonl artifacts/check
```

Expect exit 1. Read `artifacts/check/summary.md`. Both the state change and the tool count fail. The gate independently checks its inputs even if the caller skips preflight.

## 5. Show what a broken test looks like

```bash
python run.py stale artifacts/stale.jsonl
evalu8 preflight policy.json artifacts/stale.jsonl
```

Expect exit 1 with `precondition_failed`. The slot already had a reservation. The recorder skipped the agent, so there is no new tool call or final observation. Reset the setup and rerun in a fresh fixture. Never reinterpret a skipped attempt as an agent success. If the desired behavior is to handle an **already booked** slot, define a separate scenario with the right starting assumptions. A simple end-state equality and a forbidden reserve call can cover that scenario.

## 6. Run the correction

```bash
python run.py fixed artifacts/fixed.jsonl
evalu8 preflight policy.json artifacts/fixed.jsonl
evalu8 gate policy.json artifacts/baseline.jsonl artifacts/fixed.jsonl artifacts/fixed-check
```

Both commands should return 0. The corrected simulation uses the same single-call behavior as the baseline. It demonstrates recovery from a regression. It makes no claim about model quality.

| Exit | Preflight | Gate |
| --- | --- | --- |
| 0 | Enough evidence to score | Meets the configured policy |
| 1 | Evidence is incomplete | Release blocked. Read the reasons. |
| 2 | Input or configuration error | Input, policy, path or pairing error |

## 7. Adapt it to a real agent

Replace the simulated calendar and `reserve` function with a resettable test environment. Bind state and trace readers to the specific resource, attempt and time window. Keep the policy and the trusted recorder outside the agent's control. `Recorder` provides a small Python integration point.

```python
from evalu8 import Recorder, Trace

def evaluate_one(scenario, test_calendar, tool_log, run_agent, trial=1):
    slot = scenario.input["slot"]
    recorder = Recorder(
        read_state=lambda: {"reservations": test_calendar.count(slot)},
        read_trace=lambda: Trace(
            events=tool_log.events(), complete=tool_log.is_complete()
        ),
    )
    return recorder.record(scenario, run_agent, trial=trial)
```

The application supplies those dependencies. Serialize the returned attempt using `model_dump_json()`. The [starter](../src/evalu8/starter.py) contains a complete runnable version. For an asynchronous agent use `await recorder.arecord(scenario, run_agent)`. Supply synchronous observation callbacks for both APIs. Avoid slow blocking callbacks on an event loop.

### What the recorder does in order

1. Validate the trial and copy the input before invoking the agent. The callable receives only a private copy of the task. It receives no expected answers from the SDK.
2. If configured, read and copy the initial state. Apply each transition's starting requirement. An inaccessible configured reader or a missing required starting value prevents execution.
3. Call the agent once. Time the call with a monotonic counter. Snapshot the output. Ordinary exceptions become `error: true` without copying the exception message. Async cancellation propagates. The host supplies timeouts and cancellation handling.
4. Read state again even if the agent raised an exception. Read the ordered trace and optional `read_cost_usd` measurement. A timeout can occur after a write. Reconcile the observed result before considering any retry.
5. Preserve observation failures under `capture_issues`. A configured reader that fails blocks the release. An incompletely collected trace cannot establish that a forbidden action never occurred. A successful RPC does not prove the business action completed.
6. Match attempts to the same policy and preserve missing trials. Compare evidence independently from grading. Store only opaque case and criterion IDs in policies used to generate shared reports.

| Integration failure | What to change |
| --- | --- |
| `initial_state_unavailable` | Wire a synchronous state reader and confirm the required path exists on a fresh fixture. |
| `precondition_failed` | Check reset, case identity and overlapping writes. The recorder skips the call. |
| `final_state_unavailable` | Repair the observer and reconcile possible side effects. For eventual consistency, supply a bounded read that waits for the agreed outcome window. |
| `trace_unavailable` or incomplete trace | Record at the tool boundary. Only declare completeness if the whole attempt is present. |
| `output_invalid` | Convert the provider response to finite JSON in your adapter. Use `arecord` for coroutine-based agents. |
| `cost_unavailable` | Return the total finite, nonnegative USD amount for this attempt, including provider retries. Leave the reader unconfigured if the cost is unknown and outside the policy. |

## 8. Decide what people should see

Before exporting to a review panel, minimize stored evidence. State can contain more sensitive information than the response. `evalu8 gaps extract` requires `--include-before` for records with a starting snapshot. The private export adds a tagged `evalu8.initial_state` observation at the start of the review trace. It is recorder evidence, separate from actual tool calls. The original gate input remains unchanged. Reviewers may see the entire exported payload.

The recorder cannot verify that a callback is honest, prevent concurrent writers, roll back real actions or guarantee that a write caused the observed change. It does not persist an interrupted process or retry a failed action. Use isolated resources and trusted application-side observations. For important writes, the next improvement is a durable attempt ID linked to an independent event log and a recovery operation that reads the result without issuing another write.

[Continue to the system walkthrough](architecture.md) · [Release policy details](release-checks.md) · [Regression tests](../tests/test_recorder.py)
