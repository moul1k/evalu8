"""Local execution journal. Reserve each attempt before touching a fixture."""

import sqlite3
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import uuid4

from agent_eval.meta import digest
from agent_eval.schemas import StrictModel
from pydantic import JsonValue

from .dataset import DatasetError, Hash, Manifest, Split
from .recorder import Recorder, State
from .release import Attempt, Name, Policy
from .snapshots import verify_dataset
from .storage import parse, read

Role = Literal["baseline", "candidate"]


class RunError(ValueError):
    """A diagnostic safe for an operator. Do not include application payloads."""


class RunSpec(StrictModel):
    schema_version: Literal["1"] = "1"
    dataset_hash: Hash
    policy_hash: Hash
    split: Split
    role: Role
    revision: Name
    environment: Name
    planned: int


@dataclass(frozen=True)
class TrialContext:
    attempt_id: str
    case_id: str
    group_id: str
    trial: int


@dataclass(frozen=True)
class Session:
    agent: Callable[[State], JsonValue]
    recorder: Recorder
    close: Callable[[], None] | None = None


def policy_for(
    snapshot: Path, split: Split, expected_hash: str | None = None
) -> tuple[Manifest, Policy]:
    version = verify_dataset(snapshot, expected_hash)
    if version.kind != "policy" or split not in version.files:
        raise DatasetError("Select a nonempty split from a policy snapshot.")
    policy = read(Path(snapshot) / f"{split}.json", Policy)
    return version, policy


@contextmanager
def _db(directory, *, create=False, write=False):
    directory = Path(directory)
    db = directory / "journal.sqlite3"
    if create:
        directory.mkdir(parents=True, exist_ok=False)
    elif not db.is_file():
        raise RunError("No run journal found in that directory.")
    try:
        conn = sqlite3.connect(db, timeout=5)
        try:
            if create or write:
                conn.execute("PRAGMA synchronous=FULL")
            else:
                conn.execute("PRAGMA query_only=ON")
            yield conn
        finally:
            conn.close()
    except sqlite3.Error:
        raise RunError(
            "Journal unavailable, conflicting writer or invalid journal. Inspect runs status."
        ) from None


def _init(conn, spec):
    with conn:
        conn.execute("CREATE TABLE run (spec TEXT NOT NULL)")
        conn.execute("INSERT INTO run VALUES (?)", (spec.model_dump_json(),))
        conn.execute("""CREATE TABLE attempts (
            attempt_id TEXT PRIMARY KEY, case_id TEXT NOT NULL, trial INTEGER NOT NULL,
            started TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(case_id,trial))""")
        conn.execute("""CREATE TABLE results (
            attempt_id TEXT PRIMARY KEY, record TEXT NOT NULL, reviewer TEXT,
            finished TEXT DEFAULT CURRENT_TIMESTAMP)""")


def _spec(conn):
    row = conn.execute("SELECT spec FROM run").fetchone()
    if not row:
        raise RunError("Run metadata missing.")
    return parse(row[0], RunSpec)


def _status(conn):
    spec = _spec(conn)
    pending = []
    recovered = []
    started = 0
    for key, case, trial, finished, reviewer in conn.execute(
        """SELECT a.attempt_id,a.case_id,a.trial,r.finished,r.reviewer
        FROM attempts a LEFT JOIN results r USING(attempt_id) ORDER BY a.rowid"""
    ):
        started += 1
        entry = {"attempt_id": key, "case_id": case, "trial": trial}
        if not finished:
            pending.append(entry)
        if reviewer:
            recovered.append({**entry, "reviewer": reviewer})
    complete = started - len(pending)
    return {
        **spec.model_dump(),
        "completed": complete,
        "remaining": spec.planned - started,
        "pending": pending,
        "reconciled": recovered,
    }


def run_status(directory: Path):
    with _db(directory) as conn:
        return _status(conn)


def run_suite(
    snapshot: Path,
    directory: Path,
    factory: Callable[[TrialContext], Session],
    *,
    role: Role,
    revision: str,
    environment: str,
    split: Split = "test",
    expected_hash: str | None = None,
    resume: bool = False,
    max_attempts: int | None = None,
):
    """One fresh session per attempt. Existing work is never silently replayed."""
    manifest, policy = policy_for(snapshot, split, expected_hash)
    spec = RunSpec(
        dataset_hash=manifest.fingerprint,
        policy_hash=digest(policy.model_dump()),
        split=split,
        role=role,
        revision=revision,
        environment=environment,
        planned=len(policy.cases) * policy.trials,
    )
    if max_attempts is not None and (type(max_attempts) is not int or max_attempts < 1):
        raise RunError("max_attempts must be a positive integer.")
    count = 0
    with _db(directory, create=not resume, write=True) as conn:
        if resume:
            if _spec(conn) != spec:
                raise RunError(
                    "Resume requires the same dataset, split, policy, revision, environment and role."
                )
            if _status(conn)["pending"]:
                raise RunError(
                    "Unresolved attempt. Inspect runs status and reconcile before resuming."
                )
        else:
            _init(conn, spec)
        for case in policy.cases:
            for trial in range(1, policy.trials + 1):
                prior = conn.execute(
                    """SELECT r.finished FROM attempts a
                    LEFT JOIN results r USING(attempt_id) WHERE a.case_id=? AND a.trial=?""",
                    (case.id, trial),
                ).fetchone()
                if prior:
                    if not prior[0]:
                        raise RunError("Another attempt is pending. Inspect runs status.")
                    continue
                if max_attempts is not None and count >= max_attempts:
                    return _status(conn)
                ctx = TrialContext(uuid4().hex, case.id, case.group_id, trial)
                with conn:
                    conn.execute(
                        "INSERT INTO attempts (attempt_id,case_id,trial) VALUES (?,?,?)",
                        (ctx.attempt_id, case.id, trial),
                    )
                try:
                    session = factory(ctx)
                    try:
                        row = session.recorder.record(case, session.agent, trial=trial)
                    finally:
                        if session.close is not None:
                            session.close()
                except Exception:
                    raise RunError(
                        "Session interrupted. Inspect runs status before any new action."
                    ) from None
                with conn:
                    conn.execute(
                        "INSERT INTO results (attempt_id,record) VALUES (?,?)",
                        (ctx.attempt_id, row.model_dump_json()),
                    )
                count += 1
        return _status(conn)


def reconcile(snapshot: Path, directory: Path, attempt_id: str, row: Attempt, reviewer: str):
    """Record a human-verified observation for a pending attempt without calling the agent."""
    from pydantic import TypeAdapter

    reviewer = TypeAdapter(Name).validate_python(reviewer)
    with _db(directory, write=True) as conn:
        spec = _spec(conn)
        _, policy = policy_for(snapshot, spec.split, spec.dataset_hash)
        if digest(policy.model_dump()) != spec.policy_hash:
            raise RunError("Policy mismatch.")
        pending = {p["attempt_id"]: p for p in _status(conn)["pending"]}.get(attempt_id)
        case = next((c for c in policy.cases if c.id == row.id), None)
        if (
            not pending
            or not case
            or (row.id, row.trial) != (pending["case_id"], pending["trial"])
            or (row.group_id != case.group_id or digest(row.input) != digest(case.input))
        ):
            raise RunError("Observation must match a pending attempt and its original input.")
        with conn:
            conn.execute(
                "INSERT INTO results (attempt_id,record,reviewer) VALUES (?,?,?)",
                (attempt_id, row.model_dump_json(), reviewer),
            )
        return _status(conn)


def load_run(directory: Path) -> tuple[dict, list[Attempt]]:
    """Require a finished journal before exporting or comparing runs."""
    with _db(directory) as conn:
        status = _status(conn)
        if status["pending"] or status["remaining"]:
            raise RunError("Incomplete run. Inspect runs status before comparing or exporting.")
        rows = []
        for case, trial, raw in conn.execute("""SELECT a.case_id,a.trial,r.record FROM
                attempts a JOIN results r USING(attempt_id) ORDER BY a.rowid"""):
            row = parse(raw, Attempt)
            if (row.id, row.trial) != (case, trial):
                raise RunError("Attempt identity mismatch in journal.")
            rows.append(row)
        return status, rows
