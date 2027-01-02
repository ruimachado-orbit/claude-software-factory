# Changelog

## 2.3.1 — 2027-01-02

Point-by-point project review, cockpit visual QA, and safe fixes from the 2.3.0 audit.

### Fixes

- YAML parser strips unquoted inline `#` comments so `.factory/ship.example.yaml` validates.
- `constitution.py` / `signals.py` accept `--workdir` before or after the subcommand.
- Helpers default `FACTORY_HOME` like the cockpit (`CLAUDE_CONFIG_DIR/factory` when set).
- `evals.py gate` defaults to suite `all` when no regression tasks exist.
- Cockpit applies Host allowlist to `GET /` and `GET /ping`; production line sizes for seven nodes (Ship + Delivery); plugin version in chrome; breaker lists in Overview; Shipping column fallback; cloud title/h1 match.
- Ship: dry-run no longer moves board cards; git/gh use argv lists; `git_revert` runs on `base_branch`.
- Lander lock paths confined to the worktree.
- Planning board touch targets ≥44px; phone routines table stacked cards (no “Stat us” wrap / button overlap).
- Planning board visual pass: Ideas collapse frees the kanban column; full action labels; readable confidence/hop chips; markdown-free card previews; content-sized cards; Recent runs table; literal `--ship`; phone columns ~85vw with peek.
- Overview visual pass: memory graph labels only projects until a node is selected and hide when they would collide; phone time/cost bars keep a readable track; ship log statuses read as words; blocked ships say smoke not run; production-line checks stay readable; KPI comparisons sit on their own line; attention copy uses item/items.
- Overview follow-up: run tables stay readable on tablet and phone; a failed run marks the stage where it stopped; phone attention rows keep the View button on the same line as the title.

### Docs

- Full review: `docs/reviews/2027-01-02-full-review.md`. Visual QA log: `docs/reviews/cockpit-visual-qa.md`.
- CONTRIBUTING / PR template use `evals.py gate`. README screenshots refreshed. Demo generator seeds all UI states.

## 2.3.0 — 2027-01-02

Opt-in **`--ship`** to production, adversarial **breaker** in every validation round, stronger **`--land`** factory gates, and a **factory-guide** operating skill.

### Ship (`--ship`)

- Never ships without the flag. After acceptance (and after `--land` when used): branch + PR via `gh`, wait for CI, merge (squash default; `merge: false` leaves the PR open), run `deploy_cmd` from `.factory/ship.yaml`, then smoke checks.
- Smoke failure → automatic rollback (`git_revert` + redeploy, or `rollback_cmd`), reopen the board card in Review with evidence, status `shipped_rolled_back`.
- Missing/invalid config → `ship_blocked` before deploy, listing what is missing. Constitution `ship: allow|forbid|require`. `--ship --dry-run` simulates the pipeline.
- Cockpit: **Shipping** column (Review → Shipping → Done) and Overview ship log. Helper: `ship.py validate|run|example-config`. Example: `.factory/ship.example.yaml`.

### Breaker

- Every validation round runs an adversarial validator (`breaker.py`) unless `--no-breaker`. Findings without a new failing test/command are discarded; proven ones return as defects and should join the locked acceptance suite after the fix.
- Harness order matches cross-review (OpenCode → Codex → Gemini → Claude fallback). Proven/discarded lists appear in the Workflow result, cockpit, and delivery report.

### Land gates

- Besides user `--check`, each exact batch commit also runs locked acceptance tests (when present) and `evals.py gate` (configurable; `--no-factory-gates` / `--no-evals-gate`).
- Documents and tests the case where two commits pass alone but fail together → one returned.

### Docs & guide

- README **Shipping to production** guide; breaker and land-gates sections; mermaid updated; `docs/releases/v2.3.0.md`; cockpit screenshots with Shipping.
- New skill `skills/factory-guide/SKILL.md` (operate/configure/troubleshoot) + root `AGENTS.md`. CI drift test requires the guide to list every `skills/factory` script.

### Fixes (from 2.2.0 macOS e2e)

- Signals fetcher passes `--allowedTools WebSearch,WebFetch`; denied web tools fail the run with a clear error in run history.
- Weekly signal cap is per project/workdir (not board-wide).
- Hop paths for linked repo pages from topic/search seeds are recomputed (no more false hop 0).
- Built-in YAML parser supports folded/literal blocks (`>`, `>-`, `|`, `|-`, …).
- Cockpit: card tags wrap instead of truncating; routine actions wrap on narrow viewports; Ideas panel stays collapsed on mobile until tapped; Promote refreshes board state (card + sheet).
- Token UI shows input / output / cache separately; budgets prefer cost and exclude cache reads from token totals.

## 2.2.0 — 2027-01-02

Parametrised signal **routines**, real Claude Code token/cost capture, and a compact tablet/phone Planning board.

### Signal routines

- Multiple named routines in `.factory/signals.yaml` (`seeds`, `comparison`, `divergence` 0–3 with hop paths, `max_duration_seconds`, token/$ budgets, query/page/round caps, `max_autonomy`, cadence, pause).
- Backward compatible: a 2.1 flat `web`/`test`/`schedule` config loads as routine `default`.
- CLI: `signals.py routines list|validate|run <name> [--dry-run]`; `/factory signals <routine>`.
- Cockpit **Signal routines** panel: validate, edit YAML, Run now, Pause/Resume, run history (duration, pages, hops, tokens/cost, drops).
- Signal cards show routine name, hop path and evidence; **Promote** / **Spec** convert without starting a run.
- Duration hard-stop keeps partial results. Routines never auto-start factory runs.

### Usage / cost fix

- Web and judge rounds call `claude -p --output-format json` and record `usage` + `total_cost_usd` in the run log; budgets enforce those real numbers (fixes “tokens 0” after successful rounds).

### Planning board UX

- Compact cards (2-line title, one-line summary); tap opens a detail sheet.
- Signal actions as a single row of small Promote / Spec / Dismiss controls; Move to… in an overflow menu.
- Columns min-width ~260px with horizontal scroll-snap; Ideas collapses/stacks above the board on narrow viewports.

### Docs & other

- README routine parameter table + GitHub-top-vs-us example; mermaid updated; `docs/releases/v2.2.0.md`; screenshots at ~390px and ~1024px.
- Tests: config migration, hop enforcement, duration stop, autonomy cap, usage parse, never-auto-start.

## 2.1.0 — 2027-01-02

Controlled improvement signals and a human-owned project constitution. Discovery never starts a run; auto-discovered work always forces `--approve-spec`.

### Signals

- **`/factory signals`** (`signals.py`): per-project `.factory/signals.yaml` configures web sources (trending languages/topics, watched repos, accounts, competitors, keywords) and hard limits (rounds, queries/pages, domain allow/deny, token/$ budget, schedule).
- **Web source:** collect via local Claude Code web search/fetch (or a pluggable fetcher), dedupe against the board and dismissed fingerprints, judge against the constitution, require evidence links.
- **Test source:** recurring functional, non-functional, and behavioural checks; failures become signals with log evidence.
- **Planning board:** new first column **Signals** (`auto-discovered` + `web`/`test` + type). Dismiss (remembered), turn into spec, or promote to To do. Signals never start runs; Development from Signals is refused.
- **Autonomy levels** 0–3 and `signals_per_week` from the constitution. Level 0 observes only. Types above the level are dropped.
- **Scheduler:** cron/launchd examples in the README; cockpit daemon ticks `cockpit_interval_seconds`. Runs logged under `$FACTORY_HOME/signals/runs` with cost when available.

### Constitution

- **`.factory/constitution.md`:** Markdown with YAML frontmatter (version, autonomy, weekly cap, budgets, allowed sources) and fixed sections with numbered articles.
- Specs and signals must cite articles; Spec/review report `constitution_violation`. Humans amend; the factory never edits the file. Amendments are versioned in frontmatter.
- Import from spec-kit (`.specify/…/constitution.md`) when `.factory/` is missing. `/factory constitution init` scaffolds (optional `--draft` from README).
- This repository ships its own constitution and `skills/factory/templates/constitution.md` plus `.factory/signals.example.yaml`.

### Docs & other

- README modules for signals and constitution, human-in-the-loop path, updated mermaid diagram, scheduling examples.
- Release notes: `docs/releases/v2.1.0.md`. Cockpit screenshots regenerated with the Signals column.
- Tests: config validation, autonomy filtering, dedupe, constitution parse/violation, signals never auto-start, loop `constitution_violation`.

### Breaking changes

- None for existing runs. Additive column, APIs, Workflow fields (`constitution`, `constitutionHelper`), and status `constitution_violation`.

## 2.0.0 — 2027-01-02

Factory 2.0. Suggested by the community on the launch post (six loop improvements), plus the planning board and tablet/Tailscale access built on this branch. Thanks to Alex Liverant for the earlier loop safeguards kept from 1.5.0.

### Loop

- **Locked acceptance tests.** After the plan freezes the criteria, acceptance/criteria test files designated at plan time are hashed into `criteria-lock.json`. Implementers and fixers are told they are read-only; each validation round re-checks digests. Tampering stops the loop with `criteria_tampered`. Legitimate changes go through a recorded review (`criteriaRevision`) rather than silent edits.
- **Spec-first diagnosis.** When the loop hits `max_rounds`, `recurring`, `budget`, `stalled`, or `criteria_tampered`, an Opus pass asks whether the frozen spec/criteria are the problem before suggesting more implementation (`specDiagnosis`). Validators may flag criteria as `ambiguous` or `untestable` (`criterionFlags`), shown in the verdict and the cockpit.
- **Clean-checkout validation.** The usage/output validator runs from a fresh git worktree or copy of the delivered state, not the implementer's dirty workspace, and must actually run/open the result.
- **Token / dollar budget.** `--budget <tokens>` or `--budget $<dollars>` (Workflow args field `budget`) stops the loop with status `budget` and a clear message. The cockpit shows cost per acceptance criterion (equal-split estimate when finer attribution is unavailable).
- **Optional `.specify/` import.** If the project has a spec-kit tree (`.specify/spec.md`, `plan.md`, constitution), the Spec phase uses it as the starting point and standing principles. No hard dependency on spec-kit tooling.

### Planning board & access (formerly drafted as 1.6.0)

- **Planning board** tab in `/factory cockpit`: Ideas chat (local Claude Code; optional API-key fallback for ideas/spec only), Turn into spec, kanban (To do → Development → Review → Done). Moving to Development starts `/factory` with a double-start guard.
- **Touch / tablet:** pointer-event drag with drop targets, **Move to…** fallback, larger tap targets, responsive layout. Mid-drag state survives the 3s poll.
- **Tailscale Serve:** relative `/api/…` paths; `FACTORY_TRUSTED_ORIGINS` for Host/Origin behind a reverse proxy; still binds `127.0.0.1`.

### Evals & CI

- **`evals.py gate [--min-pass-rate 1.0] [--suite …] [--batch …]`.** Always runs grader integrity (`check`). With a graded batch, fails when the suite pass rate is below the threshold. CI uses the cheap no-batch path.

### Breaking changes

- **Additive Workflow args:** existing fields keep their meaning. New optional fields: `budget`, `specify`, `criteriaRevision`. New result statuses/fields: `criteria_tampered`, `specDiagnosis`, `criterionFlags`, `criteriaLock`, `criterionCosts`, `cleanCheckout`.
- **Board flag name:** Development starts now emit `--no-recurrence-stop` (aligned with SKILL.md), not `--no-stop-on-recurring`.
- **CI:** the eval step runs `evals.py gate` instead of bare `check` (same cheap work without `--batch`).

## 1.5.0 — 2027-01-02

Three loop safeguards. Thanks to Alex Liverant for suggesting these safeguards.

- **Recurring-finding stop.** When a validation finding that was fixed in an earlier round comes back, the loop stops before spending its remaining rounds and returns the status `recurring`. An Opus agent writes down the likely structural cause and the options, and the main agent asks the user how to proceed. A finding is the same when the same criterion id fails again after passing, or when an issue comes back at the same place with materially the same description; validators can also link a new issue to a finding fixed earlier. On by default; `--no-recurrence-stop` (`stopOnRecurrence: false`) disables the stop and still records recurrences.
- **Acceptance-criteria approval gate.** `--approve-spec` (`approveSpec: true`) pauses after the planner has challenged the spec and before implementation, with the status `awaiting_approval`. The user approves or edits the criteria; the relaunch with `approved: true` keeps the spec frozen. Off by default.
- **Assumption check.** Before planning, the main agent's `assumptions` about the existing project and the spec writer's assumptions are checked against the code and marked confirmed, wrong, or unverifiable. Wrong ones are corrected in the brief and, when needed, in the spec. Results are returned in `assumptionCheck`. On by default; `--no-assumption-check` disables it.
- The cockpit shows the new statuses, recurring findings, assumption checks, and the recurrence diagnosis. Hand-offs do not count towards autonomy.
- Fixed: the workflow result referenced `crossLog` outside the round loop where it was declared, so a run failed at its final step.
- Added `tests/` with Node tests for recurrence detection and a simulated run of the loop with fake agents.
- Development ontology `dev-v1` (`skills/factory/ontology/dev-v1.json`): the memory graph gains typed run, role, criterion, finding, decision and check nodes with relations (`targets`, `worked on`, `has criterion`, `yields`, `about`, `verdict`, `evidenced by`, `enforced by`). `ontology.py` validates a graph against the vocabulary and `cockpit.memory()` enriches the flat graph from runs, lessons and local transcripts.
- Lesson documents may carry `ontology`, `appliesTo`, `evidenceRefs` and `enforcedAs`; exported run records include `ontology: "dev-v1"`.
- `docs/demo/generate.py` writes ontology fields, a validator issue and accepts `FACTORY_DEMO_DATA` to choose where the demo project folders go.
- Unit and end-to-end tests under `skills/factory/tests/`.
- Repository guardrails: CI workflow (`test` check), CODEOWNERS, pull-request template, `SECURITY.md`, `docs/repository-guardrails.md`, and a ruleset protecting `main` and `v*` tags.

## 1.4.0 — 2027-01-01

First public release of the Claude Code `/factory` skill.

- Spec, plan, implement, validate, and fix loop, with a frozen spec and acceptance criteria.
- Local cockpit for runs, cost, lead time, lessons, and delivery verdicts.
- Optional shared memory through a Claude artifact that the installer configures; no account-specific artifact is bundled.
- Cross-model review through OpenCode, Codex, or Gemini, with a Claude fallback.
- Mutation checks when Stryker or mutmut is already installed.
- Blind dual builds for hard tasks.
- Optional lander (`--land`) that integrates queued changes in a temporary worktree.
- Eval suite with graders, capability/regression suites, and blind A/B comparison of factory versions.
- Per-project decision files: `specs/design-principles.md`, `specs/project-goals.md`, and `specs/empirical-research.md`.
- Cockpit, shared dashboard, workflow labels, and helper CLI messages are in English. Eval task fixtures stay in Portuguese.
- README documents cockpit observability: runs, step traces, tokens, cost, memory graph, evals, disk paths, and the local API.
- Shared-memory export does not send the machine hostname. `FACTORY_MACHINE_NAME` opts in to a chosen label; otherwise a local anonymous id is used. The project folder name is sent only when `FACTORY_SEND_PROJECT_NAME` is set.
