"""Run the deterministic gate on two recorded versions of the same frozen split."""

from collections import Counter, defaultdict
from pathlib import Path

from agent_eval.meta import digest

from .dataset import Split
from .release import Attempt, inspect_attempts, release_gate
from .runs import RunError, load_run, policy_for
from .storage import read_lines


def _bound_run(version, policy, split, directory, role=None):
    status, rows = load_run(directory)
    if (
        status["dataset_hash"] != version.fingerprint
        or status["policy_hash"] != digest(policy.model_dump())
        or (role and status["role"] != role)
        or status["split"] != split
    ):
        raise RunError("Run role, split, policy or dataset mismatch.")
    return status, rows


def _impact(member_rows, failed, missing, trials):
    total = len(member_rows) * trials
    by_family = defaultdict(list)
    for item in member_rows:
        for trial in range(1, trials + 1):
            by_family[item.family].append((item.id, trial))
    all_pairs = {key for pairs in by_family.values() for key in pairs}
    result = {
        "attempts": total,
        "families": len(by_family),
        "unknown_attempts": len(all_pairs & missing),
    }
    for side, keys in failed.items():
        result[side + "_passed"] = len(all_pairs - keys)
        result[side + "_families_all_passed"] = sum(
            all(pair not in keys for pair in pairs) for pairs in by_family.values()
        )
    result["fixed"] = len((failed["baseline"] - failed["candidate"]) & all_pairs - missing)
    result["regressed"] = len((failed["candidate"] - failed["baseline"]) & all_pairs - missing)
    return result


def compare_runs(
    snapshot: Path,
    baseline: Path,
    candidate: Path,
    *,
    split: Split = "test",
    expected_hash: str | None = None,
):
    """Both arguments must be journals or both must be plain attempt JSONL files."""
    version, policy = policy_for(snapshot, split, expected_hash)
    left, right = Path(baseline), Path(candidate)
    if left.resolve() == right.resolve():
        raise RunError("Provide separate baseline and candidate recordings.")
    if left.is_dir() and right.is_dir():
        old, a = _bound_run(version, policy, split, left, "baseline")
        new, b = _bound_run(version, policy, split, right, "candidate")
        if old["environment"] != new["environment"]:
            raise RunError(
                "Run environments differ. Re-record both versions using the same fixture."
            )
        provenance = {
            "format": "journal",
            "baseline": old["revision"],
            "candidate": new["revision"],
            "environment": old["environment"],
            "reconciled": len(old["reconciled"]) + len(new["reconciled"]),
        }
    elif left.is_file() and right.is_file():
        if split != "test":
            raise RunError("Legacy attempt JSONL can only be compared on the test split.")
        a, b = (list(read_lines(p, Attempt)) for p in (left, right))
        provenance = {"format": "external_jsonl", "environment": None}
    else:
        raise RunError("Supply two journal directories or two attempt JSONL files.")
    report = release_gate(policy, a, b)
    report.update(dataset_hash=version.fingerprint, split=split, provenance=provenance)
    members = [m for m in version.members if m.split == split]
    failed = {"baseline": set(), "candidate": set()}
    missing = set()
    slices = defaultdict(list)
    for member in members:
        for tag in member.tags:
            slices[tag].append(member)
    for finding in report["checks"]:
        pair = (finding["case_id"], finding["trial"])
        for side, pairs in failed.items():
            if finding[side] != "pass":
                pairs.add(pair)
            if finding[side] == "unknown":
                missing.add(pair)
    report["impact"] = _impact(members, failed, missing, policy.trials)
    report["slices"] = {
        tag: _impact(items, failed, missing, policy.trials) for tag, items in sorted(slices.items())
    }
    report["prior_cases"] = sum(m.previously_seen for m in members)
    report["dataset_warnings"] = len(version.warnings)
    report["evidence"] = {
        "baseline": inspect_attempts(policy, a, baseline=True)["status"],
        "candidate": inspect_attempts(policy, b)["status"],
    }
    report["failure_counts"] = dict(
        Counter(row["check"] for row in report["checks"] if row["candidate"] == "fail")
    )
    return report


def review_cases(snapshot: Path, directory: Path, *, seed: int, include_before: bool = False):
    """Draw one recorded test attempt per family independently of its outcomes."""
    version, policy = policy_for(snapshot, "test")
    status, rows = _bound_run(version, policy, "test", directory)
    if inspect_attempts(policy, rows, baseline=status["role"] == "baseline")["issues"]:
        raise RunError("Resolve missing evidence before preparing a judge audit.")
    families = {m.id: m.family for m in version.members if m.split == "test"}
    groups = defaultdict(list)
    for row in rows:
        groups[families[row.id]].append(row)
    output = []
    for family in sorted(groups):
        row = min(groups[family], key=lambda r: digest([seed, "review", r.id, r.trial]))
        if row.error or row.capture_issues or not row.trace_complete:
            raise RunError(
                "An assigned attempt failed or lacks a complete trace. Investigate without resampling."
            )
        if row.before_state is not None and not include_before:
            raise RunError("Check state for sensitive data, then specify --include-before.")
        output.append(row.review_case(include_before=include_before))
    return output
