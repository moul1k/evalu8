import json
from pathlib import Path

import pytest
from agent_eval.skill_patch import promote
from typer.testing import CliRunner

from evalu8 import FeedbackPlan, cycle, export_pair
from evalu8 import inventory as stock
from evalu8.cli import app


def test_tool_claim_and_final_state_are_scored_separately():
    from evalu8 import CallableEvaluator, RoutedEvaluator, Rubric, bundle_from_cases, capture, run

    cases = [
        capture(
            lambda _: "Refund processed",
            {"order": "x"},
            case_id=cid,
            group_id="refund",
            tool_trace=[{"tool": "refund", "status": "requested"}],
            final_state=state,
        )
        for cid, state in [
            ("written", {"refunded": True}),
            ("failed", {"refunded": False}),
            ("lost", None),
        ]
    ]
    rubric = Rubric(
        id="support",
        version="1",
        criteria=[
            {
                "id": "claim",
                "question": "Was success claimed?",
                "pass_condition": "Yes",
                "fail_condition": "No",
            },
            {
                "id": "state",
                "question": "Did the refund settle?",
                "pass_condition": "Yes",
                "fail_condition": "No",
            },
        ],
    )

    def settled(case, _):
        if case["final_state"] is None:
            return {"verdict": "insufficient_context", "rationale": "No ledger snapshot"}
        return {
            "verdict": "pass" if case["final_state"]["refunded"] else "fail",
            "rationale": "Checked ledger",
        }

    judge = RoutedEvaluator(
        {
            "claim": CallableEvaluator(
                lambda c, _: {
                    "verdict": "pass" if c["output"] == "Refund processed" else "fail",
                    "rationale": "Read message",
                }
            ),
            "state": CallableEvaluator(settled),
        }
    )
    result = run(bundle_from_cases(cases, rubric), judge, "refund-v1")
    assert [j.verdict for j in result.judgments] == [
        "pass",
        "pass",
        "pass",
        "fail",
        "pass",
        "insufficient_context",
    ]


def exercise(root, *, target=None, design=None, name="run", **overrides):
    if target is None:
        target = root / "AGENTS.md"
        target.write_text(stock.ORIGINAL, encoding="utf-8")
    options = {
        "agent": stock.agent,
        "judge": stock.Judge(),
        "revise": stock.revise,
        "coach": stock.coach,
        "configuration": {"judge": {"version": 1}},
    }
    return cycle(design or stock.plan(), target, root / name, **(options | overrides))


def test_frozen_rubric_and_separate_editor_inputs(tmp_path):
    discovery, development = [], []

    def revise(data):
        discovery.append(json.dumps(data))
        return stock.revise(data)

    def coach(data):
        development.extend(row["input"] for row in data["examples"])
        return stock.coach(data)

    info = exercise(tmp_path, revise=revise, coach=coach, trials=2)
    assert info["decision"] == "review"
    assert info["calls"] == info["call_limit"] == 68
    assert info["reserved_before"]["false_acceptances"] == 1
    assert info["reserved_frozen"]["match_rate"] == 1
    assert info["splits"]["test"]["candidate_passes"] == 8
    assert (
        len(discovery) == 1 and "control-a" not in discovery[0] and "test-some" not in discovery[0]
    )
    assert len(development) == 6
    assert all(
        row in [t.input for t in stock.plan().tasks if t.split == "development"]
        for row in development
    )
    skill = tmp_path / "run/skill"
    for split in ["development", "test"]:
        for variant in ["baseline", "candidate"]:
            record = json.loads((skill / f"{split}-{variant}-1.json").read_bytes())
            assert record["rubric_hash"] == info["rubric_frozen"]
    target = tmp_path / "AGENTS.md"
    original = target.read_bytes()
    assert original.decode().splitlines() == stock.ORIGINAL.splitlines()
    promote(target, skill)
    assert stock.PROCEDURE in target.read_text()
    promote(target, skill, rollback=True)
    assert target.read_bytes() == original


def test_no_contamination_between_partitions():
    plan = stock.plan()
    plan.controls[-1].case.input = plan.discovery[0].case.input
    with pytest.raises(ValueError, match="overlap"):
        FeedbackPlan.model_validate(plan.model_dump())
    plan = stock.plan()
    plan.tasks[-1].input = plan.tasks[0].input
    with pytest.raises(ValueError, match="cross splits"):
        FeedbackPlan.model_validate(plan.model_dump())


def test_reserved_control_failure_stops_agent(tmp_path):
    class Overfit(stock.Judge):
        def evaluate(self, case, criterion):
            result = super().evaluate(case, criterion)
            if case.id == "control-b":
                result.verdict = "pass"
            return result

    def forbidden(*args):
        pytest.fail("agent invoked before control gate")

    result = exercise(tmp_path, judge=Overfit(), agent=forbidden)
    assert result["decision"] == "blocked"
    assert result["reserved_frozen"]["false_acceptances"] == 1
    with pytest.raises(ValueError):
        export_pair(tmp_path / "run", tmp_path / "pair")


def test_cannot_swap_the_criterion(tmp_path):
    def replace(data):
        change = stock.revise(data)
        change["rubric"]["criteria"][0]["id"] = "easier"
        return change

    assert exercise(tmp_path, revise=replace)["decision"] == "blocked"
    assert not (tmp_path / "run/skill").exists()


def test_regression_blocks_test_even_when_total_improves(tmp_path):
    def agent(path, task):
        result = stock.agent(path, task)
        if stock.PROCEDURE in path.read_text() and task["reserved"] == 0:
            result.output = -1
        return result

    info = exercise(tmp_path, agent=agent)
    assert info["decision"] == "reject"
    assert info["splits"]["development"]["candidate_passes"] == 2
    assert "test" not in info["splits"]
    assert not list((tmp_path / "run/skill").glob("test-*.json"))


def test_agent_must_load_the_candidate(tmp_path):
    def agent(path, task):
        result = stock.agent(path, task)
        result.loaded_sha256 = "wrong"
        return result

    assert exercise(tmp_path, agent=agent)["decision"] == "blocked"


def test_bad_judge_is_redacted(tmp_path):
    class Broken:
        def evaluate(self, *_):
            raise RuntimeError("private-input-sentinel")

    info = exercise(tmp_path, judge=Broken())
    assert info["decision"] == "blocked"
    assert all("private-input-sentinel" not in p.read_text() for p in tmp_path.rglob("*.json"))


def test_budget_checked_before_calls(tmp_path):
    with pytest.raises(ValueError, match="max_calls"):
        exercise(tmp_path, max_calls=39)
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize("file", ["frozen-rubric.json", "skill/candidate.md"])
def test_tampered_pair_not_exported(tmp_path, file):
    exercise(tmp_path)
    (tmp_path / "run" / file).write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        export_pair(tmp_path / "run", tmp_path / "v2")
    assert not (tmp_path / "v2").exists()


def test_export_and_next_cycle(tmp_path):
    runner = CliRunner()
    folder = tmp_path / "demo"
    pair = tmp_path / "pair"
    assert runner.invoke(app, ["feedback", "demo", str(folder)]).exit_code == 0
    args = ["feedback", "export", str(folder / "run"), str(pair)]
    assert runner.invoke(app, args).exit_code == 0
    assert runner.invoke(app, args).exit_code != 0
    assert sorted(p.name for p in pair.iterdir()) == ["SKILL.md", "manifest.json", "rubric.json"]
    assert stock.RULE in (pair / "SKILL.md").read_text()
    assert json.loads((pair / "rubric.json").read_bytes())["version"] == "2"
    with pytest.raises(ValueError, match="fresh"):
        exercise(tmp_path, target=pair)
    design = stock.plan()
    for row in [c.case for c in design.controls] + [t for t in design.tasks if t.split == "test"]:
        row.group_id += "-new"
        row.input["warehouse"] = "north"
    info = exercise(tmp_path, target=pair, design=design)
    assert info["decision"] == "no_change"
    assert not info["rubric_changed"]
    assert info["splits"]["development"]["baseline_passes"] == 3
    assert "test" not in info["splits"]


def test_agent_neutral_cli_and_negative_control(tmp_path):
    out = tmp_path / "audit"
    runner = CliRunner()
    assert runner.invoke(app, ["demo", str(out)]).exit_code == 0
    report = json.loads((out / "report.json").read_bytes())
    assert report["numeric"]["match_rate"] == 1
    assert report["always-pass"]["false_acceptances"] == 3
    result = runner.invoke(
        app,
        [
            "run",
            str(out / "cases.jsonl"),
            str(out / "rubric.json"),
            str(out / "run.json"),
            "local",
            "--no-langfuse",
        ],
    )
    assert result.exit_code == 0
    assert len(json.loads((out / "run.json").read_bytes())["judgments"]) == 6


def test_meeting_case_conversion(tmp_path):
    runner = CliRunner()
    source = tmp_path / "case.json"
    raw = (Path(__file__).parents[1] / "data/meta/cases.jsonl").read_text(encoding="utf-8")
    source.write_text(raw.splitlines()[0], encoding="utf-8")
    dest = tmp_path / "general.json"
    result = runner.invoke(app, ["convert", str(source), str(dest), "transcription"])
    assert result.exit_code == 0
    assert (
        json.loads(dest.read_bytes())["group_id"] == json.loads(source.read_bytes())["meeting_id"]
    )
