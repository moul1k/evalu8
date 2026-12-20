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


class Transition(StrictModel):
    """Require a specific starting fixture and an observed change at the same pointer."""

    id: Name
    path: str = Field(pattern=r"^/final_state(/|$)")
    before: JsonValue
    after: JsonValue
    critical: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def check_transition(self):
        for value in (self.before, self.after):
            Outcome(id=self.id, path=self.path, equals=value)
            if self.path == "/final_state" and not isinstance(value, dict):
                raise ValueError("state snapshots must be objects")
        if digest(self.before) == digest(self.after):
            raise ValueError("use an outcome check for an unchanged value")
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
    checks: list[Outcome | Action | Transition] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_checks(self):
        if len({c.id for c in self.checks}) != len(self.checks):
            raise ValueError("duplicate check")
        paths = [c.path for c in self.checks if isinstance(c, Transition)]
        if len(set(paths)) != len(paths):
            raise ValueError("use one transition per path")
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


CaptureIssue = Literal[
    "initial_state_unavailable",
    "precondition_failed",
    "final_state_unavailable",
    "trace_unavailable",
    "output_invalid",
    "cost_unavailable",
]


class Attempt(EvalCase):
    split: Literal["test"] = "test"
    trial: Trial = 1
    before_state: dict[str, JsonValue] | None = None
    capture_issues: list[CaptureIssue] = Field(default_factory=list)
    trace_complete: bool = Field(default=False, strict=True)
    cost_usd: Measure | None = None
    latency_ms: Measure | None = None
    error: bool = Field(default=False, strict=True)

    def review_case(self, *, include_before=False):
        if self.error or self.capture_issues or not self.trace_complete:
            raise ValueError("Resolve errors and incomplete traces before review.")
        data = self.model_dump(include=set(EvalCase.model_fields))
        if self.before_state is not None:
            if not include_before:
                raise ValueError("Initial state export requires consent.")
            data["tool_trace"].insert(
                0, {"type": "evalu8.initial_state", "state": self.before_state}
            )
        data["id"] = f"{self.id}--trial-{self.trial}"
        return EvalCase.model_validate(data)

    @property
    def skipped(self):
        return bool(
            {"initial_state_unavailable", "precondition_failed"}.intersection(self.capture_issues)
        )


def initial_issue(check: Transition, state):
    if state is None:
        return "initial_state_unavailable"
    try:
        observed = pointer({"final_state": state}, check.path)
    except (KeyError, IndexError, TypeError, ValueError):
        return "initial_state_unavailable"
    if digest(observed) != digest(check.before):
        return "precondition_failed"
    return None


def _check(check, row, data):
    if isinstance(check, Transition):
        issue = initial_issue(check, row.before_state)
        if issue:
            return "unknown", issue
        check = Outcome(id=check.id, path=check.path, equals=check.after)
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


class PairingError(ValueError):
    """Safe to show in CLI diagnostics. Never include raw inputs or untrusted IDs."""


def _index(policy, rows):
    cases = {c.id: c for c in policy.cases}
    indexed = {}
    for number, row in enumerate(rows, 1):
        case = cases.get(row.id)
        key = row.id, row.trial
        if not case:
            raise PairingError(f"Record {number} has an unknown case ID.")
        if row.group_id != case.group_id:
            raise PairingError(f"Record {number} has a different group from the policy.")
        if digest(row.input) != digest(case.input):
            raise PairingError(f"Record {number} has a different input from the policy.")
        if row.trial > policy.trials:
            raise PairingError(f"Record {number} exceeds the policy trial count.")
        if key in indexed:
            raise PairingError(f"Record {number} repeats a case and trial.")
        indexed[key] = row
    return indexed


def _score(case, row):
    if row is None:
        missing = ("unknown", "missing attempt")
        return {check.id: missing for check in case.checks} | {"@run": missing, "@capture": missing}
    data = row.model_dump(mode="json")
    scores = {check.id: _check(check, row, data) for check in case.checks}
    scores["@run"] = ("fail", "execution error") if row.error else ("pass", "completed")
    scores["@capture"] = ("pass", "recorded")
    if row.capture_issues:
        scores["@capture"] = ("unknown", ", ".join(row.capture_issues))
        if row.skipped:
            scores["@run"] = ("unknown", "skipped before execution")
            for check in case.checks:
                scores[check.id] = ("unknown", "skipped before execution")
        elif "output_invalid" in row.capture_issues:
            for check in case.checks:
                if isinstance(check, Outcome) and check.path.startswith("/output"):
                    scores[check.id] = ("unknown", "unusable agent output")
    return scores


def inspect_attempts(policy: Policy, rows: list[Attempt], *, baseline: bool = False) -> dict:
    """Check evidence readiness. Observed agent failures are valid evidence."""
    indexed = _index(policy, rows)
    issues = []
    for case in policy.cases:
        for trial in range(1, policy.trials + 1):
            row = indexed.get((case.id, trial))
            context = {"case_id": case.id, "trial": trial}
            if row is None:
                issues.append({**context, "check": "@run", "reason": "missing attempt"})
                continue
            for check, (status, reason) in _score(case, row).items():
                if status == "unknown" and (not row.skipped or check == "@capture"):
                    issues.append({**context, "check": check, "reason": reason})
            if not baseline and not row.skipped:
                for field, limit in (
                    ("cost_usd", policy.max_cost_usd),
                    ("latency_ms", policy.max_p95_ms),
                ):
                    if limit is not None and getattr(row, field) is None:
                        issues.append(
                            {**context, "check": "@metrics", "reason": "missing " + field}
                        )
    return {
        "status": "incomplete" if issues else "ready",
        "policy_hash": digest(policy.model_dump()),
        "role": "baseline" if baseline else "candidate",
        "planned": len(policy.cases) * policy.trials,
        "recorded": len(indexed),
        "execution_errors": sum(row.error for row in rows),
        "issues": issues,
    }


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
                causes = []
                if "unknown" in (before, after):
                    causes.append("incomplete_evidence")
                if before == "pass" and after == "fail":
                    causes.append("regression")
                if check in critical and after == "fail":
                    causes.append("critical_failure")
                if check == "@run" and after == "fail":
                    causes.append("candidate_error")
                blockers.update(causes)
                differences.append(
                    {
                        "case_id": case.id,
                        "trial": trial,
                        "check": check,
                        "baseline": before,
                        "candidate": after,
                        "reason": reason
                        if after != "pass"
                        else (
                            "baseline: " + prior_reason
                            if before == "unknown"
                            else "fixed: " + prior_reason
                        ),
                        "critical": check in critical,
                        "blockers": causes,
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
        # Keep version-one fingerprints stable when no new evidence was supplied.
        records = []
        for k in sorted(rows):
            data = rows[k].model_dump(mode="json")
            if data["before_state"] is None:
                del data["before_state"]
            if not data["capture_issues"]:
                del data["capture_issues"]
            records.append(data)
        return digest(records)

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
