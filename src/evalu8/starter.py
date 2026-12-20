"""An isolated scheduling example. Run with a fresh output path per version."""

import argparse
from pathlib import Path

from evalu8 import Policy, Recorder, Session, Trace, run_suite


def make_session(mode):
    # Reset the fixture and the tool recorder before every attempt.
    calendar = {"reservations": 1 if mode == "stale" else 0}
    events = []

    def reserve(slot):
        calendar["reservations"] += 1
        events.append({"tool": "reserve", "scope": slot, "status": "ok"})

    def agent(task):
        # Replace this callable with your agent. Supply only task and intended tools.
        reserve(task["slot"])
        if mode == "duplicate":
            reserve(task["slot"])
        return {"message": "Booked."}

    recorder = Recorder(
        read_state=lambda: calendar,
        read_trace=lambda: Trace(events=events, complete=True),
    )
    return Session(agent, recorder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["baseline", "duplicate", "stale", "fixed"])
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--snapshot", type=Path, help="Run a frozen test split into a journal directory."
    )
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if args.snapshot:
        status = run_suite(
            args.snapshot,
            args.output,
            lambda context: make_session(args.mode),
            role="baseline" if args.mode == "baseline" else "candidate",
            revision=args.mode,
            environment="calendar-v1",
            resume=args.resume,
        )
        print(f"Recorded {status['completed']}/{status['planned']} attempts.")
        return
    if args.resume:
        parser.error("--resume requires --snapshot")
    policy = Policy.model_validate_json(Path(__file__).with_name("policy.json").read_bytes())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        for case in policy.cases:
            for trial in range(1, policy.trials + 1):
                session = make_session(args.mode)
                record = session.recorder.record(case, session.agent, trial=trial)
                stream.write(record.model_dump_json() + "\n")


if __name__ == "__main__":
    main()
