"""Append-only JSON-lines logs under logs/, each line stamped with harness.clock.now()."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from harness import ROOT
from harness.clock import now

_lock = threading.Lock()


def path(name: str, root: Path | None = None) -> Path:
    return Path(root or ROOT) / "logs" / name


def append(name: str, line: dict, root: Path | None = None) -> dict:
    """Write one line to logs/<name>, with `at` first unless the line has one."""
    line = {"at": now(), **line} if "at" not in line else dict(line)
    target = path(name, root)
    with _lock:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a") as fh:
            fh.write(json.dumps(line, default=str) + "\n")
    return line


def read(name: str, root: Path | None = None) -> list[dict]:
    target = path(name, root)
    if not target.exists():
        return []
    out = []
    for text in target.read_text().splitlines():
        if text.strip():
            try:
                out.append(json.loads(text))
            except json.JSONDecodeError:
                continue
    return out
