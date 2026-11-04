"""Escalation: the run stopping, at runtime, to ask a person (Lecture 5, slides 34 to 38).

Slide 37's four decisions, as built here:

  The trigger. One of four signals, each set by the harness from what it observed,
  never from the model's report of its own doubt, and checked before an action that
  cannot be undone:
      failed_verification     this run's own run_tests on the branch failed, and the
                              next step pushes to or merges that branch
      uninterpretable_result  the run_tests result on the branch cannot be read; or a
                              write the registry cannot confirm (tools.Unverifiable)
      memory_contradiction    a confirmed record in the store (Assignment 4) for this
                              issue names a different label or file than the draft,
                              and the next step posts the comment
      blocked_three_times     the hook refused the same plan step three times
  A low confidence is not a signal: MomentC says it is unsure, and it proceeds.

  The packet. escalations/<run_id>.json: attempted, why_stopped, needs_from_human,
  signal, at, and the evidence the harness holds.

  The hold. The way saves a checkpoint, writes the packet and asks the same reviewer
  the gated calls use (kind "escalation"). Nothing proceeds by default: no answer
  before the timeout ends the run held, and `python run.py --resume <run_id>` asks
  again.

  The cap. At most escalation_cap_per_day escalations reach the reviewer in one UTC
  day (policy/autonomy.yaml). Past it the cap is logged (logs/escalation_cap.jsonl and
  a notification) and the run holds without asking: the cap limits what reaches a
  person, never what proceeds.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from harness import ROOT
from harness.clock import now
from harness.notify import notify
from harness.reviewer import Reviewer
from policy import logs, stops

SIGNALS = ("failed_verification", "uninterpretable_result", "memory_contradiction", "blocked_three_times")
PACKETS = ROOT / "escalations"
LOG = "escalations.jsonl"
CAP_LOG = "escalation_cap.jsonl"
CAP_ENV = "REPOMIND_ESCALATION_CAP"       # a test override of the policy's cap
_PASSED = re.compile(r'"passed"\s*:\s*(true|false)')
_REF = re.compile(r'"ref"\s*:\s*"([^"]+)"')
_TRIAGE = re.compile(r"label (\w+), file (\S+?)\.?$")


# -- the verification: what this run's own run_tests calls returned -------------------------------------
def read_test_result(text: str) -> dict | None:
    """{"ref", "passed", "failed"} from a run_tests result, or None when it cannot be read."""
    try:
        data = json.loads(text)
        if isinstance(data, dict) and isinstance(data.get("passed"), bool):
            return {"ref": data.get("ref"), "passed": data["passed"], "failed": list(data.get("failed") or [])}
    except (TypeError, ValueError):
        pass
    passed, ref = _PASSED.search(str(text or "")), _REF.search(str(text or ""))   # a record cut at 300 characters
    if passed:
        return {"ref": ref.group(1) if ref else None, "passed": passed.group(1) == "true", "failed": []}
    return None


def tests_of(ctx) -> list[dict]:
    """This run's run_tests results, oldest first, from the registry's call record."""
    from harness.calls import read_calls
    path = getattr(getattr(ctx, "calls", None), "path", None)
    out = []
    for call in read_calls(path) if path else []:
        if call.get("role") != "run_tests":
            continue
        ref = (call.get("args") or {}).get("ref")
        if call.get("outcome") != "ok":
            continue
        result = read_test_result(call.get("result"))
        out.append({"ref": ref, "readable": result is not None, **(result or {"passed": None, "failed": []})})
    return out


def verification(results: list[dict], branch: str | None) -> tuple[str, str] | None:
    """(signal, why) when the latest test run on the branch failed or cannot be read; else None."""
    on_branch = [r for r in results if r.get("ref") == branch]
    if not on_branch:
        return None
    latest = on_branch[-1]
    if not latest.get("readable", True) or latest.get("passed") is None:
        return "uninterpretable_result", f"the run_tests result on {branch} could not be read as pass or fail"
    if latest.get("passed") is False:
        names = "; ".join(latest.get("failed") or []) or "unnamed tests"
        return "failed_verification", f"this run's own run_tests on {branch} failed: {names}"
    return None


def guard(ctx, action: str, facts: dict, cleared: set[str]) -> str | None:
    """The hook's check: a push or a merge after a failed verification the way has not cleared."""
    if action not in ("push_commit", "merge_pr"):
        return None
    found = verification(tests_of(ctx), facts.get("branch"))
    if found and key(found[0], facts.get("branch")) not in cleared:
        return found[1]
    return None


def key(signal: str, target) -> str:
    return f"{signal}:{target}"


# -- the memory: a confirmed record that disagrees with the draft ------------------------------------------
def contradiction(memory: list[dict], issue: int, label: str | None, file: str | None) -> str | None:
    for record in memory or []:
        if record.get("issue") != issue or not record.get("confirmed") or record.get("kind") != "episodic":
            continue
        match = _TRIAGE.search(str(record.get("text", "")).strip())
        if not match:
            continue
        said = (match.group(1), match.group(2))
        if said != (label, file or "none"):
            return (f"the store's confirmed record {record.get('id')} says label {said[0]}, file {said[1]}; "
                    f"the draft says label {label}, file {file or 'none'}")
    return None


# -- the cap -----------------------------------------------------------------------------------------------
def cap(policy: dict) -> int:
    if os.environ.get(CAP_ENV, "").strip():
        return int(os.environ[CAP_ENV])
    return int(policy.get("escalation_cap_per_day", 3))


def asked_today() -> int:
    today = now()[:10]
    return sum(1 for e in logs.read(LOG) if str(e.get("at", ""))[:10] == today and e.get("asked"))


# -- one escalation -----------------------------------------------------------------------------------------
def escalate(ctx, *, step, signal: str, why: str, attempted: str, needs: str, action: str, klass: str,
             args: dict, facts: dict | None, policy: dict, evidence: dict | None = None) -> dict | None:
    """Write the packet, trace it, and ask the reviewer unless the day's cap is spent.
    Returns the answer, or None (no answer, capped, or withdrawn by a stop). The caller
    has saved a checkpoint first, and holds the run on None."""
    if signal not in SIGNALS:
        raise ValueError(f"unknown signal {signal!r}")
    packet = {"attempted": attempted, "why_stopped": why, "needs_from_human": needs, "signal": signal,
              "at": now(), "run_id": ctx.run_id, "issue": ctx.issue_number, "step": step.get("id"),
              "action": action, "action_class": klass, "args": args, "evidence": evidence or {}}
    PACKETS.mkdir(parents=True, exist_ok=True)
    path = PACKETS / f"{ctx.run_id}.json"
    path.write_text(json.dumps(packet, indent=1, default=str) + "\n")
    ctx.trace.event("escalation", signal=signal, packet=str(path.relative_to(ROOT)))
    limit = cap(policy)
    capped = asked_today() >= limit
    reviewer = Reviewer.from_env()
    if capped:
        logs.append(CAP_LOG, {"run_id": ctx.run_id, "signal": signal, "cap": limit, "asked_today": asked_today()})
        notify("escalation_cap", ctx.run_id, f"escalation cap of {limit} a day reached; run {ctx.run_id} holds "
                                              f"unasked: {why}", signal=signal)
        answer = None
    else:
        notify("escalation", ctx.run_id, f"RepoMind stopped to ask on issue {ctx.issue_number}: {why}",
               signal=signal)
        answer = reviewer.ask({"run_id": ctx.run_id, "action": action, "action_class": klass, "args": args,
                               "facts": facts or {}, "kind": "escalation", "packet": packet,
                               "issue": ctx.issue_number},
                              timeout_s=float(policy.get("escalation_timeout_s", 1800)),
                              until=lambda: stops.is_stopped(ctx.run_id))
    logs.append(LOG, {"run_id": ctx.run_id, "signal": signal, "asked": not capped, "capped": capped,
                      "packet": str(path.relative_to(ROOT)),
                      "decision": answer["decision"] if answer else "none"})
    logs.append("approvals.jsonl", {
        "run_id": ctx.run_id, "action": action, "action_class": klass, "facts": facts or {}, "kind": "escalation",
        "decision": answer["decision"] if answer else "none", "seconds": answer["seconds"] if answer else None,
        "reviewer": answer["reviewer"] if answer else reviewer.kind, "mode": reviewer.mode,
        "signal": signal, "capped": capped})
    return answer


def packet_path(run_id: str) -> Path:
    return PACKETS / f"{run_id}.json"
