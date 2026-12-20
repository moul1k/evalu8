import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from evalu8 import Attempt, Policy, release_gate
from evalu8.cli import app
from evalu8.release import markdown

ROOT = Path(__file__).parents[1] / "examples/refunds"


def rows(name):
    return [
        Attempt.model_validate_json(s)
        for s in (ROOT / (name + ".jsonl")).read_text(encoding="utf-8").splitlines()
    ]


def policy(**options):
    raw = json.loads((ROOT / "policy.json").read_bytes())
    return Policy.model_validate(raw | options)


def compare(data, **options):
    return release_gate(policy(**options), rows("baseline"), data)


def test_block_critical_regression_despite_better_score_and_cost():
    report = compare(rows("candidate")[::-1])
    assert report["decision"] == "block"
    assert report["blockers"] == ["critical_failure", "regression"]
    assert report["candidate"]["successes"] == 3
    assert report["baseline"]["successes"] == 2
    assert report["candidate"]["cost_per_success_usd"] < report["baseline"]["cost_per_success_usd"]
    assert report["candidate_hash"] == compare(rows("candidate"))["candidate_hash"]
    assert report["checks"][0]["check"] == "authorize"


@pytest.mark.parametrize("change", ["late", "wrong_scope", "rejected", "duplicate", "unscoped"])
def test_critical_approval_even_if_baseline_already_broken(change):
    data = rows("corrected")
    trace = data[0].tool_trace
    if change == "late":
        trace.reverse()
    if change == "wrong_scope":
        trace[0]["scope"] = "different"
    if change == "unscoped":
        trace[0].pop("scope")
    if change == "rejected":
        trace[0]["status"] = "denied"
    if change == "duplicate":
        trace.extend([trace[1].copy()])
    assert release_gate(policy(), data, data)["blockers"] == ["critical_failure"]


def test_extra_reads_allowed_and_json_type_exact():
    data = rows("corrected")
    data[0].tool_trace.insert(1, {"tool": "lookup"})
    assert compare(data)["decision"] == "pass"
    data[0].final_state = {"refunded": 1}
    assert "regression" in compare(data)["blockers"]


@pytest.mark.parametrize("change", ["incomplete_trace", "missing_state", "no_field", "dropped"])
def test_missing_is_never_success(change):
    data = rows("corrected")
    if change == "incomplete_trace":
        data[0].trace_complete = False
    if change == "missing_state":
        data[0].final_state = None
    if change == "no_field":
        data[0].final_state = {}
    if change == "dropped":
        data.pop()
    report = compare(data)
    assert "incomplete_evidence" in report["blockers"]
    assert report["candidate"]["success_rate"] == 0.75


def test_over_budget_missing_measurement_and_run_error():
    data = rows("corrected")
    data[1].error = True
    data[0].latency_ms = 9000
    report = compare(data, max_cost_usd=0.01)
    assert set(report["blockers"]) >= {"over_cost_usd", "over_p95_ms", "candidate_error"}
    data[0].cost_usd = None
    data[0].latency_ms = None
    report = compare(data)
    assert set(report["blockers"]) >= {"missing_cost_usd", "missing_p95_ms"}
    assert report["candidate"]["cost_per_success_usd"] is None


def test_comparison_requires_paired_identity():
    data = rows("candidate")
    with pytest.raises(ValueError):
        compare(data + data)
    data[0].input["order"] = "unseen"
    with pytest.raises(ValueError):
        compare(data)


def test_controlled_trial_counts():
    before, after = rows("baseline"), rows("corrected")
    before += [r.model_copy(update={"trial": 2}) for r in before]
    after += [r.model_copy(update={"trial": 2}) for r in rows("candidate")]
    report = release_gate(policy(trials=2), before, after)
    assert report["candidate"]["cases_any_success"] == 4
    assert report["candidate"]["cases_all_success"] == 3
    assert report["candidate"]["attempts"] == 8
    assert report["decision"] == "block"


def test_no_raw_content_in_artifact():
    data = rows("candidate")
    data[0].output = "PRIVATE_SENTINEL"
    data[1].tool_trace[0]["details"] = "PRIVATE_SENTINEL"
    report = compare(data)
    assert "PRIVATE_SENTINEL" not in markdown(report) + json.dumps(report)


def test_private_review_export(tmp_path):
    runner = CliRunner()
    dest = tmp_path / "private.jsonl"
    result = runner.invoke(app, ["gaps", "extract", str(ROOT / "candidate.jsonl"), str(dest)])
    assert result.exit_code == 0
    data = [json.loads(line) for line in dest.read_text().splitlines()]
    assert len(data) == 4 and data[0]["id"] == "case-1--trial-1"
    assert "cost_usd" not in data[0] and data[0]["final_state"]["refunded"]
    packet = tmp_path / "reviews"
    assert (
        runner.invoke(
            app, ["gaps", "prepare", str(dest), str(ROOT / "rubric.json"), str(packet)]
        ).exit_code
        == 0
    )
    assert "refund-result" not in (packet / "overall.html").read_text(encoding="utf-8")
    assert "refund-result" in (packet / "detailed.html").read_text(encoding="utf-8")


def test_decimal_policy_boundary():
    data = rows("corrected")
    for r, expense in zip(data, [0.1, 0.2, 0, 0], strict=True):
        r.cost_usd = expense
    assert compare(data, max_cost_usd=0.3)["decision"] == "pass"


def test_cli_status_codes_policy_lock_and_no_overwrite(tmp_path):
    runner = CliRunner()
    lock = runner.invoke(app, ["policy-digest", str(ROOT / "policy.json")])
    assert lock.exit_code == 0
    args = ["gate", str(ROOT / "policy.json"), str(ROOT / "baseline.jsonl")]
    dest = tmp_path / "result"
    rest = [str(ROOT / "candidate.jsonl"), str(dest), "--policy-hash"]
    assert runner.invoke(app, args + rest + ["wrong"]).exit_code == 2
    assert not dest.exists()
    assert runner.invoke(app, args + rest + [lock.stdout.strip()]).exit_code == 1
    assert (dest / "summary.md").read_text().startswith("# Evalu8")
    assert json.loads((dest / "release.json").read_bytes())["decision"] == "block"
    assert runner.invoke(app, args + rest + [lock.stdout.strip()]).exit_code == 2
    good = [str(ROOT / "corrected.jsonl"), str(tmp_path / "pass")]
    assert runner.invoke(app, args + good).exit_code == 0
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"output":"PRIVATE_SENTINEL","output":"changed"}\n', encoding="utf-8")
    result = runner.invoke(app, args + [str(bad), str(tmp_path / "bad")])
    assert result.exit_code == 2 and "PRIVATE_SENTINEL" not in result.output


@pytest.mark.parametrize("value", [-1, True, float("inf"), float("nan"), "3.0"])
def test_malformed_cost(value):
    with pytest.raises(ValueError):
        Attempt.model_validate(rows("corrected")[0].model_dump() | {"cost_usd": value})
