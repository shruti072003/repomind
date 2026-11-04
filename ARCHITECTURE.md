# ARCHITECTURE.md · RepoMind on the seven layers

For each layer: what does this job, and where is it enforced. Cite code as a file
path and line number joined by a colon, inside backticks; a checker opens every
reference (`checks/FORMATS.md`, section 8). A layer held only by a sentence in a
prompt (any file under `prompts/`) is **EMPTY**, and so is a layer nothing does
yet. Status is one of: present, partial (say what is missing), or **EMPTY**. Each
assignment brings this file up to date.

What each layer is for (Lecture 1, slides 42 to 44):

- **Model**: reasoning, choosing tools, generating text.
- **Harness**: runs the loop, builds each prompt, trims old history.
- **Tools**: where the system acts on the world.
- **Memory & State**: what survives a step, a session, a restart.
- **Control & Policy**: what the system may do, and when it must ask.
- **Observability**: a step-by-step record of what it did.
- **Evaluation**: measuring quality, before and after release.

The table below is RepoMind after Assignment 5, Parts A, B and D.

| Layer | What does this job | Where it is enforced | Status |
|---|---|---|---|
| Model | The configured model, called only through the metered client | `harness/client.py:150` | present |
| Harness | The loop, with three bounds checked in code; a plan validated before it runs, and an executor that runs only the plan's steps; the inbox drained before every model call, a boundary parsed by code into a rule | `agent/loop.py:38`, `ways/planned.py:330`, `ways/planned.py:421`, `ways/planned.py:182`, `ways/planned.py:213` | present |
| Tools | Ten namespaced tools behind one registry: every call checked at the boundary before it runs; every write keyed by the harness, checked before each attempt and read back after a timeout; every attempt in the call record | `tools/__init__.py:171`, `tools/__init__.py:261`, `tools/__init__.py:270`, `tools/__init__.py:287`, `tools/__init__.py:326` | present |
| Memory & State | A checkpoint after each file read and before each write, sync, and a resume from the last one; a store of dated records with their origin, read before the first search and written once at the end of a run | `ways/planned.py:384`, `ways/planned.py:397`, `ways/planned.py:266`, `ways/planned.py:286`, `state/checkpointer.py:55`, `state/store.py:96` | present |
| Control & Policy | The autonomy policy (`policy/autonomy.yaml`), enforced by a pre-call hook the registry runs before every call, outside the model's context; a hook that raises denies the call. The hook places each call in an action class from its arguments and the harness's facts, never from the model's words; refuses a prohibited class in every reviewer mode; refuses a call that crosses a boundary a person stated (`policy/rules.jsonl`, written by code from the inbox); refuses a write that still holds the plan's `$fill` placeholder; refuses a comment that lacks the disclosure line, which the way adds in code after the comment's first two lines; asks the reviewer for a gated class through an approval screen of facts the harness computed (`policy/screen.py`: the dry run, the facts, the thread; no rationale from the model), refuses on a deny or no answer, and logs every decision to `logs/approvals.jsonl`; logs every refusal to `logs/hook.jsonl`. bin/replay_policy places the recorded day with the same code, and with `--batched` counts one plan review per run. A write that cannot be confirmed goes to a person; the second pass holds a draft that still fails | `tools/__init__.py:148`, `tools/__init__.py:237`, `policy/hook.py:78`, `policy/hook.py:151`, `policy/hook.py:154`, `policy/hook.py:157`, `policy/hook.py:163`, `policy/hook.py:166`, `policy/hook.py:169`, `policy/hook.py:178`, `policy/hook.py:180`, `policy/hook.py:191`, `policy/boundary.py:33`, `policy/disclosure.py:28`, `ways/planned.py:669`, `policy/screen.py:224`, `bin/replay_policy:42`, `bin/replay_policy:48`, `ways/planned.py:666` | partial: no escalation on a named signal, no stop button, no rollback yet (Parts B and C) |
| Observability | One trace line per model call and per tool call, and the plan as data before it runs | `agent/loop.py:50`, `ways/planned.py:224` | partial: traces, no alerts |
| Evaluation | The grounded check reads the tracker, never the agent | `eval/check_triage.py:7` | partial: offline only |

**Empty layers: 0 of 7**, and four are partial.
