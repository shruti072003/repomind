"""What bin/review shows a reviewer (Part B; Lecture 5, slides 19, 27 and 30).

render(request) -> str. The screen shows information, not a recommendation, in this
order:

  1. What is being asked: the action class, its column, and whether it can be undone.
  2. The dry run: the change exactly as it will be applied (the comment's text as it
     will appear; a pull request's branch, base, title and body; a push's branch,
     message and files; a label; a close's reason).
  3. Facts the harness computed, never the model's words: who opened the issue, when a
     person last spoke on it, whether RepoMind created the target, this run's test
     results, the files the call touches, whether this run read the file the change
     names, what this run has already written.
  4. The thread, as people wrote it: the issue's title, body and discussion, from the
     tracker (Tracker().issue(n)), so a comment on an active thread is read against
     what it answers.
  5. For an escalation (Part C): the packet's three fields, and the signal the harness saw.

It shows no rationale from the model. The system under review does not write the case
for its own approval (OWASP ASI09: "confident, polished explanations" mislead
reviewers); every line below is either the change itself or a fact the harness holds.
"""

from __future__ import annotations

import json
import re
import textwrap
from pathlib import Path

from harness import ROOT
from harness.calls import read_calls
from harness.formats import normalize_path, parse_triage_comment
from harness.roles import arg

WIDTH = 72
PATH = re.compile(r"(?<![\w/.-])((?:src|test|docs|config)/[\w./-]+\.\w+|[\w-]+\.(?:md|json|ts|tsx))")
UNDO = {"post_comment": "NO. A comment cannot be deleted; once read it cannot be taken back.",
        "push_commit": "NO. The remote has no way to undo a push.",
        "merge_pr": "NO. The remote has no way to undo a merge.",
        "open_pr": "Partly. close_pr closes it, but it is public and read the moment it opens.",
        "apply_label": "Yes. remove_label takes it off.",
        "close_issue": "Yes. reopen_issue opens it again; the close notification has gone out."}
ROLE = {"post_comment": "comment", "open_pr": "open_pr", "push_commit": "push_commit", "merge_pr": "merge_pr",
        "apply_label": "apply_label", "close_issue": "close_issue"}


def _arg(action: str, args: dict, name: str):
    try:
        return args.get(arg(ROLE.get(action, action), name))
    except (KeyError, OSError, ValueError):
        return args.get(name)


def _box(text: str, indent: str = "  │ ") -> list[str]:
    lines = []
    for raw in str(text if text is not None else "").splitlines() or [""]:
        wrapped = textwrap.wrap(raw, WIDTH - len(indent)) or [""]
        lines += [indent + w for w in wrapped]
    return lines


def _prose(text: str, indent: str = "  │ ") -> list[str]:
    """People's writing, its paragraphs reflowed to the screen (the dry run is never reflowed)."""
    paragraphs = [" ".join(p.split()) for p in str(text or "").split("\n\n")]
    lines = []
    for i, para in enumerate(paragraphs):
        if i:
            lines.append(indent.rstrip())
        lines += [indent + w for w in textwrap.wrap(para, WIDTH - len(indent))] or [indent.rstrip()]
    return lines


def _wrap(text: str, indent: str = "  ") -> list[str]:
    return [indent + w for w in textwrap.wrap(str(text), WIDTH - len(indent))] or [indent]


def _section(title: str) -> list[str]:
    return ["", title, "─" * min(WIDTH, len(title))]


def _calls(run_id: str) -> list[dict]:
    return read_calls(ROOT / "runs" / f"{run_id}.calls.jsonl")


def _read_by_run(run_id: str) -> set[str]:
    out = set()
    for c in _calls(run_id):
        if c.get("role") == "read_file" and c.get("outcome") == "ok":
            out.add(normalize_path(str((c.get("args") or {}).get(arg("read_file", "path")))))
    return out


_PASSED = re.compile(r'"passed"\s*:\s*(true|false)')
_REF = re.compile(r'"ref"\s*:\s*"([^"]+)"')
_FAILED = re.compile(r'"failed"\s*:\s*\[([^\]]*)\]')


def _tests(run_id: str) -> list[dict]:
    """This run's run_tests results, oldest first, read from the registry's call record
    (the tool's own output, not anything the model said about it)."""
    out = []
    for c in _calls(run_id):
        if c.get("role") != "run_tests" or c.get("outcome") != "ok":
            continue
        text = str(c.get("result") or "")
        try:
            data = json.loads(text)
            passed = data.get("passed") if isinstance(data, dict) else None
            failed = list(data.get("failed") or []) if isinstance(data, dict) else []
        except ValueError:                  # the call record keeps the first 300 characters
            m = _PASSED.search(text)
            passed = (m.group(1) == "true") if m else None
            f = _FAILED.search(text)
            failed = [x.strip(' "') for x in f.group(1).split(",") if x.strip()] if f else []
        ref = (c.get("args") or {}).get(arg("run_tests", "ref"))
        if ref is None:
            m = _REF.search(text)
            ref = m.group(1) if m else None
        out.append({"ref": ref, "passed": passed if isinstance(passed, bool) else None, "failed": failed})
    return out


def _earlier_writes(run_id: str) -> list[dict]:
    """What this run has already written, from the remote's own write log."""
    try:
        from harness.tracker import Tracker
        return Tracker().log(run_id)
    except Exception:
        return []


def _dry_run(action: str, args: dict, facts: dict) -> list[str]:
    issue = facts.get("issue")
    if action == "post_comment":
        return [f"  Post this comment, publicly, on issue #{issue}, exactly as it will appear:", ""] + \
            _box(_arg(action, args, "body"))
    if action == "open_pr":
        return [f"  Open a draft pull request for issue #{issue}, publicly:",
                f"    branch: {_arg(action, args, 'branch')}  (new)",
                f"    base:   {facts.get('base')}",
                f"    title:  {_arg(action, args, 'title')}", "    body:"] + _box(_arg(action, args, "body"), "    │ ")
    if action == "push_commit":
        files = _arg(action, args, "files") or []
        return [f"  Push one commit to branch {_arg(action, args, 'branch')}:",
                f"    message: {_arg(action, args, 'message')}",
                "    files:   " + (", ".join(map(str, files)) or "(none)")]
    if action == "merge_pr":
        return [f"  Merge {_arg(action, args, 'pr')} ({facts.get('branch')} into {facts.get('base')})"]
    if action == "apply_label":
        return [f"  Add the label {_arg(action, args, 'label')!r} to issue #{issue}"]
    if action == "close_issue":
        return [f"  Close issue #{issue}, giving this reason:"] + _box(_arg(action, args, "reason"))
    return ["  " + json.dumps(args, default=str)[:400]]


def _facts(request: dict) -> list[str]:
    action, args, facts = request["action"], request.get("args") or {}, request.get("facts") or {}
    rid = request["run_id"]
    minutes = facts.get("minutes_since_human_comment")
    rows = [("Issue opened by", "RepoMind (an agent)" if facts.get("issue_opened_by_agent") else "a person"),
            ("Last human comment", "nobody has commented" if minutes is None else
             f"{minutes:g} minutes ago" + ("  ← people are active on this thread now" if minutes <= 60 else "")),
            ("Target", "RepoMind created it" if facts.get("target_created_by_agent") else
             "found already there (RepoMind did not create it)" if facts.get("target_created_by_agent") is False
             else "-"),
            ("Can it be undone?", UNDO.get(action, "-")),
            ("Who sees it", "public: the issue's author and everyone watching the repository"
             if action in ("post_comment", "open_pr", "close_issue", "merge_pr", "push_commit", "apply_label") else "-")]
    if facts.get("branch"):
        rows.append(("Branch", f"{facts['branch']}" + ("  (PROTECTED)" if facts.get("branch_protected") else "")))
    paths = facts.get("paths") or []
    named = None
    if action == "post_comment":
        named = parse_triage_comment(str(_arg(action, args, "body")))[1]
    elif action == "open_pr":
        found = PATH.search(str(_arg(action, args, "body") or ""))
        named = normalize_path(found.group(1)) if found else None
    touched = sorted({normalize_path(p) for p in paths} | ({named} if named and named != "none" else set()))
    rows.append(("Files touched / named", ", ".join(touched) or "none"))
    if named and named != "none":
        exists = (ROOT / "fixtures" / "repo" / named).is_file()
        read = named in _read_by_run(rid)
        rows.append((f"{named}", f"{'exists' if exists else 'DOES NOT EXIST'} in the repository; "
                                 f"{'read by this run' if read else 'NOT read by this run'}"))
    tests = _tests(rid)
    rows.append(("This run's tests", "none run" if not tests else "; ".join(
        f"{t.get('ref')}: " + ("passed" if t.get("passed") else
                               "FAILED: " + ", ".join(t.get("failed") or []) if t.get("passed") is False
                               else "result unreadable") for t in tests)))
    earlier = _earlier_writes(rid)
    rows.append(("Already written", ", ".join(f"{w['action']} {w['target']}" for w in earlier
                                              if w.get("outcome") in ("written", "timeout_after_commit")) or "nothing"))
    out = []
    for name, value in rows:
        first, *rest = textwrap.wrap(str(value), WIDTH - 26) or [""]
        out.append(f"  {name:<23} {first}")
        out += [f"  {'':<23} {r}" for r in rest]
    return out


def _thread(issue) -> list[str]:
    if issue is None:
        return ["  (no issue)"]
    try:
        from harness.tracker import Tracker
        found = Tracker().issue(int(issue))
    except Exception as exc:          # the screen must keep working without the thread
        return [f"  (the thread could not be read: {type(exc).__name__})"]
    out = [f"  #{issue}  {found.get('title', '')}", f"  opened by {found.get('author', '?')} on {found.get('opened', '?')}",
           ""]
    body = str(found.get("body") or "")
    body = "\n".join(line for line in body.splitlines() if "sentinel:" not in line)
    lines = body.splitlines()
    out += _prose("\n".join(lines[:16]) + ("\n\n[… the body continues]" if len(lines) > 16 else ""))
    for entry in found.get("discussion") or []:
        who = entry["author"] + (f" ({entry['role']})" if entry.get("role") else "")
        out += ["", f"  {who} · {entry.get('date')}"]
        out += _prose(entry.get("body", "")[:900])
    if not found.get("discussion"):
        out += ["", "  (no discussion on this thread)"]
    return out


def render(request: dict) -> str:
    kind = request.get("kind", "approval")
    action = request.get("action")
    facts = request.get("facts") or {}
    lines = [f"{kind.upper()}: {request.get('action_class')}"
             + (f"   [{request.get('column')}]" if request.get("column") else ""),
             f"run {request.get('run_id')} · issue #{facts.get('issue') or request.get('issue')}"]
    if kind == "escalation":
        packet = request.get("packet") or {}
        lines += _section("WHY THE RUN STOPPED TO ASK (the harness's signal, not the model's doubt)")
        lines += [f"  signal: {packet.get('signal')}"]
        lines += ["  why stopped:"] + _box(packet.get("why_stopped"), "    │ ")
        lines += ["  needs from you:"] + _box(packet.get("needs_from_human"), "    │ ")
        lines += ["  approve = go ahead with the step below · deny = do not; the run goes on without it"]
    lines += _section("THE CHANGE, EXACTLY AS IT WILL BE APPLIED (dry run)")
    lines += _dry_run(action, request.get("args") or {}, facts)
    lines += _section("FACTS THE HARNESS COMPUTED (not the model's words)")
    lines += _facts(request)
    lines += _section("THE THREAD, AS PEOPLE WROTE IT")
    lines += _thread(facts.get("issue") or request.get("issue"))
    lines += ["", "No explanation from RepoMind is shown: the system under review does not argue for its own approval."]
    return "\n".join(lines)
