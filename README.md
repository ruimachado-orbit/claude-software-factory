# Factory

Factory is a Claude Code skill that turns a request into a finished, checked deliverable. You type `/factory` and what you want. The skill writes a spec, plans the work, implements it, reviews it, and repeats until the acceptance criteria pass.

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

After the repository is public, those commands fetch this repo. Until then, add a local clone:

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
/factory <what to produce> [--rounds N] [--land]
/factory cockpit
/factory cockpit stop
/factory evals [--trials N] [--task ID]
/factory evals --ab <old> <new>
```

If the request is empty, Factory uses the current conversation, or asks what to produce.

### Phases

1. **Frame.** The main agent reads enough of the project to brief agents that cannot see the chat, records assumptions, and starts a run.
2. **Spec.** Opus writes requirements and acceptance criteria. The spec is then frozen.
3. **Plan.** Opus challenges the spec, freezes it, and splits the work into a few tasks.
4. **Implement.** Sonnet builds the tasks. A task marked hard is built twice in separate copies; a reviewer who does not know which copy is which picks one.
5. **Validate.** Opus reviews content. Sonnet uses the output. A non-Claude model reviews blindly when a harness is available. Mutation testing runs only if the project already has tests and Stryker or mutmut is installed.
6. **Fix.** Defects go back to an implementer. The loop repeats up to the round limit (default 4, or `--rounds N`).
7. **Deliver.** The main agent opens the result, runs the important check, and gives the verdict. The user accepts or rejects the delivery in the cockpit.

`--land` is optional. It queues each session's branch or commit and integrates them in a temporary worktree. It pushes only if the request also asks to push.

### Cockpit

`/factory cockpit` starts a local dashboard and prints its address. The page needs the token in that address. It shows runs, phases, cost, lead time, lessons, evals, and the lander queue. It never controls an agent. The only thing it writes is your verdict on a delivery.

Runtime data lives in `~/.claude/factory` (or `$FACTORY_HOME`): run records, a local memory snapshot, verdicts, and the cockpit token. The token is created on first start with mode 600. Do not copy it between machines.

`skills/factory/cloud/index.html` is the shared dashboard page for a Claude artifact you own. Rebuild it with `python3 skills/factory/cockpit.py --cloud` after changing `cockpit.html`.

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
| `FACTORY_OPENCODE_MODEL` | unset | OpenCode `provider/model` for cross-model review |
| `FACTORY_ARTIFACT_SLUG` | unset | Your Claude artifact slug for shared lessons and runs. If unset, Factory stays local |
| `FACTORY_ARTIFACT_URL` | unset | Optional page URL of that artifact |
| `FACTORY_MACHINE_NAME` | hostname | Label written to the shared artifact in the `machine` field |

Shared memory is off until you set `FACTORY_ARTIFACT_SLUG` to an artifact on your own Claude account, with collections `lessons` and `runs`. Create that artifact yourself. This repository does not ship an artifact id.

When shared memory is on, `metrics.py export` sends metrics, a generic kind of work, the project folder name, and the machine label. It does not send titles, paths, code, or quoted work. Set `FACTORY_MACHINE_NAME` if the hostname should stay private.

## Layout

```
.claude-plugin/plugin.json
.claude-plugin/marketplace.json
skills/factory/SKILL.md
skills/factory/factory.js
skills/factory/cockpit.py
skills/factory/cockpit.html
skills/factory/cloud/index.html
skills/factory/metrics.py
skills/factory/codegraph.py
skills/factory/crossreview.py
skills/factory/mutate.py
skills/factory/lander.py
skills/factory/evals/
```

## License

Apache License 2.0. Copyright 2027 Rui Machado. See [LICENSE](LICENSE).
