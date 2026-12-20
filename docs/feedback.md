# From a failed judgment to the next candidate

The two editors have different jobs. The rubric editor sees labeled discovery mistakes. The coach sees development runs scored under the frozen rubric. Neither receives the held-out tasks through its request. A candidate runs with one staged Markdown file and the current task input.

## Reproduce the offline example

From an installed checkout, use new output paths for every experiment.

```bash
evalu8 feedback demo artifacts/inventory
evalu8 feedback schema
```

The demo writes `plan.json` and a baseline `SKILL.md`. The run directory contains the observations below.

| Check | Original | Revised | What changed |
| --- | ---: | ---: | --- |
| Discovery labels matched | 0/2 | 2/2 | Stock on hand includes units already reserved. |
| Reserved control labels matched | 1/3 | 3/3 | The revised rule recognizes a correct answer and rejects a wrong one on a different input. |
| Development tasks passed | 1/3 | 3/3 | The candidate subtracts reserved units once. |
| Held-out tasks passed | 1/4 | 4/4 | No previously passing task failed. |

These are scripted checks. The two judges use the same implementation with different rules. The example agent recognizes a predefined procedure. Three reserved judgments cover two distinct inventory inputs. No model was trained or benchmarked.

Read `run/discovery-before.json`, `run/revision.json`, `run/reserved-before.json`, `run/skill/audit.json`, `run/skill/change.diff` and `run/result.json` in order. Compare the hashes in the baseline and candidate submissions to `rubric_frozen`. The resulting skill section reads as follows.

```markdown
<!-- agent-eval:start -->
### Objective
How many units are available to promise?

### Acceptance rule
Available units equal on-hand units minus reserved units.

### Procedure
Subtract the reserved quantity once before returning the available count.
<!-- agent-eval:end -->
```

## Connect an agent

1. Use the generated plan and schema as templates. Give every case a unique ID. Group variants of the same input. Include both pass and fail labels in each of `discovery` and `controls`. Both use the kit's discovery split, with separate inputs and groups. Only the first collection can reach the rubric editor.
2. Put independent tasks in `tasks` with `development` or `test` splits. Each has input, canonical expected output and optional independently collected final state. Use one scoped criterion. The judge sees final state but never receives the expected-output field. Keep labels and hints out of IDs, input and traces.
3. Mark one editable region in a UTF-8 Markdown file using the comments above. Keep permissions, front matter, tool restrictions and fixed rules outside it. Use a copy or a dedicated test checkout.
4. Replace the four functions in the [example worker](../examples/feedback_worker.py) with trusted adapters. Each process accepts one JSON object on stdin and writes one JSON object to stdout. The CLI accepts an argument array for each role. Absolute script paths work in temporary working directories.

| Role | Request | Return |
| --- | --- | --- |
| Judge | One observed case, one criterion, schema version and output schema | Case ID, criterion ID, verdict, rationale and optional evidence |
| Rubric editor | Original rubric, discovery cases, expected and predicted discovery verdicts | Hypothesis and complete revised rubric with the same rubric and criterion IDs, changed criterion text and a new version |
| Agent | Input and the name of a staged instruction file | JSON output, `loaded_sha256` of the file bytes read, optional tool trace |
| Coach | Current document, editable text, frozen criterion and development examples with results, expected outputs and rationales | Hypothesis and replacement procedure in `instructions` |

Run the same inventory exercise through separate processes with PowerShell 7.3 or later.

```powershell
$python = (Get-Command python).Source
$worker = (Resolve-Path examples/feedback_worker.py).Path
$adapterArgs = foreach ($role in @("agent", "judge", "revise", "coach")) {
    "--$role-command"
    ConvertTo-Json -Compress -InputObject @($python, $worker, $role)
}
evalu8 feedback run artifacts/inventory/plan.json artifacts/inventory/SKILL.md artifacts/run-01 @adapterArgs
```

Or use the same commands from Python on any platform.

```python
import json
import subprocess
import sys
from pathlib import Path

worker = str(Path("examples/feedback_worker.py").resolve())
args = [sys.executable, "-m", "evalu8.cli", "feedback", "run",
        "artifacts/inventory/plan.json", "artifacts/inventory/SKILL.md", "artifacts/run-02"]
for role in ("agent", "judge", "revise", "coach"):
    args.extend([f"--{role}-command", json.dumps([sys.executable, worker, role])])
subprocess.run(args, check=True)
```

For embedded use, call `evalu8.cycle` with the four Python adapters and a configuration dictionary that identifies their versions. See [the in-process example](../src/evalu8/inventory.py). Keep the judge stateless across calls. A revised rubric can only change judgments if the judge actually uses its text.

## Decisions and next runs

- **blocked** indicates missing or incorrect controls, a judge that disagrees with the exact reference, an inconsistent file or an adapter failure. Investigate before changing the agent.
- **no_change** means every development attempt passed. The loop skips the proposal and test tasks.
- **reject** means a split had a regression or no fixes. A development rejection stops before test execution.
- **review** means both splits improved with zero observed regressions. Inspect the diff for permissions, answer copying, private data and conflicts. The source file remains unchanged.

After review, export a new directory. For the next run, supply that directory as the target in place of the original file.

```powershell
evalu8 feedback export artifacts/run-01 artifacts/versions/v2
evalu8 feedback run fresh-plan.json artifacts/versions/v2 artifacts/run-03 @adapterArgs
```

The exported directory contains only the revised Markdown, `rubric.json` and `manifest.json`. The next cycle loads this pair as its baseline. Provide the same rubric and criterion IDs in your new plan. The stored rubric supersedes the plan's text. Use fresh reserved controls and test groups with new inputs. Prior inputs and group IDs are tracked by digest within that lineage. This checks exact reuse, not paraphrases or unrelated branches. Keep the original pair to roll back. For a single-file update, the separate `evalu8 improve apply TARGET RUN/skill` and `evalu8 improve rollback TARGET RUN/skill` commands check the target and file hashes. They only update Markdown.

## Cross-grade saved outputs

The offline inventory demo now includes a second grading pass. Run `evalu8 feedback demo artifacts/stock`. Read `artifacts/stock/run/cross-grade.md` beside `cross-grade.json`.

For your own adapters add `--cross-grade` to the `feedback run` command. A run with a changed rubric that reaches `review` already contains baseline and candidate outputs graded under the revised rule. Evalu8 checks each saved batch against the frozen rubric, input and task identities. It reuses the same judge implementation with the original rule on those exact outputs. This adds judge calls only. If the rubric was unchanged, the report records a skip. An incomplete or nonbinary replay blocks the requested experiment. Experiments that stop early do not open additional test cases.

The report counts approvals, wrong approvals and wrong rejections relative to the authored exact answers. `candidate_minus_baseline` is a difference in counts within a split. `direction_changed` means one rubric showed a positive candidate gain and the other did not. A reversal is a reason to inspect the original grading rule. It cannot establish that an LLM grader is generally trustworthy. Hold the model configuration fixed and repeat unstable graders. The [separate four-arm intervention study](workflow.md#first-comparative-study) would vary how the skill is written.

### Protect the feedback partitions

Optionally pass `--snapshot PATH --expected-hash HASH` from [a frozen dataset](developer-guide.md#attach-origins-splits-and-tags). Every feedback row must match a snapshot member by ID, input, group and split. The original control convention places both editor and reserved examples in discovery. The binder checks them as separate roles and also checks development and test. A shared family across roles or a previously seen reserved or test family stops the run before adapter calls. A snapshot binds identity and membership. Expected answers and evaluation controls are still authored separately in the plan.

A version exported after a snapshot-bound run requires a snapshot on continuation. Use `--previous` when building its successor so history covers prior inputs and aliases. Preserve each earlier snapshot, protect the digest separately and use fresh controls and held-out tasks. Local history cannot detect an unrelated lineage that changes every identifier and paraphrases inputs.

## Operating limits

- One rubric revision and one candidate per run. With D discovery controls, R reserved controls, N tasks and T trials, the worst-case budget is `2 × (D + R) + 4 × N × T + 2` adapter calls. With `--cross-grade` replace 4 by 6. The inventory demo reserves 54 calls at one trial. Calls inside a provider adapter, tokens and external spend are outside this bound.
- The general runner accepts multiple criteria. This experiment deliberately keeps one criterion aligned with an exact JSON reference. A judge abstention on a task blocks the experiment. For creative or ambiguous answers, use independent review before treating a difference as a defect.
- Feedback adapters run with a reduced environment and fresh working folders. They retain ordinary host access. Use trusted programs, mock external writes and isolate untrusted agents. Never put credentials into command arguments or plans.
- Treat proposed instructions as untrusted. The example stages and executes the candidate before final review. Use a restricted worker with no irreversible tools. The marker boundary limits edited bytes and cannot enforce runtime policy.
- Keep the full run directory private. It includes labels, task inputs, outputs and instructions. The exported pair excludes raw examples by construction but proposed text may still quote them. Review it before reuse. Hash checks detect accidental edits in a trusted, single-writer workspace.
