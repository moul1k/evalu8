import json
from datetime import UTC, datetime

import pytest
from typer.testing import CliRunner

from evalu8 import (
    EvalCase,
    JudgeAudit,
    Judgment,
    Rubric,
    Submission,
    audit_judges,
    bundle_from_cases,
)
from evalu8.cli import app
from evalu8.judge import review_bundle, sample
from evalu8.judge_demo import example


def test_budget_includes_both_reviewers():
    result = CliRunner().invoke(
        app,
        [
            "judge",
            "budget",
            "--checks",
            "2",
            "--max-bad-pass-rate",
            "0.05",
            "--pass-fraction",
            "0.8",
            "--minutes-per-case",
            "1.5",
            "--diagnostic-limit",
            "10",
        ],
    )
    assert result.exit_code == 0
    assert "72" in result.output and "90" in result.output and "5.00 hours" in result.output


def test_shared_error_survives_adjudication():
    audit, a, b, referee = example()
    before, jobs, packet = audit_judges(audit, a, b)
    assert before["unresolved"] == len(packet["cases"]) == 1
    assert "dispute" in {job["action"] for job in jobs}
    report, jobs, _ = audit_judges(audit, a, b, referee)
    assert report["unresolved"] == 0
    assert report["adjudicated"] == 1
    assert report["panel"]["settled"]["random"] == {
        "agreed": 4,
        "disputed": 1,
        "incomplete_or_nonbinary": 0,
        "all_judges_wrongly_passed": 1,
    }
    for judge in report["judges"].values():
        result = judge["settled"]
        assert result["random"]["wrong_pass"] == 1
        assert result["bad_pass_upper_if_zero_errors"] is None
        assert result["random_passes_needed_if_zero_errors"] == 72
        assert result["recommendation"] == "keep_human_review"
    diag = report["judges"]["model-b"]["settled"]["diagnostic"]
    assert diag["wrong_fail"] == diag["missing"] == 1
    assert diag["coverage"] == 0.5
    assert "Simulated" not in json.dumps([report, jobs])


def test_draw_independent_of_predictions_and_order():
    audit, *_ = example()

    def random_ids():
        return [case.id for case, lane in sample(audit).values() if lane == "random"]

    original = random_ids()
    audit.cases.reverse()
    audit.judges[0].judgments.clear()
    assert original == random_ids()
    assert len(set(original)) == audit.random_groups


@pytest.mark.parametrize("field", ["seed", "evaluator", "critique", "referee", "hash"])
def test_cross_assignment_or_unobserved_label_rejected(field):
    audit, a, b, referee = example()
    if field == "seed":
        audit.seed += 1
    if field == "evaluator":
        a.evaluator_id = b.evaluator_id
    if field == "critique":
        a.metadata["initial_critiques"] = {}
    if field == "referee":
        referee.evaluator_id = a.evaluator_id
    if field == "hash":
        a.metadata["study_hash"] = "stale"
    with pytest.raises(ValueError):
        audit_judges(audit, a, b, referee)


@pytest.mark.parametrize("field", ["identity", "split", "groups", "rate", "provenance", "kind"])
def test_invalid_plan(field):
    audit, *_ = example()
    data = audit.model_dump()
    if field == "identity":
        data["referee"] = "Alex"
    if field == "split":
        data["cases"][0]["split"] = "development"
    if field == "groups":
        data["random_groups"] = 10
    if field == "rate":
        data["max_bad_pass_rate"] = 0
    if field == "provenance":
        data["judges"][0]["dataset_hash"] = "stale"
    if field == "kind":
        data["judges"][0]["kind"] = "human"
    with pytest.raises(ValueError):
        JudgeAudit.model_validate(data)


def fixture(n=59, rules=("x",), abstain=False):
    cases = [
        EvalCase(id=f"{i}-{v}", group_id=str(i), input={"q": i}, output=v)
        for i in range(n)
        for v in (1, 2)
    ]
    rubric = Rubric(
        id="rubric",
        version="1",
        criteria=[
            {"id": k, "question": k, "pass_condition": "Yes", "fail_condition": "No"} for k in rules
        ],
    )

    def submit(bundle, name, kind, fingerprint=None):
        return Submission(
            dataset_hash=bundle["dataset_hash"],
            rubric_hash=bundle["rubric_hash"],
            rubric_id=rubric.id,
            rubric_version=rubric.version,
            evaluator_id=name,
            kind=kind,
            created_at=datetime.now(UTC),
            judgments=[
                Judgment(
                    case_id=c["id"],
                    criterion_id=k,
                    verdict="insufficient_context" if kind == "judge" and abstain else "pass",
                    rationale="Decision",
                )
                for c in bundle["cases"]
                for k in rules
            ],
            metadata={
                "initial_critiques": {c["id"]: "Checked" for c in bundle["cases"]},
                "study_hash": fingerprint,
            },
        )

    source = bundle_from_cases(cases, rubric)
    audit = JudgeAudit(
        cases=cases,
        rubric=rubric,
        judges=[submit(source, "J", "judge")],
        reviewers=("A", "B"),
        referee="R",
        seed=1,
        random_groups=n,
        diagnostic_limit=0,
        max_bad_pass_rate=0.05,
        min_coverage=0.9,
    )
    bundle = review_bundle(audit, sample(audit))
    return audit, *(submit(bundle, name, "human", audit.fingerprint) for name in audit.reviewers)


@pytest.mark.parametrize("n,allowed", [(58, False), (59, True)])
def test_exact_zero_event_bound_and_one_draw_per_group(n, allowed):
    audit, a, b = fixture(n)
    assert len({c.group_id for c, _ in sample(audit).values()}) == n
    result = audit_judges(audit, a, b)[0]["judges"]["J"]["x"]
    assert result["random"]["total"] == n
    assert result["diagnostic"]["coverage"] is None
    assert result["bad_pass_upper_if_zero_errors"] == pytest.approx(1 - 0.05 ** (1 / n))
    assert (result["recommendation"] == "consider_reduced_pass_review") == allowed


def test_referee_cannot_override_agreement_and_partial_reviews_stay_visible():
    audit, a, b = fixture(72, ("x", "y"))
    b.judgments[0].verdict = "fail"
    b.judgments[2].verdict = "not_applicable"
    b.judgments.pop(4)
    report, jobs, packet = audit_judges(audit, a, b)
    assert {j["action"] for j in jobs} == {"dispute", "check_scope_or_evidence", "missing_vote"}
    assert report["judges"]["J"]["x"]["bad_pass_upper_if_zero_errors"] is None
    assert report["judges"]["J"]["y"]["reasons"] == []
    referee = a.model_copy(
        update={
            "evaluator_id": "R",
            "dataset_hash": packet["dataset_hash"],
            "judgments": a.judgments[:2],
        }
    )
    with pytest.raises(ValueError, match="disputes"):
        audit_judges(audit, a, b, referee)


def test_abstentions_cannot_qualify():
    result = audit_judges(*fixture(abstain=True))[0]["judges"]["J"]["x"]
    assert "low_coverage" in result["reasons"]
    assert result["random"]["coverage"] == 0
    assert result["random"]["unanswered_pass"] == 59


def test_diagnostic_error_vetoes_without_inflating_random_sample():
    audit, a, b, _ = example()
    for human in (a, b):
        for vote in human.judgments:
            case, _ = sample(audit)[vote.case_id]
            vote.verdict = "fail" if case.input["order"] in (2, 3) else "pass"
    result = audit_judges(audit, a, b)[0]["judges"]["model-a"]["settled"]
    assert result["random"]["wrong_pass"] == 0
    assert result["diagnostic"]["wrong_pass"] == 1
    assert "wrong_pass" in result["reasons"]
    assert result["bad_pass_upper_if_zero_errors"] == pytest.approx(1 - 0.025**0.25)


def test_cli_blind_packets_integrity_and_exit_codes(tmp_path):
    runner = CliRunner()

    def cli(*args):
        return runner.invoke(app, ["judge", *map(str, args)])

    demo = tmp_path / "demo"
    assert cli("demo", demo).exit_code == 0
    audit, *_ = example()
    cases, rubric, judges = tmp_path / "cases.jsonl", tmp_path / "rubric.json", tmp_path / "judges"
    judges.mkdir()
    cases.write_text("\n".join(c.model_dump_json() for c in audit.cases))
    rubric.write_text(audit.rubric.model_dump_json())
    for s in audit.judges:
        (judges / f"{s.evaluator_id}.json").write_text(s.model_dump_json())
    out = tmp_path / "plan"
    args = [
        "plan",
        cases,
        rubric,
        judges,
        out,
        "--first",
        "alex",
        "--second",
        "sam",
        "--referee",
        "lee",
        "--seed",
        42,
        "--random-groups",
        5,
        "--diagnostic-limit",
        2,
        "--max-bad-pass-rate",
        0.05,
        "--min-coverage",
        0.9,
    ]
    planned = cli(*args)
    assert planned.exit_code == 0, planned.output
    assert audit.fingerprint in planned.output
    assert cli(*args).exit_code == 2
    html = (out / "review-1.html").read_text(encoding="utf-8")
    assert all(k not in html for k in ("case-7", "model-a", "order-7", "diagnostic", "Simulated"))
    assert '"critique_first": true' in html
    base = ["report", out / "audit.json", demo / "first.json", demo / "second.json"]
    assert cli(*base, tmp_path / "stale", "--expected-hash", "bad").exit_code == 2
    assert cli(*base, tmp_path / "initial").exit_code == 1
    assert (tmp_path / "initial" / "referee.html").is_file()
    final = tmp_path / "final"
    assert cli(*base, final, "--referee", demo / "referee.json").exit_code == 1
    assert (final / "report.json").read_bytes() == (demo / "resolved" / "report.json").read_bytes()
    assert not (final / "referee.html").exists()
