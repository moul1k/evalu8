"""Minimal JSON bridge to the four inventory adapters. Install Evalu8 before use."""

import json
import sys
from pathlib import Path

from evalu8 import Criterion, EvalCase
from evalu8.inventory import Judge, agent, coach, revise


def main(role, payload):
    if role == "agent":
        return agent(Path(payload["instruction_file"]), payload["input"]).model_dump()
    if role == "judge":
        return (
            Judge()
            .evaluate(
                EvalCase.model_validate(payload["case"]),
                Criterion.model_validate(payload["criterion"]),
            )
            .model_dump()
        )
    if role == "revise":
        return revise(payload)
    if role == "coach":
        return coach(payload)
    raise ValueError("unknown role")


if __name__ == "__main__":
    json.dump(main(sys.argv[1], json.load(sys.stdin)), sys.stdout)
