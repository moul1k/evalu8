"""Replay saved outputs against the original rubric without re-running any agents."""

import json

from agent_eval import Submission
from agent_eval.demo import write_json
from agent_eval.meta import bundle_from_cases, digest, validate_submission
from agent_eval.runner import run


def _count(judgments, truth):
    values = {j.case_id: j.verdict for j in judgments}
    if set(values) != set(truth) or any(v not in {"pass", "fail"} for v in values.values()):
        raise ValueError("cross-grade needs complete binary labels")
    return {
        "passes": sum(v == "pass" for v in values.values()),
        "wrong_passes": sum(v == "pass" and not truth[k] for k, v in values.items()),
        "wrong_failures": sum(v == "fail" and truth[k] for k, v in values.items()),
    }


def _arm(folder, name, tasks, original, frozen, judge, configuration, info):
    saved = json.loads((folder / f"{name}-cases.json").read_bytes())
    current = bundle_from_cases(saved["cases"], frozen)
    if current != saved:
        raise ValueError("saved cases or frozen rubric changed")
    labels = Submission.model_validate_json((folder / f"{name}.json").read_bytes())
    validate_submission(labels, current)
    cases = current["cases"]
    if labels.kind != "judge" or len(cases) != len(tasks):
        raise ValueError("missing cases or invalid submission")
    truth = {}
    for case, task in zip(cases, tasks, strict=True):
        if case != task.case(case["output"], case["tool_trace"]).model_dump(mode="json"):
            raise ValueError("unexpected task")
        truth[task.id] = digest(case["output"]) == digest(task.expected_output)
    revised = _count(labels.judgments, truth)
    if revised["wrong_passes"] or revised["wrong_failures"]:
        raise ValueError("frozen judge no longer matches reference")
    previous = bundle_from_cases(cases, original)
    info["calls"] += len(cases)
    before = run(
        previous,
        judge,
        "original-rubric",
        split=tasks[0].split,
        configuration=configuration,
        max_calls=len(cases),
    )
    if before.metadata["errors"]:
        raise ValueError("incomplete original judge")
    old = _count(before.judgments, truth)
    write_json(folder / f"{name}-original.json", before.model_dump(mode="json"))
    return {"original": old, "revised": revised, "reference": {"passes": sum(truth.values())}}


def cross_grade(folder, plan, frozen, judge, configuration, info):
    """After a completed comparison only. Keep test labels out of both editors."""
    old = plan.rubric
    result = {
        "original_rubric": digest(old.model_dump()),
        "revised_rubric": digest(frozen.model_dump()),
        "splits": {},
    }
    lines = [
        "# Same outputs, two rubrics",
        "",
        "Each row counts passes on identical saved outputs. Agent calls are never repeated.",
        "",
        "| Split | Agent | Attempts | Original | Revised | Reference | Original wrong passes | Original wrong failures |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for split in ("development", "test"):
        tasks = [t for t in plan.tasks if t.split == split]
        scores = result["splits"][split] = {}
        for variant in ("baseline", "candidate"):
            n = len(tasks) * info["trials"]
            totals = {"attempts": n}
            for trial in range(1, info["trials"] + 1):
                arm = _arm(
                    folder,
                    f"{split}-{variant}-{trial}",
                    tasks,
                    old,
                    frozen,
                    judge,
                    configuration,
                    info,
                )
                for grader, values in arm.items():
                    counts = totals.setdefault(grader, {})
                    for key, value in values.items():
                        counts[key] = counts.get(key, 0) + value
            scores[variant] = totals
            before = totals["original"]
            lines.append(
                f"| {split} | {variant} | {n} | {before['passes']} | {totals['revised']['passes']} | {totals['reference']['passes']} | {before['wrong_passes']} | {before['wrong_failures']} |"
            )
        delta = {
            key: scores["candidate"][key]["passes"] - scores["baseline"][key]["passes"]
            for key in ("original", "revised", "reference")
        }
        scores["candidate_minus_baseline"] = delta
        scores["direction_changed"] = (delta["original"] > 0) != (delta["revised"] > 0)
    lines.extend(
        [
            "",
            "Reference means exact authored JSON. The revised judge was required to agree with that reference for this run to reach replay. Agreement here cannot establish generalization.",
            "",
        ]
    )
    write_json(folder.parent / "cross-grade.json", result)
    (folder.parent / "cross-grade.md").write_text("\n".join(lines), encoding="utf-8")
    return result
