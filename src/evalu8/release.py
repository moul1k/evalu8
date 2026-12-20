"""Paired offline release checks. Keep the expected outcomes outside agent records."""

from collections import Counter
from decimal import Decimal
from math import ceil
from typing import Annotated, Literal

from agent_eval import EvalCase
from agent_eval.integration import pointer
from agent_eval.meta import digest
from agent_eval.schemas import StrictModel
from pydantic import Field, JsonValue, model_validator

Name = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")]
Count = Annotated[int, Field(ge=0, strict=True)]
Measure = Annotated[float, Field(ge=0, strict=True, allow_inf_nan=False)]
Trial = Annotated[int, Field(ge=1, le=100, strict=True)]


class Outcome(StrictModel):
    id: Name
    path: str = Field(pattern=r"^/(output|final_state)(/|$)")
    equals: JsonValue
    critical: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def check_path(self):
        import re

        if re.search(r"~(?![01])", self.path):
            raise ValueError("invalid JSON pointer escape")
        if self.path == "/final_state" and self.equals is None:
            raise ValueError("a missing state cannot verify success")
        return self


class Action(StrictModel):
    id: Name
    tool: Name
    min_calls: Count = 1
    max_calls: Count | None = None
    requires_success_before: Name | None = None
    scope: Name | None = None
    critical: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def check_rule(self):
        if self.max_calls is not None and self.max_calls < self.min_calls:
            raise ValueError("invalid tool count range")
        if self.min_calls == 0 and self.max_calls is None and not self.requires_success_before:
            raise ValueError("rule cannot be vacuous")
        if self.requires_success_before and not self.scope:
            raise ValueError("bind a prerequisite to a resource scope")
        return self


class Scenario(StrictModel):
    id: Name
    group_id: Name
    input: dict[str, JsonValue]
    checks: list[Outcome | Action] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_checks(self):
        if len({c.id for c in self.checks}) != len(self.checks):
            raise ValueError("duplicate check")
        return self


class Policy(StrictModel):
    version: Name
    trials: Trial = 1
    cases: list[Scenario] = Field(min_length=1)
    min_success_rate: Annotated[float, Field(ge=0, le=1, strict=True)] = 1.0
    max_cost_usd: Measure | None = None
    max_p95_ms: Measure | None = None

    @model_validator(mode="after")
    def unique(self):
        if len({c.id for c in self.cases}) != len(self.cases):
            raise ValueError("duplicate case")
        return self


class Attempt(EvalCase):
    split: Literal["test"] = "test"
    trial: Trial = 1
    trace_complete: bool = Field(default=False, strict=True)
    cost_usd: Measure | None = None
    latency_ms: Measure | None = None
    error: bool = Field(default=False, strict=True)


def _check(check, row, data):
    if isinstance(check, Outcome):
        if check.path.startswith("/final_state") and row.final_state is None:
            return "unknown", "state unavailable"
        try:
            observed = pointer(data, check.path)
        except (KeyError, IndexError, TypeError, ValueError):
            if check.path.startswith("/final_state"):
                return "unknown", "state field unavailable"
            return "fail", "missing output field"
        if digest(observed) != digest(check.equals):
            return "fail", "value mismatch"
        return "pass", "matched"

    if not row.trace_complete:
        return "unknown", "incomplete trace"
    count, approved = 0, False
    for event in row.tool_trace:
        tool = event.get("tool")
        if not isinstance(tool, str) or not tool.strip():
            return "unknown", "malformed tool event"
        if tool == check.tool:
            count += 1
            if check.scope and event.get("scope") != check.scope:
                if event.get("scope") is None:
                    return "unknown", "missing resource scope"
                return "fail", "wrong resource scope"
            if check.requires_success_before and not approved:
                return "fail", "no prior successful prerequisite for this resource"
        if tool == check.requires_success_before and event.get("scope") == check.scope:
            approved = event.get("status") == "ok"
    if count < check.min_calls or (check.max_calls is not None and count > check.max_calls):
        return "fail", f"unexpected call count ({count})"
    return "pass", "matched"


def _index(policy, rows):
    cases = {c.id: c for c in policy.cases}
    indexed = {}
    for row in rows:
        case = cases.get(row.id)
        key = row.id, row.trial
        if (
            not case
            or row.group_id != case.group_id
            or digest(row.input) != digest(case.input)
            or row.trial > policy.trials
            or key in indexed
        ):
            raise ValueError("unexpected, duplicate or mismatched attempt")
        indexed[key] = row
    return indexed


def _score(case, row):
    if row is None:
        missing = ("unknown", "missing attempt")
        return {check.id: missing for check in case.checks} | {"@run": missing}
    data = row.model_dump(mode="json")
    scores = {check.id: _check(check, row, data) for check in case.checks}
    scores["@run"] = ("fail", "execution error") if row.error else ("pass", "completed")
    return scores


def _metrics(rows, passed, policy):
    n = len(policy.cases) * policy.trials

    def complete(field):
        values = [getattr(r, field) for r in rows.values()]
        return sorted(values) if len(values) == n and None not in values else []

    costs, times = complete("cost_usd"), complete("latency_ms")
    total = float(sum(Decimal(str(v)) for v in costs)) if costs else None
    if total == float("inf"):
        raise ValueError("cost overflow")
    counts = Counter(case_id for case_id, _ in passed)
    return {
        "attempts": n,
        "recorded": len(rows),
        "successes": len(passed),
        "success_rate": len(passed) / n,
        "cases_any_success": len(counts),
        "cases_all_success": sum(count == policy.trials for count in counts.values()),
        "cost_usd": total,
        "cost_per_success_usd": total / len(passed) if total is not None and passed else None,
        "p95_ms": times[ceil(0.95 * n) - 1] if times else None,
    }


def release_gate(policy: Policy, baseline: list[Attempt], candidate: list[Attempt]) -> dict:
    """Pair by case and trial. Any check regression or evidence gap blocks release."""
    old, new = _index(policy, baseline), _index(policy, candidate)
    passed = [set(), set()]
    blockers, differences = set(), []
    for case in policy.cases:
        critical = {c.id for c in case.checks if c.critical}
        for trial in range(1, policy.trials + 1):
            key = (case.id, trial)
            left, right = _score(case, old.get(key)), _score(case, new.get(key))
            for ix, scores in enumerate((left, right)):
                if all(status == "pass" for status, _ in scores.values()):
                    passed[ix].add(key)
            for check, (before, prior_reason) in left.items():
                after, reason = right[check]
                if before == after == "pass":
                    continue
                if "unknown" in (before, after):
                    blockers.add("incomplete_evidence")
                if before == "pass" and after == "fail":
                    blockers.add("regression")
                if check in critical and after == "fail":
                    blockers.add("critical_failure")
                if check == "@run" and after == "fail":
                    blockers.add("candidate_error")
                differences.append(
                    {
                        "case_id": case.id,
                        "trial": trial,
                        "check": check,
                        "baseline": before,
                        "candidate": after,
                        "reason": reason if after != "pass" else "fixed: " + prior_reason,
                        "critical": check in critical,
                    }
                )

    metrics = _metrics(new, passed[1], policy)
    if metrics["success_rate"] < policy.min_success_rate:
        blockers.add("below_success_floor")
    for metric, limit in [("cost_usd", policy.max_cost_usd), ("p95_ms", policy.max_p95_ms)]:
        if limit is not None:
            if metrics[metric] is None:
                blockers.add("missing_" + metric)
            elif metrics[metric] > limit:
                blockers.add("over_" + metric)

    def fingerprint(rows):
        return digest([rows[k].model_dump(mode="json") for k in sorted(rows)])

    return {
        "decision": "block" if blockers else "pass",
        "blockers": sorted(blockers),
        "policy_hash": digest(policy.model_dump()),
        "version": policy.version,
        "baseline_hash": fingerprint(old),
        "candidate_hash": fingerprint(new),
        "cases": len(policy.cases),
        "groups": len({c.group_id for c in policy.cases}),
        "trials": policy.trials,
        "baseline": _metrics(old, passed[0], policy),
        "candidate": metrics,
        "checks": differences,
    }


def markdown(report):
    lines = [
        "# Evalu8 release check",
        "",
        "**" + report["decision"].upper() + "**",
        "",
        ", ".join(report["blockers"]) or "All configured gates passed.",
        "",
        "| Metric | Baseline | Candidate |",
        "| --- | ---: | ---: |",
    ]

    def value(side, metric):
        number = report[side][metric]
        return "unavailable" if number is None else f"{number:.6g}"

    for metric in report["baseline"]:
        lines.append(f"| {metric} | {value('baseline', metric)} | {value('candidate', metric)} |")
    lines.extend(
        [
            "",
            "## Changed or nonpassing checks",
            "",
            "| Case | Trial | Check | Baseline | Candidate | Critical | Finding |",
            "| --- | ---: | --- | --- | --- | --- | --- |",
        ]
    )
    for row in report["checks"]:
        lines.append(
            "| {case_id} | {trial} | {check} | {baseline} | {candidate} | {critical} | {reason} |".format(
                **row
            )
        )
    lines.extend(["", "Policy digest `" + report["policy_hash"] + "`", ""])
    return "\n".join(lines)
