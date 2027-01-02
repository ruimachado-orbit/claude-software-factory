# Factory

Factory is a Claude Code skill that turns a request into a finished, checked deliverable. You type `/factory` and what you want. The skill writes a spec, plans the work, implements it, reviews it, and repeats until the acceptance criteria pass.

## The agent loop

The main agent frames the job: it reads enough of the project to brief agents that cannot see the chat, records assumptions, and starts a run. It then launches `factory.js` through the Workflow tool. That script runs in the background and notifies the main agent when it ends.

Inside the loop:

1. **Spec.** Opus writes the specification, including acceptance criteria.
2. **Assumptions check.** Sonnet verifies the brief's assumptions against the codebase (confirmed, wrong, or unverifiable). Wrong ones correct the brief before anything is planned.
3. **Optional approval (`--approve-spec`).** When that flag is set, the loop pauses here so the accountable person can agree to the acceptance criteria (and see unverifiable assumptions) before the build starts. Default is off.
4. **Plan.** Opus challenges the spec, freezes it, and splits the work into tasks.
5. **Implement.** Sonnet carries out the tasks. A task marked hard is built twice in separate copies; a reviewer picks one.
6. **Validate.** Opus reviews the content. Sonnet uses the final output. A model that is not Claude reviews blindly when OpenCode, Codex, or Gemini is available. If the project already has tests and Stryker or mutmut is installed, mutation testing checks whether those tests catch planted bugs.
7. **Fix.** Defects go back to an implementer. The loop repeats until every acceptance criterion passes, or until the round limit. The default is 4 rounds; `--rounds N` changes it. If a finding that was reported and then fixed comes back (same criterion or materially the same defect), the loop stops early and hands the question to a person, even when rounds remain. That stop is on by default; `--no-stop-on-recurring` disables it.

When the workflow ends, the main agent opens the deliverable, runs the most important check, and gives the final verdict. A `passed` status from the workflow is a claim, not the verdict.

```mermaid
flowchart TD
  A[Main agent frames the job] --> B[Launch factory.js in the background]
  B --> C[Opus writes the spec and acceptance criteria]
  C --> V[Verify assumptions against the codebase]
  V --> P{`--approve-spec`?}
  P -->|Yes, not yet approved| Q[Pause for the user to approve or edit the criteria]
  Q --> B
  P -->|No, or already approved| D[Opus plans the work]
  D --> E[Sonnet implements]
  E --> F[Validate: Opus reviews content, Sonnet uses the output]
  F --> G{Every criterion passes?}
  G -->|No, finding recurred after a fix| R[Stop and escalate to the user]
  G -->|No, rounds remain| H[Fix defects]
  H --> F
  G -->|Yes, or rounds exhausted| I[Main agent checks the deliverable and gives the verdict]
  R --> I
```

It is built for code, documents, research, data, and other work that can be judged against a written spec.

Author: Rui Machado / Maio Labs. License: Apache-2.0.

## Why this exists

A single agent chat tends to mix planning, building, and judging in one context. Factory splits those jobs:

- Opus writes the spec, challenges it, and reviews content.
- Sonnet implements, checks the final output, and fixes defects.
- A model that is not Claude reviews the result when OpenCode, Codex, or Gemini is available.
- Graders and the human verdict, not the implementer's claim, decide whether the work is done.

The loop keeps a frozen spec, records assumptions, and stops for credentials or decisions only the user can supply. It does not commit, push, deploy, or publish unless the request asks for that.

## How it differs from a plain agent workflow

| Plain agent chat | Factory |
|---|---|
| One model writes and then grades its own work | Separate spec, plan, implement, validate, and fix roles |
| Success is often "the agent said it was done" | Acceptance criteria with evidence; the main agent re-checks the deliverable |
| Review stays inside Claude | Blind cross-model review when another harness is installed |
| Lessons stay in the chat | Optional lessons, metrics, and a cockpit; evals measure whether a factory change helped |
| Hard tasks get one attempt | Hard tasks can be built twice, blindly, and a reviewer picks one |

## Requirements

- Claude Code with the Workflow tool. `/factory` launches `skills/factory/factory.js`.
- Python 3.8 or later, standard library only.
- git, optional, used by the code graph and the lander.
- OpenCode, Codex CLI, or Gemini CLI, optional, for cross-model review.
- A browser, optional, for the local cockpit.
- The Monitor tool, optional, to keep a shared dashboard live.
- The claude-artifacts tools (`db_list`, `db_get`, `db_write`), optional, for shared memory.

The local cockpit listens on `127.0.0.1:8787` by default.

## Install

This repository is both a Claude Code plugin and a one-plugin marketplace.

### Marketplace (recommended)

In Claude Code:

```
/plugin marketplace add ruimachado-orbit/claude-software-factory
/plugin install factory@claude-software-factory
```

Or from a shell:

```bash
claude plugin marketplace add ruimachado-orbit/claude-software-factory
claude plugin install factory@claude-software-factory
```

Those commands fetch this repository. To install from a local clone instead:

```bash
claude plugin marketplace add ./
claude plugin install factory@claude-software-factory
```

### Load the plugin directory

```bash
claude --plugin-dir /path/to/claude-software-factory
```

### Personal skill copy

Copy `skills/factory` to `~/.claude/skills/factory`. If `CLAUDE_CONFIG_DIR` is set, use that directory instead of `~/.claude`.

Restart Claude Code after installing. Then type `/factory` and a request.

## Usage

```
/factory <what to produce> [--rounds N] [--approve-spec] [--no-stop-on-recurring] [--land]
/factory cockpit
/factory cockpit stop
/factory evals [--trials N] [--task ID]
/factory evals --ab <old> <new>
```

If the request is empty, Factory uses the current conversation, or asks what to produce.

| Option | Default | Effect |
|---|---|---|
| `--rounds N` | 4 | Maximum validate/fix rounds |
| `--approve-spec` | off | Pause after the draft acceptance criteria (and assumption check) until you approve or edit them; then the build continues |
| `--no-stop-on-recurring` | stop on | Keep spending remaining rounds when a finding returns after a fix (by default the loop stops and escalates) |
| `--land` | off | Queue and integrate session branches/commits in a temporary worktree |

### Phases

1. **Frame.** The main agent reads enough of the project to brief agents that cannot see the chat, records assumptions, and starts a run.
2. **Spec.** Opus writes requirements and acceptance criteria.
3. **Assumptions check.** Assumptions about the existing code are checked against the tree; wrong ones correct the brief. Unverifiable ones are listed (and shown to you when `--approve-spec` is on).
4. **Optional approval.** With `--approve-spec`, the loop waits for agreement on the criteria before freezing or implementing.
5. **Plan.** Opus challenges the spec, freezes it, and splits the work into a few tasks.
6. **Implement.** Sonnet builds the tasks. A task marked hard is built twice in separate copies; a reviewer who does not know which copy is which picks one.
7. **Validate.** Opus reviews content. Sonnet uses the output. A non-Claude model reviews blindly when a harness is available. Mutation testing runs only if the project already has tests and Stryker or mutmut is installed.
8. **Fix.** Defects go back to an implementer. The loop repeats up to the round limit (default 4, or `--rounds N`). A finding that returns after a fix stops the loop early unless `--no-stop-on-recurring` is set.
9. **Deliver.** The main agent opens the result, runs the important check, and gives the verdict. The user accepts or rejects the delivery in the cockpit.

`--land` queues each session's branch or commit and integrates them in a temporary worktree. It pushes only if the request also asks to push.

### Cockpit

`/factory cockpit` starts a local dashboard and prints its address. The page needs the token in that address. The Overview shows runs, phases, cost, lead time, lessons, evals, and the lander queue. Delivery verdicts are written there. The **Planning board** tab can also write ideas/cards under `$FACTORY_HOME/board` and start a local Claude Code `/factory` run when you move a card to Development.

Runtime data lives in `~/.claude/factory` (or `$FACTORY_HOME`): run records, a local memory snapshot, verdicts, the planning board, and the cockpit token. The token is created on first start with mode 600. Do not copy it between machines.

`skills/factory/cloud/index.html` is the shared dashboard page for a Claude artifact you own. Rebuild it with `python3 skills/factory/cockpit.py --cloud` after changing `cockpit.html`.

### Observability: logs, traces and costs

The local cockpit is the observability view. It reads Claude Code transcripts and Factory's own files. It does not start, stop, or steer an agent.

![Cockpit overview of fictional demo runs, phases, lead time and cost](docs/images/cockpit-overview.png)

What it shows:

- **Runs.** Each factory launch found in a Claude project transcript, joined to the run record from `metrics.py start` when the working directory and start time match. The table lists title, start, state, lead time, rounds, agent count, lesson count, and cost.
- **Phases and lead time.** The production line places agents in Spec, Plan, Implement, Validate, Fix, and Delivery. Lead time is the time from the end of the Spec agent to delivery, and only when the workflow state is `passed`.
- **Per-agent cost.** For each agent transcript, the cockpit sums input, cache-write, cache-read, and output tokens and prices known Claude model families from the table in `cockpit.py` (`pricesAsOf`). If a model name is not in that table, the run is marked unpriced and the cost cell ends with `+`.
- **Step trace.** Opening a phase loads `/api/step/<workflow-run-id>/<agent-id>`. The log is the agent's own text plus tool calls: the command, file path, pattern, URL, or query, the tool output, whether the tool failed, and start and end times. Only the last 300 steps are returned; earlier steps are counted, not shown. The structured result the agent returned is shown beside the log.
- **Criteria and defects.** Spec criteria and validator verdicts by round, plus defects the validators reported.
- **Verdicts.** Accept or reject a delivery. A rejection can include a category and a one-line reason. That verdict is the only cockpit write.
- **Lessons and the memory graph.** Lessons from `$FACTORY_HOME/memory/lessons.json`, their topics, the projects they were used in or learned in, Claude notes under the project memory folder, and `specs/memory.md` when that file exists.
- **Evals, mutation, cross-model review, and the lander queue.** Graded eval batches, A/B results, mutation scores and cross-model records from `specs/**/quality.json`, and the lander queue.

![Agent step trace for a fictional implementer, with a command and its output](docs/images/cockpit-step-trace.png)

![Memory graph of fictional lessons, topics, projects and notes](docs/images/cockpit-memory-graph.png)

![Regression evals for the fictional demo batch](docs/images/cockpit-evals.png)

Where the data lives:

| Source | Path |
|---|---|
| Session transcripts and workflow launches | `$CLAUDE_CONFIG_DIR/projects/*/*.jsonl` (default `~/.claude`) |
| Per-agent transcripts and the workflow journal | `$CLAUDE_CONFIG_DIR/projects/*/<session>/subagents/workflows/<run-id>/` |
| Final workflow result and timings | `$CLAUDE_CONFIG_DIR/projects/*/<session>/workflows/<run-id>.json` |
| Run records, verdicts, memory snapshot, evals, lander queue, cockpit token | `$FACTORY_HOME` (default `~/.claude/factory`) |
| Claude notes | `$CLAUDE_CONFIG_DIR/projects/*/memory/*.md` |

HTTP endpoints, all on `127.0.0.1` only:

| Endpoint | Auth | What it does |
|---|---|---|
| `GET /` | none | Serves `cockpit.html` |
| `GET /ping` | none | Returns `"factory-cockpit"` so the starter can see the server is up |
| `GET /api/state` | `X-Token` | Current runs, evals, memory graph, and the version-1.4 extras |
| `GET /api/step/<run-id>/<agent-id>` | `X-Token` | Last 300 steps and the agent result |
| `POST /api/verdict` | `X-Token` | Stores or clears a delivery verdict |
| `GET /api/board/ideas/<id>` | `X-Token` | Idea chat history |
| `POST /api/board/ideas` | `X-Token` | Create an idea |
| `POST /api/board/ideas/<id>/chat` | `X-Token` | Append a user message and get a Claude reply |
| `POST /api/board/ideas/<id>/spec` | `X-Token` | Draft a factory-format spec from the idea |
| `POST /api/board/cards` | `X-Token` | Confirm a spec and add a To do card |
| `POST /api/board/cards/<id>/move` | `X-Token` | Move a card (Development starts a run) |
| `GET /api/board/cards/<id>/spec` | `X-Token` | Read a card's spec markdown |

The token is created on first start in `$FACTORY_HOME/cockpit.token` with mode 600. The page reads it from the URL hash and sends it as `X-Token`. Requests also have to use host `127.0.0.1` or `localhost`. Overview stays observational aside from verdicts; the planning board is the path that can start a local run.

The screenshots above use a fictional dataset (`demo-invoice-parser`, `demo-ledger-export`). Regenerate it with `docs/demo/generate.py` after setting `CLAUDE_CONFIG_DIR` and `FACTORY_HOME` to empty directories.

### Planning board

Open `/factory cockpit`, then choose **Planning board**.

![Planning board with ideas chat and kanban columns from fictional demo data](docs/images/cockpit-planning-board.png)

1. **Ideas.** Chat with the locally installed Claude Code (`claude -p`) to shape a request. Chat history is stored under `$FACTORY_HOME/board/ideas`. If Claude Code is not on `PATH`, set `FACTORY_CLAUDE_BIN`, or optionally set `ANTHROPIC_API_KEY` for ideas and draft specs only (never required for Overview).
2. **Turn into spec.** On demand, draft a markdown spec in the same shape the Spec phase uses (requirements, acceptance criteria with content/output kinds, assumptions). Edit and confirm; the card lands in **To do**, and the file is written under the card's working directory (`specs/<slug>/spec.md`).
3. **Kanban.** Columns: **To do**, **Development**, **Review**, **Done**. Drag between columns. Review maps to factory states that need a person: `--approve-spec` (`spec_approval`), recurring-finding escalation, blocked/failed runs, and deliveries waiting for accept/reject.
4. **Development starts a run.** Moving a card to Development launches Claude Code with `/factory … using the existing specification at <specPath>`, plus the card's `--rounds` / `--approve-spec` / stop-on-recurring flags. Spec refines and freezes that file instead of starting from an empty brief. A double-start guard refuses a second launch while one is starting or running. The card links to the run in Overview and follows status automatically.

Limitations: starting a run needs Claude Code with the Workflow tool and the Factory plugin/skill available; the optional API key path cannot start runs. The board does not stop or steer an in-flight workflow beyond what `/factory` already does.

### Evals

`/factory evals` runs a fixed task set. `python3 skills/factory/evals/evals.py check` proves the graders without launching agents. Each trial is a full factory run and uses model budget. `--ab` compares two factory versions on the same tasks with blind labels; the new version stays only if it wins.

See `skills/factory/evals/README.md`.

## Configuration

None of these values are secrets. Do not put API keys in this repository.

| Variable | Default | Purpose |
|---|---|---|
| `CLAUDE_CONFIG_DIR` | `~/.claude` | Claude Code config directory |
| `FACTORY_HOME` | `~/.claude/factory` | Run records, verdicts, cockpit token, evals, lander queue |
| `FACTORY_PORT` | `8787` | Local cockpit port |
| `FACTORY_CLAUDE_BIN` | unset | Absolute path to the Claude Code CLI if it is not on `PATH` |
| `FACTORY_BOARD_MODEL` | unset | Model id for the optional Anthropic HTTP fallback used by ideas/spec only |
| `FACTORY_OPENCODE_MODEL` | unset | OpenCode `provider/model` for cross-model review |
| `FACTORY_ARTIFACT_SLUG` | unset | Your Claude artifact slug for shared lessons and runs. If unset, Factory stays local |
| `FACTORY_ARTIFACT_URL` | unset | Optional page URL of that artifact |
| `FACTORY_MACHINE_NAME` | unset | Opt-in label for the shared artifact `machine` field. If unset, Factory stores a local anonymous id in `$FACTORY_HOME/machine.id` and never sends the hostname |
| `FACTORY_SEND_PROJECT_NAME` | unset | Opt-in. Set to `1` to send the project folder name in the shared artifact `project` field. If unset, that field is the neutral value `project` |

Shared memory is off until you set `FACTORY_ARTIFACT_SLUG` to an artifact on your own Claude account, with collections `lessons` and `runs`. Create that artifact yourself. This repository does not ship an artifact id.

When shared memory is on, `metrics.py export` sends metrics and a generic kind of work. It does not send titles, paths, code, quoted work, or the machine hostname. The project folder name is sent only when `FACTORY_SEND_PROJECT_NAME` is set.

## Layout

```
.claude-plugin/plugin.json
.claude-plugin/marketplace.json
skills/factory/SKILL.md
skills/factory/factory.js
skills/factory/findings.js
skills/factory/findings.test.js
skills/factory/cockpit.py
skills/factory/cockpit.html
skills/factory/board.py
skills/factory/board.test.py
skills/factory/cloud/index.html
skills/factory/metrics.py
skills/factory/codegraph.py
skills/factory/crossreview.py
skills/factory/mutate.py
skills/factory/lander.py
skills/factory/evals/
docs/images/
docs/demo/generate.py
```

## License

Apache License 2.0. Copyright 2027 Rui Machado. See [LICENSE](LICENSE).
