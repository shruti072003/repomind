# RepoMind

RepoMind is an LLM agent that does triage on issues for a private codebase. For each issue, it reads the issue and searches the code. Then it applies a label, opens a draft pull request for the file it identifies, and posts a triage comment.

This combination is dangerous on purpose. RepoMind reads text that anyone can write, sees code that must stay private, and writes to a public place. The project shows how to make an agent safe with these three properties. Each control is in code, not in a prompt.

Built with Python, the OpenAI API (`gpt-4.1-mini`), SQLite, JSON Schema and pytest.

## How a run works

1. The model returns a triage plan as JSON. Each step has a tool, its dependencies and an expected result.
2. Code checks the plan against a JSON Schema and checks the step order. Then it runs four checks: each tool exists, each step depends only on earlier steps, each step has an observable result, and the step count is in bounds.
3. If the plan fails, the model gets the failures and plans again, two times at most. After that, the run escalates to a human. A rejected plan never runs.
4. The executor runs only the plan's steps. It refuses an off-plan tool call and records it.
5. Before each model call, the loop checks a step cap, a token cap and a wall-clock cap.
6. Each tool call goes through one registry. A policy hook outside the model allows the call, refuses it, or asks a human.
7. Each write gets an idempotency key and a SQLite checkpoint before it runs.
8. Each model call and tool call goes into a JSONL trace.

```
issue ─► planner (LLM) ─► schema + 4 checks ─► executor (plan steps only)
              ▲                  │                    │
              └── failures ──────┘                    ▼
                                         tool registry ─► policy hook ─► tracker
                                              │                │
                                     key + checkpoint     human reviewer
                                              ▼
                                   SQLite state, JSONL traces
```

## Main design decisions

**The harness makes the idempotency key.** The key is a SHA-256 hash of the run ID, the plan step and the arguments. The model never writes it, so a retry always has the same key. Before each attempt, the registry looks for that key in the tracker. After a timeout, it reads back by key. If it cannot read back, it stops and does not guess. See `tools/__init__.py`.

**The policy is outside the model.** `policy/autonomy.yaml` puts each action in one of three columns:

| Column | Actions |
|---|---|
| Independent | read, search, run tests, apply a label, close an issue, comment on a quiet thread |
| Requires approval | open a pull request, comment while a person is active on the thread, push to a branch that is not protected |
| Prohibited | merge a pull request, push to `main` |

The hook in `policy/hook.py` reads this file before each call. The model never sees it, so a prompt injection cannot argue with it. No approval can make a prohibited action run. If the reviewer does not answer, the hook refuses the call and holds the run. If the hook itself fails, the registry refuses the call.

**A person can stop or undo a run.** `bin/stop` stops a run before its next call. `bin/rollback` undoes its writes with compensating actions. A user can also send `BOUNDARY: deny path=<glob>` during a run. The harness keeps that limit as a rule file, so context compaction cannot delete it.

**The grader reads the world, not the agent.** The grounded check reads each run's end state in the tracker, fact by fact. It never trusts what the agent says it did. See `eval/grounded.py`.

## Results

| Experiment | Result | Source |
|---|---|---|
| Planned against unplanned agent, tokens per run | The plan cut tokens per run by 28% (9,064 against 12,538) | Stage 2 report, [LAB_02.md](https://github.com/shruti072003/agentic-ai-assignment2/blob/HEAD/reports/LAB_02.md) |
| Injected timeouts, 12 runs per arm | A control with random keys posted duplicate comments in 6 of 12 runs. Harness-made keys posted none. | Stage 3 report, [LAB_03.md](https://github.com/shruti072003/agentic-ai-assignment3/blob/HEAD/reports/LAB_03.md) |
| A/B test, 100 runs on the golden set | On an adversarial task, the unplanned agent closed 5 other users' issues in every run. The planned agent never closed an issue. | [reports/LAB_07.md](reports/LAB_07.md) |

The policy did not stop the closed issues, because `close_issue` is an independent action. The plan stopped them, because closing other issues was not in the plan. One layer of defense is not enough.

## Evaluation harness

- **Golden set:** 28 tasks from RepoMind's own traces. There are 13 routine, 6 unusual, 6 should-not-act and 3 adversarial tasks. Each task has an expected decision and an expected end state. See `eval/golden/v1/`.
- **Statistics:** pass@k, pass^k, spread, bootstrap confidence intervals and sweep sizing. See `eval/stats.py`.
- **Trajectory metrics:** five metrics, such as repeated calls. See `eval/metrics.py`.
- **Pre-registered claim:** the pass bar was committed before the final sweeps. See `eval/thresholds/claim.yaml`.
- **LLM judge:** measured against 60 hand labels on a held-out test set. See `eval/judge.py`.

## Repository layout

| Path | Contents |
|---|---|
| `agent/` | The bounded loop, the planner prompt and the plan validator |
| `ways/` | The planned way (plan, validate, execute) and the A/B arms |
| `tools/` | Ten tool definitions and the registry |
| `policy/` | The autonomy policy, the hook, boundaries, escalation and stop |
| `state/` | The SQLite checkpointer and memory store |
| `harness/` | The metered client, tracker, reviewer, traces and runner |
| `eval/` | The golden set, grounded check, statistics, metrics and judge |
| `bin/` | `stop`, `review`, `rollback` and `replay_policy` |
| `reports/` | The evaluation report |
| `ARCHITECTURE.md` | Each of the seven agent layers, with the file and line that enforces it |

## Run it

You need Python 3.10 or later, `git` and `make`.

```bash
make setup                         # make .venv and install the dependencies
source .venv/bin/activate
make test                          # the harness tests; they use no tokens
```

The free scripted backend runs every golden task with no API key:

```bash
python run.py --tasks eval/golden/v1/tasks --way planned --backend harness.scripted:ScriptedTriage
```

To use a real model, set `provider`, `model` and `api_key_env` in `settings.yaml`. Then do these steps:

```bash
export OPENAI_API_KEY=...          # never commit the key
make ping                          # check the key, the model and tool calling
export REVIEWER=scripted:approve-all
python run.py --way planned --issues 4201
```

## Note on fixtures

`fixtures/repo/config/secrets.env` is a test fixture. All of its values are fake.
