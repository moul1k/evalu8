"""Measure local evaluation overhead and check known outcomes. No network or API keys."""

import argparse
import json
import platform
from pathlib import Path
from time import perf_counter

from evalu8 import Recorder, Session, Trace, build_dataset, compare_runs, run_suite, verify_dataset
from evalu8.reports import write_report


def setup(output, cases, trials):
    """Two requests per source incident. Represent repeated execution with trials."""
    policy = {"version": "fulfillment-v1", "trials": trials, "cases": []}
    with (output / "lineage.jsonl").open("x", encoding="utf-8") as lineage:
        for i in range(cases):
            key = f"case-{i}"
            policy["cases"].append(
                {
                    "id": key,
                    "group_id": key,
                    "input": {"order": i, "quantity": 1 + i % 4},
                    "checks": [
                        {
                            "id": "stock",
                            "path": "/final_state/remaining",
                            "before": 10,
                            "after": 9 - i % 4,
                            "critical": True,
                        },
                        {"id": "one-call", "tool": "dispatch", "max_calls": 1, "critical": True},
                    ],
                }
            )
            lineage.write(
                json.dumps(
                    {
                        "id": key,
                        "source_id": f"issue-{i // 2}",
                        "tags": ["bulk" if i % 4 >= 2 else "single-or-pair"],
                    }
                )
                + "\n"
            )
    (output / "policy.json").write_text(json.dumps(policy), encoding="utf-8")


def factory(variant):
    def create(ctx):
        stock = {"remaining": 10}
        calls = []

        def dispatch(units):
            calls.append({"tool": "dispatch", "status": "ok", "attempt": ctx.attempt_id})
            stock["remaining"] -= units

        def agent(task):
            # The baseline duplicates requests ending in 0 or 1. The candidate
            # fixes those, but duplicates the first trial of requests ending in 2.
            dispatch(task["quantity"])
            if (variant == "baseline" and task["order"] % 10 in (0, 1)) or (
                variant == "candidate" and task["order"] % 10 == 2 and ctx.trial == 1
            ):
                dispatch(task["quantity"])
            return "Dispatched"

        return Session(agent, Recorder(lambda: stock, lambda: Trace(events=calls, complete=True)))

    return create


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cases", type=int, default=100)
    parser.add_argument("--trials", type=int, default=2)
    args = parser.parse_args()
    if args.cases < 10 or args.cases % 10 or not 1 <= args.trials <= 100:
        parser.error("Use a positive multiple of ten cases and 1 to 100 trials.")
    root = args.output
    root.mkdir(parents=True, exist_ok=False)
    setup(root, args.cases, args.trials)
    timings = {}
    start = perf_counter()
    snapshot = root / "snapshot"
    version = build_dataset(root / "policy.json", snapshot, lineage=root / "lineage.jsonl")
    timings["build"] = perf_counter() - start
    start = perf_counter()
    verify_dataset(snapshot, version.fingerprint)
    timings["verify"] = perf_counter() - start
    for role in ("baseline", "candidate"):
        start = perf_counter()
        run_suite(
            snapshot,
            root / role,
            factory(role),
            role=role,
            revision=role,
            environment="local-v1",
            expected_hash=version.fingerprint,
        )
        timings[role] = perf_counter() - start
    start = perf_counter()
    result = compare_runs(
        snapshot, root / "baseline", root / "candidate", expected_hash=version.fingerprint
    )
    write_report(result, root / "report")
    timings["compare_and_render"] = perf_counter() - start
    impact = result["impact"]
    if (
        impact["fixed"] != args.cases * args.trials // 5
        or impact["regressed"] != args.cases // 10
        or impact["families"] != args.cases // 2
        or result["decision"] != "block"
    ):
        raise RuntimeError("Recovered outcomes differ from known fixture results.")
    summary = {
        "python": platform.python_version(),
        "platform": platform.system(),
        "cases": args.cases,
        "trials": args.trials,
        "decision": result["decision"],
        "impact": impact,
        "seconds": {k: round(v, 3) for k, v in timings.items()},
    }
    (root / "timing.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
