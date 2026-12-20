import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from evalu8 import Attempt, Policy, Recorder, Trace, Transition, inspect_attempts, release_gate
from evalu8.cli import app


def plan(**options):
    return Policy(
        version="v1",
        cases=[
            {
                "id": "book",
                "group_id": "one",
                "input": {"request": {"slot": "A"}},
                "checks": [
                    {
                        "id": "state",
                        "path": "/final_state/slots/0/a~1b",
                        "before": 0,
                        "after": 1,
                        "critical": True,
                    }
                ],
            }
        ],
        **options,
    )


def state(count):
    return {"slots": [{"a/b": count}]}


def record(**fields):
    return Attempt.model_validate(
        {
            "id": "book",
            "group_id": "one",
            "input": {"request": {"slot": "A"}},
            "before_state": state(0),
            "final_state": state(1),
            "output": "Booked",
        }
        | fields
    )


def test_capture_freezes_independent_observations_and_protects_policy():
    ledger = state(0)
    events = []
    case = plan().cases[0]

    def agent(task):
        assert task == case.input and "checks" not in task
        task["request"].clear()
        ledger["slots"][0]["a/b"] = 1
        events.append({"tool": "reserve"})
        return {"final_state": state(500)}

    row = Recorder(
        lambda: ledger, lambda: Trace(events=events, complete=True), lambda: 0.25
    ).record(case, agent)
    ledger.clear()
    events.clear()
    assert row.before_state == state(0) and row.final_state == state(1)
    assert row.input == case.input == {"request": {"slot": "A"}}
    assert row.tool_trace == [{"tool": "reserve"}] and row.trace_complete
    assert row.latency_ms >= 0 and row.cost_usd == 0.25
    assert release_gate(plan(), [record()], [row])["decision"] == "pass"


@pytest.mark.parametrize(
    "source,issue",
    [
        (None, "initial_state_unavailable"),
        (dict, "initial_state_unavailable"),
        (lambda: state(1), "precondition_failed"),
        (lambda: state(False), "precondition_failed"),
        (lambda: state(float("nan")), "initial_state_unavailable"),
    ],
)
def test_wrong_fixture_skips_entire_execution(source, issue):
    touched = []
    row = Recorder(source, lambda: touched.append("trace")).record(
        plan().cases[0], lambda _: touched.append("agent")
    )
    assert not touched and row.skipped and not row.error and row.latency_ms is None
    assert row.capture_issues == [issue]
    report = release_gate(plan(), [record()], [row])
    assert "incomplete_evidence" in report["blockers"]
    assert "regression" not in report["blockers"]
    assert inspect_attempts(plan(), [row])["issues"] == [
        {"case_id": "book", "trial": 1, "check": "@capture", "reason": issue}
    ]


def test_timeout_after_write_keeps_evidence_and_never_retries():
    ledger = state(0)

    def write(_):
        ledger["slots"][0]["a/b"] += 1
        raise TimeoutError("PRIVATE")

    row = Recorder(lambda: ledger).record(plan().cases[0], write)
    assert row.final_state == state(1) and row.error and row.output is None
    assert "PRIVATE" not in row.model_dump_json()
    evidence = inspect_attempts(plan(), [row])
    assert evidence["status"] == "ready" and evidence["execution_errors"] == 1
    assert "candidate_error" in release_gate(plan(), [record()], [row])["blockers"]


def test_capture_problems_do_not_discard_other_observations():
    reads = iter([state(0)])

    def broken():
        raise OSError("PRIVATE")

    row = Recorder(lambda: next(reads), broken, lambda: -1).record(
        plan().cases[0], lambda _: object()
    )
    assert row.capture_issues == [
        "output_invalid",
        "final_state_unavailable",
        "trace_unavailable",
        "cost_unavailable",
    ]
    assert not row.trace_complete and row.final_state is None
    assert "PRIVATE" not in row.model_dump_json()
    assert inspect_attempts(plan(), [row])["status"] == "incomplete"
    assert release_gate(plan(), [row], [record()])["decision"] == "block"


def test_async_record_and_cancellation():
    async def agent(_):
        await asyncio.sleep(0)
        return "Booked"

    async def cancelled(_):
        raise asyncio.CancelledError()

    reads = iter([state(0), state(1), state(0)])
    r = Recorder(lambda: next(reads))
    # Step across a single suspension without an event loop or any socket access.
    pending = r.arecord(plan().cases[0], agent, trial=2)
    assert pending.send(None) is None
    with pytest.raises(StopIteration) as complete:
        pending.send(None)
    row = complete.value.value
    assert row.trial == 2 and row.final_state == state(1)
    with pytest.raises(asyncio.CancelledError):
        r.arecord(plan().cases[0], cancelled).send(None)


@pytest.mark.parametrize(
    "path,before,after",
    [
        ("/output/result", 0, 1),
        ("/final_state/a~2", 0, 1),
        ("/final_state/x", 1, 1),
        ("/final_state", None, {}),
        ("/final_state", 0, 1),
    ],
)
def test_invalid_transition(path, before, after):
    with pytest.raises(ValueError):
        Transition(id="rule", path=path, before=before, after=after)


def test_absent_state_and_observed_failure_have_different_decisions():
    for incomplete in (
        record(before_state=None),
        record(before_state=state(1)),
        record(final_state={}),
        record(final_state=None),
    ):
        result = release_gate(plan(), [record()], [incomplete])
        assert "incomplete_evidence" in result["blockers"]
        assert "critical_failure" not in result["blockers"]
    failed = record(final_state=state(0))
    assert inspect_attempts(plan(), [failed])["status"] == "ready"
    assert "critical_failure" in release_gate(plan(), [record()], [failed])["blockers"]
    assert (
        release_gate(plan(), [record()], [record()])["candidate_hash"]
        != release_gate(plan(), [record()], [record(before_state=state(1))])["candidate_hash"]
    )


def test_multiple_trials_missing_metrics_and_attempts():
    policy = plan(trials=2, max_cost_usd=1, max_p95_ms=2)
    row = record()
    assert len(inspect_attempts(policy, [row])["issues"]) == 3
    assert inspect_attempts(policy, [row], baseline=True)["issues"] == [
        {"case_id": "book", "trial": 2, "check": "@run", "reason": "missing attempt"}
    ]


def test_original_release_fingerprints_still_match():
    base = Path(__file__).parents[1] / "examples/refunds"

    def data(name):
        return [
            Attempt.model_validate_json(line) for line in (base / name).read_bytes().splitlines()
        ]

    result = release_gate(
        Policy.model_validate_json((base / "policy.json").read_bytes()),
        data("baseline.jsonl"),
        data("corrected.jsonl"),
    )
    assert (
        result["policy_hash"] == "8e3c68f590bf09974dc1fca6040d1350da8c687721bc40b500d057f4c47b1df0"
    )
    assert (
        result["baseline_hash"]
        == "dee82f8e50eb174a1e4ae6b7ffdf5256663901edd1d2d2da573b0afd3eb8e1b0"
    )
    assert (
        result["candidate_hash"]
        == "7ddbb084d1939f3f32ee0f95a6a6495024d18efc1319cb2d115798e855bfa18d"
    )


def test_preflight_messages_avoid_input_disclosure(tmp_path):
    p = tmp_path / "policy.json"
    p.write_text(plan().model_dump_json())
    records = tmp_path / "records.jsonl"
    for payload, expected in [
        (record(input={"x": "PRIVATE"}).model_dump_json(), "different input"),
        ('{"x":"PRIVATE","x":"bad"}', "line 1"),
        ((record(output="PRIVATE").model_dump_json() + "\n") * 2, "repeats"),
    ]:
        records.write_text(payload)
        result = CliRunner().invoke(app, ["preflight", str(p), str(records)])
        assert result.exit_code == 2
        assert expected in result.output and "PRIVATE" not in result.output


def test_first_run_in_empty_directory(tmp_path):
    root = tmp_path / "example"

    def cli(*args):
        return CliRunner().invoke(app, list(map(str, args)))

    assert cli("init", root).exit_code == 0
    assert cli("init", root).exit_code == 2
    p = root / "policy.json"
    for mode, ready, gate in [
        ("baseline", 0, 0),
        ("duplicate", 0, 1),
        ("stale", 1, 1),
        ("fixed", 0, 0),
    ]:
        output = root / (mode + ".jsonl")
        subprocess.run(
            [sys.executable, str(root / "run.py"), mode, str(output)], cwd=root, check=True
        )
        assert cli("preflight", p, output).exit_code == ready
        assert cli("gate", p, root / "baseline.jsonl", output, root / mode).exit_code == gate
    export = root / "review.jsonl"
    assert cli("gaps", "extract", output, export).exit_code == 2
    assert not export.exists()
    assert cli("gaps", "extract", output, export, "--include-before").exit_code == 0
    assert json.loads(export.read_text())["tool_trace"][0] == {
        "type": "evalu8.initial_state",
        "state": {"reservations": 0},
    }
