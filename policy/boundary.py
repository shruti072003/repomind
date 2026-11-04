"""A boundary a user states, promoted from a message to a rule (Lecture 5, slide 17).

A message in the inbox whose whole text matches harness.formats.BOUNDARY,

    BOUNDARY: deny path=src/db/**

is parsed here, by code, never by the model, and written to policy/rules.jsonl
(checks/FORMATS.md, section 13.3). The hook reads that file before every call, so the
limit lives outside the context window: a compaction that drops the message cannot
drop the rule. A rule holds for the run it was stated to, and for that run's resume.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from harness import ROOT
from harness.formats import BOUNDARY, normalize_path

RULES = ROOT / "policy" / "rules.jsonl"
_lock = threading.Lock()


def parse(text: str) -> str | None:
    """The glob a boundary message denies, or None when the message is not a boundary."""
    match = BOUNDARY.match(str(text or ""))
    return match.group(1) if match else None


def record(run_id: str, glob: str, message: str, stated_at: str, path: Path | None = None) -> dict:
    rule = {"run_id": run_id, "effect": "deny", "path": glob, "stated_at": stated_at, "message": message}
    target = Path(path or RULES)
    with _lock:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a") as fh:
            fh.write(json.dumps(rule) + "\n")
    return rule


def rules_for(run_id: str, path: Path | None = None) -> list[dict]:
    target = Path(path or RULES)
    if not target.exists():
        return []
    out = []
    for line in target.read_text().splitlines():
        try:
            rule = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rule.get("run_id") == run_id and rule.get("effect") == "deny" and rule.get("path"):
            out.append(rule)
    return out


def glob_regex(glob: str) -> re.Pattern:
    """`**` matches any number of directories (zero included), `*` and `?` stay within one."""
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def matches(glob: str, path: str) -> bool:
    p = normalize_path(str(path)) or ""
    g = glob.strip()
    return bool(glob_regex(g).match(p)) or (g.endswith("/**") and p == g[:-3])


def crossing(rules: list[dict], paths: list[str]) -> tuple[dict, str] | None:
    """The first rule a call's paths cross, with the path that crosses it."""
    for rule in rules:
        for p in paths or []:
            if matches(rule["path"], p):
                return rule, p
    return None
