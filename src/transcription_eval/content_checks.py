"""Strict reference comparisons for offline regression tests."""

from collections import Counter
from datetime import UTC, datetime

from .schemas import BenchmarkCase, MeetingOutput, StrictModel


def _spaces(text: str) -> str:
    return " ".join(text.split())


def _key(item: StrictModel) -> tuple:
    fields = item.model_dump(exclude={"id", "evidence"})
    for field, value in fields.items():
        if isinstance(value, str):
            fields[field] = _spaces(value)
        elif isinstance(value, datetime) and value.utcoffset() is not None:
            fields[field] = value.astimezone(UTC)
        elif field == "attendees":
            fields[field] = tuple(sorted(_spaces(name) for name in value))
    return tuple(sorted(fields.items()))


def check_content(case: BenchmarkCase, candidate: MeetingOutput) -> dict:
    """Compare facts as multisets and check quotes separately. Never echo meeting text."""
    transcript = _spaces(case.input.transcript)
    issues = {}
    for group in MeetingOutput.model_fields:
        items = getattr(candidate, group)
        expected = Counter(map(_key, getattr(case.expected, group)))
        actual = Counter(map(_key, items))
        invalid_quotes = []
        for index, item in enumerate(items):
            quote = _spaces(item.evidence)
            if not quote or quote not in transcript:
                invalid_quotes.append(index)
        if actual != expected or invalid_quotes:
            issues[group] = {
                "missing": (expected - actual).total(),
                "extra": (actual - expected).total(),
                "invalid_quote_indices": invalid_quotes,
            }
    return {"case_id": case.id, "passed": not issues, "issues": issues}
