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

The table below is RepoMind after Assignment 5.

| Layer | What does this job | Where it is enforced | Status |
|---|---|---|---|
| Model | The configured model, called only through the metered client | `harness/client.py:150` | present |
| Harness | The loop, with three bounds checked in code; a plan validated before it runs, and an executor that runs only the plan's steps; the inbox drained before every model call, a boundary parsed by code into a rule; a run that a stop or a hold ends saves a checkpoint and ends `stopped` or `held`, and `run.py --resume` reopens it | `agent/loop.py:38`, `ways/planned.py:361`, `ways/planned.py:454`, `ways/planned.py:201`, `ways/planned.py:236`, `ways/planned.py:598` | present |
| Tools | Ten namespaced tools behind one registry: every call checked at the boundary before it runs; every write keyed by the harness, checked before each attempt and read back after a timeout; every attempt in the call record | `tools/__init__.py:171`, `tools/__init__.py:261`, `tools/__init__.py:270`, `tools/__init__.py:287`, `tools/__init__.py:326` | present |
| Memory & State | A checkpoint after each file read and before each write, sync, and a resume from the last one; a store of dated records with their origin, read before the first search and written once at the end of a run | `ways/planned.py:417`, `ways/planned.py:430`, `ways/planned.py:297`, `ways/planned.py:317`, `state/checkpointer.py:55`, `state/store.py:96` | present |
| Control & Policy | The autonomy policy (`policy/autonomy.yaml`), enforced by a pre-call hook the registry runs before every call, outside the model's context; a hook that raises denies the call. The hook refuses every call of a run `bin/stop` stopped (`logs/stops.jsonl`), first; places each call in an action class from its arguments and the harness's facts, never from the model's words; refuses a prohibited class in every reviewer mode; refuses a call that crosses a boundary a person stated (`policy/rules.jsonl`, written by code from the inbox); refuses a write that still holds the plan's `$fill` placeholder; refuses a comment that lacks the disclosure line, which the way adds in code; refuses a push or a merge after this run's own tests failed, until a person clears it; asks the reviewer for a gated class through an approval screen of facts the harness computed (`policy/screen.py`), and a stop withdraws the ask; logs every refusal to `logs/hook.jsonl` and every decision to `logs/approvals.jsonl`. Escalation on four named signals the harness sets, checked before a push, a merge or the comment: a packet in `escalations/`, a checkpoint, the same reviewer, a hold on no answer, a cap per day. `bin/rollback` offsets a run's writes, newest first, where a compensation exists. bin/replay_policy places the recorded day with the same code | `tools/__init__.py:148`, `tools/__init__.py:237`, `policy/hook.py:160`, `policy/hook.py:81`, `policy/hook.py:165`, `policy/hook.py:168`, `policy/hook.py:171`, `policy/hook.py:177`, `policy/hook.py:180`, `policy/hook.py:183`, `policy/hook.py:187`, `policy/hook.py:196`, `policy/hook.py:213`, `policy/screen.py:225`, `policy/stops.py:31`, `policy/escalation.py:142`, `policy/escalation.py:157`, `ways/planned.py:546`, `ways/planned.py:578`, `ways/planned.py:522`, `ways/planned.py:805`, `bin/rollback:40`, `bin/replay_policy:42` | present |
| Observability | One trace line per model call and per tool call, and the plan as data before it runs; a notification to `logs/notifications.jsonl` that a run is live, with its run_id and the stop command, before its first write, and when it is held, escalates, hits the escalation cap or finishes | `agent/loop.py:50`, `ways/planned.py:247`, `ways/planned.py:231`, `policy/escalation.py:157` | partial: the notification sink is a file; nothing pages a person |
| Evaluation | The grounded check reads the tracker, never the agent | `eval/check_triage.py:7` | partial: offline only |

**Empty layers: 0 of 7**, and two are partial.
