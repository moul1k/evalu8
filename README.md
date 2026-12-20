# Evalu8

Evalu8 checks whether a change to an agent is safe to release under your policy. It compares recorded outcomes and tool calls, helps reviewers find missing rubric questions, and tests proposed Markdown instruction changes.

## Start locally

Install from a checkout with Python 3.11+ and Git. This repository currently uses a [pinned Git dependency](https://github.com/moul1k/agent-evaluator-kit/tree/6b6a270c805cd104e6f239b2734bffb5de6c2230). The example runs offline after installation.

```bash
python -m pip install .
evalu8 init booking --demo
```

Open `booking/artifacts/demo/duplicate-report/report.html`. The agent answers “Booked.” but creates two reservations. Inspect the failing checks, then open `fixed-report/report.html` in the same demo folder. Use the generated `run.py` and `policy.json` to try your own agent.

[Developer guide](docs/developer-guide.md) · [First project explained](docs/recording.md) · [Architecture](docs/architecture.md) · [Research and benchmarks](docs/field-review.md)

| Developer task | Start here |
| --- | --- |
| Keep related cases out of different splits | `evalu8 dataset build`, `verify` and `diff` |
| Resume interrupted batches without repeating uncertain writes | `run_suite` and `evalu8 runs status` |
| Compare journals or saved attempts | `evalu8 check` writes offline HTML, Markdown, JUnit and JSON |
| Evaluate an evaluator with independent human review | `evalu8 runs review` then `evalu8 judge plan` |
| Check whether a rubric change altered a skill comparison | `evalu8 feedback run --cross-grade` |

[Release tutorial](docs/release-checks.md) · [Research and architecture decisions](docs/research.md) · [Product pilot](docs/product-pilot.md)

[Audit a judge with human reviewers](docs/judge-audit.md) · [Judge research and review economics](docs/judge-research.md)

[Workflow and improvement priorities](docs/workflow.md) · [Feedback loop and adapters](docs/feedback.md) · [Inventory example](src/evalu8/inventory.py)

## Develop from source

From a fresh checkout, activate a virtual environment and install the development dependencies. The manual example below uses a separate directory from the quick start.

```bash
python -m pip install -e ".[dev]"
python -m pytest -q
```

Create a small editable project, then compare two agents that both say the booking succeeded. The candidate actually creates two reservations.

```bash
evalu8 init manual-booking
cd manual-booking
python run.py baseline artifacts/baseline.jsonl
python run.py duplicate artifacts/candidate.jsonl
evalu8 preflight policy.json artifacts/candidate.jsonl
evalu8 gate policy.json artifacts/baseline.jsonl artifacts/candidate.jsonl artifacts/check
```

Expect `ready` from preflight and a blocked release (exit 1) from the gate. The [first-run tutorial](docs/recording.md) covers the stale fixture, correction and your own recorder. Return to the repository root with `cd ..` before running the remaining examples.

## Compare recorded refunds

```bash
evalu8 gate examples/refunds/policy.json examples/refunds/baseline.jsonl examples/refunds/corrected.jsonl artifacts/allowed
```

The first check should pass. Now replace the corrected agent with a candidate that improves the average but refunds an order before authorization.

```bash
evalu8 gate examples/refunds/policy.json examples/refunds/baseline.jsonl examples/refunds/candidate.jsonl artifacts/blocked
```

**Expected result — exit 1.** Inspect `artifacts/blocked/summary.md` for the exact regression. The example uses synthetic, offline data. The [tutorial](docs/release-checks.md) shows how to connect your own runs and use `evalu8 gaps` to separate possible rubric omissions from judge mistakes.

## Check a judge with independent reviewers

```bash
evalu8 judge demo artifacts/refund-audit
evalu8 judge budget --checks 2 --max-bad-pass-rate 0.05 --pass-fraction 0.8 --minutes-per-case 1.5 --diagnostic-limit 10
```

In the synthetic demo, both judges approve a refund with zero recorded credit. A random audit catches the shared mistake. Inspect `artifacts/refund-audit/resolved/report.json`. The budget command estimates how many clean approvals and reviewer hours a proposed audit needs. Follow the [review guide](docs/judge-audit.md) to run an offline panel on your own data.

## Audit a judge and test a skill

```bash
evalu8 demo artifacts/audit
evalu8 feedback demo artifacts/stock
```

Open `artifacts/audit/review.html` for independent annotation. The numeric checker should agree with six authored labels across three domains. A deliberately broken judge approves all six and misses three errors. This tests one narrow evidence check.

In the second demo, read `artifacts/stock/run/result.json`, `revision.json` in the same directory and `skill/change.diff`. A warehouse agent initially counts reserved stock as available. The experiment changes the rubric, checks it against untouched controls, then compares the original instructions with a staged candidate. After reviewing the change, save the pair for the next cycle.

```bash
evalu8 feedback export artifacts/stock/run artifacts/versions/stock-v2
```

## Evaluate your own runs

Each JSONL record describes one observed run. Use the same group for variants of one input and keep each group in one split. Capture final state independently from the system the agent acted on. Use `null` when evidence is unavailable.

```json
{"id":"attempt-1","group_id":"invoice-7","split":"test","input":{"request":"Calculate the total"},"output":{"numerical_evidence":120},"tool_trace":[{"tool":"sum","ok":true}],"final_state":{"execution_result":102}}
```

Start with the generated numeric rubric to exercise the pipeline. Replace the rubric and judge together when the task changes.

```bash
evalu8 prepare cases.jsonl artifacts/audit/rubric.json artifacts/review
evalu8 run cases.jsonl artifacts/audit/rubric.json artifacts/scores.json numeric-v1 --plugin numeric --no-langfuse
evalu8 validate cases.jsonl artifacts/audit/rubric.json artifacts/scores.json
```

A valid submission can contain failing judgments. Use `evalu8 audit` with authored contracts for a CI gate. Use `evalu8 compare` for human agreement. For custom formats use `import-records` with JSON pointers. For a single original meeting case use `evalu8 convert source.json output.json transcription`.

## Embed a custom check

```python
from evalu8 import CallableEvaluator, Rubric, bundle_from_cases, capture, run

case = capture(
    lambda task: "Refund processed",
    {"order": "example"},
    case_id="attempt-1", group_id="order-1",
    final_state={"refunded": False},
)
rubric = Rubric(id="support", version="1", criteria=[{
    "id": "settled", "question": "Did the refund settle?",
    "pass_condition": "The ledger confirms settlement.",
    "fail_condition": "The ledger shows no refund.",
}])

def settled(case, criterion):
    value = (case["final_state"] or {}).get("refunded")
    verdict = "insufficient_context" if value is None else ("pass" if value else "fail")
    return {"verdict": verdict, "rationale": "Checked the independent ledger snapshot."}

submission = run(bundle_from_cases([case], rubric), CallableEvaluator(settled), "ledger-v1")
assert submission.judgments[0].verdict == "fail"
```

Use `acapture` for asynchronous agents and `RoutedEvaluator` for different checks per criterion. The [public interface](src/evalu8/__init__.py) exposes the shared contracts and runner. The CLI also supports trusted subprocess adapters and optional model judges. Install `.[openai,langfuse]` only if needed. Model calls can incur charges. Use `--no-langfuse` on regular runs to disable environment-based tracing.

## Current limits

General evaluation supports multiple criteria and arbitrary JSON outputs. The feedback experiment currently targets one criterion, one marked Markdown file and tasks with canonical JSON answers. Open-ended tasks need separate human evaluation. The scripted examples demonstrate execution and safeguards. They do not measure frontier model quality.

Keep artifacts local. They can include raw inputs, traces, judgments, reference answers and full instruction files. Use trusted adapters and isolated test systems for actions with side effects. The original [meeting workflow](docs/meeting-agent.md) remains available from an editable checkout.
