"""Dataset commands. Diagnostic output deliberately excludes input and output values."""

import json
from pathlib import Path

import typer

from .checks_cli import _problem
from .dataset import Allocation, DatasetError, compare_versions
from .snapshots import audit_sample, build_dataset, verify_dataset

app = typer.Typer(no_args_is_help=True)


def _print(callback):
    try:
        typer.echo(json.dumps(callback(), indent=2))
    except DatasetError as exc:
        raise typer.BadParameter(str(exc)) from None
    except (OSError, ValueError) as exc:
        _problem(exc)


@app.command()
def build(
    source: Path,
    output: Path,
    *,
    lineage: Path | None = None,
    previous: Path | None = None,
    previous_hash: str | None = None,
    fresh_test: bool = False,
    seed: int | None = None,
    test_percent: int | None = typer.Option(None, min=0, max=100),
    discovery_percent: int | None = typer.Option(None, min=0, max=100),
):
    """Freeze a policy JSON or case JSONL. Unassigned families default to test for regression use."""

    def run():
        options = {
            key: value
            for key, value in {
                "seed": seed,
                "test_percent": test_percent,
                "discovery_percent": discovery_percent,
            }.items()
            if value is not None
        }
        if options and previous:
            options = verify_dataset(previous, previous_hash).allocation.model_dump() | options
        if options.get("discovery_percent", 0) + options.get("test_percent", 100) > 100:
            raise DatasetError("Specify test and discovery percentages totaling at most 100.")
        return build_dataset(
            source,
            output,
            lineage=lineage,
            previous=previous,
            previous_hash=previous_hash,
            fresh_test=fresh_test,
            allocation=Allocation(**options) if options else None,
        ).summary()

    _print(run)


@app.command()
def verify(snapshot: Path, *, expected_hash: str | None = None):
    """Verify split contents, membership, local digest and optional independently pinned digest."""
    _print(lambda: verify_dataset(snapshot, expected_hash).summary())


@app.command()
def diff(previous: Path, current: Path):
    """Compare two verified versions using identifiers and changed field names."""
    _print(lambda: compare_versions(verify_dataset(previous), verify_dataset(current)))


@app.command("audit-sample")
def audit_cases(
    snapshot: Path, output: Path, *, seed: int = typer.Option(...), expected_hash: str | None = None
):
    """Select one test example per family before generating judge submissions."""
    _print(lambda: audit_sample(snapshot, output, seed=seed, expected_hash=expected_hash))
