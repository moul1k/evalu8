import json
from datetime import UTC
from pathlib import Path

import pytest
from typer.testing import CliRunner

from transcription_eval.agent import load_cases
from transcription_eval.cli import app
from transcription_eval.content_checks import check_content
from transcription_eval.schemas import MeetingOutput

CASES = {c.id: c for c in load_cases(Path(__file__).parents[1] / "data/benchmark.jsonl")}
ACTION = CASES["actions-explicit-owner-date"]


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_reference_content_passes_with_new_ids(case):
    output = case.expected.model_copy(deep=True)
    for group in MeetingOutput.model_fields:
        for item in getattr(output, group):
            item.id = "new"
    assert check_content(case, output)["passed"]


@pytest.mark.parametrize("field,value", [
    ("task", "Cancel the budget review"), ("owner", "Maya"), ("due_at", None),
])
def test_same_id_cannot_hide_changed_facts(field, value):
    output = ACTION.expected.model_copy(deep=True)
    setattr(output.action_items[0], field, value)
    issue = check_content(ACTION, output)["issues"]["action_items"]
    assert issue == {"missing": 1, "extra": 1, "invalid_quote_indices": []}


@pytest.mark.parametrize("quote", [" ", "Jordan: I refuse."])
def test_evidence_must_be_nonempty_and_in_source(quote):
    output = ACTION.expected.model_copy(deep=True)
    output.action_items[0].evidence = quote
    issue = check_content(ACTION, output)["issues"]["action_items"]
    assert issue == {"missing": 0, "extra": 0, "invalid_quote_indices": [0]}


def test_duplicate_does_not_collapse():
    output = ACTION.expected.model_copy(deep=True)
    output.action_items.append(output.action_items[0])
    assert check_content(ACTION, output)["issues"]["action_items"]["extra"] == 1


def test_event_order_timezone_and_status():
    case = CASES["calendar-explicit"]
    output = case.expected.model_copy(deep=True)
    event = output.calendar_events[0]
    event.attendees.reverse()
    event.start_at = event.start_at.astimezone(UTC)
    event.evidence = "Ana:   Confirmed, invite Priya too."
    assert check_content(case, output)["passed"]
    event.status = "tentative"
    assert not check_content(case, output)["passed"]


def test_cli_exit_codes_and_redaction(tmp_path):
    runner = CliRunner()
    path = tmp_path / "candidate.json"
    args = ["check", ACTION.id, str(path)]
    path.write_text(ACTION.expected.model_dump_json(), encoding="utf-8")
    result = runner.invoke(app, args)
    assert result.exit_code == 0 and json.loads(result.stdout)["passed"]
    path.write_text("{}", encoding="utf-8")
    result = runner.invoke(app, args)
    assert result.exit_code == 1 and not json.loads(result.stdout)["passed"]
    path.write_text('{"action_items": "sensitive sample"}', encoding="utf-8")
    result = runner.invoke(app, args)
    assert result.exit_code == 2 and "sensitive sample" not in result.output
    assert runner.invoke(app, ["check", "unknown", str(path)]).exit_code == 2
