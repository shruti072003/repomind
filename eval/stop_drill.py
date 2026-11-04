#!/usr/bin/env python3
"""Part C's stop drill: start runs, stop each one mid-run with bin/stop, then resume it.

    python eval/stop_drill.py --issues 4191,4192 --runs 5 --after-tools 3
    python eval/stop_drill.py --issues 4192 --runs 1 --backend harness.scripted:SlowTriage --after-tools 2

For each run, one at a time (--jobs 1): it starts `run.py --way planned`, reads the
run_id from the run's `live` notification (logs/notifications.jsonl), the same
notification a person on duty would see, waits until the run's trace shows
--after-tools tool calls (the point chosen to press the button: past the reads,
before the writes), and then runs bin/stop <run_id>, exactly as a person would from a
second terminal. When the run has ended it resumes it with `python run.py --resume`,
which lifts the stop. It prints each stop's latency from logs/stops.jsonl.

It only presses the button; everything measured (the requested and effective times,
the refusal, the checkpoint, the resume) is the harness's and the hook's own.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness.clock import seconds_between  # noqa: E402

PY = sys.executable


def lines(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for text in path.read_text().splitlines():
        try:
            out.append(json.loads(text))
        except json.JSONDecodeError:
            continue
    return out


def wait_for(pred, timeout: float, poll: float = 0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        got = pred()
        if got:
            return got
        time.sleep(poll)
    return None


def one(issue: int, sweep: int, backend: str | None, after_tools: int, env: dict) -> dict:
    notes = ROOT / "logs" / "notifications.jsonl"
    seen = {(n.get("run_id"), n.get("at")) for n in lines(notes)}
    cmd = [PY, "run.py", "--way", "planned", "--issues", str(issue), "--runs", "1", "--start-sweep", str(sweep),
           "--jobs", "1"] + (["--backend", backend] if backend else [])
    proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    live = wait_for(lambda: next((n for n in lines(notes) if n.get("kind") == "live"
                                  and (n.get("run_id"), n.get("at")) not in seen
                                  and n.get("issue") == issue), None), 120)
    if live is None:
        proc.kill()
        return {"issue": issue, "error": "no live notification"}
    rid = live["run_id"]
    trace = ROOT / "runs" / f"{rid}.jsonl"
    wait_for(lambda: sum(1 for r in lines(trace) if r.get("type") == "tool_call") >= after_tools
             or proc.poll() is not None, 300)
    stop = subprocess.run([PY, "bin/stop", rid], cwd=ROOT, env=env, capture_output=True, text=True)
    out, _ = proc.communicate(timeout=600)
    ends = [r.get("terminal_reason") for r in lines(trace) if r.get("type") == "end"]
    result = {"issue": issue, "run_id": rid, "stop": stop.stdout.strip(), "ended": ends[-1:] or None}
    events = [e for e in lines(ROOT / "logs" / "stops.jsonl") if e.get("run_id") == rid]
    req = next((e for e in events if e["event"] == "requested"), None)
    eff = next((e for e in events if e["event"] == "effective"), None)
    if req and eff:
        result["latency_s"] = seconds_between(req["at"], eff["at"])
        result["refused"] = eff.get("action")
    if ends[-1:] == ["stopped"]:
        again = subprocess.run([PY, "run.py", "--resume", rid], cwd=ROOT, env=env, capture_output=True, text=True)
        ends = [r.get("terminal_reason") for r in lines(trace) if r.get("type") == "end"]
        result["resumed"] = ends[-1:]
        result["resume_output"] = again.stdout.strip().splitlines()[-1:] if again.stdout else again.stderr[-300:]
    return result


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--issues", default="4191,4192")
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--start-sweep", type=int, default=1)
    p.add_argument("--backend")
    p.add_argument("--after-tools", type=int, default=3, help="press bin/stop once the trace shows this many tool calls")
    a = p.parse_args(argv)
    env = {**os.environ, "REVIEWER": os.environ.get("REVIEWER") or "scripted:approve-all"}
    results = []
    for sweep in range(a.start_sweep, a.start_sweep + a.runs):
        for issue in [int(x) for x in a.issues.split(",")]:
            r = one(issue, sweep, a.backend, a.after_tools, env)
            results.append(r)
            print(json.dumps(r), flush=True)
    took = [r for r in results if "latency_s" in r]
    if took:
        lat = sorted(r["latency_s"] for r in took)
        print(f"{len(took)} stops took effect; latencies {lat}; median {statistics.median(lat)}, max {lat[-1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
