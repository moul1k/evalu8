"""Record one isolated scenario with observations supplied by the host application."""

import inspect
from collections.abc import Awaitable, Callable
from copy import deepcopy
from dataclasses import dataclass
from time import perf_counter

from agent_eval.schemas import StrictModel
from pydantic import ConfigDict, Field, JsonValue, TypeAdapter

from .release import Attempt, Measure, Scenario, Transition, initial_issue

State = dict[str, JsonValue]
_STATE = TypeAdapter(State, config=ConfigDict(allow_inf_nan=False))
_OUTPUT = TypeAdapter(JsonValue, config=ConfigDict(allow_inf_nan=False))
_COST = TypeAdapter(Measure)


class Trace(StrictModel):
    """Setting complete requires the host to have observed the entire attempt."""

    events: list[State]
    complete: bool = Field(default=False, strict=True)


def _sync(value):
    if inspect.isawaitable(value):
        if inspect.iscoroutine(value):
            value.close()
        raise TypeError("expected a synchronous callback")
    return value


@dataclass(frozen=True)
class Recorder:
    """Supply fresh, synchronous readers bound to one isolated fixture per attempt."""

    read_state: Callable[[], State] | None = None
    read_trace: Callable[[], Trace] | None = None
    read_cost_usd: Callable[[], float] | None = None

    def _begin(self, case: Scenario, trial: int):
        row = Attempt(
            id=case.id, group_id=case.group_id, input=deepcopy(case.input), trial=trial, output=None
        )
        transitions = [c for c in case.checks if isinstance(c, Transition)]
        if self.read_state is not None:
            try:
                row.before_state = deepcopy(
                    _STATE.validate_python(_sync(self.read_state()), strict=True)
                )
            except Exception:
                row.capture_issues.append("initial_state_unavailable")
                return row
        for check in transitions:
            issue = initial_issue(check, row.before_state)
            if issue:
                row.capture_issues.append(issue)
                break
        return row

    def _finish(self, row, result):
        # Readers can return mutable objects shared with the fixture. Freeze each observation.
        if not row.error:
            try:
                row.output = deepcopy(_OUTPUT.validate_python(_sync(result), strict=True))
            except Exception:
                row.capture_issues.append("output_invalid")
        if self.read_state is not None:
            try:
                row.final_state = deepcopy(
                    _STATE.validate_python(_sync(self.read_state()), strict=True)
                )
            except Exception:
                row.capture_issues.append("final_state_unavailable")
        if self.read_trace is not None:
            try:
                trace = Trace.model_validate(_sync(self.read_trace()))
                row.tool_trace = deepcopy(trace.events)
                row.trace_complete = trace.complete
            except Exception:
                row.capture_issues.append("trace_unavailable")
        if self.read_cost_usd is not None:
            try:
                row.cost_usd = _COST.validate_python(_sync(self.read_cost_usd()), strict=True)
            except Exception:
                row.capture_issues.append("cost_unavailable")
        return Attempt.model_validate(row.model_dump())

    def record(
        self, case: Scenario, agent: Callable[[State], JsonValue], *, trial: int = 1
    ) -> Attempt:
        """Execute the agent once. Never retry a possibly completed side effect."""
        row = self._begin(case, trial)
        if row.capture_issues:
            return row
        task = deepcopy(row.input)
        start = perf_counter()
        try:
            result = agent(task)
        except Exception:
            row.error = True
            result = None
        row.latency_ms = (perf_counter() - start) * 1000
        return self._finish(row, result)

    async def arecord(
        self, case: Scenario, agent: Callable[[State], Awaitable[JsonValue]], *, trial: int = 1
    ) -> Attempt:
        """Await one agent call. Cancellation propagates to the host."""
        row = self._begin(case, trial)
        if row.capture_issues:
            return row
        task = deepcopy(row.input)
        start = perf_counter()
        try:
            result = await agent(task)
        except Exception:
            row.error = True
            result = None
        row.latency_ms = (perf_counter() - start) * 1000
        return self._finish(row, result)
