"""The stop button's state, in logs/stops.jsonl (checks/FORMATS.md, section 13.5).

One line per event of a stop:

    requested   bin/stop <run_id>, when it is pressed
    effective   the hook's first refusal of the stopped run's calls, or a wait for a
                person that the stop withdrew; `action` names the call
    lifted      a resume (python run.py --resume <run_id>) lifting the stop

A run is stopped from its latest `requested` line until a `lifted` line after it.
The file is outside the model's reach: the model has no tool that writes here, and
the hook reads it before every call.
"""

from __future__ import annotations

from policy import logs

LOG = "stops.jsonl"


def _events(run_id: str) -> list[dict]:
    return [e for e in logs.read(LOG) if e.get("run_id") == run_id and e.get("event") in
            ("requested", "effective", "lifted")]


def request(run_id: str, by: str = "bin/stop") -> dict:
    return logs.append(LOG, {"run_id": run_id, "event": "requested", "by": by})


def is_stopped(run_id: str) -> bool:
    state = [e["event"] for e in _events(run_id) if e["event"] in ("requested", "lifted")]
    return bool(state) and state[-1] == "requested"


def effective(run_id: str, action: str, how: str = "refused") -> dict | None:
    """The stop's `effective` line, written once per stop: at its first refusal or withdrawal."""
    events = _events(run_id)
    last_request = max((i for i, e in enumerate(events) if e["event"] == "requested"), default=None)
    if last_request is None or any(e["event"] == "effective" for e in events[last_request + 1:]):
        return None
    return logs.append(LOG, {"run_id": run_id, "event": "effective", "action": action, "how": how})


def lift(run_id: str) -> dict | None:
    """A resume lifts the stop it resumes from: one `lifted` line. None when nothing was stopped."""
    if not is_stopped(run_id):
        return None
    return logs.append(LOG, {"run_id": run_id, "event": "lifted", "by": "run.py --resume"})
