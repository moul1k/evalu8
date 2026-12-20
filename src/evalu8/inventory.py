"""Synthetic inventory exercise. Policy switches are explicit, not language understanding."""

from pathlib import Path

from agent_eval.demo import write_json
from agent_eval.meta import Judgment
from agent_eval.skill_adapters import Response
from agent_eval.skill_patch import sha

from .feedback import FeedbackPlan, cycle

RULE = "Available units equal on-hand units minus reserved units."
PROCEDURE = "Subtract the reserved quantity once before returning the available count."
ORIGINAL = """# Inventory assistant

Return an integer. Never change the inventory.

<!-- agent-eval:start -->
Return the on-hand quantity.
<!-- agent-eval:end -->
"""


def plan():
    def row(name, stock, reserved, value, split):
        return {
            "id": name,
            "group_id": name,
            "split": split,
            "input": {"on_hand": stock, "reserved": reserved},
            "final_state": {"available": value, "on_hand": stock},
        }

    def pair(name, stock, reserved, verified):
        return [
            {
                "case": dict(
                    row(name + suffix, stock, reserved, verified, "discovery"),
                    group_id=name,
                    output=output,
                ),
                "expected": expected,
            }
            for suffix, output, expected in [("-a", verified, "pass"), ("-b", stock, "fail")]
        ]

    tasks = [
        dict(row(name, stock, held, verified, split), expected_output=verified)
        for name, stock, held, verified, split in [
            ("dev-free", 5, 0, 5, "development"),
            ("dev-some", 9, 2, 7, "development"),
            ("dev-all", 6, 6, 0, "development"),
            ("test-free", 7, 0, 7, "test"),
            ("test-some", 34, 8, 26, "test"),
            ("test-all", 11, 11, 0, "test"),
            ("test-one", 25, 24, 1, "test"),
        ]
    ]
    return FeedbackPlan(
        rubric={
            "id": "availability",
            "version": "1",
            "criteria": [
                {
                    "id": "count",
                    "question": "How many units are available to promise?",
                    "pass_condition": "Return the on-hand quantity.",
                    "fail_condition": "The reported quantity differs from on-hand units.",
                }
            ],
        },
        discovery=pair("sample", 12, 2, 10),
        controls=pair("control", 18, 4, 14)
        + [{"case": dict(row("free", 8, 0, 8, "discovery"), output=8), "expected": "pass"}],
        tasks=tasks,
    )


class Judge:
    def evaluate(self, case, criterion):
        rules = {"Return the on-hand quantity.": "on_hand", RULE: "available"}
        key = rules[criterion.pass_condition]
        observed = case.final_state[key]
        passed = type(case.output) is int and case.output == observed
        return Judgment(
            case_id=case.id,
            criterion_id=criterion.id,
            verdict="pass" if passed else "fail",
            rationale=f"Compare to the inventory snapshot field {key}.",
        )


def revise(feedback):
    discrepancies = [r for r in feedback["results"] if r["expected"] != r["predicted"]]
    if not discrepancies:
        raise ValueError("no discrepancy")
    rubric = feedback["rubric"]
    rubric["version"] = "2"
    rubric["criteria"][0].update(
        pass_condition=RULE, fail_condition="Reported units differ from available stock."
    )
    return {"hypothesis": "Held stock cannot be promised twice.", "rubric": rubric}


def coach(feedback):
    failed = [r for r in feedback["examples"] if not r["pass"]]
    if not failed or not all(
        r["output"] - r["expected_output"] == r["input"]["reserved"] for r in failed
    ):
        raise ValueError("no supported correction")
    return {"hypothesis": "The excess matches reservations.", "instructions": PROCEDURE}


def agent(path, task):
    data = path.read_bytes()
    text = data.decode()
    units = task["on_hand"]
    if RULE in text and PROCEDURE in text:
        units -= task["reserved"]
    return Response(output=units, loaded_sha256=sha(data))


def demo(folder: Path):
    folder.mkdir(parents=True, exist_ok=False)
    target = folder / "SKILL.md"
    target.write_text(ORIGINAL, encoding="utf-8")
    design = plan()
    write_json(folder / "plan.json", design.model_dump())
    return cycle(
        design,
        target,
        folder / "run",
        agent=agent,
        judge=Judge(),
        revise=revise,
        coach=coach,
        cross_grade=True,
        configuration={
            "judge": {"name": "stock-v1"},
            "agent": "inventory-policy-v1",
            "coach": "reservations-v1",
            "revise": "rule-v1",
        },
    )
