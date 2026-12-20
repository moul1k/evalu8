import json

import pytest
from typer.testing import CliRunner

from evalu8 import build_dataset, cycle, export_pair
from evalu8 import inventory as stock
from evalu8.cli import app


def experiment(folder, **options):
    target = folder / "SKILL.md"
    target.write_text(stock.ORIGINAL)
    params = {
        "agent": stock.agent,
        "judge": stock.Judge(),
        "coach": stock.coach,
        "revise": stock.revise,
        "configuration": {"judge": {"version": 1}},
        "cross_grade": True,
    }
    return cycle(stock.plan(), target, folder / "run", **(params | options))


def freeze(folder, conflict=False):
    plan = stock.plan()
    rows = [c.case for c in plan.discovery + plan.controls] + [t.case(None) for t in plan.tasks]
    cases = folder / "cases.jsonl"
    cases.write_text("".join(row.model_dump_json() + "\n" for row in rows))
    lineage = folder / "sources.jsonl"
    lineage.write_text(
        "".join(
            json.dumps(
                {
                    "id": row.id,
                    "source_id": "sample"
                    if conflict and row.group_id == "control"
                    else row.group_id,
                }
            )
            + "\n"
            for row in rows
        )
    )
    return build_dataset(cases, folder / "snapshot", lineage=lineage)


def test_replay_matches_identical_saved_cases_without_agent_calls(tmp_path):
    calls = []

    def agent(*args):
        calls.append(1)
        return stock.agent(*args)

    snapshot = freeze(tmp_path)
    result = experiment(
        tmp_path,
        agent=agent,
        trials=2,
        snapshot=tmp_path / "snapshot",
        expected_hash=snapshot.fingerprint,
    )
    assert result["calls"] == result["call_limit"] == 96
    assert len(calls) == 28 and result["decision"] == "review"
    test = result["cross_grade"]["splits"]["test"]
    assert test["candidate_minus_baseline"] == {"original": -6, "revised": 6, "reference": 6}
    assert test["direction_changed"] and test["baseline"]["original"]["wrong_passes"] == 6
    assert (tmp_path / "run/cross-grade.md").is_file()
    assert "on_hand" not in (tmp_path / "run/cross-grade.json").read_text()
    export_pair(tmp_path / "run", tmp_path / "pair")
    assert (
        json.loads((tmp_path / "pair/manifest.json").read_text())["dataset_hash"]
        == snapshot.fingerprint
    )


def test_shared_incident_between_editor_and_controls_rejected(tmp_path):
    freeze(tmp_path, conflict=True)
    with pytest.raises(ValueError, match="crosses feedback roles"):
        experiment(tmp_path, snapshot=tmp_path / "snapshot")
    assert not (tmp_path / "run").exists()


def test_old_rubric_abstention_blocks_requested_replay(tmp_path):
    class Incomplete(stock.Judge):
        def evaluate(self, case, criterion):
            result = super().evaluate(case, criterion)
            if case.split == "test" and criterion.pass_condition != stock.RULE:
                result.verdict = "insufficient_context"
            return result

    result = experiment(tmp_path, judge=Incomplete())
    assert result["decision"] == "blocked"
    with pytest.raises(ValueError):
        export_pair(tmp_path / "run", tmp_path / "pair")


def test_replay_budget_reserved_before_calls(tmp_path):
    with pytest.raises(ValueError, match="max_calls"):
        experiment(tmp_path, max_calls=53)
    assert not (tmp_path / "run").exists()


def test_one_command_demo(tmp_path):
    folder = tmp_path / "app"
    r = CliRunner().invoke(app, ["init", str(folder), "--demo"])
    assert r.exit_code == 0, r.output
    for name, decision in [("fixed", "pass"), ("duplicate", "block")]:
        path = folder / f"artifacts/demo/{name}-report"
        assert json.loads((path / "release.json").read_text())["decision"] == decision
        assert (path / "report.html").is_file()
