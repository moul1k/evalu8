"""Domain-independent evaluation commands plus optional meeting workflows."""

import json
import tempfile
from pathlib import Path

import typer
from agent_eval import Judgment
from agent_eval import cli as kit
from agent_eval.skill_adapters import CommandAgent, CommandProposer, invoke
from agent_eval.skill_cli import command
from pydantic import ValidationError

from .checks_cli import gaps, gate, gate_schema, init, policy_digest, preflight
from .dataset_cli import app as dataset_app
from .feedback import FeedbackPlan, cycle, export_pair
from .judge_cli import app as judge_app
from .run_cli import app as runs_app
from .run_cli import check

app = typer.Typer(no_args_is_help=True, help="Evaluate agent runs and test instruction changes.")
app.command("gate")(gate)
app.command("check")(check)
app.add_typer(runs_app, name="runs", help="Inspect, recover and export local run journals.")
app.command("init")(init)
app.add_typer(
    dataset_app, name="dataset", help="Freeze, verify and compare incident-aware datasets."
)
app.command("preflight")(preflight)
app.command("gate-schema")(gate_schema)
app.command("policy-digest")(policy_digest)
app.add_typer(gaps, name="gaps", help="Find missing criteria through independent human review.")
app.add_typer(judge_app, name="judge", help="Audit judge approvals with blinded human review.")
for name, func in {
    "demo": kit.demo,
    "import-records": kit.import_records,
    "convert": kit.convert,
    "prepare": kit.prepare,
    "run": kit.run_command,
    "validate": kit.validate,
    "audit": kit.audit_command,
    "compare": kit.compare_command,
    "repeats": kit.repeats,
    "doctor": kit.doctor,
}.items():
    app.command(name)(func)
app.add_typer(kit.challenge_app, name="challenge", help="Stress-test evaluator behavior.")
app.add_typer(kit.study_app, name="study", help="Run reproducible evaluation studies.")
app.add_typer(kit.skill_app, name="improve", help="Run a single fixed-rubric skill experiment.")
feedback = typer.Typer(no_args_is_help=True)
app.add_typer(feedback, name="feedback", help="Calibrate a rubric, then test a Markdown edit.")


def _show(result):
    typer.echo(json.dumps({k: v for k, v in result.items() if k != "seen"}, indent=2))
    if result["decision"] in ("blocked", "reject"):
        raise typer.Exit(1)


@feedback.command()
def demo(output: Path):
    """Run an offline inventory example in a new directory."""
    from .inventory import demo as exercise

    _show(exercise(output))


@feedback.command()
def schema():
    """Print the JSON plan schema."""
    typer.echo(json.dumps(FeedbackPlan.model_json_schema(), indent=2))


@feedback.command("run")
def run_cycle(
    plan: Path,
    target: Path,
    output: Path,
    *,
    agent_command: str = typer.Option(...),
    judge_command: str = typer.Option(...),
    revise_command: str = typer.Option(...),
    coach_command: str = typer.Option(...),
    timeout: int = typer.Option(45, min=1, max=300),
    trials: int = typer.Option(1, min=1, max=10),
    max_calls: int = typer.Option(100, min=1),
    snapshot: Path | None = None,
    expected_hash: str | None = None,
    cross_grade: bool = False,
):
    """Run four trusted JSON adapters. Use absolute script paths."""
    try:
        design = FeedbackPlan.model_validate_json(plan.read_bytes())
        commands = {
            role: command(value)
            for role, value in {
                "judge": judge_command,
                "agent": agent_command,
                "revise": revise_command,
                "coach": coach_command,
            }.items()
        }

        def call(role, data):
            with tempfile.TemporaryDirectory() as tmp:
                return invoke(commands[role], data, Path(tmp), timeout)

        class Judge:
            def evaluate(self, case, criterion):
                return Judgment.model_validate(
                    call(
                        "judge",
                        {
                            "schema_version": "1",
                            "case": case.model_dump(mode="json"),
                            "criterion": criterion.model_dump(),
                            "output_schema": Judgment.model_json_schema(),
                        },
                    )
                )

        result = cycle(
            design,
            target,
            output,
            agent=CommandAgent(commands["agent"], timeout),
            judge=Judge(),
            revise=lambda data: call("revise", data),
            coach=CommandProposer(commands["coach"], timeout),
            configuration={**commands, "timeout": timeout},
            trials=trials,
            max_calls=max_calls,
            snapshot=snapshot,
            expected_hash=expected_hash,
            cross_grade=cross_grade,
        )
    except (ValidationError, OSError, ValueError, KeyError, TypeError) as exc:
        raise typer.BadParameter(
            f"{type(exc).__name__}: check the plan, target markers, command arrays, "
            "call limit and unused output path."
        ) from None
    _show(result)


@feedback.command("export")
def export(run_dir: Path, destination: Path):
    """Export a reviewed skill and frozen rubric as a fresh, versioned pair."""
    try:
        export_pair(run_dir, destination)
    except (OSError, ValueError, KeyError, TypeError):
        raise typer.BadParameter("Check eligibility, run files and unused destination.") from None
    typer.echo(f"Exported {destination}")


if __name__ == "__main__":
    app()
