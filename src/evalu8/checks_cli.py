"""Offline release checks and independent review packets."""

import json
from importlib.resources import files
from pathlib import Path

import typer
from agent_eval import Submission, load_bundle
from agent_eval.meta import digest
from agent_eval.review import export_review
from pydantic import ValidationError

from .gaps import analyze_gaps, overall_bundle
from .release import Attempt, PairingError, Policy, inspect_attempts, markdown, release_gate
from .storage import RecordError, read_lines
from .storage import read as _read
from .storage import save as _save

gaps = typer.Typer(no_args_is_help=True)


def _attempts(path):
    return list(read_lines(path, Attempt))


def _problem(exc):
    if isinstance(exc, (PairingError, RecordError)):
        message = str(exc)
    elif isinstance(exc, ValidationError):
        message = "Check required fields, types and uniqueness against the schema."
    elif isinstance(exc, FileExistsError):
        message = "Choose a new output path."
    elif isinstance(exc, OSError):
        message = "Check input and output paths and access."
    else:
        message = "Check input format, matched cases, trial numbers and reviewer identities."
    raise typer.BadParameter(message) from None


def init(output: Path, *, demo: bool = False):
    """Create an offline scheduling example in a new directory."""
    template = files("evalu8").joinpath("starter.py").read_text(encoding="utf-8")
    policy = Policy.model_validate(
        {
            "version": "schedule-v1",
            "cases": [
                {
                    "id": "book-1",
                    "group_id": "slot-1",
                    "input": {"slot": "slot-1"},
                    "checks": [
                        {
                            "id": "one-booking",
                            "path": "/final_state/reservations",
                            "before": 0,
                            "after": 1,
                            "critical": True,
                        },
                        {
                            "id": "one-call",
                            "tool": "reserve",
                            "scope": "slot-1",
                            "max_calls": 1,
                            "critical": True,
                        },
                    ],
                }
            ],
        }
    )
    try:
        output.mkdir(parents=True, exist_ok=False)
        _save(output / "policy.json", policy.model_dump(exclude_unset=True))
        (output / "run.py").write_text(template, encoding="utf-8")
        (output / ".gitignore").write_text("artifacts/\n*.jsonl\n.env\n", encoding="utf-8")
    except OSError as exc:
        _problem(exc)
    if demo:
        from .comparison import compare_runs
        from .reports import write_report
        from .runs import RunError, run_suite
        from .snapshots import build_dataset
        from .starter import make_session

        folder = output / "artifacts" / "demo"
        snapshot = folder / "snapshot"
        try:
            build_dataset(output / "policy.json", snapshot)
            for mode in ("baseline", "duplicate", "fixed"):
                run_suite(
                    snapshot,
                    folder / mode,
                    lambda _, mode=mode: make_session(mode),
                    role="baseline" if mode == "baseline" else "candidate",
                    revision=mode,
                    environment="calendar-v1",
                )
            for mode, expected in (("duplicate", "block"), ("fixed", "pass")):
                report = compare_runs(snapshot, folder / "baseline", folder / mode)
                target = folder / f"{mode}-report"
                write_report(report, target)
                if report["decision"] != expected:
                    raise RunError("Unexpected demo result. Review the local report.")
                typer.echo(f"{mode}: {expected.upper()}  {target / 'report.html'}")
        except RunError as exc:
            raise typer.BadParameter(str(exc)) from None
        except (OSError, ValueError) as exc:
            _problem(exc)
        typer.echo("Synthetic local demo complete. Adapt run.py and policy.json for your task.")
        return
    typer.echo(f"Created {output}. From that directory run:")
    typer.echo("python run.py baseline artifacts/baseline.jsonl")
    typer.echo("python run.py duplicate artifacts/candidate.jsonl")
    typer.echo("evalu8 preflight policy.json artifacts/candidate.jsonl")
    typer.echo(
        "evalu8 gate policy.json artifacts/baseline.jsonl artifacts/candidate.jsonl artifacts/check"
    )
    typer.echo("Expect complete evidence and a blocked duplicate booking.")


def preflight(policy: Path, records: Path, *, baseline: bool = False):
    """Check that a recording has enough evidence to score. Does not authorize release."""
    try:
        report = inspect_attempts(_read(policy, Policy), _attempts(records), baseline=baseline)
    except (OSError, ValueError) as exc:
        _problem(exc)
    typer.echo(json.dumps(report, indent=2))
    if report["issues"]:
        raise typer.Exit(1)


def gate(policy: Path, baseline: Path, candidate: Path, output: Path, policy_hash: str = ""):
    """Compare two JSONL runs. Exit 1 for a blocked release and 2 for invalid data."""
    try:
        plan = _read(policy, Policy)
        if policy_hash and digest(plan.model_dump()) != policy_hash:
            raise typer.BadParameter("The policy differs from the expected digest.")
        report = release_gate(plan, _attempts(baseline), _attempts(candidate))
        output.mkdir(parents=True, exist_ok=False)
        _save(output / "release.json", report)
        (output / "summary.md").write_text(markdown(report), encoding="utf-8")
    except (OSError, ValueError) as exc:
        _problem(exc)
    typer.echo(markdown(report))
    if report["decision"] == "block":
        raise typer.Exit(1)


def policy_digest(policy: Path):
    """Record the normalized policy digest before evaluating either version."""
    try:
        typer.echo(digest(_read(policy, Policy).model_dump()))
    except (OSError, ValueError) as exc:
        _problem(exc)


def gate_schema():
    """Print policy and attempt schemas."""
    typer.echo(
        json.dumps(
            {"policy": Policy.model_json_schema(), "attempt": Attempt.model_json_schema()}, indent=2
        )
    )


def _bundle(cases, rubric):
    bundle = load_bundle(cases, rubric)
    if any(c["split"] != "test" for c in bundle["cases"]):
        raise typer.BadParameter("Use a test-only JSONL file for both panels and the judge.")
    return bundle


@gaps.command()
def extract(source: Path, output: Path, *, include_before: bool = False):
    """Convert complete gate runs to private review JSONL. Includes raw case data."""
    try:
        rows = _attempts(source)
        if not rows or len({(r.id, r.trial) for r in rows}) != len(rows):
            raise typer.BadParameter("Expected unique case and trial pairs.")
        if any(r.error or r.capture_issues or not r.trace_complete for r in rows):
            raise typer.BadParameter("Resolve errors and incomplete traces before exporting.")
        if not include_before and any(r.before_state is not None for r in rows):
            raise typer.BadParameter(
                "Review the initial state for sensitive data, then use --include-before."
            )
        with output.open("x", encoding="utf-8") as stream:
            for row in rows:
                stream.write(
                    row.review_case(include_before=include_before).model_dump_json() + "\n"
                )
    except (OSError, ValueError) as exc:
        _problem(exc)
    typer.echo(f"Exported {len(rows)} private review cases.")


@gaps.command()
def prepare(cases: Path, rubric: Path, output: Path):
    """Create separate offline review pages. Keep one panel blind to the detailed rubric."""
    try:
        bundle = _bundle(cases, rubric)
        overall = overall_bundle(bundle)
        output.mkdir(parents=True, exist_ok=False)
        for name, data in [("overall", overall), ("detailed", bundle)]:
            (output / name).mkdir()
            export_review(data, output / f"{name}.html")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        _problem(exc)
    typer.echo("Collect at least two exports per panel with distinct reviewers in each directory.")


@gaps.command("report")
def gap_report(cases: Path, rubric: Path, reviews: Path, output: Path, judge: Path | None = None):
    """Separate possible omissions, unresolved votes and judge disagreements."""

    def panel(name):
        return [_read(p, Submission) for p in sorted((reviews / name).glob("*.json"))]

    try:
        result = analyze_gaps(
            _bundle(cases, rubric),
            panel("overall"),
            panel("detailed"),
            _read(judge, Submission) if judge else None,
        )
        _save(output, result)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        _problem(exc)
    typer.echo(json.dumps({k: v for k, v in result.items() if k != "review_queue"}, indent=2))
