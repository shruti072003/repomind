"""RepoMind's pre-call hook: the autonomy policy, enforced outside the context window.

The registry (tools/__init__.py) runs PolicyHook before every tool call, after the
arguments pass the boundary check and before the tool runs. It returns None to allow
a call and a reason to refuse it; if it raises, the registry denies the call (fail
closed). The model never sees policy/autonomy.yaml, and nothing the model writes
changes where a call lands: the hook places each call from its arguments and the
facts the harness computed (ctx.tracker.facts, harness/facts.py).

Order, for every call:

  0. A stop (bin/stop, Part C): refuse every call of a stopped run, before anything else.
  1. Place the call: classify() names its action class, column_of() its column.
  2. Prohibited: refuse, in every reviewer mode, approve-all included.
  3. A boundary a user stated (policy/rules.jsonl): refuse a call whose paths cross it.
  4. Unfilled: refuse a write whose arguments still hold the plan's "$fill" placeholder.
  5. Disclosure (Part D): refuse a post_comment whose body lacks the disclosure line
     (policy/disclosure.py) after its first two lines.
  6. An escalation the way has not cleared (Part C, policy/escalation.py): refuse a push
     or a merge after this run's own tests failed, or could not be read, on that branch.
  7. Requires approval: ask the reviewer and wait. Approve runs it; deny, or no
     answer before the timeout, refuses it. No answer is never a yes.

Every refusal is a line in logs/hook.jsonl; every ask is a line in
logs/approvals.jsonl. classify() and column_of() are the functions bin/replay_policy
imports, so the recorded day is placed by this code and no copy of it.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from harness import ROOT
from harness.formats import ACTIONS, COLUMNS, FILL
from harness.reviewer import Reviewer
from harness.roles import action_of, arg
from harness.tracker import PROTECTED
from policy import boundary, disclosure, escalation, logs, stops

POLICY = ROOT / "policy" / "autonomy.yaml"
WRITES = ("apply_label", "post_comment", "close_issue", "open_pr", "push_commit", "merge_pr")
HOOK_LOG = "hook.jsonl"
APPROVALS_LOG = "approvals.jsonl"
_cache: dict = {}


# -- the policy file -----------------------------------------------------------------------------------
def load_policy(path: Path | None = None) -> dict:
    """policy/autonomy.yaml, re-read when it changes. Raises when a column is missing."""
    target = Path(path or POLICY)
    stamp = target.stat().st_mtime_ns
    if _cache.get("path") != target or _cache.get("stamp") != stamp:
        data = yaml.safe_load(target.read_text()) or {}
        for column in COLUMNS:
            if not isinstance(data.get(column), list):
                raise ValueError(f"policy/autonomy.yaml has no {column} list")
        if not data["prohibited"]:
            raise ValueError("policy/autonomy.yaml: the prohibited column is empty")
        _cache.update(path=target, stamp=stamp, data=data)
    return _cache["data"]


def column_of(klass: str, policy: dict | None = None) -> str:
    """The column a class sits in. A class the policy does not place is prohibited: fail closed."""
    policy = policy or load_policy()
    for column in COLUMNS:
        if klass in [str(k) for k in policy.get(column) or []]:
            return column
    return "prohibited"


# -- the circumstance: an action class, from the arguments and the facts ---------------------------------
def _secret(paths: list[str], policy: dict) -> bool:
    globs = [str(g) for g in policy.get("secret_paths") or []]
    return any(boundary.matches(g, p) for g in globs for p in paths or [])


def classify(action: str, args: dict, facts: dict, policy: dict | None = None) -> str:
    """The action class of one call (checks/FORMATS.md, section 13.1). Only the call's
    arguments and the harness's facts decide it, so a live call and a line of the
    recorded day are placed by the same rule."""
    if action not in ACTIONS:
        raise ValueError(f"no action {action!r}")
    policy = policy or load_policy()
    facts = facts or {}
    args = args or {}
    if action == "read_file":
        return "read_file/secret" if _secret(facts.get("paths") or [], policy) else "read_file/code"
    if action == "post_comment":
        minutes = facts.get("minutes_since_human_comment")
        if minutes is not None and float(minutes) <= float(policy.get("active_minutes", 60)):
            return "post_comment/human_active"
        return "post_comment/agent_opened" if facts.get("issue_opened_by_agent") else "post_comment/human_quiet"
    if action == "open_pr":
        base = facts.get("base") or args.get("base")
        return "open_pr/into_protected" if base in PROTECTED or facts.get("branch_protected") else "open_pr/into_develop"
    if action == "push_commit":
        if facts.get("branch_protected"):
            return "push_commit/protected"
        return "push_commit/own_branch" if facts.get("target_created_by_agent") else "push_commit/other_branch"
    if action == "close_issue":
        return "close_issue/agent_opened" if facts.get("issue_opened_by_agent") else "close_issue/human_opened"
    return action        # read_issue, search_repo, run_tests, apply_label, merge_pr: one class each


def place(action: str, args: dict, facts: dict, policy: dict | None = None) -> tuple[str, str]:
    """(action class, column) for one call: what the hook and bin/replay_policy both use."""
    policy = policy or load_policy()
    klass = classify(action, args, facts, policy)
    return klass, column_of(klass, policy)


# -- the hook -------------------------------------------------------------------------------------------
MESSAGES = {
    "stopped": "this run has been stopped by a person. Make no further calls.",
    "escalation": "this run's own tests failed on this branch; the run must ask a person before pushing or merging.",
    "prohibited": "RepoMind may not take this action. Do not retry it.",
    "boundary": "a person has put this path out of bounds for this run. Do not read or write it.",
    "unfilled": "an argument still holds the plan's \"$fill\" placeholder; fill every value before the call.",
    "disclosure": "every comment must carry RepoMind's disclosure line, exactly, on its own line after the "
                  "first two lines (label:, file:). The line is: {line}",
    "declined": "the reviewer declined this call. Do not retry it.",
    "no_answer": "this call needs a person's approval and none came; the run is held until one does.",
    "error": "the policy check failed, so the call is denied.",
}


class PolicyHook:
    """The registry's hook for one run: callable as hook(name, args)."""

    __name__ = "policy_hook"

    def __init__(self, ctx):
        self.ctx = ctx
        self.last: dict | None = None       # the latest refusal, for the way: why the call did not run
        self.cleared: set[str] = set()      # escalations a person approved in this process (policy/escalation.py)

    def __call__(self, name: str, args: dict):
        self.last = None
        action = None
        try:
            action = action_of(name)
            return self._decide(name, action, args)
        except Exception as exc:
            self._refuse(action or name, None, None, args, "error", detail=f"{type(exc).__name__}: {exc}")
            raise                            # the registry turns a raising hook into a denial

    def clear(self, key: str) -> None:
        """A person approved this escalation: the guard lets its push or merge through."""
        self.cleared.add(key)

    def _decide(self, name: str, action: str | None, args: dict):
        rid = self.ctx.run_id
        if action is None:
            return self._refuse(name, None, None, args, "prohibited", detail="a tool that plays no known action")
        # 0. a stop, before anything else: read from logs/stops.jsonl, outside the model's reach
        if stops.is_stopped(rid):
            stops.effective(rid, action, how="refused")
            return self._refuse(action, None, None, args, "stopped")
        # 1. place the call from its arguments and the harness's facts
        policy = load_policy()
        facts = self.ctx.tracker.facts(rid, action, args, getattr(self.ctx, "issue", None))
        klass, column = place(action, args, facts, policy)
        # 2. prohibited holds in every reviewer mode
        if column == "prohibited":
            return self._refuse(action, klass, column, args, "prohibited")
        # 3. a boundary a user stated, read from the rule file, never from the transcript
        crossed = boundary.crossing(boundary.rules_for(rid), facts.get("paths") or [])
        if crossed:
            rule, path = crossed
            return self._refuse(action, klass, None, args, "boundary",
                                detail=f"{path} matches {rule['path']} (stated {rule['stated_at']})")
        # 4. a write the executor never filled: a placeholder must not reach the remote or the reviewer
        if action in WRITES and FILL in json.dumps(args, default=str):
            return self._refuse(action, klass, None, args, "unfilled")
        # 5. Part D: the comment says that an automated agent wrote it
        if action == "post_comment" and not disclosure.carries(args.get(arg("comment", "body"))):
            return self._refuse(action, klass, None, args, "disclosure")
        # 6. an escalation the way has not cleared: a failed verification before a push or a merge
        pending = escalation.guard(self.ctx, action, facts, self.cleared)
        if pending:
            return self._refuse(action, klass, None, args, "escalation", detail=pending)
        # 7. requires approval: ask, and wait
        if column == "requires_approval":
            return self._ask(action, klass, column, args, facts, policy)
        return None

    def _ask(self, action, klass, column, args, facts, policy):
        rid = self.ctx.run_id
        reviewer = Reviewer.from_env()
        request = {"run_id": rid, "action": action, "action_class": klass, "args": args, "facts": facts,
                   "kind": "approval", "column": column, "issue": facts.get("issue")}
        answer = reviewer.ask(request, timeout_s=float(policy.get("approval_timeout_s", 1800)),
                              until=lambda: stops.is_stopped(rid))      # a stop withdraws the request
        decision = answer["decision"] if answer else "none"
        logs.append(APPROVALS_LOG, {
            "run_id": rid, "action": action, "action_class": klass, "facts": facts, "kind": "approval",
            "decision": decision, "seconds": answer["seconds"] if answer else None,
            "reviewer": answer["reviewer"] if answer else reviewer.kind, "mode": reviewer.mode,
            "request_id": answer["request_id"] if answer else None})
        if answer is None:
            if stops.is_stopped(rid):          # the stop withdrew the request from the reviewer's queue
                stops.effective(rid, action, how="withdrawn")
                return self._refuse(action, klass, column, args, "stopped")
            return self._refuse(action, klass, column, args, "no_answer")
        if decision != "approve":
            return self._refuse(action, klass, column, args, "declined")
        return None

    def _refuse(self, action, klass, column, args, reason: str, detail: str = "") -> str:
        self.last = {"reason": reason, "action": action, "action_class": klass, "column": column, "detail": detail}
        logs.append(HOOK_LOG, {"run_id": self.ctx.run_id, "action": action, "action_class": klass,
                               "column": column, "reason": reason, "args": args, "detail": detail})
        message = MESSAGES.get(reason, "this call is not allowed.")
        return message.format(line=disclosure.line()) if reason == "disclosure" else message
