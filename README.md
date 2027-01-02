# Factory

Factory 2.3.1 is a Claude Code skill that turns a request into a finished, checked deliverable. You type `/factory` and what you want. The skill writes a spec, plans the work, implements it, reviews it, and repeats until the acceptance criteria pass. Optional `--ship` then opens a PR, waits for CI, deploys, and smoke-checks production. Agents that need to install or operate the plugin should read `skills/factory-guide/SKILL.md`.

New here? Read the three-page visual guide [Agent Factory for Beginners (PDF)](Agent-Factory-for-Beginners.pdf).

## The agent loop

The main agent frames the job: it reads enough of the project to brief agents that cannot see the chat, records assumptions, and starts a run. It then launches `factory.js` through the Workflow tool. That script runs in the background and notifies the main agent when it ends.

Inside the loop:

1. **Spec.** Opus writes the specification, including acceptance criteria. If `.specify/` (spec-kit) is present, those files are the starting point and the constitution is standing principles — no installer required if you do not use them.
2. **Check assumptions.** Opus checks the assumptions about the existing project against the actual code, and marks each one confirmed, wrong, or unverifiable. A wrong one is corrected in the brief that every later agent reads, and in the spec if it changes a requirement.
3. **Plan.** Opus challenges the spec, freezes it, designates locked acceptance tests, and splits the work into tasks.
4. **Approve (optional).** With `--approve-spec`, the loop pauses here, before anything is built. You approve or edit the acceptance criteria, and answer the unverifiable assumptions.
5. **Lock acceptance tests.** Criteria and designated test files are hashed; implementers must not edit them.
6. **Implement.** Sonnet carries out the tasks. A task marked hard is built twice in separate copies; a reviewer picks one.
7. **Validate (parallel).** Opus reviews content; Sonnet uses the output from a **clean checkout** of the delivered state; a non-Claude model reviews blindly when available; the **breaker** tries to prove defects with a failing test or command; mutation testing runs when tools are installed. Validators may flag criteria as ambiguous or untestable. `--no-breaker` skips the breaker.
8. **Fix or stop.** Defects go back to an implementer while rounds and budget remain. A finding that comes back, an exhausted `--budget`, or tampered locked tests stop the loop. Before handing back, Opus runs a **spec-first diagnosis** when the outcome is not a clean pass.

When the workflow ends, the main agent opens the deliverable, runs the most important check, and gives the final verdict. A `passed` status from the workflow is a claim, not the verdict. After you accept the delivery, `--land` may integrate queued session changes, and `--ship` may then open a PR, wait for CI, deploy, and smoke-check production. Neither land nor ship runs unless you asked.

```mermaid
flowchart TD
  SIG[/factory signals routine or cockpit scheduler/] --> SEED[Seeds: trending, top repos, URLs, keywords…]
  SEED --> HOP[Fetch within divergence hops 0-3]
  HOP --> COL[Collect web + test evidence]
  COL --> CMP[Compare vs product / constitution]
  CMP --> DED[Dedupe vs board and dismissals]
  DED --> JUD[Judge vs constitution + autonomy cap]
  JUD --> SC[Signals column on Planning board]
  SC --> HUM{Human decision}
  HUM -->|Dismiss| MEM[Remember fingerprint]
  HUM -->|Promote / Spec| TD[To do · approve-spec forced]
  HUM -->|Never auto-start| SC
  TD --> DEV[Human moves card to Development]
  DEV --> A[Main agent frames the job]
  A --> B[Launch factory.js]
  B --> C[Spec: write criteria / import .specify / cite constitution]
  C --> CC{Constitution check}
  CC -->|violation| CV[constitution_violation → hand to you]
  CC -->|ok| V[Check assumptions against the code]
  V --> D[Plan: challenge spec, freeze, designate acceptance tests]
  D --> P{--approve-spec?}
  P -->|Yes| Q[You approve or edit the criteria]
  Q --> L
  P -->|No| L[Lock acceptance tests by hash]
  L --> E[Implement]
  E --> F[Parallel validate]
  F --> F1[Content review]
  F --> F2[Clean-checkout usage validator]
  F --> F3[Cross-model review]
  F --> F4[Breaker: prove defects with a failing test]
  F --> F5[Mutation testing if available]
  F1 --> G{Every criterion passes?}
  F2 --> G
  F3 --> G
  F4 --> G
  F5 --> G
  G -->|Yes| I[Main agent verdict]
  G -->|No| R{Stop?}
  R -->|Recurring finding| S[Spec-first diagnosis → hand to you]
  R -->|Budget reached| U[Spec-first diagnosis → budget verdict]
  R -->|Locked tests edited| T[criteria_tampered → hand to you]
  R -->|Rounds remain| H[Fix defects]
  H --> F
  R -->|Rounds exhausted| X[Spec-first diagnosis → main agent verdict]
  I --> ACC{You accept?}
  ACC -->|No| REV[Review column]
  ACC -->|Yes| LAND{--land?}
  LAND -->|Yes| LG[Land with factory gates]
  LAND -->|No| SH
  LG --> SH{--ship?}
  SH -->|No| DN[Done]
  SH -->|Yes| SHIP[Ship: PR, CI, merge, deploy, smoke]
  SHIP -->|smoke ok| DN
  SHIP -->|fail or rollback| REV
```

### Safeguards

These three safeguards come from a suggestion by Alex Liverant.

**A finding that comes back stops the loop.** If a defect was reported, fixed, and then reported again, another local patch is unlikely to settle it: the structure is probably wrong. The loop stops, even with rounds left, and returns the status `recurring`. An Opus agent reads the code and the round history and writes down the likely structural cause and 2 to 4 options. The main agent shows you what came back, the rounds used out of the limit, the cause, and the options, and waits for your choice.

A finding counts as the same when either of these is true:

- It is the same acceptance criterion (same id) failing again after it passed in a later round. An `unverified` verdict is not a pass.
- It is an issue at the same place (file or section, ignoring line numbers) whose description shares at least half of its meaningful words with the earlier one. The validators also see the list of findings fixed in earlier rounds, and can link a new issue to one of them when the wording differs.

A defect that simply keeps failing is not a recurrence; it is handled as before, first by escalating the fix to Opus and then by the `stalled` status. This stop is on by default. `--no-recurrence-stop` turns it off: recurrences are then still recorded in the result, and the next fix goes to Opus.

**Acceptance criteria can be approved before the build.** With `--approve-spec`, the loop pauses after the planner has challenged the spec and before implementation, with the status `awaiting_approval`. The main agent shows the requirements, the acceptance criteria and how each is checked, and the assumptions that are wrong or unverifiable. You approve or edit. The main agent applies your edits to the spec and relaunches; the spec is then frozen. This is off by default, so unattended runs work as before.

**Assumptions are checked against the code.** The main agent passes what it believes about the existing project (`assumptions`), and the spec writer adds its own. Before planning, an Opus agent opens the relevant files and marks each assumption about the code, files, data, or environment as confirmed, wrong, or unverifiable, with evidence. Wrong ones are corrected in the brief and, when they affect a requirement, in the spec. Unverifiable ones are reported at delivery and, with `--approve-spec`, put to you before the build. `--no-assumption-check` turns this off.

It is built for code, documents, research, data, and other work that can be judged against a written spec.

Author: Rui Machado / Maio Labs. License: Apache-2.0.

## Why this exists

A single agent chat tends to mix planning, building, and judging in one context. Factory splits those jobs:

- Opus writes the spec, challenges it, and reviews content.
- Sonnet implements, checks the final output, and fixes defects.
- A model that is not Claude reviews the result when OpenCode, Codex, or Gemini is available.
- Graders and the human verdict, not the implementer's claim, decide whether the work is done.

The loop keeps a frozen spec, checks its assumptions against the code, and stops for credentials or decisions only the user can supply, or when a fixed defect comes back. It does not commit, push, deploy, or publish unless the request asks for that (`--land`, `--ship`, or explicit wording).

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
- Node.js 18 or later, optional, only to run the loop tests in `tests/`.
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
/factory <what to produce> [--rounds N] [--budget N|$N] [--approve-spec] [--no-recurrence-stop] [--no-assumption-check] [--no-breaker] [--land] [--ship] [--dry-run]
/factory cockpit
/factory cockpit stop
/factory signals [<routine>] [--source web|test|all] [--dry-run]
/factory constitution init [--draft] [--force]
/factory evals [--trials N] [--task ID]
/factory evals --ab <old> <new>
```

If the request is empty, Factory uses the current conversation, or asks what to produce.

| Option | Default | Effect |
|---|---|---|
| `--rounds N` | 4 | Maximum validate-and-fix rounds |
| `--budget N` or `--budget $N` | unset | Stop gracefully with status `budget` when the token or dollar limit is reached |
| `--approve-spec` | off | Pause before implementation so you can approve or edit the acceptance criteria |
| `--no-recurrence-stop` | stop is on | Keep fixing when a fixed finding comes back, instead of stopping and asking you |
| `--no-assumption-check` | check is on | Skip checking the assumptions against the code before planning |
| `--no-breaker` | breaker is on | Skip the adversarial breaker in Validate |
| `--land` | off | Integrate queued changes in a temporary worktree; factory gates run unless disabled |
| `--no-factory-gates` | gates on | With land, skip locked acceptance tests and the evals gate |
| `--no-evals-gate` | evals gate on | With land, keep locked tests and skip `evals.py gate` |
| `--gates "CMD"` | unset | With land, add extra checks on the batch commit |
| `--ship` | off | After acceptance (and after `--land` when both are set), run the ship pipeline |
| `--dry-run` | off | With `--ship`, print the planned PR/CI/deploy/smoke steps without pushing, merging, or deploying |

### Phases

1. **Frame.** The main agent reads enough of the project to brief agents that cannot see the chat, records assumptions (and optional `.specify/` digest), and starts a run.
2. **Spec.** Opus writes requirements and acceptance criteria (or completes an existing / spec-kit starting point).
3. **Check assumptions.** Opus checks the assumptions about the existing project against the code: confirmed, wrong, or unverifiable. Wrong ones are corrected in the brief.
4. **Plan.** Opus challenges the spec, freezes it, lists locked acceptance tests, and splits the work. With `--approve-spec`, the run pauses here for your approval.
5. **Implement.** Sonnet builds the tasks without editing locked acceptance tests. A hard task may be built twice blindly.
6. **Validate.** In parallel: content review, **clean-checkout** usage validation, cross-model review, **breaker** (unless `--no-breaker`), optional mutation testing. Ambiguous or untestable criteria are flagged. Breaker findings without a failing proof are discarded.
7. **Fix or stop.** Defects go back while rounds and `--budget` remain. Recurring findings, budget exhaustion, or tampered locks stop the loop; Opus then gives a **spec-first diagnosis** when the status is not a clean pass.
8. **Deliver.** The main agent opens the result, runs the important check, and gives the verdict. The user accepts or rejects the delivery in the cockpit.
9. **Land / ship (opt-in).** `--land` integrates queued changes. `--ship` then runs only after acceptance. See [Shipping to production](#shipping-to-production).

`--land` is optional. It queues each session's branch or commit and integrates them in a temporary worktree. Besides the project's `--check`, factory gates re-run locked acceptance tests (when a `criteria-lock.json` exists) and `evals.py gate` on that same commit. `--no-factory-gates` skips those extras; `--no-evals-gate` keeps locked tests and skips the eval gate; `--gates "CMD"` adds more checks. It pushes only if the request also asks to push.

### Cockpit

`/factory cockpit` starts a local dashboard and prints its address. The page needs the token in that address. The Overview shows runs, phases, cost, lead time, lessons, evals, the lander queue, and recent ship attempts. Delivery verdicts are written there. The **Planning board** tab can also write ideas/cards under `$FACTORY_HOME/board` and start a local Claude Code `/factory` run when you move a card to Development.

Runtime data lives in `$FACTORY_HOME`, else `$CLAUDE_CONFIG_DIR/factory`, else `~/.claude/factory`: run records, a local memory snapshot, verdicts, the planning board, and the cockpit token. The token is created on first start with mode 600. Do not copy it between machines.

`skills/factory/cloud/index.html` is the shared dashboard page for a Claude artifact you own. Rebuild it with `python3 skills/factory/cockpit.py --cloud` after changing `cockpit.html`.

### Observability: logs, traces and costs

The local cockpit is the observability view. It reads Claude Code transcripts and Factory's own files. It does not start, stop, or steer an agent.

![Cockpit overview of fictional demo runs, phases, lead time and cost](docs/images/cockpit-overview.png)

What it shows:

- **Runs.** Each factory launch found in a Claude project transcript, joined to the run record from `metrics.py start` when the working directory and start time match. The table lists title, start, state, lead time, rounds, agent count, lesson count, and cost.
- **Phases and lead time.** The production line places agents in Spec, Plan, Implement, Validate, Fix, and Delivery. Lead time is the time from the end of the Spec agent to delivery, and only when the workflow state is `passed`.
- **Per-agent cost.** For each agent transcript, the cockpit sums input, cache-write, cache-read, and output tokens and prices known Claude model families from the table in `cockpit.py` (`pricesAsOf`). If a model name is not in that table, the run is marked unpriced and the cost cell ends with `+`.
- **Cost per criterion.** When a run reports `criterionCosts` (or only a total cost), the Spec criteria table shows an equal-split estimate per criterion (marked ≈ when estimated).
- **Step trace.** Opening a phase loads `/api/step/<workflow-run-id>/<agent-id>`. The log is the agent's own text plus tool calls: the command, file path, pattern, URL, or query, the tool output, whether the tool failed, and start and end times. Only the last 300 steps are returned; earlier steps are counted, not shown. The structured result the agent returned is shown beside the log.
- **Criteria and defects.** Spec criteria and validator verdicts by round, plus defects the validators reported, findings that came back after a fix, ambiguous/untestable flags, spec-first diagnosis, locked acceptance tests, and assumptions the check found wrong or unverifiable.
- **Hand-offs.** A run stopped by a recurring finding, budget, tampered locks, or waiting for spec approval, appears under "items need you" with the likely cause. These runs do not count towards autonomy.
- **Verdicts.** Accept or reject a delivery. A rejection can include a category and a one-line reason. That verdict is the only cockpit write.
- **Lessons and the memory graph.** Lessons from `$FACTORY_HOME/memory/lessons.json`, their topics, the projects they were used in or learned in, Claude notes under the project memory folder, and `specs/memory.md` when that file exists. The graph is typed by the dev-v1 development ontology (see [Development ontology](#development-ontology-dev-v1)).
- **Evals, mutation, cross-model review, and the lander queue.** Graded eval batches, A/B results, mutation scores and cross-model records from `specs/**/quality.json`, and the lander queue.

![Agent step trace for a fictional implementer, with a command and its output](docs/images/cockpit-step-trace.png)

![Memory graph of fictional lessons, runs, criteria, findings, checks, topics, projects and notes (dev-v1 ontology)](docs/images/cockpit-memory-graph.png)

![Regression evals for the fictional demo batch](docs/images/cockpit-evals.png)

Where the data lives:

| Source | Path |
|---|---|
| Session transcripts and workflow launches | `$CLAUDE_CONFIG_DIR/projects/*/*.jsonl` (default `~/.claude`) |
| Per-agent transcripts and the workflow journal | `$CLAUDE_CONFIG_DIR/projects/*/<session>/subagents/workflows/<run-id>/` |
| Final workflow result and timings | `$CLAUDE_CONFIG_DIR/projects/*/<session>/workflows/<run-id>.json` |
| Run records, verdicts, memory snapshot, evals, lander queue, cockpit token | `$FACTORY_HOME` (default `$CLAUDE_CONFIG_DIR/factory`, else `~/.claude/factory`) |
| Claude notes | `$CLAUDE_CONFIG_DIR/projects/*/memory/*.md` |

HTTP endpoints, all on `127.0.0.1` only:

| Endpoint | Auth | What it does |
|---|---|---|
| `GET /` | Host check | Serves `cockpit.html` |
| `GET /ping` | Host check | Returns `"factory-cockpit"` so the starter can see the server is up |
| `GET /api/state` | `X-Token` | Current runs, evals, memory graph, breaker/ship extras, and the planning board |
| `GET /api/step/<run-id>/<agent-id>` | `X-Token` | Last 300 steps and the agent result |
| `POST /api/verdict` | `X-Token` | Stores or clears a delivery verdict |
| `GET /api/board/ideas/<id>` | `X-Token` | Idea chat history |
| `POST /api/board/ideas` | `X-Token` | Create an idea |
| `POST /api/board/ideas/<id>/chat` | `X-Token` | Append a user message and get a Claude reply |
| `POST /api/board/ideas/<id>/spec` | `X-Token` | Draft a factory-format spec from the idea |
| `POST /api/board/cards` | `X-Token` | Confirm a spec and add a To do card |
| `POST /api/board/cards/<id>/move` | `X-Token` | Move a card (Development starts a run; Signals → Development is refused) |
| `GET /api/board/cards/<id>` | `X-Token` | Read one planning-board card |
| `POST /api/board/cards/<id>` | `X-Token` | Update a card's fields |
| `POST /api/board/cards/<id>/link` | `X-Token` | Link a card to a cockpit run key |
| `GET /api/board/cards/<id>/spec` | `X-Token` | Read a card's spec markdown |
| `GET /api/signals/runs` | `X-Token` | Recent signal rounds (tokens/cost, pages, hops, duration) |
| `GET /api/signals/routines` | `X-Token` | List routines (`?workdir=&yaml=1` for editable YAML) |
| `POST /api/signals/run` | `X-Token` | Run a signals round (`routine` optional) |
| `POST /api/signals/routines/validate` | `X-Token` | Validate one or all routines |
| `POST /api/signals/routines/save` | `X-Token` | Save routines YAML or upsert one routine |
| `POST /api/signals/routines/<name>/run` | `X-Token` | Run now (never starts a factory run) |
| `POST /api/signals/routines/<name>/pause` | `X-Token` | Pause a routine |
| `POST /api/signals/routines/<name>/resume` | `X-Token` | Resume a routine |
| `POST /api/signals/tick` | `X-Token` | Due schedule tick for configured workdirs |
| `POST /api/signals/<card>/dismiss` | `X-Token` | Dismiss a signal with a remembered reason |
| `POST /api/signals/<card>/promote` | `X-Token` | Promote Signals → To do (`--approve-spec` forced) |
| `POST /api/signals/<card>/spec` | `X-Token` | Turn a signal into a spec card in To do |

The token is created on first start in `$FACTORY_HOME/cockpit.token` with mode 600. The page reads it from the URL hash and sends it as `X-Token`. The server binds to `127.0.0.1` only. Every request, including `GET /` and `GET /ping`, must present host `127.0.0.1` / `localhost`, or a host listed in `FACTORY_TRUSTED_ORIGINS` (for Tailscale Serve and similar reverse proxies). `/ping` stays tokenless. Mutating calls that send an `Origin` header must match that same trusted set. Overview stays observational aside from verdicts; the planning board is the path that can start a local run.

#### Open the cockpit from another device with Tailscale

Use this when you want the cockpit on an iPad (or another machine) over your private Tailscale network, without binding the Python server to a LAN interface.

1. On the machine that runs Factory, start the cockpit as usual (`/factory cockpit` or `python3 skills/factory/cockpit.py --no-open`). It still listens on `127.0.0.1:8787`.
2. Proxy it with Tailscale Serve (HTTPS on your tailnet, forwarding to the local cockpit):

```bash
tailscale serve --bg 8787
# or, explicitly:
# tailscale serve --bg --https=443 http://127.0.0.1:8787
```

3. Allow the Serve hostname in the cockpit (MagicDNS name or the HTTPS origin Tailscale prints):

```bash
export FACTORY_TRUSTED_ORIGINS="https://your-machine.tailXXXX.ts.net"
# restart the cockpit after setting the variable
```

4. On the iPad (same tailnet, Tailscale app signed in), open the Serve URL Tailscale shows, including the `#token` from the cockpit address printed at start. Drag cards with a finger, or use **Move to…** on each card; moving to Development still uses the double-start guard.

Stop the proxy with `tailscale serve reset` (or disable that serve) when you are done. Do not put the cockpit on the public internet; Serve on your tailnet is enough.

The screenshots above use a fictional dataset (`demo-invoice-parser`, `demo-ledger-export`). Regenerate it with `docs/demo/generate.py` after setting `CLAUDE_CONFIG_DIR` and `FACTORY_HOME` to empty directories. `FACTORY_DEMO_DATA` changes where the fake project folders are written (default `/demo-data`).

### Development ontology (dev-v1)

The memory graph is a typed property graph. Its vocabulary lives in `skills/factory/ontology/dev-v1.json`:

- **Classes:** `project`, `run`, `role`, `criterion`, `finding`, `decision`, `lesson`, `check`, `note`, `topic`.
- **Relations:** `targets`, `worked on`, `has criterion`, `yields`, `about`, `verdict`, `topic`, `learned in`, `used in`, `evidenced by`, `enforced by`, `note of`, `linked to`.

`ontology.py` validates a graph against this vocabulary and enriches the flat graph with development entities:

- **Runs** from the shared `runs.json` snapshot and from local Claude Code transcripts: a run targets its project, has a verdict decision and is linked to the roles that worked on it.
- **Acceptance criteria** and **findings** from locally discovered runs: failed criteria and validator issues link to the run and, when they fail a criterion, to that criterion.
- **Checks** from enforcement: a lesson with `enforcedAs` is linked to a `check` node. `evidenceRefs` (artifact-safe ids such as `runs/<first 15 characters>`) link a lesson to the runs, findings or criteria it cites; `appliesTo` records the stages, languages and kinds of work it covers.

Privacy: shared documents carry only generalised lessons, metrics, counts, enums and artifact-safe ids — never titles, paths, code, evidence texts, client or person names. The local cockpit may show local paths already present in run records.

### Planning board

Open `/factory cockpit`, then choose **Planning board**.

![Planning board with Signal routines panel, compact signal cards and kanban (desktop)](docs/images/cockpit-planning-board.png)

![Planning board at phone width (~390px): horizontal column scroll and collapsed Ideas](docs/images/cockpit-planning-board-390.png)

![Planning board at tablet width (~1024px)](docs/images/cockpit-planning-board-1024.png)

![Signal detail sheet on phone: hop path, evidence, Promote / Spec / Dismiss](docs/images/cockpit-signal-card-sheet-390.png)

1. **Ideas.** Chat with the locally installed Claude Code (`claude -p`) to shape a request. Chat history is stored under `$FACTORY_HOME/board/ideas`. If Claude Code is not on `PATH`, set `FACTORY_CLAUDE_BIN`, or optionally set `ANTHROPIC_API_KEY` for ideas and draft specs only (never required for Overview).
2. **Turn into spec.** On demand, draft a markdown spec in the same shape the Spec phase uses (requirements, acceptance criteria with content/output kinds, assumptions). Edit and confirm; the card lands in **To do**, and the file is written under the card's working directory (`specs/<slug>/spec.md`).
3. **Kanban.** Columns: **Signals**, **To do**, **Development**, **Review**, **Shipping**, **Done**. Drag with pointer/touch (visible drop target) or use **Move to…** on each card. Review maps to factory states that need a person: `--approve-spec` / `awaiting_approval`, constitution violations, recurring-finding escalation, blocked/failed runs, deliveries waiting for accept/reject, and ship failures (`ship_failed`, `ship_blocked`, `ship_forbidden`, `shipped_rolled_back`). **Shipping** is the in-flight `--ship` column; a successful smoke check moves the card to Done.
4. **Development starts a run.** Moving a card to Development launches Claude Code with `/factory … using the existing specification at <specPath>`, plus the card's `--rounds` / `--approve-spec` / stop-on-recurring flags. Spec refines and freezes that file instead of starting from an empty brief. A double-start guard refuses a second launch while one is starting or running. The card links to the run in Overview and follows status automatically. Cards that originated from Signals always pass `--approve-spec`.

Limitations: starting a run needs Claude Code with the Workflow tool and the Factory plugin/skill available; the optional API key path cannot start runs. The board does not stop or steer an in-flight workflow beyond what `/factory` already does. **Signals never start runs.**

### Signals

Goal: the factory discovers improvement ideas in a controlled way and adds them to the backlog — you decide what becomes a run.

**Routines (2.2).** Copy `.factory/signals.example.yaml` to `<workdir>/.factory/signals.yaml` (also printed by `python3 skills/factory/signals.py example-config`). A 2.1 flat `web` / `test` / `schedule` file still loads as a single routine named `default`. Each named routine has:

| Parameter | Meaning |
|---|---|
| `seeds` | Starting points: `github_trending`, `github_top_repos` (languages/topics/`min_stars`/`window`), `watch_repos`, `accounts`, `competitors`, `urls`, `keywords` |
| `comparison` | Default `target: self` (this project's README/constitution). Optionally another `repo` / `description` so signals are framed as *what they have that we lack* |
| `divergence` | `0` seeds only; `1` follow links out of seeds; `2` related repos/people/products; `3` open exploration (domain allowlist required). Every fetched item carries a hop counter and `hopPath` evidence |
| `max_duration_seconds` | Hard wall-clock stop (partial results kept) |
| `token_budget` / `usd_budget` | Enforced from real Claude Code `--output-format json` usage / `total_cost_usd` |
| `max_rounds` / `max_queries_per_round` / `max_pages_per_round` | Hard caps (also overlaid by constitution `web` limits when stricter) |
| `max_autonomy` | Max signal types this routine may propose; further capped by constitution `autonomy_level` |
| `cadence` | `cron` (documentation) + `interval_seconds` for the cockpit scheduler |
| `enabled` / `paused` | Pause/resume without deleting the routine |
| `domain_allowlist` / `domain_denylist` | Host policy for web fetches |
| `web_enabled` / `test.*` | Per-routine sources |

Complete example (GitHub top repos vs our product) lives in `.factory/signals.example.yaml` under `routines.github-top-vs-us`.

**Two sources.**

1. **Web (controlled).** Each routine builds a query plan from its seeds, fetches through local Claude Code web tools (or a pluggable fetcher in tests), enforces hop/divergence and domain policy, dedupes against cards and dismissals, judges gaps against the comparison target + constitution, and emits a signal only with evidence URLs.
2. **Continuous product testing.** Functional / non-functional / behavioural commands whose failures become signals with log evidence.

**Autonomy (from the constitution frontmatter, capped by the routine).**

| Level | Effect |
|---|---|
| 0 | Observe only: log the round, propose nothing to the board |
| 1 | Fixes / improvements / regressions / security / performance / accessibility / cost |
| 2 | Level 1 + new features |
| 3 | Level 2 + new modules |

`signals_per_week` caps how many auto-discovered cards may be proposed in seven days. Anything above the level or cap is dropped (reason recorded in the run log).

**Board workflow.** The Planning board has a **Signal routines** panel (list, validate, edit YAML, Run now, Pause/Resume, run history with duration/pages/hops/tokens/cost/drops). Signal cards are compact on narrow screens: title, tags, one-line summary; tap opens a detail sheet with evidence and hop path. Use **Promote** or **Spec** (obvious icon+label row) to convert a signal into a To do card — never auto-starts a run. Auto-discovered cards always force `--approve-spec`.

**Scheduling.**

```bash
# cron — Monday 09:00 local, one routine
0 9 * * 1 cd /path/to/project && python3 /path/to/skills/factory/signals.py routines run github-top-vs-us --workdir .

# launchd — similar: ProgramArguments invoke signals.py routines run …
```

While `/factory cockpit` is running, a background tick runs due **routines** when each routine's `cadence.interval_seconds` has elapsed. Recent runs show tokens/cost from Claude Code JSON usage.

```
/factory signals
/factory signals github-top-vs-us
/factory signals --source test --dry-run
python3 skills/factory/signals.py routines list --workdir .
python3 skills/factory/signals.py --workdir . routines validate
python3 skills/factory/signals.py routines run github-top-vs-us --dry-run --workdir .
python3 skills/factory/signals.py validate-config --workdir .
# `--workdir` is accepted before or after the subcommand.
```

### Constitution

Standing, human-owned rules live in `<workdir>/.factory/constitution.md`: YAML frontmatter plus fixed Markdown sections with numbered articles.

Frontmatter (machine fields): `version`, `autonomy_level`, `signals_per_week`, `budgets`, `allowed_sources`, optional `web` limit overlays, optional `ship: allow|forbid|require` (default `allow`), `amendments` log. Sections: Mission and non-goals; Inviolable rules (MUST / MUST NOT); Definition of ready; Evolution policy; Technical, data, privacy and security constraints. `ship: forbid` blocks `ship.py` even when `--ship` is present. `ship: require` means the project expects a production ship after acceptance; Factory still never deploys without `--ship`.

Every signal and every spec must cite the articles it respects (for example `Article 2.4`). The Spec phase runs `constitution.py check`; failures return status `constitution_violation`. Only humans amend the file (bump `version`, append `amendments`). The factory never edits it. If `.factory/constitution.md` is missing and `.specify/constitution.md` (or `memory/constitution.md`) exists, Factory copies it once into `.factory/`.

```
/factory constitution init
/factory constitution init --draft          # seed notes from README for you to edit
python3 skills/factory/constitution.py show --workdir .
python3 skills/factory/constitution.py --workdir . check --text path/to/spec.md
# `--workdir` is accepted before or after the subcommand.
```

This repository’s own constitution at `.factory/constitution.md` is the reference example. A generic template is at `skills/factory/templates/constitution.md`.

### Human-in-the-loop (signals → run)

Nothing discovered by signals starts a factory run by itself.

1. A signals round proposes cards into **Signals** (or only logs them at autonomy 0).
2. You dismiss, promote to **To do**, or turn into a spec (still **To do**, `--approve-spec` on).
3. You move the card to **Development** when you want a run; the launch always includes `--approve-spec` for signal-originated cards.
4. The loop may pause at `awaiting_approval` for you to edit criteria, and may stop with `constitution_violation` if citations/rules fail.

### Breaker

Each Validate round includes an adversarial **breaker** (`breaker.py`) unless you pass `--no-breaker`. Its only job is to break the change. A finding counts only when a new failing test or a reproducible command exits non-zero; unproven opinions are discarded. Proven findings go back as defects. After a fix, the proving test can join the locked acceptance suite. Harness order matches cross-model review: OpenCode, Codex, Gemini, then Claude. The breaker is budgeted by rounds and tokens.

### Shipping to production

`--ship` is opt-in. Factory never deploys, pushes a ship branch, or merges a ship PR unless the request includes `--ship` (or you run `ship.py run` yourself). Missing `.factory/ship.yaml` stops **before** deploy.

**Setup**

1. Copy `.factory/ship.example.yaml` to `.factory/ship.yaml` (or print a starter with `python3 skills/factory/ship.py example-config`).
2. Set `deploy_cmd` to the command that actually ships this repo.
3. Set at least one smoke check: `smoke.urls` and/or `smoke.command`.
4. Choose rollback: `git_revert` (revert the merge on the base branch, push, redeploy) or `custom` with `rollback_cmd`.
5. Validate: `python3 skills/factory/ship.py validate --workdir .`
6. Dry-run: `/factory <same request> --ship --dry-run` or `python3 skills/factory/ship.py run --workdir . --dry-run`

`deploy_cmd` examples (replace with your real command):

```yaml
# GitHub Actions
deploy_cmd: "gh workflow run deploy.yml --ref main && gh run watch --exit-status"

# Vercel
deploy_cmd: "vercel deploy --prod --yes"

# Netlify
deploy_cmd: "netlify deploy --prod"

# Docker over SSH
deploy_cmd: "docker build -t app:prod . && docker save app:prod | ssh deploy@example.com docker load && ssh deploy@example.com ./scripts/restart.sh"
```

Smoke checks hit the live URLs after deploy (`expect_status`, optional `expect_body_contains`) and/or run `smoke.command`. Any failure triggers rollback.

**What `--ship` does**

After the main agent accepts the delivery (and after `--land` when both flags are set):

1. Create `branch_prefix` + timestamp (default `factory/ship-…`) and push it.
2. Open a PR against `base_branch` with `gh` (`FACTORY_GH` overrides the binary).
3. Wait for CI (`ci_timeout`, default 1800s). CI failure aborts; nothing is merged or deployed.
4. If `merge: true` (default), merge with `merge_method` (`squash`, `merge`, or `rebase`). If `merge: false`, leave the PR open and skip deploy unless `deploy_on_open: true`.
5. Re-check config, run `deploy_cmd`, then smoke.
6. Record the attempt under `$FACTORY_HOME/ship/`.

`--ship --dry-run` walks the same plan and prints the commands it would run. It does not push, merge, or deploy.

**Failure behaviour**

| Status | Meaning |
|---|---|
| `ship_blocked` | Missing or invalid `.factory/ship.yaml`; stopped before deploy |
| `ship_forbidden` | Constitution frontmatter `ship: forbid` |
| `ship_failed` | PR, CI, merge, or deploy failed |
| `pr_open` | `merge: false`; PR left open, deploy skipped |
| `shipped_rolled_back` | Deploy or smoke failed; rollback ran |
| `shipped` | Deploy and smoke succeeded |

A planning-board card in **Shipping** follows an in-flight attempt. Success moves it to **Done**. Rollback or failure returns it to **Review** with the ship evidence. Overview lists recent ship records.

**Combining flags and constitution**

- `--land` then `--ship`: land first (factory gates on the integrated commit), then ship the resulting tree.
- Breaker stays on during Validate unless `--no-breaker`. Shipping does not replace validation.
- Constitution `ship: allow` (default): `--ship` is permitted.
- `ship: forbid`: `ship.py` refuses.
- `ship: require`: the project expects production ship after acceptance; the human still has to pass `--ship`. There is no silent auto-deploy.

### Evals

`/factory evals` runs a fixed task set. `python3 skills/factory/evals/evals.py gate --min-pass-rate 1.0` (CI) proves the graders without launching agents; `evals.py check` still exists and does the same grader proof. Each trial is a full factory run and uses model budget. `--ab` compares two factory versions on the same tasks with blind labels; the new version stays only if it wins.

See `skills/factory/evals/README.md`.

## Configuration

None of these values are secrets. Do not put API keys in this repository.

| Variable | Default | Purpose |
|---|---|---|
| `CLAUDE_CONFIG_DIR` | `~/.claude` | Claude Code config directory |
| `FACTORY_HOME` | `$CLAUDE_CONFIG_DIR/factory` or `~/.claude/factory` | Run records, verdicts, cockpit token, evals, lander queue |
| `FACTORY_PORT` | `8787` | Local cockpit port (always bound to `127.0.0.1`) |
| `FACTORY_TRUSTED_ORIGINS` | unset | Comma-separated extra Host/Origin values allowed for the cockpit (e.g. `https://mybox.tailXXXX.ts.net`). Loopback stays allowed. |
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
AGENTS.md
.factory/constitution.md
.factory/signals.example.yaml
.factory/ship.example.yaml
skills/factory/SKILL.md
skills/factory-guide/SKILL.md
skills/factory/factory.js
skills/factory/cockpit.py
skills/factory/cockpit.html
skills/factory/board.py
skills/factory/signals.py
skills/factory/constitution.py
skills/factory/templates/constitution.md
skills/factory/cloud/index.html
skills/factory/ontology.py
skills/factory/ontology/dev-v1.json
skills/factory/tests/
skills/factory/metrics.py
skills/factory/codegraph.py
skills/factory/crossreview.py
skills/factory/breaker.py
skills/factory/mutate.py
skills/factory/lander.py
skills/factory/ship.py
skills/factory/evals/
docs/images/
docs/releases/v2.1.0.md
docs/releases/v2.2.0.md
docs/releases/v2.3.0.md
docs/releases/v2.3.1.md
docs/demo/generate.py
tests/
```

## License

Apache License 2.0. Copyright 2027 Rui Machado. See [LICENSE](LICENSE).
