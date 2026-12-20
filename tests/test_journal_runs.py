import json
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from typer.testing import CliRunner

from evalu8 import (
    Attempt,
    Recorder,
    Session,
    Trace,
    build_dataset,
    compare_runs,
    load_run,
    reconcile,
    review_cases,
    run_status,
    run_suite,
)
from evalu8.cli import app
from evalu8.dataset import DatasetError
from evalu8.reports import write_report
from evalu8.runs import RunError

EXAMPLE = Path(__file__).parents[1] / "examples/refunds"


def cli(*args):
    return CliRunner().invoke(app, list(map(str, args)))


def snapshot(root, trials=2, folder="set", **options):
    cases = [
        {
            "id": f"case-{i}",
            "group_id": f"group-{i}",
            "input": {"key": i, "private": "SECRET"},
            "checks": [{"id": "correct", "path": "/output/ok", "equals": True}],
        }
        for i in range(3)
    ]
    file = root / "policy.json"
    file.write_text(json.dumps({"version": "test", "cases": cases, "trials": trials, **options}))
    lineage = root / "lineage.jsonl"
    lineage.write_text(
        "".join(
            json.dumps(
                {
                    "id": case["id"],
                    "source_id": f"origin-{i // 2}",
                    "tags": ["common", "hard"] if i == 0 else ["common"],
                }
            )
            + "\n"
            for i, case in enumerate(cases)
        )
    )
    build_dataset(file, root / folder, lineage=lineage)
    return root / folder


def session(ok=True):
    return Session(
        lambda task: {"ok": ok, "text": "SECRET"},
        Recorder(
            read_trace=lambda: Trace(events=[{"tool": "read", "value": "SECRET"}], complete=True)
        ),
    )


def execute(dataset, output, role="candidate", factory=lambda _: session(), **kwargs):
    return run_suite(
        dataset,
        output,
        factory,
        role=role,
        revision="v1" if role == "baseline" else "v2",
        environment="staging",
        **kwargs,
    )


def test_bound_runs_and_report(tmp_path):
    s = snapshot(tmp_path)
    a, b = tmp_path / "a", tmp_path / "b"
    execute(s, a, "baseline")
    execute(s, b, factory=lambda ctx: session(not (ctx.case_id == "case-0" and ctx.trial == 2)))
    r = compare_runs(s, a, b)
    assert r["decision"] == "block" and r["blockers"] == ["below_success_floor", "regression"]
    assert r["impact"]["regressed"] == 1 and r["candidate"]["successes"] == 5
    assert r["impact"]["families"] == 2 and r["impact"]["candidate_families_all_passed"] == 1
    assert r["slices"]["hard"]["attempts"] == 2 and r["slices"]["common"]["attempts"] == 6
    cases = review_cases(s, b, seed=10)
    assert len(cases) == 2
    assert [c.id for c in cases] == [c.id for c in review_cases(s, a, seed=10)]
    dest = tmp_path / "report"
    assert cli("check", s, a, b, dest).exit_code == 1
    assert cli("check", s, a, b, dest).exit_code == 2
    assert {p.name for p in dest.iterdir()} == {
        "summary.md",
        "junit.xml",
        "report.html",
        "release.json",
    }
    for path in dest.iterdir():
        assert "SECRET" not in path.read_text(encoding="utf-8")
    assert ET.parse(dest / "junit.xml").getroot().attrib["failures"] == "2"
    assert cli("runs", "export", b, tmp_path / "out.jsonl").exit_code == 0
    assert len((tmp_path / "out.jsonl").read_text().splitlines()) == 6
    assert cli("runs", "review", s, b, tmp_path / "cases.jsonl", "--seed", 10).exit_code == 0
    assert len((tmp_path / "cases.jsonl").read_text().splitlines()) == 2
    assert cli("runs", "status", b).exit_code == 0
    assert "SECRET" not in cli("runs", "status", b).output


def test_partial_run_resume_no_replay_and_cleanup(tmp_path):
    s = snapshot(tmp_path)
    touched = []
    closed = []

    def factory(ctx):
        touched.append(ctx)
        return Session(lambda _: {"ok": True}, Recorder(), lambda: closed.append(ctx.attempt_id))

    dest = tmp_path / "run"
    result = execute(s, dest, factory=factory, max_attempts=2)
    assert result["remaining"] == 4 and result["completed"] == 2
    with pytest.raises(RunError, match="Incomplete"):
        load_run(dest)
    with pytest.raises(RunError, match="Resume"):
        execute(s, dest, "baseline", factory=factory, resume=True)
    assert len(touched) == 2
    execute(s, dest, factory=factory, resume=True)
    execute(s, dest, factory=factory, resume=True)
    assert len({(t.case_id, t.trial) for t in touched}) == len(touched) == len(set(closed)) == 6
    assert len(load_run(dest)[1]) == 6


def test_pending_write_is_never_retried_after_interrupt(tmp_path):
    s = snapshot(tmp_path, 1)
    dest = tmp_path / "run"
    effects = []

    def interrupted(ctx):
        def call(_):
            effects.append(ctx.attempt_id)
            raise KeyboardInterrupt

        return Session(call, Recorder())

    with pytest.raises(KeyboardInterrupt):
        execute(s, dest, factory=interrupted)
    pending = run_status(dest)["pending"][0]
    assert effects == [pending["attempt_id"]]
    with pytest.raises(RunError, match="Unresolved"):
        execute(s, dest, factory=interrupted, resume=True)
    assert len(effects) == 1
    record = Attempt(
        id="case-0",
        group_id="group-0",
        input={"key": 0, "private": "SECRET"},
        output=None,
        error=True,
    )
    with pytest.raises(RunError):
        reconcile(s, dest, effects[0], record.model_copy(update={"trial": 2}), "lead")
    observed = tmp_path / "observed.json"
    observed.write_text(record.model_dump_json())
    args = ["runs", "reconcile", s, dest, effects[0], observed, "--reviewer", "lead"]
    assert cli(*args).exit_code == 0
    assert cli(*args).exit_code == 2
    result = execute(s, dest, resume=True)
    assert result["completed"] == 3 and result["reconciled"] == [{**pending, "reviewer": "lead"}]
    assert load_run(dest)[1][0].error
    execute(s, tmp_path / "base", "baseline")
    assert "candidate_error" in compare_runs(s, tmp_path / "base", dest)["blockers"]


def test_agent_exception_is_recorded_instead_of_retried(tmp_path):
    s = snapshot(tmp_path, 1)
    dest = tmp_path / "bad"

    def boom(_):
        raise ValueError("SECRET")

    status = execute(s, dest, factory=lambda _: Session(boom, Recorder()))
    assert status["pending"] == [] and all(r.error for r in load_run(dest)[1])
    with pytest.raises(RunError):
        review_cases(s, dest, seed=22)


def test_binding_checks_before_execution_and_at_comparison(tmp_path):
    s = snapshot(tmp_path, 1)
    dest = tmp_path / "a"
    with pytest.raises(DatasetError, match="pinned"):
        execute(s, dest, expected_hash="incorrect")
    assert not dest.exists()
    execute(s, dest, "baseline")
    b = tmp_path / "b"
    run_suite(s, b, lambda _: session(), role="candidate", revision="v2", environment="other")
    with pytest.raises(RunError, match="environments"):
        compare_runs(s, dest, b)
    with pytest.raises(RunError, match="role"):
        compare_runs(s, b, dest)
    other = snapshot(tmp_path, 2, "other")
    with pytest.raises(RunError, match="mismatch"):
        compare_runs(other, dest, b)
    assert cli("check", s, dest, b, tmp_path / "no").exit_code == 2
    assert not (tmp_path / "no").exists()


def test_release_and_evidence_results_differ(tmp_path):
    s = tmp_path / "snap"
    build_dataset(EXAMPLE / "policy.json", s)
    report = compare_runs(s, EXAMPLE / "baseline.jsonl", EXAMPLE / "candidate.jsonl")
    assert report["impact"]["fixed"] == 2 and report["impact"]["regressed"] == 1
    assert report["provenance"]["format"] == "external_jsonl"
    assert report["evidence"] == {"baseline": "ready", "candidate": "ready"}
    missing = tmp_path / "partial.jsonl"
    missing.write_text("\n".join((EXAMPLE / "corrected.jsonl").read_text().splitlines()[1:]))
    report = compare_runs(s, EXAMPLE / "baseline.jsonl", missing)
    assert report["impact"]["unknown_attempts"] == 1 and report["impact"]["regressed"] == 0
    write_report(report, tmp_path / "unknown")
    assert ET.parse(tmp_path / "unknown/junit.xml").getroot().attrib["errors"] == "1"
    assert (
        cli(
            "check", s, EXAMPLE / "baseline.jsonl", EXAMPLE / "corrected.jsonl", tmp_path / "yes"
        ).exit_code
        == 0
    )


def test_starter_runs_as_a_project(tmp_path):
    root = tmp_path / "project"
    assert cli("init", root).exit_code == 0
    s = root / "set"
    assert cli("dataset", "build", root / "policy.json", s).exit_code == 0
    for name in ("baseline", "duplicate", "fixed"):
        subprocess.run(
            [sys.executable, "run.py", name, name, "--snapshot", "set"],
            cwd=root,
            check=True,
            timeout=40,
        )
    assert compare_runs(s, root / "baseline", root / "duplicate")["decision"] == "block"
    assert compare_runs(s, root / "baseline", root / "fixed")["decision"] == "pass"
    assert (
        cli("runs", "review", s, root / "baseline", root / "raw.jsonl", "--seed", 7).exit_code == 2
    )
    assert (
        cli(
            "runs",
            "review",
            s,
            root / "baseline",
            root / "raw.jsonl",
            "--seed",
            7,
            "--include-before",
        ).exit_code
        == 0
    )
