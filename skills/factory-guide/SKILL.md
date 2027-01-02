---
name: factory-guide
description: Operating manual for the Factory plugin — setup, configure, operate, explain or troubleshoot (not for running a build; use /factory for builds).
---

# Factory guide

Use this skill when the user asks how to **set up, configure, operate, explain, or troubleshoot** the Factory plugin. Do **not** use it to run a production build — that is `/factory` (`skills/factory/SKILL.md`).

Prefer linking to README sections over pasting long examples.

## Module map (`skills/factory/`)

| Module | Role |
|---|---|
| `SKILL.md` | `/factory` build-loop skill (Workflow + verdict) |
| `factory.js` | Background Workflow: Spec → Plan → Implement → Validate → Fix (+ Ship intent) |
| `board.py` | Planning board store: Ideas, cards, column moves; Development starts a local `/factory` |
| `cockpit.py` / `cockpit.html` | Local dashboard (Overview + Planning board); `--serve`, `--watch`, `--cloud`, `--json` |
| `signals.py` | Improvement signals + named **routines** (never starts a factory run) |
| `constitution.py` | Human-owned `.factory/constitution.md`; cite articles; `constitution_violation` |
| `lander.py` | `--land` integrator: batch cherry-picks, user `--check` + factory gates, bisect |
| `crossreview.py` | Blind non-Claude review (OpenCode → Codex → Gemini → Claude fallback) |
| `breaker.py` | Adversarial validator; keeps only findings with a **failing** proof |
| `ship.py` | Opt-in `--ship`: PR, CI, merge, deploy, smoke, rollback |
| `evals/` (`evals.py`) | Graders, suites, A/B, CI `gate` |
| `metrics.py` | Run clock, finish/export, lesson pick/snapshot |
| `mutate.py` | Optional mutation score (Stryker/mutmut if already installed) |
| `codegraph.py` | Lightweight code overview / focus / find for large trees |
| `ontology.py` + `ontology/` | Memory-graph vocabulary (`dev-v1`) |
| `templates/` | Constitution scaffold |
| `cloud/index.html` | Shared artifact dashboard (rebuild: `cockpit.py --cloud`) |

## Config files

| Path | Purpose |
|---|---|
| `.factory/constitution.md` | Frontmatter (`autonomy_level`, `ship: allow\|forbid\|require`, budgets…) + numbered articles. Humans amend; factory never edits. |
| `.factory/signals.yaml` | Named routines (seeds, comparison, hops, budgets). Weekly cap is per workdir. Example: `.factory/signals.example.yaml` |
| `.factory/ship.yaml` | Deploy/smoke/rollback for `--ship`. Example: `.factory/ship.example.yaml` |
| `.specify/` | Optional spec-kit import (`spec.md`, `plan.md`, constitution) when present |

Minimal ship stub:

```yaml
deploy_cmd: "gh workflow run deploy.yml --ref main"
smoke:
  urls: [{url: https://example.com/health, expect_status: 200}]
rollback: {strategy: git_revert}
```

See README **Shipping to production**.

## Flags (`/factory …`)

| Flag | Default | Notes |
|---|---|---|
| `--rounds N` | 4 | Validation/fix rounds |
| `--budget N` / `--budget $N` | off | Stop with status `budget` |
| `--approve-spec` | off | Pause before implement |
| `--no-recurrence-stop` | stop on | Keep going after a finding returns |
| `--no-assumption-check` | off (check is on) | Skip assumption check |
| `--no-breaker` | breaker on | Disable adversarial validator |
| `--land` | off | Queue/integrate via `lander.py` |
| `--ship` | off | After accept (+ land): PR → CI → merge → deploy → smoke |
| `--ship --dry-run` | — | Simulate ship; no real deploy |
| `--no-factory-gates` | gates on | Land without locked tests / evals gate |
| `--no-evals-gate` | evals gate on | Land with locked tests, skip evals gate |
| `--gates "CMD"` | unset | Extra land checks |
| `signals …` / `constitution …` / `cockpit` / `evals` | — | Subcommands; see `SKILL.md` |
| cockpit `--stop` / `--no-open` | — | Stop the server, or start without opening a browser |

## Cockpit views and card lifecycle

1. **Overview** — runs, phases (including **Ship**), cost, lander queue, ship log, breaker/cross-review quality.
2. **Planning board** — Ideas + kanban.

Columns: **Signals → To do → Development → Review → Shipping → Done**.

- Signals never start runs (Promote/Spec → To do; `--approve-spec` forced). Web fetch uses `--allowedTools WebSearch,WebFetch`; denied tools fail the run.
- Development starts local Claude Code `/factory` once.
- Review: approval, constitution violation, recurrence, blocked/failed, await human verdict.
- Shipping: only with `--ship` (or card `runState` shipping/\*).
- Done: accepted / shipped.

Port default **8787** (`FACTORY_PORT`). Token in URL hash → `X-Token`.

## Safety

- Never commit/push/deploy/publish unless the **user request** asked (`--land` / `--ship`).
- Signals/routines never auto-start factory runs.
- Humans approve specs for signal-originated cards (`--approve-spec`).
- Constitution `ship: forbid` blocks ship; missing `ship.yaml` → `ship_blocked` before deploy.
- Breaker opinions without a failing proof are discarded.

## Common commands

```bash
python3 skills/factory/cockpit.py --no-open
python3 skills/factory/cockpit.py --stop
python3 skills/factory/constitution.py init --workdir .
python3 skills/factory/signals.py routines validate --workdir .
python3 skills/factory/ship.py validate --workdir .
python3 skills/factory/ship.py run --workdir . --dry-run
python3 skills/factory/lander.py land --check "pytest -q" --repo .
# `--workdir` works before or after the subcommand on constitution.py and signals.py.
python3 skills/factory/evals/evals.py gate --min-pass-rate 1.0
python3 skills/factory/breaker.py prove . findings.json
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| Port 8787 in use after update | `python3 skills/factory/cockpit.py --stop` then start again; or set `FACTORY_PORT` |
| Tokens/cost show 0 | Claude Code path must use `claude -p --output-format json`; see README observability / 2.2 notes |
| Board cannot start runs | Install Claude Code CLI on `PATH`, or set `FACTORY_CLAUDE_BIN`; Workflow + Factory skill required |
| Ship stops early | `ship.py validate` — need `deploy_cmd` + smoke; check constitution `ship` |
| Breaker finds nothing | Expected when proofs cannot fail; check `breaker` proven vs discarded in result/cockpit |

## Deeper docs

README: agent loop, Planning board, Signals, Constitution, **Shipping to production**, breaker, land gates, observability, install. Release notes: `docs/releases/`. Build loop detail: `skills/factory/SKILL.md`.
