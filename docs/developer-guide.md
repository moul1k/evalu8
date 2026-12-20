# Evalu8 for developers · 0.3.0

Evalu8 checks whether an agent change breaks a requirement, even when its average improves. It runs in your process or on saved recordings. [Research and tradeoffs](field-review.md) · [System walkthrough](architecture.md) · [Release policy](release-checks.md)

## First result in one command

In a Python 3.11+ virtual environment, from a checkout of this repository, install with `python -m pip install .`. Installation needs Git and access to the [pinned evaluation kit](https://github.com/moul1k/agent-evaluator-kit/tree/6b6a270c805cd104e6f239b2734bffb5de6c2230). There is no PyPI release. After installation the example runs offline in a new directory.

```bash
evalu8 init booking --demo
```

Open `booking/artifacts/demo/duplicate-report/report.html`. The candidate said “Booked.” It actually reserved twice. Search for `one-call`, inspect the state change, then compare the corrected version in `fixed-report/report.html`. The demo exits 0 only when the simulated duplicate blocks and the correction passes. It also leaves the editable `booking/policy.json` and `booking/run.py`.

**For an existing project** choose the shortest route.

| What you have | Start here |
| --- | --- |
| A callable and a resettable system | Use the journal runner below. |
| Two JSONL files of recorded attempts | Build a policy snapshot and run `check`. |
| Examples with prompts, outputs and traces | Use [case datasets](#case-datasets) and `judge plan`. |
| A prompt, rubric or skill diff | Read [the feedback experiment](feedback.md) and use `--cross-grade`. |

## Freeze an experiment before running the agent

From the new `booking` directory, use fresh names. This is independent of `artifacts/demo`.

```bash
evalu8 dataset build policy.json artifacts/v1
evalu8 dataset verify artifacts/v1
python run.py baseline artifacts/base --snapshot artifacts/v1
python run.py duplicate artifacts/change --snapshot artifacts/v1
evalu8 check artifacts/v1 artifacts/base artifacts/change artifacts/release
```

The last command exits 1 as intended. Replace `duplicate` with `fixed` and use new run and report directories for the passing version. The original `gate` and `preflight` commands still accept individual policy and JSONL files. The new workflow adds dataset history, run identity, interrupted execution recovery and CI reports.

### The four identities

| Key | Meaning | Example |
| --- | --- | --- |
| `source_id` | Stable origin of related requests. Store an opaque alias. | Both wordings came from ticket 18. |
| `group_id` | Variants of the same exact input | Multiple outputs for one wording |
| `id` | Unique case within the policy or case dataset | `reserve-mobile` |
| `trial` | One repetition of the same case | Trial 2 of 5 |

The journal adds a unique attempt ID **before** invoking a factory. Pass that ID to your tool logger and idempotency mechanism. A tool retry within the same agent call stays in its original trace.

### Attach origins, splits and tags

For the starter policy, create `origins.jsonl` with this line.

```json
{"id":"book-1","source_id":"incident-18","split":"test","tags":["booking","write"]}
```

```bash
evalu8 dataset build policy.json artifacts/tracked --lineage origins.jsonl
evalu8 dataset build policy.json artifacts/next --lineage origins.jsonl --previous artifacts/tracked
evalu8 dataset diff artifacts/tracked artifacts/next
```

When supplied, the lineage file needs exactly one entry per case. Reuse the same source across paraphrases, channels or variants of one incident. A shared case ID, group ID, source ID, exact input or input normalized for case and whitespace links examples transitively. Different inputs need separate group IDs. Related examples must stay in one split. Keep aliases stable and pass the complete lineage file on each build. The tool does not infer semantic similarity across unrelated identifiers.

Each snapshot contains a manifest, a local checksum and a file per nonempty split. `manifest.json` stores opaque IDs, tags, digests and historical bindings. The split files contain private tasks, checks or recorded outputs. Keep the directory local. Hashes are useful for integrity checks and can still reveal information about predictable inputs. Use access controls.

- **Regression suite**. Unassigned cases go to test by default. Reusing incidents is useful here. This does not establish performance on new incidents.
- **Development split**. For a new collection, add `--test-percent 20 --discovery-percent 20 --seed 42`. The remainder goes to development. These are target proportions over families. Small samples can leave a split empty. The tool never copies examples to fill it. Explicit and inherited assignments take precedence.
- **Fresh holdout**. Supply `--previous PATH --fresh-test`. Test cases linked to any earlier version in the supplied chain are rejected, including through removed records. Changing the seed affects only unassigned families. Treat groups from a prior snapshot as seen even if you never executed them. An unrelated branch or a new chain cannot detect the old assignments.
- **Reproducibility**. Record the printed `dataset_hash` outside the snapshot. Use `dataset verify PATH --expected-hash HASH` and `check ... --expected-hash HASH`. Use `--previous-hash HASH` when extending a chain. The adjacent checksum catches accidental edits. Anyone able to rewrite the whole folder can also replace that checksum.
- **Collisions**. Equal inputs across distinct sources produce a warning and remain separate rows in the same family. Shared case-folded text is also grouped. This conservative rule can merge distinct case-sensitive identifiers. Check the warnings. Keep information that distinguishes genuinely different tasks in their structured inputs.
- **Policy budgets**. Each nonempty partition inherits the original limits. A total spend ceiling applies to the selected partition. Revisit budgets when changing the population. Only the test partition should inform release. Other splits are labeled advisory.

## Connect your own Python agent

Adapt the generated `run.py`. Your factory receives the case ID, group, trial and unique attempt ID. It returns a fresh `Session` per attempt. This is an integration sketch with three host-supplied objects.

```python
from evalu8 import Recorder, Session, run_suite

def factory(context):
    fixture = sandbox.reset_for(context.case_id, context.attempt_id)
    log = tool_logger.for_attempt(context.attempt_id)

    def agent(task):
        return my_agent.run(task, tools=fixture.tools, log=log)

    return Session(
        agent=agent,
        recorder=Recorder(
            read_state=fixture.snapshot,
            read_trace=log.as_evalu8_trace,
            read_cost_usd=log.total_usd,
        ),
        close=fixture.close,
    )

status = run_suite(
    "artifacts/v1", "artifacts/new-run", factory,
    role="candidate", revision="commit-abc123", environment="calendar-v1",
    expected_hash=approved_dataset_hash,
)
```

The agent accepts one JSON object and returns JSON. The recorder needs an independent state reader for transitions. `read_trace` returns `Trace(events=[...], complete=True)` only if all events were captured. State readers and journal factories are synchronous. For async applications the individual `Recorder.arecord` API remains available. See [capture semantics and timeout cases](recording.md).

Choose revision and environment aliases that pin the prompt, model, tool schema, fixture and runtime constraints you actually used. The environment must match across the two journals. Evalu8 compares the supplied declarations and cannot attest to a remote provider configuration. Use dedicated test infrastructure. The journal provides no sandbox or application authorization.

### Recover without replaying a write

Use a local disk, one writer and one directory per role and version. `run_suite(..., max_attempts=10)` lets a job stop after ten new attempts. Resume with the same arguments and `resume=True`. Successful and failed observations are both retained. In the starter, use `python run.py baseline artifacts/base --snapshot artifacts/v1 --resume`.

```bash
evalu8 runs status artifacts/base
```

| Status | Operator decision |
| --- | --- |
| Completed | Inspect the recorded outcome. Resume skips this trial even if the agent failed. |
| Remaining | This job never reserved the trial. Resume can start it. |
| Pending | The process stopped after reserving the attempt. It may have performed a write. Stop the original worker and reconcile against the tool log using the attempt ID. |

When a trusted observer can reconstruct a pending trial, save exactly one [Attempt](release-checks.md) JSON object. Include its original case ID, group, input, trial, response or null, verified state and trace, applicable measurements and error status. Keep the independent evidence with the operator. Replace `ATTEMPT_ID` below with the value from status.

```bash
evalu8 runs reconcile artifacts/v1 artifacts/base ATTEMPT_ID observation.json --reviewer reviewer-1
```

This records a decision once. It does not invoke the agent. The reviewer name is a local attribution, not authentication. If evidence is unavailable, leave the run pending or preserve an honest incomplete record. Never assume a missing response proves no write happened. To repeat an experiment, reset the system independently and use a new run directory. The journal cannot make external writes exactly once. Do not reconcile while another process still owns the attempt.

## Use existing recordings

From the repository root, run the refund example without connecting an agent.

```bash
evalu8 dataset build examples/refunds/policy.json artifacts/refunds
evalu8 check artifacts/refunds examples/refunds/baseline.jsonl examples/refunds/candidate.jsonl artifacts/refund-report
```

The release blocks even as total success improves. Here `check` verifies case identity, grouping, input, trial coverage and evidence. Separate JSONL files lack journal provenance and the report marks their environment unverified. To get private JSONL from a completed test journal, run `evalu8 runs export RUN_DIR output.jsonl`.

### Reading the decision

| Artifact | Use |
| --- | --- |
| `report.html` | Open locally and search by case or check. Filter evidence, blocked checks, fixes and persistent failures. No external assets are requested. |
| `release.json` | Machine-readable gate, dataset and run hashes, paired outcomes, evidence readiness and tag summaries |
| `summary.md` | Human-readable CI job summary |
| `junit.xml` | One aggregate policy test plus affected case/trial tests. An evidence gap is an error. A blocked requirement is a failure. Test count is not dataset size. |

Exit 0 indicates the configured comparison passed, 1 a blocked comparison, 2 invalid or incomparable inputs. An unfinished journal must be resolved before comparison. Missing rows in an external JSONL recording produce an evidence block. Findings are at check level. A paired fix requires the entire attempt to go from observed failure to all checks passing. Unknown pairs are excluded from fixes and regressions. A newly broken critical check can block even if a different check was already failing. A family succeeds only if every included variant and trial passes. Tag slices overlap and family counts in each slice refer only to the included records.

### Use the decision in CI

Run the following Bash step after installing Evalu8 and generating both journals in a trusted job. Pin the dataset digest outside the candidate's branch. Preserve the command status even when appending the report. Use a fresh report directory on every job.

```bash
set -eu
: "${EVALU8_DATASET_HASH:?Supply the approved digest}"
status=0
evalu8 check artifacts/v1 artifacts/base artifacts/change artifacts/report \
  --expected-hash "$EVALU8_DATASET_HASH" || status=$?
if [ -f artifacts/report/summary.md ] && [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  cat artifacts/report/summary.md >> "$GITHUB_STEP_SUMMARY"
fi
exit "$status"
```

Publish only the four report files after reviewing identifiers and tags. Never upload journals, snapshots, annotation pages or raw cases with public CI artifacts. The repository's [workflow](../.github/workflows/ci.yml) runs installed-package checks outside the checkout and publishes synthetic reports.

## Case datasets

For judge evaluation, start with one `EvalCase` per JSONL line. Include `id`, `group_id`, `input` and `output`. Optional fields are `tool_trace`, `final_state` and `split`. Use opaque alphanumeric IDs with dots, underscores or dashes, up to 96 characters. Previously labeled splits are honored. Use `evalu8 import-records` to map another schema first. Its default split is test, so set intentional splits before building a development collection.

```bash
evalu8 dataset build cases.jsonl artifacts/cases --lineage origins.jsonl
evalu8 dataset audit-sample artifacts/cases artifacts/audit.jsonl --seed 41
```

Alternatively, from a journal created by the booking demo, select one attempt per incident family directly.

```bash
evalu8 runs review booking/artifacts/demo/snapshot booking/artifacts/demo/duplicate artifacts/audit.jsonl --seed 41 --include-before
```

Choose one route and a fresh output file. Lock the seed **before** looking at outcomes. Both sampling routes select one example per family. For journals the sampling unit within each family is a case/trial pair. The journal path requires sufficient evidence. It stops on an assigned execution error or incomplete trace. Resolve the evidence rather than changing the seed until errors disappear.

Use this same file for all judge submissions and [blinded human review](judge-audit.md). The single booking case is a plumbing check. It cannot qualify a judge. For [instruction experiments](feedback.md), use the original snapshot to validate source isolation. Keep test answers out of the agent's context.
