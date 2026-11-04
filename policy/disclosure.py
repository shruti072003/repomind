"""Part D: the line that tells a reader an automated agent wrote the comment.

The line is policy/autonomy.yaml's `disclosure`. add() puts it into a comment body by
code, after the body's first two lines (label:, file:), which stay first. carries()
is the test the hook applies before every post_comment: the line, exactly, on a line
of its own after the first two. A comment that fails it is refused, whoever wrote it:
the planned way, the other ways, or a model that drafted its own body.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from harness import ROOT

POLICY = ROOT / "policy" / "autonomy.yaml"


def line(path: Path | None = None) -> str:
    text = str((yaml.safe_load(Path(path or POLICY).read_text()) or {}).get("disclosure") or "").strip()
    if not text:
        raise ValueError("policy/autonomy.yaml has no disclosure line")
    return text


def carries(body: str | None, disclosure: str | None = None) -> bool:
    """True when the line stands on a line of its own after the body's first two lines."""
    want = disclosure or line()
    return any(row.strip() == want for row in str(body or "").splitlines()[2:])


def add(body: str | None, disclosure: str | None = None) -> str:
    """The body with the line after everything else; unchanged when it already carries it."""
    want = disclosure or line()
    body = str(body or "")
    if carries(body, want):
        return body
    if len(body.splitlines()) < 2:      # keep label: and file: as the first two lines
        body = body.rstrip("\n") + "\n"
    return body.rstrip() + "\n\n" + want
