"""File-based judge audits. Only assigned HTML pages go to reviewers."""

from math import ceil
from pathlib import Path

import typer
from agent_eval import Submission
from agent_eval.review import export_review
from pydantic import ValidationError

from .checks_cli import _bundle, _problem, _read, _save
from .judge import JudgeAudit, audit_judges, required_passes, review_bundle, sample

app = typer.Typer(no_args_is_help=True)


@app.command()
def budget(
    *,
    checks: int = typer.Option(..., min=1, help="Number of judges times number of criteria."),
    max_bad_pass_rate: float = typer.Option(..., min=1e-9, max=0.999999999),
    pass_fraction: float = typer.Option(
        ..., min=1e-9, max=1, help="Expected passes per sampled group for the least frequent check."
    ),
    minutes_per_case: float = typer.Option(
        ..., min=0, help="Minutes for one person to review all criteria on one case."
    ),
    diagnostic_limit: int = typer.Option(0, min=0),
):
    """Estimate two reviewers' workload before collecting labels. Excludes adjudication."""
    if not (
        0 < max_bad_pass_rate < 1
        and 0 < pass_fraction <= 1
        and 0 <= minutes_per_case < float("inf")
    ):
        raise typer.BadParameter("Use finite fractions and review minutes.")
    needed = required_passes(0.05 / checks, max_bad_pass_rate)
    groups = ceil(needed / pass_fraction)
    hours = 2 * (groups + diagnostic_limit) * minutes_per_case / 60
    typer.echo(f"Required random passes per check with zero errors: {needed}")
    typer.echo(f"Estimated random groups: {groups}. Actual pass counts can vary.")
    typer.echo(f"Two reviewers combined, if diagnostics fill: {hours:.2f} hours before disputes.")


def _page(audit, bundle, name, path):
    export_review(
        bundle,
        path,
        context={
            "reviewer_id": name,
            "study_hash": audit.fingerprint,
            "batch_id": path.stem,
            "critique_first": True,
        },
    )


def _prepare(audit, output):
    selected = sample(audit)
    packet = review_bundle(audit, selected)
    output.mkdir(parents=True, exist_ok=False)
    _save(output / "audit.json", audit.model_dump(mode="json"))
    _save(
        output / "key.json",
        {k: {"case_id": c.id, "lane": lane} for k, (c, lane) in selected.items()},
    )
    for i, name in enumerate(audit.reviewers, 1):
        _page(audit, packet, name, output / f"review-{i}.html")
    typer.echo(f"Review {len(selected)} cases per person. Keep JSON private.")
    alpha = 0.05 / (len(audit.judges) * len(audit.rubric.criteria))
    needed = required_passes(alpha, audit.max_bad_pass_rate)
    typer.echo(f"Each check needs at least {needed} random passes with zero errors.")
    if needed > audit.random_groups:
        typer.echo("Sample too small to reduce review, even if every case passes.")
    typer.echo(f"Audit hash {audit.fingerprint}")


@app.command()
def plan(
    cases: Path,
    rubric: Path,
    judges: Path,
    output: Path,
    *,
    first: str = typer.Option(...),
    second: str = typer.Option(...),
    referee: str = typer.Option(...),
    seed: int = typer.Option(...),
    random_groups: int = typer.Option(..., min=1),
    diagnostic_limit: int = typer.Option(..., min=0),
    max_bad_pass_rate: float = typer.Option(..., help="Risk limit among passes, e.g. 0.05."),
    min_coverage: float = typer.Option(..., help="Minimum answered fraction, e.g. 0.9."),
):
    """Freeze test data and a directory of judge JSON submissions. Generate two offline pages."""
    try:
        bundle = _bundle(cases, rubric)
        submissions = [_read(p, Submission) for p in sorted(judges.glob("*.json"))]
        if not submissions:
            raise typer.BadParameter("Provide a directory of judge submission JSON files.")
        audit = JudgeAudit(
            cases=bundle["cases"],
            rubric=bundle["rubric"],
            judges=submissions,
            reviewers=(first, second),
            referee=referee,
            seed=seed,
            random_groups=random_groups,
            diagnostic_limit=diagnostic_limit,
            max_bad_pass_rate=max_bad_pass_rate,
            min_coverage=min_coverage,
        )
        _prepare(audit, output)
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        if not error["loc"] and error["type"] == "value_error":
            raise typer.BadParameter(error["msg"]) from None
        _problem(exc)
    except (OSError, ValueError) as exc:
        _problem(exc)


def _write(audit, first, second, referee, output):
    summary, actions, packet = audit_judges(audit, first, second, referee)
    output.mkdir(parents=True, exist_ok=False)
    _save(output / "report.json", summary)
    _save(output / "actions.json", actions)
    disputes = [
        {k: v for k, v in row.items() if k != "action"}
        for row in actions
        if row["action"] == "dispute"
    ]
    if disputes:
        _page(audit, packet, audit.referee, output / "referee.html")
        _save(output / "disputes.json", disputes)
        typer.echo("Send the referee only referee.html and disputes.json.")
    checks = [s for rules in summary["judges"].values() for s in rules.values()]
    held = sum(s["recommendation"] == "keep_human_review" for s in checks)
    typer.echo(
        f"Keep human review for {held}/{len(checks)} checks. "
        f"Unresolved cells {summary['unresolved']}. See report.json."
    )
    return held


@app.command()
def report(
    plan_file: Path,
    first: Path,
    second: Path,
    output: Path,
    *,
    referee: Path | None = None,
    expected_hash: str = "",
):
    """Score independent exports in assignment order. Exit 1 if any check needs review."""
    try:
        audit = _read(plan_file, JudgeAudit)
        if expected_hash and audit.fingerprint != expected_hash:
            raise typer.BadParameter("Audit differs from the pinned plan.")
        held = _write(
            audit,
            _read(first, Submission),
            _read(second, Submission),
            _read(referee, Submission) if referee else None,
            output,
        )
    except (OSError, ValueError) as exc:
        _problem(exc)
    if held:
        raise typer.Exit(1)


@app.command()
def demo(output: Path):
    """Simulate a shared judge error and a human dispute without calling a model."""
    from .judge_demo import example

    try:
        audit, first, second, referee = example()
        typer.echo("Synthetic judges and reviewers. No evidence of real-world performance.")
        _prepare(audit, output)
        for name, review in zip(
            ("first", "second", "referee"), (first, second, referee), strict=True
        ):
            _save(output / f"{name}.json", review.model_dump(mode="json"))
        _write(audit, first, second, None, output / "initial")
        _write(audit, first, second, referee, output / "resolved")
    except (OSError, ValueError) as exc:
        _problem(exc)
