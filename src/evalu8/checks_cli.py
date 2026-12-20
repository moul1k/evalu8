"""Offline release checks and independent review packets."""

import json
from pathlib import Path

import typer
from agent_eval import EvalCase, Submission, load_bundle
from agent_eval.meta import digest
from agent_eval.review import export_review
from pydantic import ValidationError

from .gaps import analyze_gaps, overall_bundle
from .release import Attempt, Policy, markdown, release_gate

gaps = typer.Typer(no_args_is_help=True)


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def _parse(data, model):
    return model.model_validate(json.loads(data, object_pairs_hook=_unique))


def _read(path, model):
    return _parse(path.read_bytes(), model)


def _attempts(path):
    rows = []
    with path.open(encoding="utf-8-sig") as stream:
        for n, line in enumerate(stream, 1):
            if line.strip():
                try:
                    rows.append(_parse(line, Attempt))
                except ValueError:
                    raise typer.BadParameter(
                        f"Invalid attempt on line {n} of {path.name}"
                    ) from None
    return rows


def _save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")


def _problem(exc):
    if isinstance(exc, ValidationError):
        message = "Check required fields, types and uniqueness against the schema."
    elif isinstance(exc, FileExistsError):
        message = "Choose a new output path."
    elif isinstance(exc, OSError):
        message = "Check input and output paths and access."
    else:
        message = "Check input format, matched cases, trial numbers and reviewer identities."
    raise typer.BadParameter(message) from None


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
def extract(source: Path, output: Path):
    """Convert complete gate runs to private review JSONL. Includes raw case data."""
    try:
        rows = _attempts(source)
        if not rows or len({(r.id, r.trial) for r in rows}) != len(rows):
            raise typer.BadParameter("Expected unique case and trial pairs.")
        if any(r.error or not r.trace_complete for r in rows):
            raise typer.BadParameter("Resolve errors and incomplete traces before exporting.")
        with output.open("x", encoding="utf-8") as stream:
            for row in rows:
                data = row.model_dump(include=set(EvalCase.model_fields))
                data["id"] = f"{row.id}--trial-{row.trial}"
                stream.write(EvalCase.model_validate(data).model_dump_json() + "\n")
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
