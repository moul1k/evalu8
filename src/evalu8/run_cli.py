"""Batch inspection, recovery and CI comparisons."""

import json
from pathlib import Path

import typer

from .checks_cli import _problem
from .comparison import compare_runs, review_cases
from .dataset import DatasetError, Split
from .release import Attempt
from .reports import summary, write_report
from .runs import RunError, load_run, reconcile, run_status
from .storage import read

app = typer.Typer(no_args_is_help=True)


def _handle(fn):
    try:
        return fn()
    except (RunError, DatasetError) as exc:
        raise typer.BadParameter(str(exc)) from None
    except (ValueError, OSError) as exc:
        _problem(exc)


@app.command()
def status(directory: Path):
    """Show progress, pending attempt IDs and previously reconciled observations."""
    typer.echo(json.dumps(_handle(lambda: run_status(directory)), indent=2))


@app.command("reconcile")
def resolve(
    snapshot: Path,
    directory: Path,
    attempt_id: str,
    observation: Path,
    *,
    reviewer: str = typer.Option(...),
):
    """Fill one pending attempt with independently verified Attempt JSON. Never re-executes."""
    result = _handle(
        lambda: reconcile(snapshot, directory, attempt_id, read(observation, Attempt), reviewer)
    )
    typer.echo(json.dumps(result, indent=2))


@app.command()
def export(directory: Path, output: Path):
    """Export all private release attempts from a completed test journal."""

    def write():
        info, rows = load_run(directory)
        if info["split"] != "test":
            raise RunError("The legacy attempt format is test-only. Export a test journal.")
        with output.open("x", encoding="utf-8") as stream:
            for row in rows:
                stream.write(row.model_dump_json() + "\n")
        typer.echo(f"Exported {len(rows)} private attempts.")

    _handle(write)


@app.command()
def review(
    snapshot: Path,
    directory: Path,
    output: Path,
    *,
    seed: int = typer.Option(...),
    include_before: bool = False,
):
    """Export one private test observation per incident family for judge calibration."""

    def write():
        rows = review_cases(snapshot, directory, seed=seed, include_before=include_before)
        with output.open("x", encoding="utf-8") as stream:
            for row in rows:
                stream.write(row.model_dump_json() + "\n")
        typer.echo(f"Exported {len(rows)} private cases. Use the same file for every judge.")

    _handle(write)


def check(
    snapshot: Path,
    baseline: Path,
    candidate: Path,
    output: Path,
    *,
    split: Split = "test",
    expected_hash: str | None = None,
):
    """Compare journals or attempt JSONL. Write HTML, Markdown, JUnit and JSON. Block exits 1."""

    def evaluate():
        report = compare_runs(
            snapshot, baseline, candidate, split=split, expected_hash=expected_hash
        )
        write_report(report, output)
        return report

    report = _handle(evaluate)
    typer.echo(summary(report))
    typer.echo(f"Offline report: {output / 'report.html'}")
    if report["decision"] == "block":
        raise typer.Exit(1)
