import json
from datetime import UTC, datetime

import pytest
from typer.testing import CliRunner

from evalu8 import (
    EvalCase,
    Judgment,
    Rubric,
    Submission,
    analyze_gaps,
    bundle_from_cases,
    overall_bundle,
)
from evalu8.cli import app


def sample():
    cases = [
        EvalCase(id=f"r{i}", group_id=f"g{i}", input={"order": i}, output="done") for i in range(5)
    ]
    rubric = Rubric(
        id="refund",
        version="1",
        criteria=[
            {
                "id": key,
                "question": "Confidential rubric question " + key,
                "pass_condition": "Satisfied",
                "fail_condition": "Unsatisfied",
            }
            for key in ["clear", "settled"]
        ],
    )
    return bundle_from_cases(cases, rubric)


def label(bundle, name, values, kind="human"):
    return Submission(
        dataset_hash=bundle["dataset_hash"],
        rubric_hash=bundle["rubric_hash"],
        rubric_id=bundle["rubric"]["id"],
        rubric_version=bundle["rubric"]["version"],
        evaluator_id=name,
        kind=kind,
        created_at=datetime.now(UTC),
        judgments=[
            Judgment(
                case_id=case["id"],
                criterion_id=entry["id"],
                verdict=v,
                rationale="PRIVATE_SENTINEL",
            )
            for case, row in zip(bundle["cases"], values, strict=True)
            for entry, v in zip(bundle["rubric"]["criteria"], row, strict=True)
            if v
        ],
    )


def panels(bundle):
    p, f = "pass", "fail"
    overall = [
        label(overall_bundle(bundle), user, [[f], [f], [f], [p], [p]]) for user in ("A", "B")
    ]
    detailed = [
        label(bundle, user, [[p, p], [p, f], [p, None], [p, f], [p, p]]) for user in ("C", "D")
    ]
    judge = label(
        bundle, "J", [[p, p], [p, p], [None, None], [p, "insufficient_context"], [f, p]], "judge"
    )
    return overall, detailed, judge


def test_omission_is_distinct_from_bad_grade():
    bundle = sample()
    report = analyze_gaps(bundle, *panels(bundle))
    assert report["overall_failures"] == 3
    assert report["observed_failure_coverage"] == pytest.approx(1 / 3)
    assert report["max_coverage_if_unresolved_detected"] == pytest.approx(2 / 3)
    assert [r["status"] for r in report["review_queue"]] == [
        "possible_rubric_gap",
        "covered_failure",
        "scope_unresolved",
        "possible_overconstraint",
        "aligned_pass",
    ]
    assert report["judge_vs_resolved_cells"] == {
        "agreement": 5,
        "unanswered": 2,
        "false_acceptance": 1,
        "false_rejection": 1,
    }
    assert "PRIVATE_SENTINEL" not in json.dumps(report)


def test_uncertainty_never_becomes_a_gap():
    bundle = sample()
    overall, detailed, _ = panels(bundle)
    overall[0].judgments[0].verdict = "pass"
    detailed[0].judgments[3].verdict = "insufficient_context"
    report = analyze_gaps(bundle, overall, detailed)
    assert report["counts"]["overall_unresolved"] == 1
    assert report["counts"]["scope_unresolved"] == 2
    assert "possible_rubric_gap" not in report["counts"]
    assert report["judge_vs_resolved_cells"] is None
    for review in overall:
        for j in review.judgments:
            j.verdict = "pass"
    assert analyze_gaps(bundle, overall, detailed)["observed_failure_coverage"] is None


@pytest.mark.parametrize(
    "invalid", ["overlap", "duplicate", "single", "wrong_hash", "wrong_kind", "wrong_split"]
)
def test_mismatched_submissions_rejected(invalid):
    bundle = sample()
    a, b, j = panels(bundle)
    if invalid == "overlap":
        b[0].evaluator_id = " a "
    elif invalid == "duplicate":
        b[0].evaluator_id = b[1].evaluator_id
    elif invalid == "single":
        a.pop()
    elif invalid == "wrong_hash":
        j.dataset_hash = "old"
    elif invalid == "wrong_kind":
        b[0].kind = "judge"
    else:
        j.metadata["split"] = "development"
    with pytest.raises(ValueError):
        analyze_gaps(bundle, a, b, j)


def test_review_roundtrip(tmp_path):
    bundle = sample()
    cases, rubric, folder = tmp_path / "cases.jsonl", tmp_path / "rubric.json", tmp_path / "reviews"
    cases.write_text("\n".join(json.dumps(c) for c in bundle["cases"]), encoding="utf-8")
    rubric.write_text(json.dumps(bundle["rubric"]), encoding="utf-8")
    runner = CliRunner()
    args = [str(cases), str(rubric), str(folder)]
    assert runner.invoke(app, ["gaps", "prepare", *args]).exit_code == 0
    assert "Confidential rubric question" not in (folder / "overall.html").read_text(
        encoding="utf-8"
    )
    assert "Confidential rubric question" in (folder / "detailed.html").read_text(encoding="utf-8")
    a, b, j = panels(bundle)
    for sub, reviews in [("overall", a), ("detailed", b)]:
        for review in reviews:
            (folder / sub / f"{review.evaluator_id}.json").write_text(
                review.model_dump_json(), encoding="utf-8"
            )
    judge = tmp_path / "judge.json"
    judge.write_text(j.model_dump_json(), encoding="utf-8")
    output = tmp_path / "result.json"
    result = runner.invoke(app, ["gaps", "report", *args, str(output), "--judge", str(judge)])
    assert result.exit_code == 0
    assert json.loads(output.read_bytes()) == analyze_gaps(bundle, a, b, j)
    assert runner.invoke(app, ["gaps", "report", *args, str(output)]).exit_code == 2
